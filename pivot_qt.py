"""Optional source-only Qt Widgets workspace for Pivot Fixer."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import shutil
import sys

from PIL import Image
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget, QAbstractItemView, QHeaderView, QInputDialog,
    QLineEdit, QMessageBox, QTreeWidget, QTreeWidgetItem, QSlider, QBoxLayout,
)

from pivot_aseprite import AsepriteEngine
from pivot_diagnostics import configure_logging, event, read_recent_events, user_data_dir
from pivot_png import process_image, save_png, undo_created_file
from pivot_files import safe_filename
from pivot_workspace_state import (ase_arguments, initial_ase_options, pivot_kwargs, plan_pivot,
                                   png_defaults, predict_shift, selected_tags, shifted, suffix_pattern)
from pivot_qt_theme import EDGE, ICONS, apply_theme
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


@lru_cache(maxsize=6)
def ase_image(host, path, frame, layers, signature):
    engine = AsepriteEngine(host)
    if layers == ():
        return None
    output = engine.export_aseprite_preview_png_with_visible_layers(path, frame, layers)
    if not output:
        raise ValueError("Aseprite 미리보기를 내보내지 못했습니다.")
    try:
        with Image.open(output) as image:
            return image.convert("RGBA")
    finally:
        shutil.rmtree(Path(output).parent, ignore_errors=True)


def read_ase_image(host, path, frame, layers=None):
    stat = Path(path).stat()
    return ase_image(host, path, frame, layers, (stat.st_mtime_ns, stat.st_size))


class NoWheelSpin(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()


class NoWheelCombo(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class OptionPages(QStackedWidget):
    """Expose the visible form's constraints to the surrounding splitter."""

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint().expandedTo(page.minimumSize()) if page else QSize(0, 0)

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint().expandedTo(self.minimumSizeHint()) if page else self.minimumSizeHint()


