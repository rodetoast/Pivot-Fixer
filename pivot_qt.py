"""Optional source-only Qt Widgets workspace for Pivot Fixer."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from pathlib import Path
import shutil
import sys

from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QStyle,
    QToolButton, QVBoxLayout, QWidget,
)

from pivot_aseprite import AsepriteEngine
from pivot_diagnostics import configure_logging, event, read_recent_events, user_data_dir
from pivot_png import process_image, save_png
from pivot_qt_theme import EDGE, TEXT, apply_theme
from pivot_settings import default_store

ASE_SUFFIXES = {".ase", ".aseprite"}
CHECKED = Qt.CheckState.Checked
ROLE = Qt.ItemDataRole.UserRole


class JobQueue:
    """One worker, one latest preview, one explicit write/analysis action."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pivot-qt")
        self.active = None
        self.preview = None
        self.action = None

    def submit(self, kind, work, complete):
        setattr(self, kind, (work, complete))
        self.dispatch()

    def dispatch(self):
        if self.active is not None:
            return
        kind = "action" if self.action is not None else "preview"
        job = getattr(self, kind)
        if job is not None:
            setattr(self, kind, None)
            work, complete = job
            self.active = self.pool.submit(work), complete

    def poll(self):
        if self.active is not None and self.active[0].done():
            future, complete = self.active
            self.active = None
            try:
                result = future.result()
            except Exception as exc:
                complete(None, exc)
            else:
                complete(result, None)
        self.dispatch()

    def close(self):
        self.preview = None
        self.pool.shutdown(wait=False, cancel_futures=True)


def qimage(image):
    with image.convert("RGBA") as rgba:
        return QImage(rgba.tobytes(), rgba.width, rgba.height,
                      QImage.Format.Format_RGBA8888).copy()


def read_ase_preview(engine, path, frame):
    output = engine.export_aseprite_preview_png(str(path), frame)
    if not output:
        raise ValueError("Aseprite 미리보기를 내보내지 못했습니다.")
    try:
        with Image.open(output) as image:
            return qimage(image)
    finally:
        shutil.rmtree(Path(output).parent, ignore_errors=True)


class PixelCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("픽셀 미리보기")
        self.image = None
        self.peer = None
        self.fit = True
        self.tile = QImage(16, 16, QImage.Format.Format_RGB32)
        self.tile.fill(QColor("#303548"))
        with QPainter(self.tile) as painter:
            painter.fillRect(0, 0, 8, 8, QColor("#272C3B"))
            painter.fillRect(8, 8, 8, 8, QColor("#272C3B"))

    def set_image(self, image):
        self.image = image
        self.update()

    def available_scale(self):
        room = self.rect().adjusted(10, 10, -10, -10)
        return min(room.width() / self.image.width(), room.height() / self.image.height())

    def image_rect(self):
        if self.image is None:
            return QRect()
        image = self.image
        scale = self.available_scale()
        if not self.fit:
            scale = 1 / self.devicePixelRatioF()
        else:
            if self.peer is not None and self.peer.isVisible() and self.peer.image is not None:
                scale = min(scale, self.peer.available_scale())
            if scale >= 1:
                scale = int(scale)
        width, height = max(1, round(image.width() * scale)), max(1, round(image.height() * scale))
        return QRect((self.width() - width) // 2, (self.height() - height) // 2, width, height)

    def paintEvent(self, _):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor("#191C2A"))
            painter.setPen(QColor(EDGE))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            if self.image is None:
                painter.setPen(QColor("#B7B9CB"))
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "미리보기 없음")
                return
            area = self.image_rect()
            painter.save()
            painter.setClipRect(area.intersected(self.rect()))
            visible = area.intersected(self.rect())
            for y in range(visible.top() - (visible.top() - area.top()) % 16, visible.bottom() + 1, 16):
                for x in range(visible.left() - (visible.left() - area.left()) % 16, visible.right() + 1, 16):
                    painter.drawImage(QPoint(x, y), self.tile)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.drawImage(area, self.image)
            painter.setPen(QPen(QColor("#8ED4B4"), 1))
            center = QPoint(area.x() + area.width() // 2, area.y() + area.height() // 2)
            painter.drawLine(center.x() - 5, center.y(), center.x() + 5, center.y())
            painter.drawLine(center.x(), center.y() - 5, center.x(), center.y() + 5)
            painter.restore()


def label(text, role=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


def panel():
    frame = QFrame()
    frame.setProperty("panel", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(8)
    return frame, layout


def file_list():
    widget = QListWidget()
    widget.setUniformItemSizes(True)
    widget.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    return widget


class PivotWorkspace(QMainWindow):
    def __init__(self, host=None):
        super().__init__()
        self.setWindowTitle("Pivot Fixer")
        self.setAcceptDrops(True)
        self.setMinimumSize(640, 520)
        self.resize(1120, 700)
        self.queue = JobQueue()
        self.generation = 0
        self.busy = False
        self.mode = 0
        self.host = host if host is not None else default_store().read()[0].get("aseprite_path")
        self.metadata = {}
        self.layer_choices = {}
        self.outputs = {}
        self.updating_controls = False
        self.history = deque(maxlen=100)
        self.preview_timer = QTimer(self, singleShot=True, interval=95)
        self.preview_timer.timeout.connect(self.request_preview)
        self.poll_timer = QTimer(self, interval=20)
        self.poll_timer.timeout.connect(self.queue.poll)
        self.poll_timer.start()

        root = QWidget(objectName="workspace")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 10)
        outer.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Pivot Fixer", "title"))
        top.addStretch()
        self.mode_buttons = QButtonGroup(self)
        for i, title in enumerate(("PNG", "Aseprite")):
            button = QPushButton(title, checkable=True)
            self.mode_buttons.addButton(button, i)
            button.setChecked(i == 0)
            top.addWidget(button)
        self.mode_buttons.idClicked.connect(self.set_mode)
        history = QPushButton("작업 기록")
        history.clicked.connect(self.show_history)
        top.addWidget(history)
        outer.addLayout(top)

        shell = QSplitter(Qt.Orientation.Horizontal)
        shell.setChildrenCollapsible(False)
        outer.addWidget(shell, 1)
        files, files_layout = panel()
        files.setMinimumWidth(156)
        bar = QHBoxLayout()
        bar.addWidget(label("작업 파일", "heading"))
        bar.addStretch()
        self.add_button = self.tool("파일 추가 (Ctrl+O)", QStyle.StandardPixmap.SP_DialogOpenButton, self.open_files)
        self.remove_button = self.tool("목록에서 제거 (Delete)", QStyle.StandardPixmap.SP_DialogDiscardButton,
                                       self.remove_file)
        bar.addWidget(self.add_button)
        bar.addWidget(self.remove_button)
        files_layout.addLayout(bar)
        self.files_stack = QStackedWidget()
        self.lists = [file_list(), file_list()]
        for i, widget in enumerate(self.lists):
            widget.setAccessibleName(("PNG 파일 목록", "Aseprite 파일 목록")[i])
            widget.currentItemChanged.connect(self.selection_changed)
            widget.itemChanged.connect(self.refresh_controls)
            self.files_stack.addWidget(widget)
        files_layout.addWidget(self.files_stack, 1)
        self.file_count = label("0개", "muted")
        files_layout.addWidget(self.file_count)
        shell.addWidget(files)

        self.work = QSplitter(Qt.Orientation.Horizontal)
        self.work.setChildrenCollapsible(False)
        shell.addWidget(self.work)
        shell.setSizes([205, 865])
        shell.setStretchFactor(1, 1)
        preview, previews = panel()
        preview_bar = QHBoxLayout()
        preview_bar.addWidget(label("미리보기", "heading"))
        preview_bar.addStretch()
        self.zoom_buttons = QButtonGroup(self)
        for i, name in enumerate(("맞춤", "1×")):
            button = QPushButton(name, checkable=True)
            self.zoom_buttons.addButton(button, i)
            button.setChecked(i == 0)
            preview_bar.addWidget(button)
        self.zoom_buttons.idClicked.connect(self.set_zoom)
        previews.addLayout(preview_bar)
        self.canvases = [PixelCanvas(), PixelCanvas()]
        self.canvases[0].peer = self.canvases[1]
        self.canvases[1].peer = self.canvases[0]
        self.image_labels = [label("원본", "muted"), label("보정 결과", "muted")]
        comparison = QHBoxLayout()
        for heading, canvas in zip(self.image_labels, self.canvases):
            column = QVBoxLayout()
            column.addWidget(heading)
            column.addWidget(canvas, 1)
            comparison.addLayout(column, 1)
        previews.addLayout(comparison, 1)
        self.preview_text = label("선택된 파일 없음", "muted")
        self.preview_text.setWordWrap(True)
        previews.addWidget(self.preview_text)
        self.work.addWidget(preview)

        options, self.options_layout = panel()
        self.options_layout.addWidget(label("보정 옵션", "heading"))
        self.options_stack = QStackedWidget()
        self.options_layout.addWidget(self.options_stack, 1)
        self.build_png_options()
        self.build_ase_options()
        self.action = QPushButton()
        self.action.setProperty("role", "primary")
        self.action.clicked.connect(self.run_copy)
        self.options_layout.addWidget(self.action)
        self.work.addWidget(options)
        self.work.setSizes([610, 245])
        self.work.setStretchFactor(0, 1)

        self.status = label("대기 중", "muted")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.status)
        for key, callback in (("Ctrl+O", self.open_files), ("Ctrl+Return", self.run_copy),
                              ("Ctrl+1", lambda: self.set_mode(0)), ("Ctrl+2", lambda: self.set_mode(1))):
            QShortcut(QKeySequence(key), self, activated=callback)
        for widget in self.lists:
            shortcut = QShortcut(QKeySequence("Delete"), widget, activated=self.remove_file)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.set_mode(0)

    def tool(self, title, icon, callback):
        button = QToolButton()
        glyph = self.style().standardIcon(icon).pixmap(18, 18)
        with QPainter(glyph) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(glyph.rect(), QColor(TEXT))
        button.setIcon(QIcon(glyph))
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.clicked.connect(callback)
        return button

    def form_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widget = QWidget()
        form = QFormLayout(widget)
        form.setContentsMargins(1, 4, 6, 4)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        scroll.setWidget(widget)
        self.options_stack.addWidget(scroll)
        return form

    def build_png_options(self):
        form = self.form_page()
        self.png_x, self.png_y = (QSpinBox(minimum=-512, maximum=512) for _ in range(2))
        self.png_center = QCheckBox("가로 중앙 정렬", checked=True)
        self.png_trim = QCheckBox("가로 여백 최소화")
        self.png_rotate = QComboBox()
        self.png_rotate.addItems(["0°", "90°", "180°", "270°"])
        form.addRow("가로 오프셋", self.png_x)
        form.addRow("세로 오프셋", self.png_y)
        form.addRow("회전", self.png_rotate)
        form.addRow(self.png_center)
        form.addRow(self.png_trim)
        for control in (self.png_x, self.png_y):
            control.valueChanged.connect(self.invalidate_preview)
        self.png_rotate.currentIndexChanged.connect(self.invalidate_preview)
        self.png_center.toggled.connect(self.invalidate_preview)
        self.png_trim.toggled.connect(self.invalidate_preview)

    def build_ase_options(self):
        form = self.form_page()
        self.host_button = QPushButton("Aseprite 경로 선택")
        self.host_button.clicked.connect(self.choose_host)
        self.host_status = label("", "muted")
        self.host_status.setWordWrap(True)
        form.addRow(self.host_status)
        form.addRow(self.host_button)
        self.frame = QSpinBox(minimum=1, maximum=1)
        self.frame.valueChanged.connect(self.invalidate_preview)
        self.ranges = QComboBox()
        self.ranges.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        form.addRow("미리보기 프레임", self.frame)
        form.addRow("적용 범위", self.ranges)
        self.layers = file_list()
        self.layers.setAccessibleName("수정 레이어")
        self.layers.setMinimumHeight(76)
        self.layers.setMaximumHeight(104)
        self.layers.itemChanged.connect(self.layer_changed)
        form.addRow(label("수정 레이어", "muted"))
        form.addRow(self.layers)
        self.ase_x, self.ase_y = (QSpinBox(minimum=-512, maximum=512) for _ in range(2))
        form.addRow("가로 오프셋", self.ase_x)
        form.addRow("세로 오프셋", self.ase_y)
        self.axis = QComboBox()
        self.axis.addItems(["X + Y", "X", "Y"])
        form.addRow("보정 축", self.axis)
        self.analysis_button = QPushButton("피봇 분석")
        self.analysis_button.clicked.connect(lambda: self.run_ase_action("analyze"))
        form.addRow(self.analysis_button)

    def resizeEvent(self, event_):
        super().resizeEvent(event_)
        if not hasattr(self, "work"):
            return
        orientation = Qt.Orientation.Vertical if self.width() < 900 else Qt.Orientation.Horizontal
        if orientation != self.work.orientation():
            self.work.setOrientation(orientation)
            self.work.setSizes([275, 310] if orientation == Qt.Orientation.Vertical else [610, 250])

    def set_zoom(self, index):
        for canvas in self.canvases:
            canvas.fit = index == 0
            canvas.update()

    def set_mode(self, mode):
        self.mode = mode
        self.mode_buttons.button(mode).setChecked(True)
        self.files_stack.setCurrentIndex(mode)
        self.options_stack.setCurrentIndex(mode)
        self.selection_changed()

    def current_path(self):
        item = self.lists[self.mode].currentItem()
        return item.data(ROLE) if item else None

    def selection_changed(self, *_):
        if self.mode == 1:
            self.populate_metadata(self.metadata.get(self.current_path()))
        self.refresh_controls()
        self.invalidate_preview()

    def refresh_controls(self, *_):
        widget = self.lists[self.mode]
        checked = sum(widget.item(i).checkState() == CHECKED for i in range(widget.count()))
        self.file_count.setText(f"{widget.count()}개 · 체크 {checked}개" if self.mode == 0
                                else f"{widget.count()}개")
        self.remove_button.setEnabled(widget.currentItem() is not None)
        valid = AsepriteEngine.validate_aseprite_path(self.host)
        self.host_status.setText("Aseprite 실행 경로 확인됨" if valid else "Aseprite 실행 경로 필요")
        have_layers = any(self.layers.item(i).checkState() == CHECKED for i in range(self.layers.count()))
        ready = bool(valid and have_layers and self.current_path() in self.metadata and not self.busy)
        self.host_button.setEnabled(not self.busy)
        self.analysis_button.setEnabled(self.mode == 1 and ready)
        text = f"체크 파일 저장 · {checked}개" if self.mode == 0 else "피봇 복사본 생성"
        self.action.setText(text)
        self.action.setEnabled(not self.busy and (bool(checked) if self.mode == 0 else ready))

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "작업 파일 추가", "",
                                                "작업 파일 (*.png *.ase *.aseprite);;모든 파일 (*)")
        if paths:
            self.add_files(paths)

    def dragEnterEvent(self, event_):
        if any(url.isLocalFile() for url in event_.mimeData().urls()):
            event_.acceptProposedAction()

    def dropEvent(self, event_):
        paths = [url.toLocalFile() for url in event_.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.add_files(paths)
            event_.acceptProposedAction()

    def add_files(self, paths):
        counts = [0, 0]
        seen = [{widget.item(i).data(ROLE).casefold() for i in range(widget.count())}
                for widget in self.lists]
        for raw in paths:
            path = Path(raw)
            if path.is_dir():
                try:
                    candidates = sorted(path.iterdir())
                except OSError:
                    continue
            else:
                candidates = [path]
            for candidate in candidates:
                suffix = candidate.suffix.lower()
                if not candidate.is_file() or suffix not in ASE_SUFFIXES | {".png"}:
                    continue
                mode = int(suffix in ASE_SUFFIXES)
                full = str(candidate.resolve())
                if full.casefold() in seen[mode]:
                    continue
                seen[mode].add(full.casefold())
                item = QListWidgetItem(candidate.name)
                item.setData(ROLE, full)
                item.setToolTip(full)
                if mode == 0:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(CHECKED)
                widget = self.lists[mode]
                widget.addItem(item)
                counts[mode] += 1
                if widget.currentItem() is None:
                    widget.setCurrentItem(item)
        if not self.lists[self.mode].count() and self.lists[1 - self.mode].count():
            self.set_mode(1 - self.mode)
        self.refresh_controls()
        self.set_status(f"PNG {counts[0]}개 · Aseprite {counts[1]}개 추가" if any(counts) else "추가할 파일 없음")

    def remove_file(self):
        widget = self.lists[self.mode]
        if widget.currentRow() >= 0:
            path = self.current_path()
            if self.mode == 1:
                self.metadata.pop(path, None)
                self.layer_choices.pop(path, None)
                self.outputs.pop(path, None)
            widget.takeItem(widget.currentRow())
            self.refresh_controls()
            self.invalidate_preview()

    def choose_host(self):
        path, _ = QFileDialog.getOpenFileName(self, "Aseprite 실행 파일", "", "Aseprite (*.exe)")
        if AsepriteEngine.validate_aseprite_path(path):
            self.host = path
            self.metadata.clear()
            self.selection_changed()

    def populate_metadata(self, metadata):
        self.updating_controls = True
        try:
            self.layers.clear()
            self.ranges.clear()
            self.ranges.addItem("전체 프레임", None)
            self.ranges.addItem("현재 프레임", "current")
            self.frame.setMaximum(max(1, metadata.get("frames", 1)) if metadata else 1)
            if metadata:
                saved = self.layer_choices.get(self.current_path())
                for layer in metadata.get("layers", []):
                    if layer.get("isGroup"):
                        continue
                    item = QListWidgetItem(layer["path"])
                    item.setCheckState(CHECKED if saved is None or layer["path"] in saved
                                       else Qt.CheckState.Unchecked)
                    self.layers.addItem(item)
                for tag in metadata.get("tags", []):
                    self.ranges.addItem(tag["name"], (tag["fromFrame"], tag["toFrame"]))
        finally:
            self.updating_controls = False

    def layer_changed(self, *_):
        if not self.updating_controls and self.current_path():
            self.layer_choices[self.current_path()] = set(self.checked_layers())
            self.refresh_controls()

    def checked_layers(self):
        return [self.layers.item(i).text() for i in range(self.layers.count())
                if self.layers.item(i).checkState() == CHECKED]

    def png_options(self):
        return {"offset_x": self.png_x.value(), "offset_y": self.png_y.value(),
                "h_align": self.png_center.isChecked(), "trim_margin_x": self.png_trim.isChecked(),
                "flip_h": False, "flip_v": False, "rotate_angle": f"{self.png_rotate.currentIndex() * 90}도",
                "transform_order": "before"}

    def invalidate_preview(self, *_):
        if self.updating_controls:
            return
        self.generation += 1
        self.queue.preview = None
        for canvas in self.canvases:
            canvas.set_image(None)
        ase = self.mode == 1
        self.canvases[1].setVisible(not ase or self.current_path() in self.outputs)
        self.image_labels[1].setVisible(not ase or self.current_path() in self.outputs)
        self.image_labels[1].setText("저장된 복사본" if ase else "보정 결과")
        path = self.current_path()
        if self.mode == 1 and path and not AsepriteEngine.validate_aseprite_path(self.host):
            self.preview_text.setText("Aseprite 실행 경로를 선택하세요.")
            self.preview_timer.stop()
        else:
            self.preview_text.setText("미리보기 준비 중…" if path else "선택된 파일 없음")
            if path:
                self.preview_timer.start()
            else:
                self.preview_timer.stop()

    def request_preview(self):
        path, mode, generation = self.current_path(), self.mode, self.generation
        if not path:
            return
        if mode == 0:
            options = self.png_options()

            def work():
                with Image.open(path) as before, process_image(before, options) as after:
                    return qimage(before), qimage(after), None
        else:
            engine = AsepriteEngine(self.host)
            frame = self.frame.value()
            cached = self.metadata.get(path)
            output = self.outputs.get(path)

            def work():
                info = cached or engine.inspect_aseprite_file(path)
                if info is None:
                    raise ValueError("Aseprite 문서 정보를 읽지 못했습니다.")
                original = read_ase_preview(engine, path, frame)
                after = read_ase_preview(engine, output, frame) if output else None
                return original, after, info

        def complete(result, error):
            if generation != self.generation:
                return
            if error:
                self.preview_text.setText(f"미리보기 실패 · {error}")
                event("qt.preview", "failed", code=type(error).__name__)
                return
            before, after, info = result
            self.canvases[0].set_image(before)
            self.canvases[1].set_image(after)
            if info is not None and path not in self.metadata:
                self.metadata[path] = info
                self.populate_metadata(info)
            sizes = f"{before.width()} × {before.height()} px"
            if after is not None:
                sizes += f"  →  {after.width()} × {after.height()} px"
            if info is not None:
                sizes += f" · 프레임 {frame}/{info['frames']} · 보기 레이어"
            self.preview_text.setText(sizes)
            self.refresh_controls()

        self.queue.submit("preview", work, complete)

    def run_copy(self):
        if self.busy or not self.action.isEnabled():
            return
        if self.mode == 1:
            self.run_ase_action("copy")
            return
        widget = self.lists[0]
        paths = [widget.item(i).data(ROLE) for i in range(widget.count())
                 if widget.item(i).checkState() == CHECKED]
        options = self.png_options()

        def work():
            return [(Path(path).name, save_png(path, Path(path).name, options)) for path in paths]

        def complete(results):
            saved = sum(result.status == "saved" for _, result in results)
            unchanged = sum(result.status == "unchanged" for _, result in results)
            failed = len(results) - saved - unchanged
            for name, result in results:
                self.history.append(f"{name} · {result.status} · {result.output_path or result.error}")
            self.set_status(f"PNG 저장 {saved}개 · 변경 없음 {unchanged}개 · 실패 {failed}개",
                            "warning" if failed else "success")

        self.start_action("PNG 저장 중…", work, complete)

    def run_ase_action(self, kind):
        if self.busy or self.mode != 1 or not self.analysis_button.isEnabled():
            return
        path, layers = self.current_path(), self.checked_layers()
        target = self.ranges.currentData()
        ranges = [(self.frame.value(), self.frame.value())] if target == "current" else [tuple(target)] if target else []
        mode = "tags" if ranges else "all"
        axis = self.axis.currentIndex()
        engine = AsepriteEngine(self.host)
        operation = engine.run_aseprite_pivot_apply_copy if kind == "copy" else engine.analyze_aseprite_pivot
        opts = dict(offset_x=self.ase_x.value(), offset_y=self.ase_y.value(),
                    fix_x=axis != 2, fix_y=axis != 1)

        def work():
            return operation(path, layers, mode, ranges, **opts)

        def complete(result):
            if not result.get("ok"):
                self.set_status("클리핑으로 저장 차단" if result.get("clipped_blocked") else "피봇 작업 실패",
                                "warning")
                self.history.append(f"{Path(path).name} · {result.get('error', '저장 차단')}")
                return
            if kind == "copy":
                output = result["output_path"]
                self.history.append(f"피봇 복사본 · {output}")
                widget = self.lists[1]
                if any(widget.item(i).data(ROLE) == path for i in range(widget.count())):
                    self.outputs[path] = output
                if self.mode == 1 and self.current_path() == path:
                    self.invalidate_preview()
                self.set_status(f"복사본 저장 · {Path(output).name}", "success")
            else:
                frames = result.get("per_frame", [])
                clipped = sum(bool(frame.get("clipped")) for frame in frames)
                self.history.append(f"{Path(path).name} · 분석 {len(frames)}프레임 · 클리핑 {clipped}개")
                for frame in frames[:50]:
                    self.history.append(f"  F{frame.get('frame')} · dx {frame.get('dx')} · dy {frame.get('dy')}"
                                        + (" · 클리핑" if frame.get("clipped") else ""))
                self.set_status(f"분석 완료 · {len(frames)}프레임 · 클리핑 {clipped}개",
                                "warning" if clipped else "success")

        self.start_action("피봇 작업 중…", work, complete)

    def start_action(self, message, work, complete):
        self.busy = True
        self.set_status(message)
        self.refresh_controls()

        def done(result, error):
            self.busy = False
            self.refresh_controls()
            if error:
                self.set_status("작업 실패 · 작업 기록을 확인하세요.", "error")
                self.history.append(str(error))
                event("qt.action", "failed", code=type(error).__name__)
            else:
                complete(result)

        self.queue.submit("action", work, done)

    def set_status(self, text, state=""):
        self.status.setText(text)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def show_history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("진단 / 작업 기록")
        dialog.resize(680, 420)
        layout = QVBoxLayout(dialog)
        directory = user_data_dir() / "logs"
        recent = read_recent_events(directory)
        history = "\n".join(self.history)
        report = "\n\n".join(part for part in (history, recent) if part) or "표시할 작업 기록이 없습니다."
        details = QPlainTextEdit(report, readOnly=True)
        layout.addWidget(details)
        row = QHBoxLayout()
        copy = QPushButton("복사")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(report))
        row.addWidget(copy)
        folder = QPushButton("로그 폴더 열기", enabled=directory.is_dir())
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))
        row.addWidget(folder)
        row.addStretch()
        close = QPushButton("닫기")
        close.clicked.connect(dialog.accept)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()

    def closeEvent(self, event_):
        if self.busy:
            self.set_status("처리 완료 후 창을 닫을 수 있습니다.", "warning")
            event_.ignore()
            return
        self.preview_timer.stop()
        self.poll_timer.stop()
        self.queue.close()
        event_.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Pivot Fixer")
    apply_theme(app)
    configure_logging()
    event("qt.start", "ok")
    window = PivotWorkspace()
    window.show()
    code = app.exec()
    event("qt.exit", "ok", exit_code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