class PixelCanvas(QWidget):
    zoom_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(56)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("픽셀 미리보기")
        self.image = None
        self.peer = None
        self.fit = True
        self.manual_scale = 1.0
        self.pan = QPoint()
        self.drag_at = None
        self.guides = True
        self.tile = QImage(16, 16, QImage.Format.Format_RGB32)
        self.tile.fill(QColor("#303548"))
        with QPainter(self.tile) as painter:
            painter.fillRect(0, 0, 8, 8, QColor("#272C3B"))
            painter.fillRect(8, 8, 8, 8, QColor("#272C3B"))

    def set_image(self, image):
        self.image = image
        self.update()
        self.zoom_changed.emit()

    def available_scale(self):
        room = self.rect().adjusted(10, 10, -10, -10)
        return min(room.width() / self.image.width(), room.height() / self.image.height())

    def display_scale(self):
        if self.image is None:
            return 0.0
        scale = self.available_scale()
        if not self.fit:
            scale = self.manual_scale / self.devicePixelRatioF()
        else:
            if self.peer is not None and self.peer.isVisible() and self.peer.image is not None:
                scale = min(scale, self.peer.available_scale())
            density = self.devicePixelRatioF()
            # A fit between 1x and 2x is especially useful in the compact inspector.
            if scale * density >= 2:
                scale = int(scale * density) / density
        return scale

    def image_rect(self):
        if self.image is None:
            return QRect()
        scale = self.display_scale()
        width = max(1, round(self.image.width() * scale))
        height = max(1, round(self.image.height() * scale))
        return QRect((self.width() - width) // 2 + self.pan.x(),
                     (self.height() - height) // 2 + self.pan.y(), width, height)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_at = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.drag_at is not None:
            point = event.position().toPoint()
            self.pan += point - self.drag_at
            self.drag_at = point
            if self.peer:
                self.peer.pan = QPoint(self.pan)
                self.peer.update()
            self.update()

    def mouseReleaseEvent(self, event):
        self.drag_at = None

    def wheelEvent(self, event):
        if self.image is None or not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()
            return
        current = self.image_rect().width() / self.image.width() * self.devicePixelRatioF()
        # Clicking Fit resets the pan and restores shared automatic scale.
        scale = max(0.25, min(32, current * (1.25 if event.angleDelta().y() > 0 else 0.8)))
        for canvas in (self, self.peer):
            if canvas is not None:
                canvas.fit = False
                canvas.manual_scale = scale
                canvas.update()
        event.accept()
        self.zoom_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.zoom_changed.emit()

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
            painter.setPen(QPen(QColor("#7CBCE8"), 1))
            center = QPoint(area.x() + area.width() // 2, area.y() + area.height() // 2)
            if self.guides:
                painter.drawLine(center.x() - 5, center.y(), center.x() + 5, center.y())
                painter.drawLine(center.x(), center.y() - 5, center.x(), center.y() + 5)
            painter.restore()


def label(text, role=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


class ElidedLabel(QLabel):
    def set_text(self, text):
        self.full_text = text
        self.setText(self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_text(getattr(self, "full_text", ""))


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
    widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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
        self.auto_host = host is None
        self.dark_theme = True
        self.split_sizes = {}
        self.compact_inspector = False
        self.metadata = {}
        self.ase_options = {}
        self.png_documents = {}
        self.outputs = {}
        self.exact_preview = {}
        self.undo_records = []
        self.output_folders = set()
        self.output_paths = []
        self.png_directory = None
        self.settings_store = default_store()
        self.result_view = False
        self.settings_epoch = 0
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
        top.addSpacing(10)
        self.mode_buttons = QButtonGroup(self)
        for i, title in enumerate(("PNG", "Aseprite")):
            button = QPushButton(title, checkable=True)
            self.mode_buttons.addButton(button, i)
            button.setChecked(i == 0)
            top.addWidget(button)
        self.mode_buttons.idClicked.connect(self.set_mode)
        top.addStretch()
        history = QPushButton("작업 기록")
        history.clicked.connect(self.show_history)
        top.addWidget(history)
        for title, handler in (("도움말", self.show_help), ("설정", self.show_settings)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            top.addWidget(button)
        outer.addLayout(top)

        shell = self.shell = QSplitter(Qt.Orientation.Horizontal)
        shell.setChildrenCollapsible(False)
        outer.addWidget(shell, 1)
        files, files_layout = panel()
        self.files_panel = files
        bar = QHBoxLayout()
        files_layout.addWidget(label("작업 파일", "heading"))
        bar.addStretch()
        self.add_button = self.tool("파일 추가 (Ctrl+O)", "file", self.open_files)
        self.remove_button = self.tool("목록에서 제거 (Delete)", "remove", self.remove_file)
        bar.addWidget(self.add_button)
        bar.addWidget(self.tool("폴더 추가", "folder", self.open_folder))
        bar.addWidget(self.remove_button)
        files_layout.addLayout(bar)
        self.file_search = QLineEdit(placeholderText="파일 찾기")
        self.file_search.setAccessibleName("파일 찾기")
        self.file_search.textChanged.connect(self.filter_files)
        self.file_queries = ["", ""]
        files_layout.addWidget(self.file_search)
        self.files_stack = QStackedWidget()
        self.lists = [file_list(), file_list()]
        for i, widget in enumerate(self.lists):
            widget.setAccessibleName(("PNG 파일 목록", "Aseprite 파일 목록")[i])
            widget.currentItemChanged.connect(self.selection_changed)
            widget.itemChanged.connect(self.refresh_controls)
            widget.itemSelectionChanged.connect(self.refresh_controls)
            self.files_stack.addWidget(widget)
        self.lists[0].setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.lists[0].itemDoubleClicked.connect(self.rename_png)
        files_layout.addWidget(self.files_stack, 1)
        self.empty_files = label("파일이나 폴더를 추가하세요.", "muted")
        self.empty_files.setWordWrap(True)
        files_layout.addWidget(self.empty_files)
        self.active_file = ElidedLabel()
        self.active_file.setTextFormat(Qt.TextFormat.PlainText)
        self.active_file.setProperty("role", "muted")
        self.active_file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        files_layout.addWidget(self.active_file)
        self.file_count = label("0개", "muted")
        files_layout.addWidget(self.file_count)
        self.filter_count = label("", "muted")
        self.filter_count.setWordWrap(True)
        files_layout.addWidget(self.filter_count)
        self.hidden_checks = label("")
        self.hidden_checks.setProperty("state", "warning")
        self.hidden_checks.setWordWrap(True)
        files_layout.addWidget(self.hidden_checks)
        file_tools = QHBoxLayout()
        for title, handler in (("전체 체크", lambda: self.set_file_checks(True)),
                               ("해제", lambda: self.set_file_checks(False)),
                               ("비우기", self.clear_files)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            file_tools.addWidget(button)
        files_layout.addLayout(file_tools)
        shell.addWidget(files)

        self.work = QSplitter(Qt.Orientation.Horizontal)
        self.work.setChildrenCollapsible(False)
        shell.addWidget(self.work)
        shell.setSizes([205, 865])
        shell.setStretchFactor(1, 1)
        preview, previews = panel()
        self.preview_panel = preview
        preview_bar = QHBoxLayout()
        preview_bar.addWidget(label("미리보기", "heading"))
        preview_bar.addStretch()
        self.zoom_label = label("", "coordinate")
        preview_bar.addWidget(self.zoom_label)
        self.result_button = QPushButton("저장 결과", checkable=True)
        self.result_button.toggled.connect(self.toggle_result)
        preview_bar.addWidget(self.result_button)
        guide = QCheckBox("기준선", checked=True)
        guide.toggled.connect(self.set_guides)
        preview_bar.addWidget(guide)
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
        for canvas in self.canvases:
            canvas.zoom_changed.connect(self.update_zoom_label)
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
        self.center = QSplitter(Qt.Orientation.Vertical)
        self.center.setChildrenCollapsible(False)
        self.center.addWidget(preview)
        self.center.addWidget(self.build_inspector())
        self.center.setStretchFactor(0, 1)
        self.center.setSizes([390, 190])
        self.work.addWidget(self.center)

        options, self.options_layout = panel()
        self.options_panel = options
        option_header = QHBoxLayout()
        self.option_title = label("보정 옵션", "heading")
        option_header.addWidget(self.option_title)
        self.inspector_mode = label("", "muted")
        option_header.addWidget(self.inspector_mode)
        option_header.addStretch()
        self.compact_toggle = QPushButton("레이어 · 태그", checkable=True)
        self.compact_toggle.toggled.connect(self.show_compact_page)
        option_header.addWidget(self.compact_toggle)
        self.options_layout.addLayout(option_header)
        self.ase_operation = NoWheelCombo()
        self.ase_operation.addItems(["피봇 보정", "레이어 이동"])
        self.options_stack = OptionPages()
        self.options_stack.currentChanged.connect(self.options_stack.updateGeometry)
        self.options_layout.addWidget(self.options_stack, 1)
        self.build_png_options()
        self.build_ase_options()
        self.ase_operation.currentIndexChanged.connect(self.ase_controls)
        operation_row = QHBoxLayout()
        self.operation_group = QButtonGroup(self)
        for i, title in enumerate(("피봇 보정", "레이어 이동")):
            button = QPushButton(title, checkable=True)
            button.setChecked(i == 0)
            self.operation_group.addButton(button, i)
            operation_row.addWidget(button)
        self.operation_group.idClicked.connect(self.ase_operation.setCurrentIndex)
        self.ase_operation.currentIndexChanged.connect(
            lambda index: self.operation_group.button(index).setChecked(True))
        self.ase_operation.currentIndexChanged.connect(self.refresh_inspector_mode)
        self.operation_panel = QWidget()
        self.operation_panel.setLayout(operation_row)
        operation_row.setContentsMargins(0, 0, 0, 0)
        self.options_layout.insertWidget(1, self.operation_panel)
        self.ase_operation.hide()
        self.action = QPushButton()
        self.action.setProperty("role", "primary")
        self.action.clicked.connect(self.run_copy)
        self.batch = QPushButton()
        self.batch.clicked.connect(self.run_pivot_batch)
        self.secondary_actions = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.secondary_actions.addWidget(self.analysis_button)
        self.secondary_actions.addWidget(self.batch)
        self.options_layout.addLayout(self.secondary_actions)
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
        self.minimum_timer = QTimer(self, singleShot=True, interval=0)
        self.minimum_timer.timeout.connect(self.sync_workspace_minimum)
        root.installEventFilter(self)
        self.set_mode(0)

    def tool(self, title, icon, callback):
        button = QToolButton()
        button.setProperty("glyph", icon)
        self.style_tool(button)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.clicked.connect(callback)
        return button

    def style_tool(self, button):
        glyph = QIcon(str(ICONS / (button.property("glyph") + ".svg"))).pixmap(18, 18)
        with QPainter(glyph) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(glyph.rect(), QColor("#F5F3FF" if self.dark_theme else "#202435"))
        button.setIcon(QIcon(glyph))

    def option_page(self):
        widget = QWidget()
        widget.setProperty("formPage", True)
        self.options_stack.addWidget(widget)
        return widget

    @staticmethod
    def option_form(widget):
        form = QFormLayout(widget)
        form.setContentsMargins(1, 2, 6, 2)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        return form

    def build_png_options(self):
        self.png_columns = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.option_page())
        self.png_columns.setContentsMargins(0, 0, 0, 0)
        transform, storage = QWidget(), QWidget()
        self.png_columns.addWidget(transform, alignment=Qt.AlignmentFlag.AlignTop)
        self.png_columns.addWidget(storage, alignment=Qt.AlignmentFlag.AlignTop)
        form = self.option_form(transform)
        save = self.option_form(storage)
        self.png_x, self.png_y = (NoWheelSpin(minimum=-10000, maximum=10000) for _ in range(2))
        self.png_center = QCheckBox("가로 중앙 정렬", checked=True)
        self.png_trim = QCheckBox("가로 여백 최소화")
        self.png_flip_h = QCheckBox("좌우 뒤집기")
        self.png_flip_v = QCheckBox("상하 뒤집기")
        self.png_rotate = NoWheelCombo()
        self.png_rotate.addItems(["0°", "90°", "180°", "270°"])
        self.png_order = NoWheelCombo()
        self.png_order.addItems(["보정 전 변환", "보정 후 변환"])
        self.png_scope = label("", "muted")
        self.png_scope.setWordWrap(True)
        form.addRow(self.png_scope)
        form.addRow(label("위치 및 여백", "section"))
        form.addRow(self.offset_row(self.png_x, self.png_y))
        for control in (self.png_center, self.png_trim):
            form.addRow(control)
        form.addRow(label("이미지 변환", "section"))
        for control in (self.png_flip_h, self.png_flip_v):
            form.addRow(control)
        form.addRow("회전", self.png_rotate)
        form.addRow("적용 순서", self.png_order)
        for control in (self.png_center, self.png_trim, self.png_flip_h, self.png_flip_v):
            control.toggled.connect(self.png_changed)
        self.png_x.valueChanged.connect(self.png_changed)
        self.png_y.valueChanged.connect(self.png_changed)
        self.png_rotate.currentIndexChanged.connect(self.png_changed)
        self.png_order.currentIndexChanged.connect(self.png_changed)
        apply_all = QPushButton("모든 파일에 설정 적용")
        apply_all.clicked.connect(self.apply_png_all)
        save.addRow(apply_all)
        save.addRow(label("저장 설정", "section"))
        self.png_save = NoWheelCombo()
        self.png_save.addItems(["원본 폴더에 복사", "한 폴더에 모아 저장", "원본 덮어쓰기"])
        self.png_save.currentIndexChanged.connect(self.refresh_controls)
        save.addRow("저장 방식", self.png_save)
        self.output_button = QPushButton("저장 폴더 선택")
        self.output_button.clicked.connect(self.choose_output_folder)
        save.addRow(self.output_button)
        self.output_path_label = ElidedLabel()
        self.output_path_label.setTextFormat(Qt.TextFormat.PlainText)
        self.output_path_label.setProperty("role", "muted")
        self.output_path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        save.addRow(self.output_path_label)
        self.undo_button = QPushButton("마지막 복사 저장 되돌리기")
        self.undo_button.clicked.connect(self.undo_png)
        save.addRow(self.undo_button)

    def build_inspector(self):
        self.inspector = QWidget()
        layout = QHBoxLayout(self.inspector)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        layout.addWidget(split)
        left, ll = panel()
        right, rl = panel()
        for layout_, title in ((ll, "레이어"), (rl, "태그 · 프레임")):
            layout_.addWidget(label(title, "heading"))
        self.layers = QTreeWidget()
        self.layers.setHeaderLabels(["레이어", "보기", "수정"])
        self.layers.setUniformRowHeights(True)
        self.layers.setMinimumHeight(44)
        self.layers.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.layers.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.layers.header().setStretchLastSection(False)
        self.layers.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.layers.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.layers.header().setSectionsClickable(True)
        self.layers.header().sectionClicked.connect(lambda col: self.toggle_tree(self.layers, col) if col else None)
        self.layers.itemChanged.connect(self.layer_changed)
        self.tags = QTreeWidget()
        self.tags.setHeaderLabels(["태그", "프레임"])
        self.tags.setUniformRowHeights(True)
        self.tags.setMinimumHeight(44)
        self.tags.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tags.header().setStretchLastSection(False)
        self.tags.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tags.header().setSectionsClickable(True)
        self.tags.header().sectionClicked.connect(lambda col: self.toggle_tree(self.tags, 0) if not col else None)
        self.tags.itemChanged.connect(self.layer_changed)
        self.tags.currentItemChanged.connect(self.tag_selected)
        self.inspector_filters = {}
        for box, tree, title in ((ll, self.layers, "레이어 찾기"), (rl, self.tags, "태그 찾기")):
            field = QLineEdit(placeholderText=title)
            self.inspector_filters[tree] = field
            field.setAccessibleName(title)
            field.textChanged.connect(lambda text, view=tree: self.filter_tree(view, text))
            box.addWidget(field)
            box.addWidget(tree, 1)
        self.frame = NoWheelSpin(minimum=1, maximum=1)
        self.frame.valueChanged.connect(self.frame_changed)
        self.ranges = NoWheelCombo()
        self.ranges.addItems(["체크된 태그", "모든 프레임"])
        self.ranges.currentIndexChanged.connect(self.ase_changed)
        browse = QHBoxLayout()
        browse.addWidget(label("프레임", "muted"))
        browse.addWidget(self.frame)
        browse.addWidget(self.ranges, 1)
        rl.addLayout(browse)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 220])
        return self.inspector

    def build_ase_options(self):
        form = self.option_form(self.option_page())
        self.host_button = QPushButton("Aseprite 경로 선택")
        self.host_button.clicked.connect(self.choose_host)
        self.host_status = label("", "muted")
        self.host_status.setWordWrap(True)
        self.ase_x, self.ase_y = (NoWheelSpin(minimum=-10000, maximum=10000) for _ in range(2))
        self.offset_hint = label("피벗 오프셋 · +Y 위", "muted")
        form.addRow(self.offset_hint)
        form.addRow(self.offset_row(self.ase_x, self.ase_y))
        self.axis = NoWheelCombo()
        self.axis.addItems(["X + Y", "X", "Y", "없음"])
        form.addRow("보정 축", self.axis)
        self.ase_suffix = QLineEdit(placeholderText="_pivot / _move")
        self.ase_suffix.setToolTip("{dx}, {dy}는 현재 오프셋 값으로 바뀝니다.")
        form.addRow("복사본 접미사", self.ase_suffix)
        self.ase_save = NoWheelCombo()
        self.ase_save.addItems(["복사본 저장", "원본 덮어쓰기"])
        form.addRow("저장 방식", self.ase_save)
        form.addRow(self.host_status)
        form.addRow(self.host_button)
        for signal in (self.ase_x.valueChanged, self.ase_y.valueChanged, self.axis.currentIndexChanged,
                       self.ase_suffix.textChanged, self.ase_save.currentIndexChanged):
            signal.connect(self.ase_changed)
        self.analysis_button = QPushButton("정밀 분석")
        self.analysis_button.clicked.connect(lambda: self.run_ase_action("analyze"))

    @staticmethod
    def offset_row(x, y):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        for axis, control in (("X", x), ("Y", y)):
            caption = label(axis, "coordinate")
            caption.setBuddy(control)
            control.setAccessibleName(f"{axis} 오프셋 (px)")
            row.addWidget(caption)
            row.addWidget(control, 1)
        row.addWidget(label("px", "muted"))
        return widget

    def resizeEvent(self, event_):
        super().resizeEvent(event_)
        if not hasattr(self, "secondary_actions"):
            return
        self.arrange_workspace()

    def eventFilter(self, watched, event):
        if watched is self.centralWidget() and event.type() == QEvent.Type.LayoutRequest:
            self.minimum_timer.start()
        return super().eventFilter(watched, event)

    def sync_workspace_minimum(self):
        required = self.minimumSizeHint().expandedTo(QSize(640, 520))
        if self.minimumSize() != required:
            self.setMinimumSize(required)

    def arrange_workspace(self):
        narrow = self.width() < 900
        self.png_columns.setDirection(QBoxLayout.Direction.LeftToRight if narrow
                                      else QBoxLayout.Direction.TopToBottom)
        compact = narrow and self.mode == 1
        if compact != self.compact_inspector:
            self.compact_inspector = compact
            self.inspector.setProperty("compactInspector", compact)
            for child in self.inspector.findChildren(QFrame):
                if child.property("panel"):
                    child.style().unpolish(child)
                    child.style().polish(child)
            if compact:
                self.split_sizes["center"] = self.center.sizes()
                self.options_stack.addWidget(self.inspector)
            else:
                self.options_stack.removeWidget(self.inspector)
                self.center.addWidget(self.inspector)
                self.center.setSizes(self.split_sizes.get("center", [390, 190]))
        self.compact_toggle.setVisible(compact)
        if not compact:
            self.inspector.setVisible(self.mode == 1)
        self.show_compact_page(self.compact_toggle.isChecked())
        self.secondary_actions.setDirection(QBoxLayout.Direction.LeftToRight if narrow
                                            else QBoxLayout.Direction.TopToBottom)
        orientation = Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal
        if orientation != self.work.orientation():
            self.split_sizes[self.work.orientation()] = self.work.sizes()
            self.work.setOrientation(orientation)
            self.work.setSizes(self.split_sizes.get(orientation, [285, 300] if narrow else [610, 250]))

    def show_compact_page(self, inspector):
        visible = self.compact_inspector and inspector
        self.option_title.setText("레이어 · 태그" if visible else "보정 옵션")
        self.compact_toggle.setText("보정 옵션 보기" if visible else "레이어 · 태그 보기")
        self.inspector_mode.setVisible(visible)
        self.refresh_inspector_mode()
        self.operation_panel.setVisible(self.mode == 1 and not visible)
        for canvas in self.canvases:
            canvas.setMinimumHeight(88 if visible else 56)
        self.options_stack.setCurrentWidget(self.inspector if visible else self.options_stack.widget(self.mode))
        self.minimum_timer.start()

    def refresh_inspector_mode(self):
        self.inspector_mode.setText(self.ase_operation.currentText())

    def set_zoom(self, index):
        for canvas in self.canvases:
            canvas.fit = index == 0
            canvas.manual_scale = 1
            canvas.pan = QPoint()
            canvas.update()
        self.update_zoom_label()

    def update_zoom_label(self):
        canvas = self.canvases[0]
        scale = canvas.display_scale() * canvas.devicePixelRatioF()
        self.zoom_label.setText(f"{scale:.2f}".rstrip("0").rstrip(".") + "×" if scale else "—")
        if not canvas.fit and canvas.manual_scale != 1:
            self.zoom_buttons.setExclusive(False)
            for button in self.zoom_buttons.buttons():
                button.setChecked(False)
            self.zoom_buttons.setExclusive(True)

    def set_guides(self, checked):
        for canvas in self.canvases:
            canvas.guides = checked
            canvas.update()

    def toggle_result(self, checked):
        self.result_view = checked
        self.invalidate_preview()

    def reset_result(self):
        self.result_view = False
        self.result_button.blockSignals(True)
        self.result_button.setChecked(False)
        self.result_button.blockSignals(False)

    def set_mode(self, mode):
        self.file_queries[self.mode] = self.file_search.text()
        self.mode = mode
        self.file_search.setText(self.file_queries[mode])
        self.filter_files(self.file_search.text())
        self.mode_buttons.button(mode).setChecked(True)
        self.files_stack.setCurrentIndex(mode)
        self.options_stack.setCurrentIndex(mode)
        self.inspector.setVisible(mode == 1)
        self.operation_panel.setVisible(mode == 1)
        self.arrange_workspace()
        if mode == 1 and self.auto_host and not AsepriteEngine.validate_aseprite_path(self.host):
            self.auto_host = False
            self.detect_host()
        self.selection_changed()

    def current_path(self):
        item = self.lists[self.mode].currentItem()
        return item.data(ROLE) if item else None

    def selection_changed(self, *_):
        if self.mode == 1:
            self.populate_metadata(self.metadata.get(self.current_path()))
        else:
            self.load_png_options()
        self.reset_result()
        self.set_zoom(0)
        self.zoom_buttons.button(0).setChecked(True)
        self.refresh_controls()
        self.invalidate_preview()

    def checked_paths(self, *, hidden_only=False):
        widget = self.lists[self.mode]
        return [widget.item(i).data(ROLE) for i in range(widget.count())
                if widget.item(i).checkState() == CHECKED and (not hidden_only or widget.item(i).isHidden())]

    @staticmethod
    def checked_scope(total, hidden):
        summary = f"체크 파일 {total}개"
        return f"{summary} · 검색으로 숨겨진 {hidden}개 포함" if hidden else summary

    def filter_files(self, query):
        widget = self.lists[self.mode]
        query = query.strip().casefold()
        for index in range(widget.count()):
            item = widget.item(index)
            item.setHidden(query not in item.text().casefold())
        self.refresh_file_counts()

    def refresh_file_counts(self):
        widget = self.lists[self.mode]
        checked = self.checked_paths()
        hidden = len(self.checked_paths(hidden_only=True))
        self.file_count.setText(f"전체 {widget.count()} · 선택 {len(widget.selectedItems())} · 체크 {len(checked)}")
        searching = bool(self.file_search.text().strip())
        self.filter_count.setVisible(searching)
        if searching:
            matches = sum(not widget.item(i).isHidden() for i in range(widget.count()))
            self.filter_count.setText(f"검색 결과 {matches}개")
        self.hidden_checks.setVisible(bool(hidden))
        if hidden:
            self.hidden_checks.setText(f"일괄 대상에 숨긴 체크 {hidden}개 포함")

    def refresh_controls(self, *_):
        widget = self.lists[self.mode]
        count = len(self.checked_paths())
        path = self.current_path()
        self.refresh_file_counts()
        self.empty_files.setVisible(not widget.count())
        self.active_file.set_text(f"활성 · {widget.currentItem().text()}" if path else "활성 파일 없음")
        self.active_file.setToolTip(path or "")
        self.remove_button.setEnabled(widget.currentItem() is not None)
        self.result_button.setEnabled(path in self.outputs)
        valid = AsepriteEngine.validate_aseprite_path(self.host)
        self.host_status.setText("Aseprite 경로 확인 · 파일 검사 전" if valid and path not in self.metadata else
                                 "Aseprite 문서 정보 확인" if valid else "Aseprite 실행 경로 필요")
        self.host_button.setVisible(not valid)
        self.host_button.setEnabled(not self.busy)
        self.undo_button.setEnabled(bool(self.undo_records) and not self.busy)
        collecting = self.png_save.currentIndex() == 1
        location = self.png_directory or "저장 폴더를 선택하세요."
        self.output_path_label.set_text(location)
        self.output_path_label.setToolTip(self.png_directory or "")
        self.output_path_label.setAccessibleName(f"취합 저장 위치 · {location}")
        self.output_path_label.setVisible(collecting)
        self.png_scope.setText(f"설정 편집 · 선택 {len(self.lists[0].selectedItems())}개")
        pivot = self.ase_operation.currentIndex() == 0
        active = self.ase_options.get(path) if self.mode == 1 else None
        ready = False
        if valid and active and path in self.metadata and not self.busy:
            try:
                ase_arguments(active, self.metadata[path], pivot=pivot)
                ready = True
            except ValueError:
                pass
        self.analysis_button.setVisible(self.mode == 1 and pivot)
        self.analysis_button.setEnabled(ready and pivot)
        self.analysis_button.setText("현재 파일 분석")
        self.analysis_button.setToolTip("현재 파일을 읽기 전용으로 정밀 분석")
        self.batch.setVisible(self.mode == 1 and pivot)
        self.batch.setText(f"일괄 사전 점검 · 체크 {count}개")
        self.batch.setToolTip("체크 파일을 점검한 뒤 실제 실행 대상을 확정")
        self.batch.setEnabled(bool(self.mode == 1 and valid and count and not self.busy))
        if self.mode == 0:
            verb = "백업 후 덮어쓰기" if self.png_save.currentIndex() == 2 else "체크 파일 저장"
            self.action.setText(f"{verb} · {count}개")
            self.action.setEnabled(not self.busy and bool(count) and
                                   (self.png_save.currentIndex() != 1 or self.png_directory is not None))
        elif pivot:
            self.action.setText("현재 파일 피봇 복사본")
            self.action.setEnabled(ready)
        else:
            verb = "백업 후 레이어 이동" if active and active.move_save == "overwrite" else "체크 파일 레이어 이동"
            self.action.setText(f"{verb} · {count}개")
            self.action.setEnabled(ready and bool(count))
        danger = (self.mode == 0 and self.png_save.currentIndex() == 2) or (
            self.mode == 1 and not pivot and active and active.move_save == "overwrite")
        role = "danger" if danger else "primary"
        if self.action.property("role") != role:
            self.action.setProperty("role", role)
            self.action.style().unpolish(self.action)
            self.action.style().polish(self.action)

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "작업 파일 추가", "",
                                                "작업 파일 (*.png *.ase *.aseprite);;모든 파일 (*)")
        if paths:
            self.add_files(paths)

    def open_folder(self):
        path = QFileDialog.getExistingDirectory(self, "작업 폴더 추가")
        if path:
            self.add_files([path])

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
                    candidates = sorted(path.iterdir()) + sorted(
                        p for p in path.rglob("*") if p.parent != path and p.suffix.lower() in ASE_SUFFIXES)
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
                    self.png_documents[full] = {"name": candidate.name, "opts": self.png_options()}
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(CHECKED)
                widget = self.lists[mode]
                widget.addItem(item)
                counts[mode] += 1
                if widget.currentItem() is None:
                    widget.setCurrentItem(item, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if not self.lists[self.mode].count() and self.lists[1 - self.mode].count():
            self.set_mode(1 - self.mode)
        self.refresh_controls()
        self.filter_files(self.file_search.text())
        self.set_status(f"PNG {counts[0]}개 · Aseprite {counts[1]}개 추가" if any(counts) else "추가할 파일 없음")

    def remove_file(self):
        widget = self.lists[self.mode]
        selected = widget.selectedItems()
        for item in selected:
            path = item.data(ROLE)
            for table in (self.metadata, self.ase_options, self.png_documents, self.outputs, self.exact_preview):
                table.pop(path, None)
            widget.takeItem(widget.row(item))
        self.selection_changed()

    def clear_files(self):
        widget = self.lists[self.mode]
        if not widget.count() or QMessageBox.question(self, "목록 비우기",
                "목록과 이 세션의 파일별 옵션을 비울까요?") != QMessageBox.StandardButton.Yes:
            return
        for index in range(widget.count()):
            path = widget.item(index).data(ROLE)
            for table in (self.metadata, self.ase_options, self.png_documents, self.outputs, self.exact_preview):
                table.pop(path, None)
        widget.clear()
        self.selection_changed()

    def set_file_checks(self, enabled):
        widget = self.lists[self.mode]
        widget.blockSignals(True)
        try:
            for index in range(widget.count()):
                widget.item(index).setCheckState(CHECKED if enabled else Qt.CheckState.Unchecked)
        finally:
            widget.blockSignals(False)
        self.refresh_controls()

    def rename_png(self, item):
        data = self.png_documents[item.data(ROLE)]
        name, ok = QInputDialog.getText(self, "저장 파일명", "이름", text=data["name"])
        if not ok or not name.strip():
            return
        name = name.strip()
        if not name.lower().endswith(".png"):
            name += ".png"
        try:
            safe_filename(name)
        except ValueError:
            QMessageBox.warning(self, "저장 파일명", "사용할 수 없는 파일 이름입니다.")
            return
        data["name"] = name
        self.png_item_summary(item)
        self.changed_options(item.data(ROLE))

    def choose_output_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "저장 폴더 선택")
        if chosen:
            self.png_directory = chosen
            self.png_save.setCurrentIndex(1)
            self.output_button.setText("저장 폴더 변경")
            self.output_button.setToolTip(chosen)
            self.refresh_controls()

    def choose_host(self):
        path, _ = QFileDialog.getOpenFileName(self, "Aseprite 실행 파일", "", "Aseprite (*.exe)")
        if AsepriteEngine.validate_aseprite_path(path):
            self.set_host(path)
            settings, _ = self.settings_store.read()
            settings["aseprite_path"] = path
            try:
                self.settings_store.save(settings)
            except (OSError, ValueError) as exc:
                self.set_status(f"현재 세션에만 적용 · 설정 저장 실패: {exc}", "warning")

    def set_host(self, path):
        self.host = path
        self.metadata.clear()
        self.exact_preview.clear()
        self.selection_changed()

    def detect_host(self):
        candidates = [shutil.which("aseprite"), shutil.which("aseprite.exe"),
                      "C:/Program Files/Aseprite/Aseprite.exe",
                      "C:/Program Files (x86)/Aseprite/Aseprite.exe",
                      "C:/Program Files (x86)/Steam/steamapps/common/Aseprite/Aseprite.exe",
                      "C:/Program Files/Steam/steamapps/common/Aseprite/Aseprite.exe"]
        path = next((candidate for candidate in candidates if AsepriteEngine.validate_aseprite_path(candidate)), None)
        if path:
            self.set_host(path)
            self.set_status("Aseprite 실행 경로를 찾았습니다.")
        else:
            self.set_status("Aseprite 실행 파일을 찾지 못했습니다.", "warning")

    def populate_metadata(self, metadata):
        self.updating_controls = True
        try:
            self.layers.clear()
            self.tags.clear()
            self.frame.setMaximum(max(1, metadata.get("frames", 1)) if metadata else 1)
            if metadata is None:
                return
            path = self.current_path()
            state = self.ase_options.setdefault(path, initial_ase_options(metadata))
            groups = {}
            for layer in metadata["layers"]:
                name = layer["path"]
                parent = groups.get(name.rpartition("/")[0], self.layers)
                item = QTreeWidgetItem(parent, [layer["name"], "", ""])
                item.setData(0, ROLE, name)
                item.setToolTip(0, name)
                if layer["isGroup"]:
                    groups[name] = item
                    item.setExpanded(True)
                item.setCheckState(1, CHECKED if name in state.visible else Qt.CheckState.Unchecked)
                if not layer["isGroup"]:
                    item.setCheckState(2, CHECKED if name in state.editable else Qt.CheckState.Unchecked)
            for index, tag in enumerate(metadata["tags"]):
                item = QTreeWidgetItem(self.tags, [tag["name"], f"{tag['fromFrame']}–{tag['toFrame']}"])
                item.setData(0, ROLE, index)
                item.setToolTip(0, tag["name"])
                item.setCheckState(0, CHECKED if index in state.tags else Qt.CheckState.Unchecked)
            self.frame.setValue(state.frame)
            self.ranges.setCurrentIndex(1 if state.scope == "all" else 0)
            for tree, field in self.inspector_filters.items():
                self.filter_tree(tree, field.text())
        finally:
            self.updating_controls = False
            self.ase_controls()

    @staticmethod
    def tree_items(tree):
        stack = [tree.topLevelItem(i) for i in reversed(range(tree.topLevelItemCount()))]
        while stack:
            item = stack.pop()
            yield item
            stack.extend(item.child(i) for i in reversed(range(item.childCount())))

    def filter_tree(self, tree, text):
        items = list(self.tree_items(tree))
        needle = text.casefold()
        for item in reversed(items):
            show = needle in (item.toolTip(0) or item.text(0)).casefold()
            show |= any(not item.child(i).isHidden() for i in range(item.childCount()))
            item.setHidden(not show)
            if show and needle and item.childCount():
                item.setExpanded(True)

    def toggle_tree(self, tree, column):
        items = [item for item in self.tree_items(tree)
                 if item.data(column, Qt.ItemDataRole.CheckStateRole) is not None]
        if not items:
            return
        state = Qt.CheckState.Unchecked if all(item.checkState(column) == CHECKED for item in items) else CHECKED
        self.updating_controls = True
        try:
            for item in items:
                item.setCheckState(column, state)
        finally:
            self.updating_controls = False
        self.layer_changed()

    def layer_changed(self, *_):
        if self.updating_controls:
            return
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        if state:
            state.visible = {item.data(0, ROLE) for item in self.tree_items(self.layers)
                             if item.checkState(1) == CHECKED}
            state.editable = {item.data(0, ROLE) for item in self.tree_items(self.layers)
                              if item.checkState(2) == CHECKED}
            state.tags = {item.data(0, ROLE) for item in self.tree_items(self.tags)
                          if item.checkState(0) == CHECKED}
            self.ase_changed()

    def tag_selected(self, item, *_):
        path = self.current_path()
        if item is not None and path in self.metadata and not self.updating_controls:
            self.frame.setValue(self.metadata[path]["tags"][item.data(0, ROLE)]["fromFrame"])

    def frame_changed(self, *_):
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        if state and not self.updating_controls:
            state.frame = self.frame.value()
            self.invalidate_preview()

    def ase_controls(self, *_):
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        pivot = self.ase_operation.currentIndex() == 0
        self.updating_controls = True
        try:
            self.axis.setEnabled(pivot)
            self.ase_save.setEnabled(not pivot)
            self.offset_hint.setText("피벗 오프셋 · +Y 위" if pivot else "이동 거리 · +Y 아래")
            self.ase_x.setValue((state.pivot_x if pivot else state.move_x) if state else 0)
            self.ase_y.setValue((state.pivot_y if pivot else state.move_y) if state else 0)
            self.ase_suffix.setText((state.pivot_suffix if pivot else state.move_suffix)
                                    if state else "_pivot" if pivot else "_move")
            self.ase_save.setCurrentIndex(int(not pivot and state is not None and state.move_save == "overwrite"))
            self.axis.setCurrentIndex({(True, True): 0, (True, False): 1, (False, True): 2,
                                       (False, False): 3}[(state.fix_x, state.fix_y)] if state else 0)
        finally:
            self.updating_controls = False
        self.reset_result()
        self.refresh_controls()
        self.invalidate_preview()

    def ase_changed(self, *_):
        path = self.current_path()
        state = self.ase_options.get(path) if self.mode == 1 else None
        if not state or self.updating_controls:
            return
        state.scope = "all" if self.ranges.currentIndex() == 1 else "tags"
        if self.ase_operation.currentIndex() == 0:
            state.pivot_x, state.pivot_y = self.ase_x.value(), self.ase_y.value()
            state.fix_x, state.fix_y = self.axis.currentIndex() in (0, 1), self.axis.currentIndex() in (0, 2)
            state.pivot_suffix = self.ase_suffix.text()
        else:
            state.move_x, state.move_y = self.ase_x.value(), self.ase_y.value()
            state.move_suffix = self.ase_suffix.text()
            state.move_save = "overwrite" if self.ase_save.currentIndex() else "copy"
        self.changed_options(path)

    def checked_layers(self):
        state = self.ase_options.get(self.current_path())
        return sorted(state.editable) if state else []

    def png_options(self):
        return {"offset_x": self.png_x.value(), "offset_y": self.png_y.value(),
                "h_align": self.png_center.isChecked(), "trim_margin_x": self.png_trim.isChecked(),
                "flip_h": self.png_flip_h.isChecked(), "flip_v": self.png_flip_v.isChecked(),
                "rotate_angle": f"{self.png_rotate.currentIndex() * 90}도",
                "transform_order": "after" if self.png_order.currentIndex() else "before"}

    def load_png_options(self):
        path = self.current_path()
        options = self.png_documents[path]["opts"] if path in self.png_documents else png_defaults()
        self.updating_controls = True
        try:
            self.png_x.setValue(options["offset_x"])
            self.png_y.setValue(options["offset_y"])
            self.png_center.setChecked(options["h_align"])
            self.png_trim.setChecked(options["trim_margin_x"])
            self.png_flip_h.setChecked(options["flip_h"])
            self.png_flip_v.setChecked(options["flip_v"])
            self.png_rotate.setCurrentIndex(int(options["rotate_angle"].split("도")[0]) // 90)
            self.png_order.setCurrentIndex(int(options["transform_order"] == "after"))
        finally:
            self.updating_controls = False

    def png_item_summary(self, item):
        path = item.data(ROLE)
        data = self.png_documents[path]
        opts = data["opts"]
        item.setText(data["name"])
        item.setToolTip(f"{path}\n저장 이름: {data['name']}\n"
                        f"X {opts['offset_x']} / Y {opts['offset_y']} / 회전 {opts['rotate_angle']}")

    def png_changed(self, *_):
        if self.updating_controls or self.mode != 0:
            return
        widget = self.lists[0]
        selected = widget.selectedItems() or ([widget.currentItem()] if widget.currentItem() else [])
        for item in selected:
            path = item.data(ROLE)
            self.png_documents[path]["opts"] = self.png_options()
            self.outputs.pop(path, None)
            self.png_item_summary(item)
        self.changed_options(self.current_path())

    def apply_png_all(self):
        widget = self.lists[0]
        if not widget.count() or QMessageBox.question(self, "전체 설정 적용",
                f"PNG {widget.count()}개에 현재 보정 옵션을 적용할까요?") != QMessageBox.StandardButton.Yes:
            return
        for index in range(widget.count()):
            item = widget.item(index)
            path = item.data(ROLE)
            self.png_documents[path]["opts"] = self.png_options()
            self.outputs.pop(path, None)
            self.png_item_summary(item)
        self.changed_options(self.current_path())

    def changed_options(self, path):
        self.settings_epoch += 1
        self.outputs.pop(path, None)
        self.exact_preview.pop(path, None)
        self.reset_result()
        self.refresh_controls()
        self.invalidate_preview()

    def invalidate_preview(self, *_):
        if self.updating_controls:
            return
        self.generation += 1
        self.queue.preview = None
        for canvas in self.canvases:
            canvas.set_image(None)
        exact = self.exact_preview.get(self.current_path()) if self.mode == 1 else None
        exact_label = exact is not None and self.frame.value() in exact and self.ase_operation.currentIndex() == 0
        self.image_labels[1].setText("저장된 복사본" if self.result_view else
                                     "정밀 분석 예상" if exact_label else "빠른 보정 예상" if self.mode == 1 else "보정 예상")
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
        output = self.outputs.get(path) if self.result_view else None
        if mode == 0:
            options = self.png_options()

            def work():
                with Image.open(path) as before:
                    after = Image.open(output) if output else process_image(before, options)
                    with after:
                        return qimage(before), qimage(after), None, ""
        else:
            host = self.host
            frame = self.frame.value()
            cached = self.metadata.get(path)
            state = deepcopy(self.ase_options.get(path))
            pivot = self.ase_operation.currentIndex() == 0
            exact = self.exact_preview.get(path, {}).get(frame) if pivot else None

            def work():
                info = cached or AsepriteEngine(host).inspect_aseprite_file(path)
                if info is None:
                    raise ValueError("Aseprite 문서 정보를 읽지 못했습니다.")
                options = state or initial_ase_options(info)
                visible = tuple(sorted(options.visible))
                try:
                    before = read_ase_image(host, path, frame, visible)
                    if before is None:
                        before = Image.new("RGBA", (info["width"], info["height"]))
                    if output:
                        after = read_ase_image(host, output, frame, visible)
                        detail = "저장 완료"
                    else:
                        covered = options.scope == "all" or any(t["fromFrame"] <= frame <= t["toFrame"]
                                    for t in selected_tags(options, info))
                        delta = exact if exact is not None else predict_shift(before, options, pivot=pivot)
                        if not covered:
                            delta = (0, 0)
                        after = shifted(before, *delta)
                        detail = ("정밀 이동량 · 보기 레이어 합성" if exact is not None else
                                  "빠른 예상 · 보기 레이어 합성") if covered else "적용 범위 밖"
                    return qimage(before), qimage(after) if after else None, info, detail
                except (OSError, ValueError) as exc:
                    return None, None, info, str(exc)

        def complete(result, error):
            if generation != self.generation:
                return
            if error:
                self.preview_text.setText(f"미리보기 실패 · {error}")
                event("qt.preview", "failed", code=type(error).__name__)
                return
            before, after, info, detail = result
            if info is not None and path not in self.metadata:
                self.metadata[path] = info
                self.populate_metadata(info)
                return
            self.canvases[0].set_image(before)
            self.canvases[1].set_image(after)
            if before is None:
                self.preview_text.setText(f"미리보기 실패 · {detail}")
                return
            sizes = f"{before.width()} × {before.height()} px"
            if after is not None:
                sizes += f"  →  {after.width()} × {after.height()} px"
            if info is not None:
                sizes += f" · F{frame}/{info['frames']} · {detail}"
            self.preview_text.setText(sizes)
            self.refresh_controls()

        self.queue.submit("preview", work, complete)

    def run_copy(self):
        if self.busy or not self.action.isEnabled():
            return
        if self.mode == 1:
            self.run_ase_action("copy" if self.ase_operation.currentIndex() == 0 else "move")
            return
        paths = self.checked_paths()
        mode = self.png_save.currentIndex()
        scope = self.checked_scope(len(paths), len(self.checked_paths(hidden_only=True)))
        if mode == 2 and QMessageBox.question(self, "원본 덮어쓰기",
                f"PNG {scope}\n이 원본을 백업한 뒤 덮어쓸까요?") != QMessageBox.StandardButton.Yes:
            event("qt.png.batch", "cancelled")
            return
        items = [(path, deepcopy(self.png_documents[path])) for path in paths]
        directory = self.png_directory if mode == 1 else None
        epoch = self.settings_epoch

        def work():
            return [(path, data, save_png(path, data["name"], data["opts"], output_dir=directory,
                                         overwrite=mode == 2)) for path, data in items]

        def complete(results):
            self.undo_records = [result.created for _, _, result in results if result.created]
            totals = {status: 0 for status in ("saved", "unchanged", "failed", "partial")}
            for path, data, result in results:
                totals[result.status] += 1
                self.history.append(f"{Path(path).name} · {result.status} · {result.output_path or result.error}")
                if result.output_path:
                    self.add_output(result.output_path)
                    if mode == 2:
                        self.update_png_path(path, str(result.output_path))
                    elif path in self.png_documents and epoch == self.settings_epoch:
                        self.outputs[path] = str(result.output_path)
                if result.backup_path:
                    self.history.append(f"백업 · {result.backup_path}")
            self.set_status(f'PNG 저장 {totals["saved"]}개 · 변경 없음 {totals["unchanged"]}개 '
                            f'· 실패 {totals["failed"]}개' +
                            (f' · 부분 성공 {totals["partial"]}개' if totals["partial"] else ""),
                            "warning" if totals["failed"] or totals["partial"] else "success")
            self.refresh_controls()
            self.invalidate_preview()

        self.start_action("PNG 저장 중…", work, complete)

    def update_png_path(self, before, after):
        self.outputs.pop(before, None)
        if before == after:
            return
        widget = self.lists[0]
        for index in range(widget.count()):
            item = widget.item(index)
            if item.data(ROLE) == before:
                self.png_documents[after] = self.png_documents.pop(before)
                item.setData(ROLE, after)
                self.png_item_summary(item)
                break

    def undo_png(self):
        records = list(self.undo_records)
        if self.busy or not records or QMessageBox.question(self, "복사 저장 되돌리기",
                f"변경되지 않은 마지막 복사본 {len(records)}개를 삭제할까요?") != QMessageBox.StandardButton.Yes:
            return

        def complete(outcomes):
            self.undo_records = [record for record, status in outcomes if status == "failed"]
            removed = {str(record.path) for record, status in outcomes if status in ("removed", "missing")}
            kept = sum(status in ("changed", "failed") for _, status in outcomes)
            self.outputs = {path: output for path, output in self.outputs.items() if output not in removed}
            self.output_paths = [output for output in self.output_paths if output not in removed]
            self.output_folders = {str(Path(output).parent) for output in self.output_paths}
            self.reset_result()
            self.refresh_controls()
            self.invalidate_preview()
            self.set_status(f"되돌리기 · 제거/없음 {len(removed)}개 · 변경/실패로 보존 {kept}개",
                            "warning" if kept else "success")
            event("qt.png.undo", "partial" if kept else "ok", removed_or_missing=len(removed), kept=kept)

        self.start_action("되돌리는 중…",
                          lambda: [(record, undo_created_file(record)) for record in records], complete)

    def run_ase_action(self, kind):
        path = self.current_path()
        state = deepcopy(self.ase_options.get(path))
        if self.busy or self.mode != 1 or state is None:
            return
        meta = self.metadata[path]
        try:
            args = ase_arguments(state, meta, pivot=kind != "move")
        except ValueError as exc:
            self.set_status(str(exc), "warning")
            return
        engine = AsepriteEngine(self.host)
        epoch = self.settings_epoch
        if kind == "move":
            paths = self.checked_paths()
            if not paths:
                return
            scope = self.checked_scope(len(paths), len(self.checked_paths(hidden_only=True)))
            if state.move_save == "overwrite" and QMessageBox.question(self, "원본 덮어쓰기",
                    f"Aseprite {scope}\n이 원본을 백업한 뒤 덮어쓸까요?") != QMessageBox.StandardButton.Yes:
                event("qt.ase.move", "cancelled")
                return
            if QMessageBox.question(self, "레이어 이동 범위",
                    f"{scope}\n현재 파일의 이동 옵션·레이어·프레임 범위를 적용할까요?") != QMessageBox.StandardButton.Yes:
                return
            suffix = suffix_pattern(state.move_suffix, "_move", state.move_x, state.move_y)
            self.start_action("레이어 이동 중…",
                              lambda: engine.run_aseprite_layer_move(paths, state.move_x, state.move_y,
                                                                     *args, state.move_save, suffix),
                              lambda results: self.finish_ase_results(
                                  [(item.get("source", ""), item) for item in results], epoch,
                                  "레이어 이동", overwrite=state.move_save == "overwrite"))
            return
        opts = pivot_kwargs(state)
        if kind == "copy":
            opts["suffix"] = suffix_pattern(state.pivot_suffix, "_pivot", state.pivot_x, state.pivot_y)
            self.start_action("피봇 복사본 생성 중…",
                              lambda: engine.run_aseprite_pivot_apply_copy(path, *args, **opts),
                              lambda result: self.finish_ase_results([(path, result)], epoch, "피봇 복사본",
                                                                     show_saved=True))
        else:
            self.start_action("정밀 분석 중…", lambda: engine.analyze_aseprite_pivot(path, *args, **opts),
                              lambda result: self.show_analysis(path, state, meta, result, epoch))

    def show_analysis(self, path, state, meta, result, epoch):
        if not result.get("ok"):
            self.history.append(f"{Path(path).name} · {result.get('error', '분석 실패')}")
            self.set_status("피봇 분석 실패 · 작업 기록을 확인하세요.", "warning")
            return
        frames = result.get("per_frame", [])
        clipped = sum(bool(frame.get("clipped")) for frame in frames)
        self.history.append(f"{Path(path).name} · 분석 {len(frames)}프레임 · 클리핑 {clipped}개")
        self.set_status(f"분석 완료 · {len(frames)}프레임 · 클리핑 {clipped}개",
                        "warning" if clipped else "success")
        dialog = QDialog(self)
        dialog.setWindowTitle("정밀 분석 · 읽기 전용")
        dialog.resize(500, 420)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(Path(path).name, "heading"))
        table = QTreeWidget()
        table.setHeaderLabels(["프레임", "dx", "dy", "결과"])
        for row in frames:
            QTreeWidgetItem(table, [str(row.get("frame")), str(row.get("dx", "—")),
                                  str(row.get("dy", "—")), "클리핑" if row.get("clipped") else ""])
        layout.addWidget(table, 1)
        tags = selected_tags(state, meta) if state.scope == "tags" else meta["tags"]
        options = NoWheelCombo()
        options.addItem("태그 첫 프레임 보기", None)
        for tag in tags:
            options.addItem(tag["name"], tag["fromFrame"])
        layout.addWidget(options)
        open_frame = QPushButton("선택 프레임 예상 보기")
        open_frame.setEnabled(self.mode == 1 and self.current_path() == path and epoch == self.settings_epoch)
        layout.addWidget(open_frame)

        def highlight():
            frame = options.currentData()
            if frame is None:
                row = table.currentItem()
                frame = int(row.text(0)) if row else (frames[0]["frame"] if frames else 1)
            if self.current_path() != path or self.mode != 1 or epoch != self.settings_epoch:
                return
            self.exact_preview[path] = {r["frame"]: (int(r["dx"]), int(r["dy"])) for r in frames
                                        if r.get("dx") is not None and r.get("dy") is not None}
            self.reset_result()
            self.frame.setValue(frame)
            self.invalidate_preview()
            dialog.accept()

        open_frame.clicked.connect(highlight)
        table.itemDoubleClicked.connect(lambda *_: highlight() if open_frame.isEnabled() else None)
        close = QPushButton("닫기")
        close.clicked.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def run_pivot_batch(self):
        if self.busy or self.mode != 1 or not self.batch.isEnabled():
            return
        paths = self.checked_paths()
        if not paths:
            return
        scope = self.checked_scope(len(paths), len(self.checked_paths(hidden_only=True)))
        engine = AsepriteEngine(self.host)
        entries = [(path, self.metadata.get(path), deepcopy(self.ase_options.get(path))) for path in paths]
        fallback = deepcopy(self.ase_options.get(self.current_path())) or initial_ase_options({"layers": []})
        epoch = self.settings_epoch

        def choose(plans):
            ready = [p for p in plans if not p[3] and not p[4]]
            valid = [p for p in plans if not p[4]]
            dialog = QMessageBox(self)
            dialog.setWindowTitle("배치 사전 점검")
            dialog.setText(f"사전 점검 대상 · {scope}\n"
                           f"설정 완료 {len(ready)}개 · 기본값 포함 가능 {len(valid) - len(ready)}개 "
                           f"· 오류 {len(plans) - len(valid)}개")
            dialog.setDetailedText("\n".join(
                f"{Path(p[0]).name} · {p[4] or '; '.join(p[3]) or '설정 완료'}" +
                (f" · 레이어 {len(p[1][0])}개 · {p[1][1]} · 접미사 {p[2]['suffix']}" if p[1] else "")
                for p in plans))
            safe = dialog.addButton(f"설정 완료 {len(ready)}개 실행", QMessageBox.ButtonRole.AcceptRole)
            include = dialog.addButton(f"기본값 포함 {len(valid)}개 실행", QMessageBox.ButtonRole.ActionRole)
            dialog.addButton(QMessageBox.StandardButton.Cancel)
            safe.setEnabled(bool(ready))
            include.setEnabled(bool(valid))
            dialog.exec()
            chosen = dialog.clickedButton()
            items = ready if chosen == safe else valid if chosen == include else []
            denied = [plan for plan in plans if plan not in items]
            if not items:
                event("qt.ase.batch", "cancelled")
                self.set_status("배치 사전 점검 취소")
                return
            for path, _, _, notes, error in denied:
                self.history.append(f"{Path(path).name} · 제외 · {error or '; '.join(notes)}")

            def work():
                return [(path, engine.run_aseprite_pivot_apply_copy(path, *args, **opts))
                        for path, args, opts, _, _ in items]

            self.start_action(f"일괄 피봇 복사본 · 확정 {len(items)}개 처리 중…", work,
                              lambda results: self.finish_ase_results(results, epoch, "일괄 피봇 복사본",
                                                                     excluded=len(denied)))

        self.start_action("체크 파일 사전 점검 중…", lambda: plan_pivot(engine, entries, fallback), choose)

    def add_output(self, output):
        path = str(output)
        self.output_folders.add(str(Path(path).parent))
        self.output_paths.append(path)

    def finish_ase_results(self, results, epoch, operation, *, show_saved=False, excluded=0, overwrite=False):
        success, clipped, failure = 0, 0, 0
        for path, result in results:
            output = result.get("output_path")
            if result.get("ok"):
                success += 1
                if output:
                    self.add_output(output)
                self.history.append(f"{Path(path).name} · 저장 · {output}")
                if overwrite:
                    self.outputs.pop(path, None)
                    self.exact_preview.pop(path, None)
                    self.metadata.pop(path, None)
                    if result.get("backup_path"):
                        self.history.append(f"백업 · {result['backup_path']}")
                elif epoch == self.settings_epoch and path in self.ase_options and output:
                    self.outputs[path] = output
            elif result.get("clipped_blocked"):
                clipped += 1
                self.history.append(f"{Path(path).name} · 클리핑 차단 · {result.get('clipped_frames', [])}")
            else:
                failure += 1
                self.history.append(f"{Path(path).name} · {result.get('error', '실패')}")
        self.set_status(f"{operation} · 저장 {success}개 · 클리핑 {clipped}개 · 실패 {failure}개"
                        + (f" · 제외 {excluded}개" if excluded else ""), "warning" if clipped or failure else "success")
        self.refresh_controls()
        if self.mode == 1 and show_saved and self.current_path() in self.outputs:
            self.result_button.setChecked(True)
        self.invalidate_preview()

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

    def show_help(self):
        QMessageBox.information(self, "Pivot Fixer 도움말",
            "PNG: 선택한 행의 설정을 편집하고 체크한 파일을 저장합니다. "
            "파일명을 두 번 클릭하면 저장 이름을 바꿀 수 있습니다.\n\n"
            "Aseprite: 보기 레이어는 미리보기, 수정 레이어는 처리에 적용됩니다. "
            "태그 행을 선택하면 첫 프레임으로 이동하고, 체크하면 적용 범위에 포함됩니다. "
            "일괄 피봇은 체크 파일의 개별 설정을 사용합니다.\n\n"
            "Ctrl+O 파일 추가 · Ctrl+1/2 모드 전환 · Ctrl+Enter 저장 · "
            "Ctrl+휠 확대/축소 · 드래그로 미리보기 이동")

    def show_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("작업 공간 설정")
        layout = QFormLayout(dialog)
        dark = QCheckBox("다크 모드", checked=self.dark_theme)
        top = QCheckBox("항상 위", checked=bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
        opacity = QSlider(Qt.Orientation.Horizontal, minimum=30, maximum=100,
                          value=round(self.windowOpacity() * 100))
        dark.toggled.connect(self.set_theme)
        opacity.valueChanged.connect(lambda value: self.setWindowOpacity(value / 100))
        layout.addRow(dark)
        layout.addRow(top)
        layout.addRow("창 불투명도", opacity)
        detect = QPushButton("Aseprite 경로 자동 찾기")
        detect.clicked.connect(self.detect_host)
        layout.addRow(detect)
        choose = QPushButton("Aseprite 경로 선택")
        choose.clicked.connect(self.choose_host)
        layout.addRow(choose)
        done = QPushButton("닫기")
        done.clicked.connect(dialog.accept)
        layout.addRow(done)
        dialog.exec()
        if bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) != top.isChecked():
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, top.isChecked())
            self.show()

    def set_theme(self, enabled):
        self.dark_theme = enabled
        apply_theme(QApplication.instance(), dark=enabled)
        for button in self.findChildren(QToolButton):
            if button.property("glyph"):
                self.style_tool(button)
        self.set_status(self.status.text(), self.status.property("state") or "")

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
        copy_paths = QPushButton("성공 경로 복사", enabled=bool(self.output_paths))
        copy_paths.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(self.output_paths)))
        row.addWidget(copy_paths)
        open_output = QPushButton("결과 폴더", enabled=bool(self.output_folders))
        open_output.clicked.connect(self.open_result_folder)
        row.addWidget(open_output)
        row.addStretch()
        close = QPushButton("닫기")
        close.clicked.connect(dialog.accept)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()

    def open_result_folder(self):
        folders = sorted(self.output_folders)
        if not folders:
            return
        choice, ok = (folders[0], True) if len(folders) == 1 else QInputDialog.getItem(
            self, "결과 폴더", "열 폴더 선택", folders, editable=False)
        if ok:
            QDesktopServices.openUrl(QUrl.fromLocalFile(choice))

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
