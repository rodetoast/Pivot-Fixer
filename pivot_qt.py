"""Optional source-only Qt Widgets workspace for Sprite Pivot."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from copy import deepcopy
from functools import lru_cache
import os
from pathlib import Path
import shutil
import sys
from time import monotonic

from PIL import Image, ImageDraw
from PySide6.QtCore import (QEvent, QFileSystemWatcher, QItemSelectionModel, QPoint, QRect, QSize, Qt,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget, QAbstractItemView, QHeaderView, QInputDialog,
    QLineEdit, QMessageBox, QTreeWidget, QTreeWidgetItem, QSlider, QBoxLayout, QTabWidget,
    QRadioButton, QStyle, QStyleOptionHeader, QStyledItemDelegate,
)

from pivot_aseprite import AsepriteEngine, ase_save_target
from pivot_diagnostics import VERSION, configure_logging, event, read_recent_events, user_data_dir
from pivot_png import png_save_target, process_image, save_png
from pivot_files import fingerprint, planned_copy, safe_filename, same_path
from pivot_file_history import FileHistory
from pivot_identity import PRODUCT_ICO, PRODUCT_NAME, PRODUCT_PNG
from pivot_playback import block_length, duration_ms, read_frame_pairs, stamp
from pivot_qt_host import HostCard
from pivot_workspace_state import (ase_arguments, initial_ase_options, pivot_kwargs, plan_pivot,
                                   png_defaults, predict_shift, selected_tags, shifted, suffix_pattern)
from pivot_qt_theme import EDGE, ICONS, LIGHT_MUTED, MUTED, apply_theme
from pivot_settings import default_store

ASE_SUFFIXES = {".ase", ".aseprite"}
CHECKED = Qt.CheckState.Checked
ROLE = Qt.ItemDataRole.UserRole


@lru_cache(maxsize=1)
def product_icon():
    return QIcon(str(PRODUCT_ICO if PRODUCT_ICO.is_file() else PRODUCT_PNG))


class JobQueue:
    """One worker, one latest preview, one explicit write/analysis action."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pivot-qt")
        self.active = None
        self.preview = None
        self.action = None
        self.closed = False

    def submit(self, kind, work, complete):
        if self.closed:
            return
        setattr(self, kind, (work, complete))
        self.dispatch()

    def dispatch(self):
        if self.closed or self.active is not None:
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
        self.closed = True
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

class NoWheelSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


class HeaderToggle(QCheckBox):
    requested = Signal()

    def nextCheckState(self):
        self.requested.emit()


class InspectorHeader(QHeaderView):
    def __init__(self, tree, columns, toggle):
        self.boxes = {}
        super().__init__(Qt.Orientation.Horizontal, tree)
        for column, title in columns.items():
            box = HeaderToggle(title, self.viewport())
            box.setTristate(True)
            box.setAccessibleName(f"{title} 전체 체크")
            box.requested.connect(lambda col=column: toggle(tree, col))
            self.boxes[column] = box
        self.sectionResized.connect(self.place_boxes)
        self.geometriesChanged.connect(self.place_boxes)

    def sectionSizeFromContents(self, index):
        size = super().sectionSizeFromContents(index)
        if box := self.boxes.get(index):
            size.setWidth(max(size.width(), box.sizeHint().width() + 8))
        return size

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place_boxes()

    def place_boxes(self, *_):
        for index, box in self.boxes.items():
            box.resize(min(self.sectionSize(index), box.sizeHint().width()), self.viewport().height())
            box.move(self.sectionViewportPosition(index) + 3, 0)

    def paintSection(self, painter, rect, index):
        if index in self.boxes:
            option = QStyleOptionHeader()
            self.initStyleOptionForIndex(option, index)
            option.text = ""
            option.rect = rect
            self.style().drawControl(QStyle.ControlElement.CE_Header, option, painter, self)
        else:
            super().paintSection(painter, rect, index)


class InspectorRows(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(24, size.height()))
        return size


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

    def __init__(self, dark=True):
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
        self.set_theme(dark)

    def set_theme(self, dark):
        if dark:
            background, base, alternate, edge, guide, muted = (
                "#191C2A", "#303548", "#272C3B", EDGE, "#7CBCE8", MUTED)
        else:
            background, base, alternate, edge, guide, muted = (
                "#F0F1F5", "#E9EAF0", "#D4D7E0", "#C5C9D4", "#397BAA", LIGHT_MUTED)
        self.background = QColor(background)
        self.edge = QColor(edge)
        self.guide = QColor(guide)
        self.muted = QColor(muted)
        self.tile.fill(QColor(base))
        with QPainter(self.tile) as painter:
            painter.fillRect(0, 0, 8, 8, QColor(alternate))
            painter.fillRect(8, 8, 8, 8, QColor(alternate))
        self.update()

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
            painter.fillRect(self.rect(), self.background)
            painter.setPen(self.edge)
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            if self.image is None:
                painter.setPen(self.muted)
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
            painter.setPen(QPen(self.guide, 1))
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
        self.setWindowTitle(PRODUCT_NAME)
        self.setWindowIcon(product_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(640, 520)
        screen = self.screen().availableGeometry()
        self.resize(min(1440, screen.width() - 24), min(950, screen.height() - 72))
        self.queue = JobQueue()
        self.operation_result = None
        self.result_reason = ""
        self.pending_result = False
        self.result_context = None
        self.playback = None
        self.playback_timer = QTimer(self, singleShot=True)
        self.playback_timer.timeout.connect(self.advance_playback)
        self.playback_watch = QFileSystemWatcher(self)
        self.playback_watch.fileChanged.connect(self.playback_file_changed)
        self.generation = 0
        self.busy = False
        self.mode = 0
        self.host = host if host is not None else default_store().read()[0].get("aseprite_path")
        self.injected_host = host is not None
        self.dark_theme = True
        self.split_sizes = {}
        self.compact_split_sizes = {}
        self.mode_views = {}
        self.center_ratio = None
        self.inspector_ratio = None
        self.compact_inspector = False
        self.metadata = {}
        self.ase_options = {}
        self.png_documents = {}
        self.outputs = {}
        self.result_watcher = QFileSystemWatcher(self)
        self.result_watcher.fileChanged.connect(self.saved_file_changed)
        self.exact_preview = {}
        self.file_history = FileHistory()
        self.history_checkpoint = 0
        self.edit_undo, self.edit_redo = [], []
        self.last_edit = None
        self.last_batch = None
        self.output_folders = set()
        self.output_paths = []
        self.png_directory = None
        self.settings_store = default_store()
        self.preferences = self.settings_store.read()[0].get("qt_workspace", {})
        if not isinstance(self.preferences, dict):
            self.preferences = {}
        self.ase_directory = self.preferences.get("ase_directory")
        if not isinstance(self.ase_directory, str):
            self.ase_directory = None
        self.host_probe = None
        self.result_view = False
        self.preview_focus = None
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
        top.addWidget(label(PRODUCT_NAME, "title"))
        top.addSpacing(10)
        self.mode_buttons = QButtonGroup(self)
        for i, title in enumerate(("PNG", "Aseprite")):
            button = QPushButton(title, checkable=True)
            self.mode_buttons.addButton(button, i)
            button.setChecked(i == 0)
            top.addWidget(button)
        self.mode_buttons.idClicked.connect(self.set_mode)
        self.folded_scope = ElidedLabel()
        self.folded_scope.setTextFormat(Qt.TextFormat.PlainText)
        self.folded_scope.setProperty("role", "muted")
        self.folded_scope.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.folded_scope, 1)
        self.edit_back = self.tool("편집 실행 취소", "undo", lambda: self.apply_edit())
        self.edit_forward = self.tool("편집 다시 실행", "redo", lambda: self.apply_edit(True))
        top.addWidget(self.edit_back)
        top.addWidget(self.edit_forward)
        self.files_toggle = QPushButton("파일 패널", checkable=True, checked=True)
        self.files_toggle.setToolTip("파일 패널 접기 / 펼치기 · 현재 파일과 체크 상태 유지")
        top.addWidget(self.files_toggle)
        history = QPushButton("작업 기록")
        history.setToolTip("현재 세션의 처리 결과와 로컬 진단 기록을 확인합니다.")
        history.clicked.connect(self.show_history)
        top.addWidget(history)
        settings_controls = [history]
        for title, handler in (("도움말", self.show_help), ("설정", self.show_settings)):
            button = QPushButton(title)
            button.setToolTip("Aseprite 연결과 작업 환경을 설정합니다." if title == "설정" else
                              "그림으로 보정, 저장, 실행 취소의 차이를 확인합니다.")
            button.clicked.connect(handler)
            top.addWidget(button)
            if title == "설정":
                settings_controls.append(button)
        self.focus_edit_controls = [
            *self.mode_buttons.buttons(), self.edit_back, self.edit_forward, self.files_toggle, *settings_controls,
        ]
        outer.addLayout(top)

        shell = self.shell = QSplitter(Qt.Orientation.Horizontal)
        shell.setChildrenCollapsible(False)
        outer.addWidget(shell, 1)
        files, files_layout = panel()
        self.files_panel = files
        self.files_toggle.toggled.connect(self.toggle_file_panel)
        bar = QHBoxLayout()
        files_layout.addWidget(label("작업 파일", "heading"))
        bar.addStretch()
        self.add_button = self.tool("파일 추가 (Ctrl+O)", "file", self.open_files)
        self.remove_button = self.tool("목록에서 제거 (Delete)", "remove", self.remove_file)
        bar.addWidget(self.add_button)
        bar.addWidget(self.tool("선택한 폴더에서 지원하는 작업 파일을 찾아 목록에 추가합니다.", "folder", self.open_folder))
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
        for title, handler, tip in (
            ("전체 체크", lambda: self.set_file_checks(True), "검색으로 숨긴 파일까지 체크합니다."),
            ("해제", lambda: self.set_file_checks(False), "현재 모드의 전체 파일 체크를 해제합니다."),
            ("비우기", self.clear_files, "현재 목록과 파일별 설정을 초기화합니다. 원본 파일은 유지합니다."),
        ):
            button = QPushButton(title)
            button.clicked.connect(handler)
            button.setToolTip(tip)
            file_tools.addWidget(button)
        files_layout.addLayout(file_tools)
        shell.addWidget(files)

        self.work = QSplitter(Qt.Orientation.Horizontal)
        self.work.setChildrenCollapsible(False)
        self.work.splitterMoved.connect(self.remember_compact_split)
        shell.addWidget(self.work)
        shell.setSizes([205, 865])
        shell.setStretchFactor(1, 1)
        preview, previews = panel()
        self.preview_panel = preview
        previews.setContentsMargins(10, 9, 10, 9)
        previews.setSpacing(6)
        preview_bar = QHBoxLayout()
        preview_bar.addWidget(label("미리보기", "heading"))
        preview_bar.addStretch()
        self.zoom_label = label("", "coordinate")
        self.result_button = QPushButton("저장된 결과", checkable=True)
        self.result_button.toggled.connect(self.toggle_result)
        preview_bar.addWidget(self.result_button)
        guide = QCheckBox("기준선", checked=True)
        guide.toggled.connect(self.set_guides)
        preview_bar.addWidget(guide)
        guide.setToolTip("두 미리보기의 중심 기준선을 표시합니다. 저장에는 적용되지 않습니다.")
        self.focus_preview_button = QPushButton("미리보기 집중")
        self.focus_preview_button.setToolTip("작업 패널을 접고 두 캔버스를 넓게 봅니다. Esc 또는 복원으로 돌아옵니다.")
        self.focus_preview_button.clicked.connect(self.toggle_preview_focus)
        preview_bar.addWidget(self.focus_preview_button)
        zoom_bar = QHBoxLayout()
        zoom_bar.addWidget(self.zoom_label)
        self.zoom_buttons = QButtonGroup(self)
        for i, name in enumerate(("맞춤", "1×", "2×", "3×")):
            button = QPushButton(name, checkable=True)
            self.zoom_buttons.addButton(button, i)
            button.setChecked(i == 0)
            zoom_bar.addWidget(button)
        zoom_bar.addStretch()
        self.preview_gesture = label("Ctrl+휠 · 드래그 이동", "muted")
        zoom_bar.addWidget(self.preview_gesture)
        self.zoom_buttons.idClicked.connect(self.set_zoom)
        self.preview_tools = QWidget()
        self.preview_tools.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.preview_toolbar = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.preview_tools)
        self.preview_toolbar.setContentsMargins(0, 0, 0, 0)
        self.preview_toolbar.addLayout(preview_bar)
        self.preview_toolbar.addLayout(zoom_bar)
        previews.addWidget(self.preview_tools)
        self.canvases = [PixelCanvas(), PixelCanvas()]
        self.canvases[0].peer = self.canvases[1]
        self.canvases[1].peer = self.canvases[0]
        for canvas in self.canvases:
            canvas.zoom_changed.connect(self.update_zoom_label)
        self.image_labels = [label("원본", "muted"), label("보정 예상", "muted")]
        comparison = QHBoxLayout()
        for heading, canvas in zip(self.image_labels, self.canvases):
            column = QVBoxLayout()
            column.addWidget(heading)
            column.addWidget(canvas, 1)
            comparison.addLayout(column, 1)
        previews.addLayout(comparison, 1)
        self.preview_panel.setToolTip("Ctrl+휠 확대/축소 · 드래그 이동")
        self.preview_text = label("선택된 파일 없음", "muted")
        self.preview_text.setWordWrap(True)
        preview_info = QHBoxLayout()
        preview_info.addWidget(self.preview_text, 1)
        self.preview_scope_button = QPushButton("범위 설정")
        self.preview_scope_button.setStyleSheet("min-height: 22px;")
        self.preview_scope_button.setToolTip("보정할 전체 프레임 또는 체크 태그 범위로 이동합니다.")
        self.preview_scope_button.clicked.connect(self.show_preview_scope)
        self.preview_scope_button.hide()
        preview_info.addWidget(self.preview_scope_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        previews.addLayout(preview_info)
        self.center = QSplitter(Qt.Orientation.Vertical)
        self.center.setChildrenCollapsible(False)
        self.center.addWidget(preview)
        self.center.addWidget(self.build_inspector())
        previews.addWidget(self.frame_bar)
        self.center.splitterMoved.connect(lambda *_: self.remember_center_sizes())
        self.work.addWidget(self.center)

        options, self.options_shell = panel()
        self.options_panel = options
        self.options_content = QWidget()
        self.options_layout = QVBoxLayout(self.options_content)
        self.options_layout.setContentsMargins(0, 0, 0, 0)
        self.options_layout.setSpacing(8)
        self.options_shell.addWidget(self.options_content)
        option_header = QHBoxLayout()
        self.option_title = label("보정 옵션", "heading")
        option_header.addWidget(self.option_title)
        self.inspector_mode = label("", "muted")
        option_header.addWidget(self.inspector_mode)
        option_header.addStretch()
        self.compact_toggle = QPushButton("레이어 · 태그", checkable=True)
        self.compact_toggle.toggled.connect(self.show_compact_page)
        option_header.addWidget(self.compact_toggle)
        self.storage_toggle = QPushButton("저장 설정", checkable=True)
        self.storage_toggle.toggled.connect(self.show_compact_storage)
        option_header.addWidget(self.storage_toggle)
        self.options_layout.addLayout(option_header)
        self.ase_operation = NoWheelCombo()
        self.ase_operation.addItems(["피봇 보정", "이미지 위치 이동"])
        self.options_stack = OptionPages()
        self.options_stack.currentChanged.connect(self.options_stack.updateGeometry)
        self.options_layout.addWidget(self.options_stack)
        self.build_png_options()
        self.build_ase_options()
        self.ase_operation.currentIndexChanged.connect(self.ase_controls)
        operation_row = QHBoxLayout()
        self.operation_group = QButtonGroup(self)
        for i, title in enumerate(("피봇 보정", "이미지 위치 이동")):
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
        self.execution_actions = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.action_layout_mode = None
        self.single_section = label("현재 파일 실행", "optionSection")
        self.options_layout.addWidget(self.single_section)
        self.execution_actions.addLayout(self.secondary_actions)
        self.execution_actions.addWidget(self.action)
        self.batch_section = label("일괄 작업", "optionSection")
        self.execution_actions.addWidget(self.batch_section)
        self.execution_actions.addWidget(self.batch)
        self.execution_scope = ElidedLabel()
        self.execution_scope.setTextFormat(Qt.TextFormat.PlainText)
        self.execution_scope.setProperty("role", "section")
        self.execution_scope.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.options_layout.addWidget(self.execution_scope)
        self.planned_output = ElidedLabel()
        self.planned_output.setTextFormat(Qt.TextFormat.PlainText)
        self.planned_output.setProperty("role", "muted")
        self.planned_output.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.options_layout.addWidget(self.planned_output)
        self.options_layout.addLayout(self.execution_actions)
        self.result_panel, result_body = panel()
        result_body.setContentsMargins(9, 8, 9, 8)
        result_body.setSpacing(4)
        self.result_headline = label("", "heading")
        self.result_path = ElidedLabel()
        self.result_path.setTextFormat(Qt.TextFormat.PlainText)
        self.result_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.result_detail = label("")
        self.result_detail.setWordWrap(True)
        self.result_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.result_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        result_body.addWidget(self.result_headline)
        result_body.addWidget(self.result_path)
        result_body.addWidget(self.result_detail)
        result_controls = QHBoxLayout()
        for title, callback in (("폴더 열기", self.open_latest_output), ("저장된 결과", self.view_latest_output),
                                ("상세", self.show_operation_result)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            result_controls.addWidget(button)
        self.latest_folder, self.latest_view, _ = (
            result_controls.itemAt(i).widget() for i in range(result_controls.count()))
        result_body.addLayout(result_controls)
        self.options_layout.addWidget(self.result_panel)
        self.result_panel.hide()
        self.result_section = label("", "muted")
        self.result_section.setWordWrap(True)
        self.result_section.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.result_section.hide()
        self.work.addWidget(options)
        self.work.setSizes([610, 245])
        self.work.setStretchFactor(0, 1)

        self.status = label("대기 중", "muted")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        result_line = QHBoxLayout()
        result_line.addWidget(self.status, 1)
        self.batch_report = QPushButton("일괄 결과")
        self.batch_report.clicked.connect(self.show_batch_report)
        self.batch_report.hide()
        result_line.addWidget(self.batch_report)
        self.latest_details = QPushButton("저장 결과")
        self.latest_details.clicked.connect(self.show_operation_result)
        self.latest_details.hide()
        result_line.addWidget(self.latest_details)
        opacity = self.preferences.get("opacity", 100)
        initial_opacity = max(30, min(100, opacity)) if isinstance(opacity, int) else 100
        self.opacity = NoWheelSlider(Qt.Orientation.Horizontal, minimum=30, maximum=100, value=initial_opacity)
        self.opacity.setFixedWidth(108)
        self.opacity.setAccessibleName("창 불투명도")
        self.opacity.setToolTip("메인 창 투명도를 조절합니다. 100%는 불투명이며 설정은 다음 실행에도 유지됩니다.")
        self.opacity_caption = label(f"{initial_opacity}%", "muted")
        self.opacity_caption.setMinimumWidth(35)
        self.opacity_timer = QTimer(self, singleShot=True, interval=450)
        self.opacity_timer.timeout.connect(self.save_opacity)
        self.opacity.valueChanged.connect(self.change_opacity)
        self.opacity.sliderReleased.connect(self.save_opacity)
        result_line.addWidget(label("창 불투명도", "muted"))
        result_line.addWidget(self.opacity)
        result_line.addWidget(self.opacity_caption)
        self.file_history_button = QPushButton("파일 이력")
        self.file_history_button.setToolTip("실제 저장 파일의 실행 취소와 다시 실행")
        self.file_history_button.clicked.connect(self.show_file_history)
        result_line.addWidget(self.file_history_button)
        outer.addWidget(self.result_section)
        outer.addLayout(result_line)
        self.focus_edit_controls.append(self.file_history_button)
        self.focus_escape = QShortcut(QKeySequence("Esc"), self, activated=self.toggle_preview_focus)
        self.focus_escape.setEnabled(False)
        for key, callback in (("Ctrl+O", self.open_files), ("Ctrl+Return", self.run_copy),
                              ("Ctrl+1", lambda: self.set_mode(0)), ("Ctrl+2", lambda: self.set_mode(1)),
                              ("Ctrl+Z", lambda: self.apply_edit()), ("Ctrl+Shift+Z", lambda: self.apply_edit(True)),
                              ("Ctrl+Y", lambda: self.apply_edit(True))):
            QShortcut(QKeySequence(key), self, activated=lambda f=callback: self.workspace_action(f))
        for widget in self.lists:
            shortcut = QShortcut(QKeySequence("Delete"), widget, activated=self.remove_file)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.minimum_timer = QTimer(self, singleShot=True, interval=0)
        self.minimum_timer.timeout.connect(self.sync_workspace_minimum)
        self.layout_timer = QTimer(self, singleShot=True, interval=0)
        self.layout_timer.timeout.connect(self.balance_workspace)
        for handle in (self.center.handle(1), self.work.handle(1), self.inspector_split.handle(1)):
            handle.setToolTip("드래그로 크기 조절 · 두 번 클릭하면 기본 배치")
            handle.installEventFilter(self)
        root.installEventFilter(self)
        self.preview_panel.installEventFilter(self)
        QApplication.instance().installEventFilter(self)
        self.set_mode(0)
        self.set_theme(self.preferences.get("dark", True))
        self.setWindowOpacity(initial_opacity / 100)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.preferences.get("top") is True)
        if isinstance(self.preferences.get("png_directory"), str):
            self.png_directory = self.preferences["png_directory"]
        self.png_save.setCurrentIndex(int(bool(self.png_directory) and self.preferences.get("png_collect") is True))
        self.refresh_controls()
        self.add_tooltips()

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
        apply_all.setToolTip("현재 PNG 보정값을 목록 전체에 복사합니다. 이 조작만으로 이미지를 저장하지 않습니다.")
        apply_all.clicked.connect(self.apply_png_all)
        save.addRow(apply_all)
        save.addRow(label("저장 설정", "optionSection"))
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

    def build_inspector(self):
        self.inspector = QWidget()
        layout = QHBoxLayout(self.inspector)
        layout.setContentsMargins(0, 0, 0, 0)
        split = self.inspector_split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        layout.addWidget(split)
        left, ll = panel()
        right, rl = panel()
        self.inspector_counts = []
        for layout_, title in ((ll, "레이어"), (rl, "태그 · 프레임")):
            heading = QHBoxLayout()
            heading.addWidget(label(title, "heading"))
            heading.addStretch()
            count = label("", "muted")
            heading.addWidget(count)
            self.inspector_counts.append(count)
            layout_.addLayout(heading)
        self.layers = QTreeWidget()
        self.layers.setHeader(InspectorHeader(self.layers, {1: "보기", 2: "보정"}, self.toggle_tree))
        self.layers.setHeaderLabels(["레이어", "보기", "보정"])
        self.layers.headerItem().setToolTip(1, "미리보기 화면에 표시할 레이어")
        self.layers.headerItem().setToolTip(2, "실제로 위치 이동 또는 피봇 보정할 레이어")
        self.layers.setUniformRowHeights(True)
        self.layers.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.layers.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.layers.header().setStretchLastSection(False)
        self.layers.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.layers.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.layers.itemChanged.connect(self.layer_changed)
        self.tags = QTreeWidget()
        self.tags.setHeader(InspectorHeader(self.tags, {0: "태그"}, self.toggle_tree))
        self.tags.setHeaderLabels(["태그", "프레임"])
        self.tags.setUniformRowHeights(True)
        self.tags.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tags.header().setStretchLastSection(False)
        self.tags.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tags.itemChanged.connect(self.layer_changed)
        self.tags.currentItemChanged.connect(self.tag_selected)
        self.inspector_filters = {}
        for box, tree, title in ((ll, self.layers, "레이어 찾기"), (rl, self.tags, "태그 찾기")):
            tree.setItemDelegate(InspectorRows(tree))
            tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
            box.setContentsMargins(9, 8, 9, 8)
            box.setSpacing(5)
            field = QLineEdit(placeholderText=title)
            self.inspector_filters[tree] = field
            field.setAccessibleName(title)
            field.textChanged.connect(lambda text, view=tree: self.filter_tree(view, text))
            box.addWidget(field)
            box.addWidget(tree, 1)
        self.frame_bar = QWidget()
        self.frame = NoWheelSpin(self.frame_bar, minimum=1, maximum=1)
        self.frame.hide()
        self.frame.valueChanged.connect(self.frame_changed)
        self.frame_slider = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=1)
        self.frame_slider.setAccessibleName("미리볼 프레임 탐색")
        self.frame_slider.valueChanged.connect(self.frame.setValue)
        self.frame.valueChanged.connect(self.frame_slider.setValue)
        self.ranges = NoWheelCombo()
        self.ranges.addItems(["체크한 태그 범위에 적용", "전체 프레임에 적용"])
        self.ranges.currentIndexChanged.connect(self.ase_changed)
        browse = QHBoxLayout(self.frame_bar)
        browse.setContentsMargins(0, 0, 0, 0)
        previous, following = QPushButton("‹"), QPushButton("›")
        for button, title, handler in ((previous, "이전 프레임", self.frame.stepDown),
                                       (following, "다음 프레임", self.frame.stepUp)):
            button.setToolTip(title)
            button.setAccessibleName(title)
            button.clicked.connect(lambda _checked=False, step=handler: (self.stop_playback(), step()))
        browse.addWidget(previous)
        self.play_button = self.tool("미리보기 재생", "play", self.toggle_playback)
        browse.addWidget(self.play_button)
        browse.addWidget(following)
        self.frame_total = label("1 / 1", "muted")
        browse.addWidget(self.frame_total)
        browse.addWidget(self.frame_slider, 1)
        self.frame_slider.sliderPressed.connect(self.stop_playback)
        self.frame_slider.setToolTip("보여줄 프레임만 바꿉니다. 적용 범위와 체크는 그대로입니다.")
        self.play_scope = NoWheelCombo()
        self.play_scope.addItems(["전체 재생", "선택 태그 재생"])
        self.play_scope.setToolTip("선택 태그 재생은 강조 표시된 행만 반복합니다. 태그 체크와 별개입니다.")
        self.play_scope.currentIndexChanged.connect(self.play_scope_changed)
        browse.addWidget(self.play_scope)
        rl.addWidget(self.ranges)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([1, 1])
        split.splitterMoved.connect(self.remember_inspector_sizes)
        return self.inspector

    def build_ase_options(self):
        self.ase_page = self.option_page()
        self.ase_sections = QVBoxLayout(self.ase_page)
        self.ase_sections.setContentsMargins(0, 0, 0, 0)
        options = QWidget()
        self.ase_storage = QWidget()
        for section in (options, self.ase_storage):
            section.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        form = self.option_form(options)
        storage = self.option_form(self.ase_storage)
        self.ase_sections.addWidget(options)
        self.ase_sections.addWidget(self.ase_storage)
        self.host_button = QPushButton("Aseprite 경로 선택")
        self.host_button.clicked.connect(self.choose_host)
        self.host_status = label("", "muted")
        self.host_status.setWordWrap(True)
        self.ase_x, self.ase_y = (NoWheelSpin(minimum=-10000, maximum=10000) for _ in range(2))
        self.offset_hint = ElidedLabel()
        self.offset_hint.setProperty("role", "muted")
        self.offset_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        form.addRow(self.offset_hint)
        form.addRow(self.offset_row(self.ase_x, self.ase_y))
        self.axis = NoWheelCombo()
        self.axis.addItems(["가로+세로", "가로만", "세로만", "보정 안 함"])
        form.addRow("보정 방향", self.axis)
        storage.addRow(label("저장 설정", "optionSection"))
        self.ase_suffix = QLineEdit(placeholderText="_pivot / _move")
        self.ase_suffix.setToolTip("{dx}, {dy}는 현재 오프셋 값으로 바뀝니다.")
        storage.addRow("복사본 접미사", self.ase_suffix)
        self.ase_save = NoWheelCombo()
        self.ase_save.addItems(["복사본 저장", "원본 덮어쓰기"])
        self.pivot_save_only = label("복사본 저장 · 원본 유지", "muted")
        self.ase_save_choice = QWidget()
        choice = QVBoxLayout(self.ase_save_choice)
        choice.setContentsMargins(0, 0, 0, 0)
        choice.addWidget(self.ase_save)
        choice.addWidget(self.pivot_save_only)
        storage.addRow("저장 방식", self.ase_save_choice)
        self.ase_output = QPushButton("저장 폴더 선택")
        self.ase_output.clicked.connect(self.choose_ase_output_folder)
        self.ase_original = QPushButton("각 원본 파일 폴더")
        self.ase_original.clicked.connect(self.clear_ase_output_folder)
        destinations = QHBoxLayout()
        destinations.addWidget(self.ase_output)
        destinations.addWidget(self.ase_original)
        storage.addRow(destinations)
        self.ase_path_label = ElidedLabel()
        self.ase_path_label.setTextFormat(Qt.TextFormat.PlainText)
        self.ase_path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        storage.addRow(self.ase_path_label)
        self.ase_invalid = label("", "muted")
        self.ase_invalid.setWordWrap(True)
        form.addRow(self.ase_invalid)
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
        for axis, control in (("가로", x), ("세로", y)):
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
        if watched is self.preview_panel and event.type() == QEvent.Type.Resize:
            self.arrange_preview_toolbar()
        if watched is self.centralWidget() and event.type() == QEvent.Type.LayoutRequest:
            self.minimum_timer.start()
        if event.type() == QEvent.Type.MouseButtonDblClick:
            if watched is self.center.handle(1) or (watched is self.work.handle(1) and self.compact_inspector):
                if watched is self.center.handle(1):
                    self.center_ratio = None
                else:
                    self.compact_split_sizes.pop(self.options_stack.currentWidget(), None)
                self.balance_workspace()
                return True
            if watched is self.inspector_split.handle(1):
                self.inspector_ratio = None
                self.inspector_split.setSizes([1, 1])
                return True
            if watched is self.work.handle(1):
                self.work.setSizes([610, 245])
                return True
        if event.type() == QEvent.Type.Show and isinstance(watched, (QMainWindow, QDialog)):
            if watched is self or watched.window() in self.findChildren(QDialog):
                self.apply_native_theme(watched)
        if (event.type() == QEvent.Type.FocusIn and isinstance(watched, QWidget) and self.isAncestorOf(watched)
                and event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)):
            if watched.toolTip() and not watched.isWindow():
                QTimer.singleShot(650, watched, lambda: self.show_focus_tip(watched))
        return super().eventFilter(watched, event)

    @staticmethod
    def show_focus_tip(widget):
        from PySide6.QtWidgets import QToolTip
        if widget.hasFocus() and widget.isVisible():
            QToolTip.showText(widget.mapToGlobal(widget.rect().bottomLeft()), widget.toolTip(), widget)

    def apply_native_theme(self, window):
        if os.name != "nt" or QApplication.platformName() != "windows":
            return
        import ctypes
        try:
            dark = ctypes.c_int(int(self.dark_theme))
            native = ctypes.windll.dwmapi.DwmSetWindowAttribute
            for attribute in (20, 19):
                if not native(ctypes.c_void_p(int(window.winId())), attribute,
                              ctypes.byref(dark), ctypes.sizeof(dark)):
                    break
        except (AttributeError, OSError, RuntimeError):
            pass

    def sync_workspace_minimum(self):
        if self.preview_focus is not None:
            self.setMinimumSize(self.minimumSizeHint().expandedTo(QSize(640, 520)))
            return
        targets = self.compact_inspector and self.options_stack.currentWidget() is self.inspector
        items = [self.options_layout.itemAt(i) for i in range(self.options_layout.count())]
        visible_items = [item for item in items if not item.isEmpty()]
        preferred = (sum(max(item.minimumSize().height(), item.sizeHint().height()) for item in visible_items)
                     + max(0, len(visible_items) - 1) * self.options_layout.spacing())
        maximum = 16777215 if targets else preferred
        if self.options_content.maximumHeight() != maximum:
            self.options_content.setMaximumHeight(maximum)
        minimum_rows = 4 if targets else 2
        for tree in (self.layers, self.tags):
            minimum = tree.header().sizeHint().height() + minimum_rows * self.row_height(tree) + 2 * tree.frameWidth()
            if minimum != tree.minimumHeight():
                tree.setMinimumHeight(minimum)
        # In the compact target view, yield the equivalent of two rows from the preview's minimum.
        canvas_minimum = max(70, 124 - 2 * self.row_height(self.tags)) if targets else 124
        for canvas in self.canvases:
            if canvas.minimumHeight() != canvas_minimum:
                canvas.setMinimumHeight(canvas_minimum)
        required = self.minimumSizeHint().expandedTo(QSize(640, 520))
        if self.minimumSize() != required:
            self.setMinimumSize(required)

    def workspace_action(self, callback):
        if self.preview_focus is not None:
            self.set_status("작업 공간으로 돌아온 뒤 실행하세요.", "warning")
            return
        callback()

    def show_preview_scope(self):
        if self.preview_focus is not None or self.mode != 1:
            return
        if self.compact_inspector:
            self.compact_toggle.setChecked(True)
        self.ranges.setFocus()

    def toggle_preview_focus(self):
        if self.busy or self.pending_result:
            return
        if self.preview_focus is None:
            self.preview_focus = (self.work.orientation(), self.shell.sizes(), self.work.sizes(),
                                  self.center.sizes(), not self.inspector.isHidden(), self.focusWidget(),
                                  self.status.text(), self.status.property("state") or "")
            self.options_panel.hide()
            self.inspector.hide()
            self.files_panel.hide()
            for control in self.focus_edit_controls:
                control.setEnabled(False)
            self.result_section.hide()
            self.preview_scope_button.hide()
            self.focus_preview_button.setText("작업 공간 복원")
            self.focus_escape.setEnabled(True)
            self.focus_preview_button.setFocus()
            self.set_status("미리보기 전용 · 보정 대상과 설정은 유지됩니다.")
            self.arrange_preview_toolbar()
            self.minimum_timer.start()
            return
        orientation, shell, work, center, inspector, focus, status, tone = self.preview_focus
        self.preview_focus = None
        self.options_panel.show()
        self.inspector.setVisible(inspector)
        self.files_panel.setVisible(self.files_toggle.isChecked())
        for control in self.focus_edit_controls:
            control.setEnabled(True)
        self.focus_preview_button.setText("미리보기 집중")
        self.focus_escape.setEnabled(False)
        if not self.playback:
            self.set_status(status, tone)
        self.arrange_workspace()
        if self.work.orientation() == orientation:
            self.layout_timer.stop()
            self.shell.setSizes(shell)
            self.work.setSizes(work)
            self.center.setSizes(center)
        if focus is not None and focus.isVisible() and focus.isEnabled():
            focus.setFocus()
        self.preview_scope_button.setVisible(
            self.mode == 1 and self.image_labels[1].text() == "보정 대상 아님")
        self.refresh_controls()

    def arrange_workspace(self):
        if self.preview_focus is not None:
            self.arrange_preview_toolbar()
            self.minimum_timer.start()
            return
        narrow = self.width() < 900
        self.png_columns.setDirection(QBoxLayout.Direction.LeftToRight if narrow
                                      else QBoxLayout.Direction.TopToBottom)
        compact = narrow and self.mode == 1
        restore_center = False
        if compact != self.compact_inspector:
            self.compact_inspector = compact
            self.inspector.setProperty("compactInspector", compact)
            for child in self.inspector.findChildren(QFrame):
                if child.property("panel"):
                    child.style().unpolish(child)
                    child.style().polish(child)
            if compact:
                self.options_stack.addWidget(self.inspector)
                self.options_stack.addWidget(self.ase_storage)
            else:
                self.options_stack.removeWidget(self.inspector)
                self.options_stack.removeWidget(self.ase_storage)
                self.ase_sections.insertWidget(1, self.ase_storage)
                self.ase_storage.show()
                self.center.addWidget(self.inspector)
                restore_center = True
        self.compact_toggle.setVisible(compact)
        self.storage_toggle.setVisible(compact)
        if not compact:
            self.inspector.setVisible(self.mode == 1)
        self.show_compact_page(self.compact_toggle.isChecked())
        self.arrange_preview_toolbar()
        self.secondary_actions.setDirection(QBoxLayout.Direction.LeftToRight if narrow
                                            else QBoxLayout.Direction.TopToBottom)
        self.arrange_execution_actions()
        orientation = Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal
        if orientation != self.work.orientation():
            self.split_sizes[self.work.orientation()] = self.work.sizes()
            self.work.setOrientation(orientation)
            self.work.setSizes(self.split_sizes.get(orientation, [430, 240] if narrow else [610, 250]))
        if restore_center:
            self.center.refresh()
        self.layout_timer.start()

    @staticmethod
    def row_height(tree):
        return max(24, tree.sizeHintForRow(0), tree.fontMetrics().height() + 6)

    def inspector_height(self, rows):
        heights = []
        for tree in (self.layers, self.tags):
            layout = tree.parentWidget().layout()
            margins = layout.contentsMargins()
            chrome = margins.top() + margins.bottom() + (layout.count() - 1) * layout.spacing()
            chrome += sum(layout.itemAt(i).minimumSize().height() for i in range(layout.count())
                          if layout.itemAt(i).widget() is not tree)
            chrome += tree.header().sizeHint().height() + 2 * tree.frameWidth()
            heights.append(chrome + rows * self.row_height(tree) + 4)
        return max(heights)

    def balance_workspace(self):
        if self.preview_focus is not None:
            return
        if self.work.orientation() == Qt.Orientation.Vertical:
            self.balance_compact_preview()
        else:
            self.restore_center_sizes()
        if self.inspector.isVisible():
            span = self.inspector_split.width() - self.inspector_split.handleWidth()
            left = round(span * (self.inspector_ratio or 0.5))
            if 0 < left < span:
                self.inspector_split.setSizes([left, span - left])

    def remember_inspector_sizes(self, *_):
        sizes = self.inspector_split.sizes()
        if sum(sizes):
            self.inspector_ratio = sizes[0] / sum(sizes)

    def restore_center_sizes(self):
        if not self.compact_inspector and self.mode == 1:
            total = self.center.height() - self.center.handleWidth()
            if total > 0:
                target = round(total * (self.center_ratio or 0.42))
                if self.center_ratio is None:
                    rows = 8 if self.height() >= 890 else 6 if self.height() >= 810 else 4
                    target = max(target, self.inspector_height(rows))
                self.center.setSizes([max(1, total - target), target])

    def remember_center_sizes(self):
        if self.mode == 1 and not self.compact_inspector:
            sizes = self.center.sizes()
            if sum(sizes):
                self.center_ratio = sizes[1] / sum(sizes)

    def show_compact_page(self, inspector):
        visible = self.compact_inspector and inspector
        if visible and self.storage_toggle.isChecked():
            self.storage_toggle.blockSignals(True)
            self.storage_toggle.setChecked(False)
            self.storage_toggle.blockSignals(False)
        storage = self.compact_inspector and self.storage_toggle.isChecked()
        self.option_title.setText("작업 대상 설정" if visible else "저장 설정" if storage else "보정 옵션")
        self.compact_toggle.setText("보정 옵션 보기" if visible else "작업 대상 설정")
        self.storage_toggle.setText("보정 옵션 보기" if storage else "저장 설정")
        self.inspector_mode.setVisible(visible)
        self.refresh_inspector_mode()
        self.operation_panel.setVisible(self.mode == 1 and not visible)
        page = self.inspector if visible else self.ase_storage if storage else self.options_stack.widget(self.mode)
        if self.options_stack.currentWidget() is not page:
            self.options_stack.setCurrentWidget(page)
            self.layout_timer.start()
        self.arrange_execution_actions()
        self.options_layout.setStretchFactor(self.options_stack, int(visible))
        self.options_shell.setAlignment(self.options_content, Qt.AlignmentFlag(0) if visible else Qt.AlignmentFlag.AlignTop)
        self.options_stack.setSizePolicy(QSizePolicy.Policy.Preferred,
                                        QSizePolicy.Policy.Expanding if visible else QSizePolicy.Policy.Maximum)
        self.execution_scope.setVisible(self.width() >= 900)
        self.planned_output.setVisible(self.width() >= 900 or not visible)
        self.single_section.setVisible(self.width() >= 900 and not visible)
        self.refresh_operation_result()
        self.minimum_timer.start()

    def show_compact_storage(self, checked):
        if checked and self.compact_toggle.isChecked():
            self.compact_toggle.blockSignals(True)
            self.compact_toggle.setChecked(False)
            self.compact_toggle.blockSignals(False)
        self.show_compact_page(self.compact_toggle.isChecked())

    def balance_compact_preview(self):
        if self.work.orientation() == Qt.Orientation.Vertical:
            height = self.options_panel.minimumSizeHint().height()
            available = self.work.height() - self.work.handleWidth()
            page = self.options_stack.currentWidget()
            if ratio := self.compact_split_sizes.get(page):
                height = max(height, round(available * ratio))
            elif page is self.inspector:
                rows = 6 if self.height() >= 730 else 4
                height += max(0, self.inspector_height(rows) - self.inspector.minimumSizeHint().height())
                height = min(height, max(self.options_panel.minimumSizeHint().height(),
                                         available - self.center.minimumSizeHint().height()))
            self.work.setSizes([max(1, available - height), height])

    def remember_compact_split(self, *_):
        if self.work.orientation() == Qt.Orientation.Vertical:
            sizes = self.work.sizes()
            if sum(sizes):
                self.compact_split_sizes[self.options_stack.currentWidget()] = sizes[1] / sum(sizes)

    def arrange_preview_toolbar(self):
        self.preview_panel.layout().setSpacing(3 if self.width() < 700 else 6)
        self.preview_gesture.setVisible(self.preview_panel.width() >= 760)
        needed = sum(self.preview_toolbar.itemAt(i).layout().minimumSize().width()
                     for i in range(self.preview_toolbar.count()))
        inline = self.preview_panel.width() >= needed + 32
        direction = QBoxLayout.Direction.LeftToRight if inline else QBoxLayout.Direction.TopToBottom
        if direction != self.preview_toolbar.direction():
            self.preview_toolbar.setDirection(direction)
            self.layout_timer.start()

    def arrange_execution_actions(self):
        inline = (self.compact_inspector and self.options_stack.currentWidget() is self.inspector
                  and not self.files_toggle.isChecked())
        mode = "inline" if inline else "compact" if self.width() < 900 else "wide"
        self.batch_section.setVisible(mode == "wide" and self.mode == 1 and self.ase_operation.currentIndex() == 0)
        if self.action_layout_mode == mode:
            return
        self.action_layout_mode = mode
        self.secondary_actions.removeWidget(self.batch)
        if mode == "compact":
            self.execution_actions.removeWidget(self.batch)
            self.secondary_actions.addWidget(self.batch)
        else:
            self.execution_actions.addWidget(self.batch, int(inline))
        self.execution_actions.setStretch(0, int(inline))
        self.execution_actions.setStretch(1, int(inline) * 2)
        self.execution_actions.setDirection(QBoxLayout.Direction.LeftToRight if inline else
                                            QBoxLayout.Direction.TopToBottom)

    def toggle_file_panel(self, visible):
        self.files_panel.setVisible(visible)
        self.arrange_preview_toolbar()
        self.arrange_execution_actions()
        self.minimum_timer.start()
        self.layout_timer.start()
        self.refresh_file_counts()

    def refresh_inspector_mode(self):
        self.inspector_mode.setText(self.ase_operation.currentText())

    def set_zoom(self, index):
        for canvas in self.canvases:
            canvas.fit = index == 0
            canvas.manual_scale = index or 1
            canvas.pan = QPoint()
            canvas.update()
        self.update_zoom_label()

    def update_zoom_label(self):
        canvas = self.canvases[0]
        scale = canvas.display_scale() * canvas.devicePixelRatioF()
        self.zoom_label.setText(f"{scale:.2f}".rstrip("0").rstrip(".") + "×" if scale else "—")
        if not canvas.fit and canvas.manual_scale not in (1, 2, 3):
            self.zoom_buttons.setExclusive(False)
            for button in self.zoom_buttons.buttons():
                button.setChecked(False)
            self.zoom_buttons.setExclusive(True)
        else:
            self.zoom_buttons.button(0 if canvas.fit else int(canvas.manual_scale)).setChecked(True)

    def set_guides(self, checked):
        for canvas in self.canvases:
            canvas.guides = checked
            canvas.update()

    def toggle_result(self, checked):
        self.result_view = checked
        self.invalidate_preview()

    def saved_file_changed(self, changed):
        affected = [source for source, output in self.outputs.items() if output[0] == changed]
        for source in affected:
            self.outputs.pop(source, None)
        if self.current_path() in affected and self.result_view:
            self.reset_result()
            self.invalidate_preview()
            self.set_status("저장된 결과가 외부에서 바뀌어 보정 예상으로 돌아갔습니다.", "warning")
        self.refresh_controls()

    def reset_result(self):
        self.result_view = False
        self.result_button.blockSignals(True)
        self.result_button.setChecked(False)
        self.result_button.blockSignals(False)

    def set_mode(self, mode):
        changing = mode != self.mode
        if changing:
            canvas = self.canvases[0]
            self.mode_views[self.mode] = (self.current_path(), canvas.fit, canvas.manual_scale, QPoint(canvas.pan))
        self.file_queries[self.mode] = self.file_search.text()
        self.mode = mode
        self.file_search.setText(self.file_queries[mode])
        self.filter_files(self.file_search.text())
        self.mode_buttons.button(mode).setChecked(True)
        self.files_stack.setCurrentIndex(mode)
        self.frame_bar.setVisible(mode == 1)
        self.options_stack.setCurrentIndex(mode)
        self.inspector.setVisible(mode == 1)
        self.operation_panel.setVisible(mode == 1)
        self.arrange_workspace()
        self.selection_changed()
        if changing and (view := self.mode_views.get(mode)) and view[0] == self.current_path():
            _, fit, scale, pan = view
            for canvas in self.canvases:
                canvas.fit, canvas.manual_scale, canvas.pan = fit, scale, QPoint(pan)
                canvas.update()
            self.update_zoom_label()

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
        current = widget.currentItem()
        summary = f"{current.text() if current else '현재 파일 없음'} · 체크 {len(checked)}개"
        self.folded_scope.set_text(summary if not self.files_toggle.isChecked() else "")
        self.folded_scope.setToolTip(summary if not self.files_toggle.isChecked() else "")
        searching = bool(self.file_search.text().strip())
        self.filter_count.setVisible(searching)
        if searching:
            matches = sum(not widget.item(i).isHidden() for i in range(widget.count()))
            self.filter_count.setText(f"검색 결과 {matches}개")
        self.hidden_checks.setVisible(bool(hidden))
        if hidden:
            self.hidden_checks.setText(f"일괄 대상에 숨긴 체크 {hidden}개 포함")

    def current_save_plan(self):
        checked = self.checked_paths()
        path = self.current_path()
        if self.mode == 0:
            mode = self.png_save.currentIndex()
            if not checked or (mode == 1 and not self.png_directory):
                return "", "PNG를 체크하고 필요한 저장 폴더를 선택하세요."
            path = checked[0]
            overwrite = mode == 2
            args = dict(output_dir=self.png_directory if mode == 1 else None, overwrite=overwrite)
            build = lambda: png_save_target(path, self.png_documents[path]["name"], **args)
            count = len(checked)
        else:
            state = self.ase_options.get(path)
            if state is None:
                return "", "파일 정보를 확인한 뒤 저장 위치를 계산합니다."
            pivot = self.ase_operation.currentIndex() == 0
            if not pivot and not checked:
                return "", "위치를 이동할 파일을 체크하세요."
            count = 1 if pivot else len(checked)
            if not pivot:
                path = checked[0]
            overwrite = not pivot and state.move_save == "overwrite"
            suffix = (suffix_pattern(state.pivot_suffix, "_pivot", state.pivot_x, state.pivot_y) if pivot else
                      suffix_pattern(state.move_suffix, "_move", state.move_x, state.move_y))
            build = lambda: ase_save_target(path, suffix, output_dir=self.ase_directory, overwrite=overwrite)
        try:
            target = build()
            if not target.parent.is_dir():
                return "", "저장 폴더에 접근할 수 있는지 확인하세요."
            if overwrite and not same_path(path, target) and os.path.lexists(target):
                return "", f"이미 같은 이름이 있습니다. 저장 전 확인하세요.\n{target}"
            if not overwrite:
                target = planned_copy(target, forbidden=path)
        except (ValueError, OSError):
            return "", "예정 이름 또는 저장 경로를 확인하세요."
        prefix = f"{count}개 · 대표 " if count > 1 else ""
        return prefix + target.name, str(target)

    def refresh_controls(self, *_):
        widget = self.lists[self.mode]
        count = len(self.checked_paths())
        path = self.current_path()
        self.refresh_file_counts()
        self.refresh_master_checks()
        self.refresh_play_controls()
        self.empty_files.setVisible(not widget.count())
        self.active_file.set_text(f"활성 · {widget.currentItem().text()}" if path else "활성 파일 없음")
        self.active_file.setToolTip(path or "")
        self.remove_button.setEnabled(widget.currentItem() is not None)
        self.result_button.setEnabled(path in self.outputs)
        self.result_button.setToolTip(self.outputs[path][0] if path in self.outputs else
                                      "현재 설정으로 검증된 저장 결과가 없습니다.")
        watched = self.result_watcher.files()
        result_path = self.outputs[path][0] if path in self.outputs else None
        unused = [item for item in watched if item != result_path]
        if unused:
            self.result_watcher.removePaths(unused)
        if result_path and result_path not in watched and Path(result_path).exists():
            self.result_watcher.addPath(result_path)
        valid = AsepriteEngine.validate_aseprite_path(self.host)
        self.host_status.setText("Aseprite 미연결 · 실행 파일을 연결하세요." if not valid else
                                 "문서 정보를 읽는 중…" if path and path not in self.metadata else "")
        self.host_status.setVisible(bool(self.host_status.text()))
        self.host_button.setVisible(not valid)
        self.host_button.setEnabled(not self.busy)
        for button, stack, title in ((self.edit_back, self.edit_undo, "편집 실행 취소"),
                                     (self.edit_forward, self.edit_redo, "편집 다시 실행")):
            button.setEnabled(bool(stack) and not self.busy)
            button.setToolTip(f"{title} · {stack[-1][0]} · 저장 파일에는 적용되지 않습니다." if stack else
                              "되돌리거나 다시 실행할 옵션 변경이 없습니다. 저장 파일은 파일 이력을 사용하세요.")
        collecting = self.png_save.currentIndex() == 1
        location = (self.png_directory or "저장 폴더를 선택하세요.") if collecting else (
            "백업 후 각 원본 파일에 저장" if self.png_save.currentIndex() == 2 else "각 원본 파일 폴더")
        self.output_path_label.set_text(location)
        self.output_path_label.setToolTip(location)
        self.output_path_label.setAccessibleName(f"PNG 저장 위치 · {location}")
        self.output_button.setEnabled(self.png_save.currentIndex() != 2 and not self.busy)
        self.png_scope.setText(f"설정 편집 · 선택 {len(self.lists[0].selectedItems())}개")
        pivot = self.ase_operation.currentIndex() == 0
        active = self.ase_options.get(path) if self.mode == 1 else None
        metadata = self.metadata.get(path) if active else None
        self.inspector_counts[0].setText(
            f"{len(metadata['layers'])}개 · 보정 {len(active.editable)}" if metadata else "")
        self.inspector_counts[1].setText(
            f"{len(metadata['tags'])}개 · 체크 {len(active.tags)}" if metadata else "")
        overwrite = bool(active and not pivot and active.move_save == "overwrite")
        self.ase_output.setEnabled(not overwrite and not self.busy)
        self.ase_original.setEnabled(not overwrite and not self.busy)
        destination = ("백업 후 각 원본 파일에 저장" if overwrite else self.ase_directory or
                       (str(Path(path).parent) if path and pivot else "각 원본 파일 폴더"))
        self.ase_path_label.set_text(destination)
        self.ase_path_label.setToolTip(destination)
        self.ase_output.setText("지정 폴더 변경" if self.ase_directory else "지정 폴더 선택")
        ready = False
        reason = ""
        if valid and active and path in self.metadata and not self.busy:
            try:
                ase_arguments(active, self.metadata[path], pivot=pivot)
                ready = True
            except ValueError as exc:
                reason = str(exc)
        self.ase_invalid.setText(reason)
        self.ase_invalid.setVisible(bool(reason))
        self.analysis_button.setVisible(self.mode == 1 and pivot)
        self.analysis_button.setEnabled(ready and pivot)
        self.analysis_button.setText("프레임별 보정 분석")
        self.analysis_button.setToolTip("현재 파일과 보정 레이어를 읽기 전용으로 분석합니다." if ready else
                                       reason or "Aseprite 연결과 보정 대상을 확인하세요.")
        self.batch.setVisible(self.mode == 1 and pivot)
        self.batch.setText(f"일괄 보정 및 저장 · 체크 {count}개")
        self.batch.setToolTip(f"{count}개를 점검하고 옵션이 없는 파일은 별도로 확인합니다." if count else
                               "목록에서 일괄 보정·저장할 파일을 체크하세요.")
        self.batch.setEnabled(bool(self.mode == 1 and valid and count and not self.busy))
        self.batch_section.setVisible(self.width() >= 900 and self.mode == 1 and pivot)
        if self.mode == 0:
            verb = "PNG 백업 후 덮어쓰기" if self.png_save.currentIndex() == 2 else "PNG 복사본 저장"
            self.action.setText(f"{verb} · {count}개")
            self.action.setEnabled(not self.busy and bool(count) and
                                   (self.png_save.currentIndex() != 1 or self.png_directory is not None))
        elif pivot:
            self.action.setText("피봇 보정 후 복사본 저장")
            self.action.setEnabled(ready)
        else:
            verb = "위치 이동 · 백업 후 덮어쓰기" if overwrite else "위치 이동 후 복사본 저장"
            self.action.setText(f"{verb} · {count}개")
            self.action.setEnabled(ready and bool(count))
        danger = (self.mode == 0 and self.png_save.currentIndex() == 2) or (
            self.mode == 1 and not pivot and active and active.move_save == "overwrite")
        role = "danger" if danger else "primary"
        if self.action.property("role") != role:
            self.action.setProperty("role", role)
            self.action.style().unpolish(self.action)
            self.action.style().polish(self.action)
        extent = ("전체 프레임" if active.scope == "all" else f"체크 태그 {len(active.tags)}개") if active else ""
        destination = (self.ase_directory or (str(Path(path).parent) if path else "각 원본 파일 폴더")) if not overwrite else "각 원본 파일"
        text = (f"현재 파일 · {Path(path).name} · 보정 {len(active.editable)}개 · {extent}"
                if active and path else f"체크 파일 {count}개")
        if self.mode == 1 and not pivot:
            text = f"체크 파일 {count}개" + (f" · 현재 파일 설정: 보정 {len(active.editable)}개 · {extent}" if active else "")
        self.execution_scope.set_text(text)
        self.execution_scope.setToolTip(f"{text}\n저장: {destination if self.mode == 1 else location}")
        planned, output = self.current_save_plan()
        self.planned_output.set_text(f"예정 · {planned}" if planned else "예정 이름 · 확인 필요")
        self.planned_output.setToolTip(output + ("\n저장 시점의 충돌·변경 없음 판단에 따라 달라질 수 있습니다." if planned else ""))
        instruction = (f"{text}\n저장: {destination if self.mode == 1 else location}" if self.action.isEnabled() else
                       "다른 작업이 끝난 뒤 실행하세요." if self.busy else reason or
                       "저장 대상을 체크하고 필요한 연결과 저장 폴더를 확인하세요.")
        self.action.setToolTip(instruction + (f"\n예정: {planned}" if planned else ""))
        self.focus_preview_button.setEnabled(not self.busy and not self.pending_result)
        self.focus_escape.setEnabled(self.preview_focus is not None and not self.busy and not self.pending_result)
        if self.preview_focus is not None:
            for control in self.focus_edit_controls:
                control.setEnabled(False)
        self.refresh_operation_result()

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
        if self.preview_focus is not None:
            event_.ignore()
            return
        if any(url.isLocalFile() for url in event_.mimeData().urls()):
            event_.acceptProposedAction()

    def dropEvent(self, event_):
        if self.preview_focus is not None:
            event_.ignore()
            return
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
        if not widget.count() or not self.confirm("목록 비우기", "목록과 이 세션의 파일별 옵션을 비울까요?"):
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
        before = deepcopy(data)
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
        self.record_edit("저장 파일명", 0, {item.data(ROLE): before})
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

    def choose_ase_output_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "Aseprite 복사본 저장 폴더", self.ase_directory or "")
        if chosen:
            self.ase_directory = chosen
            self.refresh_controls()

    def clear_ase_output_folder(self):
        self.ase_directory = None
        self.refresh_controls()

    def should_offer_host(self):
        return (not self.injected_host and not AsepriteEngine.validate_aseprite_path(self.host)
                and not self.preferences.get("host_setup"))

    def choose_host(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Aseprite 연결 - {PRODUCT_NAME}")
        dialog.resize(490, 405)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("초기 설정 · Aseprite 연결", "heading"))
        layout.addWidget(label("Aseprite 작업에 사용할 실행 파일을 확인합니다.", "muted"))
        card = HostCard(self)
        layout.addWidget(card)
        layout.addWidget(label("연결하지 않아도 PNG 작업을 계속할 수 있습니다.", "muted"))
        later = QPushButton("나중에 설정 · PNG 작업 시작")
        later.clicked.connect(dialog.accept)
        def ready():
            later.setText("작업 시작")
            later.setProperty("role", "primary")
            later.style().unpolish(later)
            later.style().polish(later)
            later.setFocus()

        card.saved.connect(ready)
        if card.state == "saved":
            ready()
        layout.addWidget(later)
        dialog.finished.connect(card.cancel)
        dialog.exec()
        if not AsepriteEngine.validate_aseprite_path(self.host) and not self.preferences.get("host_setup"):
            self.save_preferences(host_setup="deferred")

    def persist_host(self, path):
        settings, _ = self.settings_store.read()
        prefs = {**self.preferences, "host_setup": "complete"}
        settings.update(aseprite_path=path, qt_workspace=prefs)
        try:
            self.settings_store.save(settings)
        except (OSError, ValueError):
            return False
        self.preferences.update(prefs)
        self.set_host(path)
        return True

    def set_host(self, path):
        self.host = path
        self.host_probe = None
        self.metadata.clear()
        self.exact_preview.clear()
        self.selection_changed()

    def find_host(self):
        candidates = [self.host, shutil.which("aseprite"), shutil.which("aseprite.exe"),
                      "C:/Program Files/Aseprite/Aseprite.exe",
                      "C:/Program Files (x86)/Aseprite/Aseprite.exe",
                      "C:/Program Files (x86)/Steam/steamapps/common/Aseprite/Aseprite.exe",
                      "C:/Program Files/Steam/steamapps/common/Aseprite/Aseprite.exe"]
        return next((candidate for candidate in candidates if AsepriteEngine.validate_aseprite_path(candidate)), None)

    def populate_metadata(self, metadata):
        selection = self.tags.currentItem()
        selected = selection.data(0, ROLE) if selection is not None else None
        selection_path = getattr(self, "inspected_path", None)
        self.inspected_path = self.current_path()
        self.updating_controls = True
        try:
            self.layers.clear()
            self.tags.clear()
            maximum = max(1, metadata.get("frames", 1)) if metadata else 1
            self.frame.setMaximum(maximum)
            self.frame_slider.setMaximum(maximum)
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
            self.frame_total.setText(f"{self.frame.value()} / {maximum}")
            if selected is not None and selection_path == path and selected < self.tags.topLevelItemCount():
                self.tags.setCurrentItem(self.tags.topLevelItem(selected))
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
        if tree is self.tags and not self.updating_controls:
            self.refresh_play_controls()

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

    def refresh_master_checks(self):
        for tree in (self.layers, self.tags):
            rows = list(self.tree_items(tree))
            for col, box in tree.header().boxes.items():
                eligible = [row for row in rows if row.data(col, Qt.ItemDataRole.CheckStateRole) is not None]
                checked = sum(row.checkState(col) == CHECKED for row in eligible)
                total = len(eligible)
                box.setEnabled(bool(total))
                box.setCheckState(CHECKED if total and checked == total else
                                  Qt.CheckState.PartiallyChecked if checked else Qt.CheckState.Unchecked)
                box.setToolTip(f"{checked}/{total}개 체크. 검색으로 숨긴 행과 접힌 그룹의 항목도 포함합니다.")

    def layer_changed(self, *_):
        if self.updating_controls:
            return
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        if state:
            before = deepcopy(state)
            state.visible = {item.data(0, ROLE) for item in self.tree_items(self.layers)
                             if item.checkState(1) == CHECKED}
            state.editable = {item.data(0, ROLE) for item in self.tree_items(self.layers)
                              if item.checkState(2) == CHECKED}
            state.tags = {item.data(0, ROLE) for item in self.tree_items(self.tags)
                          if item.checkState(0) == CHECKED}
            self.ase_changed(previous=before)

    def tag_selected(self, item, *_):
        if not self.updating_controls:
            self.stop_playback()
        path = self.current_path()
        if item is not None and path in self.metadata and not self.updating_controls:
            self.frame.setValue(self.metadata[path]["tags"][item.data(0, ROLE)]["fromFrame"])
        if not self.updating_controls:
            self.refresh_play_controls()
            if item is None and self.play_scope.currentIndex() == 1:
                self.set_status("태그 재생: 태그 목록에서 재생할 행을 선택하세요.", "warning")

    def frame_changed(self, *_):
        self.frame_total.setText(f"{self.frame.value()} / {self.frame.maximum()}")
        if not self.updating_controls:
            self.stop_playback()
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        if state and not self.updating_controls:
            state.frame = self.frame.value()
            self.invalidate_preview()

    def play_bounds(self):
        info = self.metadata.get(self.current_path()) if self.mode == 1 else None
        if not info or self.busy or not AsepriteEngine.validate_aseprite_path(self.host):
            return None, "프레임 정보 및 Aseprite 연결이 필요합니다."
        if self.play_scope.currentIndex() == 1:
            item = self.tags.currentItem()
            if item is None or item.isHidden():
                return None, "태그 목록에서 재생할 행을 선택하세요. 체크와 별개입니다."
            tag = info["tags"][item.data(0, ROLE)]
            first, last = tag["fromFrame"], tag["toFrame"]
        else:
            first, last = 1, info["frames"]
        if first == last:
            return None, "선택한 범위는 한 프레임입니다."
        return (first, last), ""

    def refresh_play_controls(self):
        bounds, reason = self.play_bounds()
        self.play_button.setEnabled(bool(bounds) or self.playback is not None)
        self.play_button.setToolTip("현재 프레임에서 멈춥니다." if self.playback else
                                    reason or "선택한 재생 범위를 반복합니다.")
        self.play_button.setAccessibleName("일시정지" if self.playback else "미리보기 재생")
        if reason and self.play_scope.currentIndex() == 1 and self.mode == 1:
            self.play_scope.setToolTip(reason)
        else:
            self.play_scope.setToolTip("강조된 태그의 프레임만 반복합니다. 보정용 체크와 별개입니다.")

    def play_scope_changed(self, *_):
        self.stop_playback()
        self.refresh_play_controls()
        _, reason = self.play_bounds()
        if reason and self.mode == 1:
            self.set_status(reason, "warning")

    def stop_playback(self):
        if self.playback is None:
            return
        self.playback = None
        self.playback_timer.stop()
        watched = self.playback_watch.files()
        if watched:
            self.playback_watch.removePaths(watched)
        self.queue.preview = None
        self.play_button.setProperty("glyph", "play")
        self.style_tool(self.play_button)
        self.refresh_play_controls()
        if self.status.text().startswith(("재생 프레임", "미리보기 재생 중")):
            self.set_status("미리보기 일시정지")

    def playback_file_changed(self, _path):
        if self.playback:
            self.stop_playback()
            self.invalidate_preview()
            self.set_status("재생 파일이 바뀌어 일시정지했습니다.", "warning")

    def toggle_playback(self):
        if self.playback is not None:
            self.stop_playback()
            self.request_preview()
            return
        bounds, reason = self.play_bounds()
        if not bounds:
            self.set_status(reason, "warning")
            return
        path = self.current_path()
        try:
            source = stamp(path)
        except OSError:
            self.set_status("재생할 파일을 열 수 없습니다.", "warning")
            return
        self.generation += 1
        self.preview_timer.stop()
        self.queue.preview = None
        info = self.metadata[path]
        output, signature = self.outputs.get(path, (None, None)) if self.result_view else (None, None)
        self.playback = dict(bounds=bounds, path=path, host=self.host, stamp=source, info=info,
                             state=deepcopy(self.ase_options[path]), pivot=self.ase_operation.currentIndex() == 0,
                             exact=self.exact_preview.get(path, {}).copy() if self.ase_operation.currentIndex() == 0 else {},
                             output=output, signature=signature, current=None, waiting=None, pending=False,
                             active={}, following={}, slow=False)
        self.playback_watch.addPaths([path, output] if output else [path])
        self.play_button.setProperty("glyph", "pause")
        self.style_tool(self.play_button)
        self.refresh_play_controls()
        frame = self.frame.value()
        self.show_playback_frame(frame if bounds[0] <= frame <= bounds[1] else bounds[0])

    def advance_playback(self):
        if ctx := self.playback:
            start, end = ctx["bounds"]
            current = ctx["current"]
            self.show_playback_frame(start if current == end else current + 1)

    def show_playback_frame(self, frame):
        ctx = self.playback
        if frame not in ctx["active"] and frame in ctx["following"]:
            ctx["active"], ctx["following"] = ctx["following"], {}
        if frame not in ctx["active"]:
            ctx["waiting"] = frame
            ctx["slow"] |= ctx["current"] is not None
            self.set_status("재생 프레임 읽는 중 · 마지막 완성 프레임 유지", "warning")
            self.load_playback_block(frame)
            return
        ctx["waiting"] = None
        ctx["current"] = frame
        for widget in (self.frame, self.frame_slider):
            widget.blockSignals(True)
            widget.setValue(frame)
            widget.blockSignals(False)
        self.frame_total.setText(f"{frame} / {ctx['info']['frames']}")
        self.ase_options[ctx["path"]].frame = frame
        for canvas, img in zip(self.canvases, ctx["active"][frame]):
            canvas.set_image(qimage(img))
        state = ctx["state"]
        covered = state.scope == "all" or any(t["fromFrame"] <= frame <= t["toFrame"]
                                              for t in selected_tags(state, ctx["info"]))
        self.image_labels[1].setText("저장된 결과 · 파일에서 읽음" if ctx["output"] else
                                     "보정 대상 아님" if not covered else
                                     "정밀 분석 기반 예상" if frame in ctx["exact"] else "빠른 보정 예상")
        delay = duration_ms(ctx["info"], frame)
        reported = ctx["info"].get("durations_ms", [])
        timing = f"{delay} ms" if frame <= len(reported) and reported[frame - 1] else "100 ms · 기본 속도"
        self.preview_scope_button.setVisible(not ctx["output"] and not covered and self.preview_focus is None)
        self.preview_text.setText(f"F{frame}/{ctx['info']['frames']} · {timing}" +
                                  (" · 읽기 지연으로 재생 대기 발생" if ctx["slow"] else ""))
        if self.status.text().startswith("재생 프레임 읽는 중"):
            self.set_status("미리보기 재생 중")
        self.playback_timer.start(delay)
        end = max(ctx["active"])
        next_block = ctx["bounds"][0] if end == ctx["bounds"][1] else end + 1
        if end - frame <= 4 and next_block not in ctx["active"] and next_block not in ctx["following"]:
            self.load_playback_block(next_block)

    def load_playback_block(self, first):
        ctx = self.playback
        if ctx["pending"]:
            return
        ctx["pending"] = True
        info = ctx["info"]
        last = min(ctx["bounds"][1], first + block_length(info["width"], info["height"]) - 1)

        def work():
            return read_frame_pairs(ctx["host"], ctx["path"], first, last, info, ctx["state"],
                                    ctx["pivot"], ctx["exact"], ctx["output"], ctx["signature"], ctx["stamp"])

        def complete(pairs, error):
            if self.playback is not ctx:
                return
            ctx["pending"] = False
            if error:
                self.stop_playback()
                self.set_status(f"미리보기 재생 중단 · {error}", "warning")
                event("qt.playback", "failed", code=type(error).__name__)
                return
            ctx["following"] = pairs
            if ctx["waiting"] is not None:
                self.show_playback_frame(ctx["waiting"])

        self.queue.submit("preview", work, complete)

    def ase_controls(self, *_):
        state = self.ase_options.get(self.current_path()) if self.mode == 1 else None
        pivot = self.ase_operation.currentIndex() == 0
        self.updating_controls = True
        try:
            self.axis.setEnabled(pivot)
            self.ase_save.setEnabled(not pivot)
            self.ase_save.setVisible(not pivot)
            self.pivot_save_only.setVisible(pivot)
            description = ("선택 레이어를 기준점에 맞춤 · +세로는 위" if pivot else
                           "선택 레이어를 입력한 픽셀만큼 이동 · +세로는 아래")
            self.offset_hint.set_text(description)
            self.offset_hint.setToolTip(description)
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

    def ase_changed(self, *_, previous=None):
        path = self.current_path()
        state = self.ase_options.get(path) if self.mode == 1 else None
        if not state or self.updating_controls:
            return
        before = previous if previous is not None else deepcopy(state)
        state.scope = "all" if self.ranges.currentIndex() == 1 else "tags"
        if self.ase_operation.currentIndex() == 0:
            state.pivot_x, state.pivot_y = self.ase_x.value(), self.ase_y.value()
            state.fix_x, state.fix_y = self.axis.currentIndex() in (0, 1), self.axis.currentIndex() in (0, 2)
            state.pivot_suffix = self.ase_suffix.text()
        else:
            state.move_x, state.move_y = self.ase_x.value(), self.ase_y.value()
            state.move_suffix = self.ase_suffix.text()
            state.move_save = "overwrite" if self.ase_save.currentIndex() else "copy"
        control = self.sender()
        self.record_edit("Aseprite 보정 설정", 1, {path: before},
                         merge=control if control in (self.ase_x, self.ase_y, self.ase_suffix) else None)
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
        before = {item.data(ROLE): deepcopy(self.png_documents[item.data(ROLE)]) for item in selected}
        for item in selected:
            path = item.data(ROLE)
            self.png_documents[path]["opts"] = self.png_options()
            self.outputs.pop(path, None)
            self.png_item_summary(item)
        control = self.sender()
        self.record_edit("PNG 보정 설정", 0, before,
                         merge=control if control in (self.png_x, self.png_y) else None)
        self.changed_options(self.current_path())

    def apply_png_all(self):
        widget = self.lists[0]
        if not widget.count() or not self.confirm("전체 설정 적용",
                f"PNG {widget.count()}개에 현재 보정 옵션을 적용할까요?"):
            return
        before = deepcopy(self.png_documents)
        for index in range(widget.count()):
            item = widget.item(index)
            path = item.data(ROLE)
            self.png_documents[path]["opts"] = self.png_options()
            self.outputs.pop(path, None)
            self.png_item_summary(item)
        self.record_edit("PNG 일괄 설정", 0, before)
        self.changed_options(self.current_path())

    def record_edit(self, title, mode, before, *, merge=None):
        docs = self.ase_options if mode else self.png_documents
        after = {path: deepcopy(docs[path]) for path in before}
        if before != after:
            now = monotonic()
            if (merge is not None and self.last_edit and merge is self.last_edit[0]
                    and now - self.last_edit[1] < 0.6 and self.edit_undo
                    and before == self.edit_undo[-1][3]):
                original = self.edit_undo.pop()[2]
                if original != after:
                    self.edit_undo.append((title, mode, original, after))
            else:
                self.edit_undo.append((title, mode, before, after))
            self.last_edit = (merge, now)
            del self.edit_undo[:-100]
            self.edit_redo.clear()

    def apply_edit(self, redo=False):
        if self.busy:
            return
        self.last_edit = None
        source, dest = (self.edit_redo, self.edit_undo) if redo else (self.edit_undo, self.edit_redo)
        while source:
            entry = source.pop()
            title, mode, before, after = entry
            docs = self.ase_options if mode else self.png_documents
            paths = [path for path in before if path in docs]
            if not paths:
                continue
            for path in paths:
                value = deepcopy((after if redo else before)[path])
                if mode:
                    value.frame = docs[path].frame
                docs[path] = value
                self.outputs.pop(path, None)
                self.exact_preview.pop(path, None)
            dest.append(entry)
            if not mode:
                for index in range(self.lists[0].count()):
                    self.png_item_summary(self.lists[0].item(index))
            if self.mode == mode:
                if mode:
                    self.populate_metadata(self.metadata.get(self.current_path()))
                else:
                    self.load_png_options()
            self.changed_options(self.current_path())
            self.set_status(f"{title} · {'다시 실행' if redo else '실행 취소'}")
            return
        self.refresh_controls()

    def changed_options(self, path):
        self.settings_epoch += 1
        self.outputs.pop(path, None)
        self.exact_preview.pop(path, None)
        self.reset_result()
        self.refresh_controls()
        self.invalidate_preview()

    def invalidate_preview(self, *_):
        if self.updating_controls or self.queue.closed:
            return
        self.stop_playback()
        self.generation += 1
        self.queue.preview = None
        for canvas in self.canvases:
            canvas.set_image(None)
        exact = self.exact_preview.get(self.current_path()) if self.mode == 1 else None
        exact_label = exact is not None and self.frame.value() in exact and self.ase_operation.currentIndex() == 0
        self.image_labels[1].setText("저장된 결과 읽는 중…" if self.result_view else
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
        output, signature = self.outputs.get(path, (None, None)) if self.result_view else (None, None)

        def verify_output():
            if output and (Path(output).is_symlink() or fingerprint(output) != signature):
                raise OSError("저장된 결과가 외부에서 바뀌었습니다.")
        if mode == 0:
            options = self.png_options()

            def work():
                verify_output()
                with Image.open(path) as before:
                    after = Image.open(output) if output else process_image(before, options)
                    with after:
                        images = qimage(before), qimage(after), None, ""
                verify_output()
                return images
        else:
            host = self.host
            frame = self.frame.value()
            cached = self.metadata.get(path)
            state = deepcopy(self.ase_options.get(path))
            pivot = self.ase_operation.currentIndex() == 0
            exact = self.exact_preview.get(path, {}).get(frame) if pivot else None

            def work():
                verify_output()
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
                        if after is None:
                            raise OSError("저장본의 프레임을 읽지 못했습니다.")
                        verify_output()
                        detail = "저장 파일에서 읽음"
                    else:
                        covered = options.scope == "all" or any(t["fromFrame"] <= frame <= t["toFrame"]
                                    for t in selected_tags(options, info))
                        delta = exact if exact is not None else predict_shift(before, options, pivot=pivot)
                        if not covered:
                            delta = (0, 0)
                        after = shifted(before, *delta)
                        detail = ("정밀 이동량 · 보기 레이어 합성" if exact is not None else
                                  "빠른 예상 · 보기 레이어 합성") if covered else (
                                      "현재 프레임은 보정 대상 아님")
                    return qimage(before), qimage(after) if after else None, info, detail
                except (OSError, ValueError) as exc:
                    return None, None, info, str(exc)

        def complete(result, error):
            if generation != self.generation:
                return
            if error:
                self.preview_scope_button.hide()
                if output:
                    self.outputs.pop(path, None)
                    self.reset_result()
                    self.refresh_controls()
                    self.image_labels[1].setText("보정 예상")
                self.preview_text.setText(f"{'저장본 다시 읽기 실패' if output else '미리보기 실패'} · {error}")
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
                self.preview_scope_button.hide()
                if output:
                    self.reset_result()
                    self.image_labels[1].setText("보정 예상")
                self.preview_text.setText(f"{'저장본 다시 읽기 실패' if output else '미리보기 실패'} · {detail}")
                return
            outside = detail.startswith("현재 프레임")
            self.image_labels[1].setText("저장된 결과 · 파일에서 읽음" if output else
                                         "정밀 분석 기반 예상" if detail.startswith("정밀") else
                                         "보정 대상 아님" if outside else "빠른 보정 예상" if info else "보정 예상")
            self.preview_scope_button.setVisible(outside and self.preview_focus is None)
            sizes = f"{before.width()} × {before.height()} px"
            if after is not None:
                sizes += f"  →  {after.width()} × {after.height()} px"
            if info is not None:
                sizes += f" · F{frame}/{info['frames']} · {detail}"
            self.preview_text.setText(sizes)
            self.refresh_controls()

        self.queue.submit("preview", work, complete)

    def run_copy(self):
        if self.preview_focus is not None or self.busy or not self.action.isEnabled():
            return
        if self.mode == 1:
            self.run_ase_action("copy" if self.ase_operation.currentIndex() == 0 else "move")
            return
        paths = self.checked_paths()
        mode = self.png_save.currentIndex()
        scope = self.checked_scope(len(paths), len(self.checked_paths(hidden_only=True)))
        items = [(path, deepcopy(self.png_documents[path])) for path in paths]
        renamed = {path for path, item in items if mode == 2 and not same_path(
            path, Path(path).with_name(item["name"]))}
        warning = (f"\n\n원본 이름도 바뀌는 {len(renamed)}개는 파일 실행 취소를 지원하지 않습니다."
                   if renamed else "")
        if mode == 2:
            warning += self.large_backup_warning(path for path in paths if path not in renamed)
        if mode == 2 and not self.confirm("원본 덮어쓰기",
                f"PNG {scope}\n이 원본을 백업한 뒤 덮어쓸까요?{warning}"):
            event("qt.png.batch", "cancelled")
            self.cancel_save_result()
            return
        directory = self.png_directory if mode == 1 else None
        epoch = self.settings_epoch

        def work():
            return [(path, data, save_png(path, data["name"], data["opts"], output_dir=directory,
                                         overwrite=mode == 2, history=self.file_history)) for path, data in items]

        def complete(results):
            totals = {status: 0 for status in ("saved", "unchanged", "failed", "partial")}
            retained = self.retained_for_action()
            unrecorded = 0
            files, failures = [], []
            for path, data, result in results:
                output_exists = result.output_path and result.output_path.is_file()
                status = "failed" if result.output_path and not output_exists else result.status
                totals[status] += 1
                if status in ("failed", "partial"):
                    failures.append(f"{Path(path).name} · {result.error or '저장 경로에서 결과를 찾지 못했습니다.'}")
                self.history.append(f"{Path(path).name} · {result.status} · {result.output_path or result.error}")
                if output_exists:
                    files.append((path, str(result.output_path)))
                    if path in renamed or Path(result.output_path) not in retained:
                        unrecorded += 1
                        reason = "원본 이름 변경" if path in renamed else "파일 이력 한도"
                        self.history.append(f"{Path(result.output_path).name} · 파일 실행 취소 미지원 · {reason}")
                    self.add_output(result.output_path)
                    if mode == 2:
                        self.update_png_path(path, str(result.output_path))
                    elif path in self.png_documents and epoch == self.settings_epoch:
                        self.outputs[path] = (str(result.output_path), result.created.signature)
                if result.backup_path:
                    self.history.append(f"백업 · {result.backup_path}")
            self.set_status(f'PNG 저장 {totals["saved"]}개 · 변경 없음 {totals["unchanged"]}개 '
                            f'· 실행 오류(실패) {totals["failed"]}개' +
                            (f' · 부분 성공 {totals["partial"]}개' if totals["partial"] else "") +
                            (f" · 파일 이력 미기록 {unrecorded}개" if unrecorded else ""),
                            "warning" if totals["failed"] or totals["partial"] or unrecorded else "success")
            title = ("일부 파일만 저장" if files and failures else "저장하지 못했습니다" if failures else
                     "저장 완료" if files else "변경 없음")
            detail = "원본 유지" if mode != 2 else "덮어쓰기 · 백업과 대상 경로를 확인하세요."
            reason = failures[0] if failures else ("파일 이력 미기록 · 작업 기록에서 사유를 확인하세요." if unrecorded else "")
            self.publish_result(title, "\n".join((self.status.text(), detail, *failures)), files,
                                "warning" if failures or unrecorded else "success" if files else "", reason=reason)
            self.refresh_controls()
            self.invalidate_preview()

        self.begin_result("PNG 저장 중…", scope)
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

    def change_saved_file(self, redo=False):
        records = self.file_history.redo if redo else self.file_history.undo
        if self.preview_focus is not None or self.busy or not records:
            return
        record = records[-1]
        title = "파일 작업 다시 실행" if redo else "파일 작업 실행 취소"
        effect = ("저장 결과로 다시 덮어쓰기" if redo else "백업으로 원본 복구") if record.backup else (
            "복사본 다시 저장" if redo else "복사본 삭제")
        if not self.confirm(title, f"{record.path}\n\n파일 1개 · {effect}"):
            return

        def complete(outcome):
            path, error = outcome
            if error:
                self.set_status(f"{title} 차단 · {error}", "warning")
                self.history.append(f"{path.name} · {title} 차단 · {error}")
                event("qt.file_history", "blocked", redo=redo)
                return
            changed = str(path)
            self.outputs = {src: out for src, out in self.outputs.items() if out[0] != changed}
            self.output_paths = [output for output in self.output_paths if output != changed]
            if redo:
                self.add_output(path)
            self.output_folders = {str(Path(output).parent) for output in self.output_paths}
            self.metadata.pop(changed, None)
            self.exact_preview.pop(changed, None)
            self.reset_result()
            self.refresh_controls()
            self.invalidate_preview()
            self.history.append(f"{path.name} · {title} 완료")
            self.set_status(f"{title} 완료 · {path.name}", "success")
            event("qt.file_history", "ok", redo=redo)

        self.start_action(f"{title} 중…", lambda: self.file_history.apply(redo=redo), complete)

    def retained_for_action(self):
        return {record.path for record in self.file_history.undo if record.serial > self.history_checkpoint}

    def large_backup_warning(self, paths):
        count = 0
        for path in paths:
            try:
                count += Path(path).stat().st_size > self.file_history.LIMIT
            except OSError:
                pass
        return f"\n\n원본 {count}개는 백업이 이력 크기 한도를 초과해 실행 취소할 수 없습니다." if count else ""

    def run_ase_action(self, kind):
        path = self.current_path()
        state = deepcopy(self.ase_options.get(path))
        if self.preview_focus is not None or self.busy or self.mode != 1 or state is None:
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
            if state.move_save == "overwrite" and not self.confirm("원본 덮어쓰기",
                    f"Aseprite {scope}\n이 원본을 백업한 뒤 덮어쓸까요?" + self.large_backup_warning(paths)):
                event("qt.ase.move", "cancelled")
                self.cancel_save_result()
                return
            destination = ("각 원본 파일 · 백업 후 덮어쓰기" if state.move_save == "overwrite" else
                           self.ase_directory or "각 원본 파일 폴더")
            if not self.confirm("이미지 위치 이동 범위",
                    f"{scope}\n현재 파일의 이동 옵션·레이어·프레임 범위를 적용할까요?\n저장: {destination}"):
                self.cancel_save_result()
                return
            suffix = suffix_pattern(state.move_suffix, "_move", state.move_x, state.move_y)
            directory = self.ase_directory if state.move_save == "copy" else None
            self.begin_result("이미지 위치 이동 중…", scope)
            self.start_action("이미지 위치 이동 중…",
                              lambda: engine.run_aseprite_layer_move(paths, state.move_x, state.move_y,
                                                                     *args, state.move_save, suffix,
                                                                     output_dir=directory, history=self.file_history),
                              lambda results: self.finish_ase_results(
                                  [(item.get("source", ""), item) for item in results], epoch,
                                  "이미지 위치 이동", overwrite=state.move_save == "overwrite"))
            return
        opts = pivot_kwargs(state)
        if kind == "copy":
            opts["suffix"] = suffix_pattern(state.pivot_suffix, "_pivot", state.pivot_x, state.pivot_y)
            opts["output_dir"] = self.ase_directory
            opts["history"] = self.file_history
            self.begin_result("피봇 복사본 저장 중…", Path(path).name)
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
        dialog.setWindowTitle("프레임별 보정 분석 · 파일 변경 없음")
        dialog.resize(680, 440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(Path(path).name, "heading"))
        skipped = result.get("skipped_frames") or []
        moving = sum(bool(row.get("dx") or row.get("dy")) for row in frames)
        scope = "전체 프레임" if state.scope == "all" else f"체크 태그 {len(selected_tags(state, meta))}개"
        layout.addWidget(label(f"보정 레이어 {len(state.editable)}개 · {scope}"))
        counts = QHBoxLayout()
        for title, count in (("분석", len(frames)), ("이동", moving), ("변경 없음", len(frames) - moving),
                             ("빈 프레임", len(skipped)), ("잘림 위험", clipped)):
            counts.addWidget(label(f"{title} {count}", "section"), 1)
        layout.addLayout(counts)
        if clipped:
            warning = label("잘림이 예상되는 파일은 피봇 복사본 저장이 차단됩니다.")
            warning.setProperty("state", "warning")
            warning.setWordWrap(True)
            layout.addWidget(warning)
        table = QTreeWidget()
        table.setHeaderLabels(["프레임", "태그", "가로 이동(px)", "세로 이동(px)", "결과"])
        def direction(value, positive, negative):
            return "—" if value is None else f"{positive if value > 0 else negative} {abs(value)}" if value else "0"

        for row in sorted([*frames, *skipped], key=lambda item: item["frame"]):
            frame = row["frame"]
            tags_here = ", ".join(tag["name"] for tag in meta["tags"]
                                  if tag["fromFrame"] <= frame <= tag["toFrame"])
            dx, dy = row.get("dx"), row.get("dy")
            note = ("잘림 위험" if row.get("clipped") else "이동 필요" if dx or dy else
                    "변경 없음" if dx is not None else "빈 프레임")
            item = QTreeWidgetItem(table, [str(frame), tags_here, direction(dx, "오른쪽", "왼쪽"),
                                          direction(dy, "아래", "위"), note])
            item.setToolTip(4, row.get("reason", note))
        for col in range(4):
            table.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        table.setCurrentItem(table.topLevelItem(0))
        layout.addWidget(table, 1)
        tags = selected_tags(state, meta) if state.scope == "tags" else meta["tags"]
        options = NoWheelCombo()
        options.addItem("태그 첫 프레임 보기", None)
        for tag in tags:
            options.addItem(tag["name"], tag["fromFrame"])
        navigation = QHBoxLayout()
        navigation.addWidget(options, 1)
        open_frame = QPushButton("선택 프레임을 미리보기에서 확인")
        open_frame.setEnabled(self.mode == 1 and self.current_path() == path and epoch == self.settings_epoch)
        navigation.addWidget(open_frame)
        open_frame.setProperty("role", "primary")
        open_frame.setToolTip("선택 프레임으로 이동합니다. 파일에는 쓰지 않습니다.")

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
        table.itemClicked.connect(lambda *_: options.setCurrentIndex(0))
        table.itemDoubleClicked.connect(lambda *_: highlight() if open_frame.isEnabled() else None)
        close = QPushButton("닫기")
        close.clicked.connect(dialog.reject)
        navigation.addWidget(close)
        close.setDefault(True)
        layout.addLayout(navigation)
        dialog.exec()

    def run_pivot_batch(self):
        if self.preview_focus is not None or self.busy or self.mode != 1 or not self.batch.isEnabled():
            return
        paths = self.checked_paths()
        if not paths:
            return
        scope = self.checked_scope(len(paths), len(self.checked_paths(hidden_only=True)))
        engine = AsepriteEngine(self.host)
        entries = [(path, self.metadata.get(path), deepcopy(self.ase_options.get(path))) for path in paths]
        fallback = deepcopy(self.ase_options.get(self.current_path())) or initial_ase_options({"layers": []})
        epoch = self.settings_epoch
        directory = self.ase_directory

        def choose(plans):
            ready = [p for p in plans if not p[3] and not p[4]]
            valid = [p for p in plans if not p[4]]
            dialog = QDialog(self)
            dialog.setWindowTitle("피봇 복사본 사전 점검")
            dialog.resize(760, 410)
            layout = QVBoxLayout(dialog)
            layout.addWidget(label(f"사전 점검 대상 · {scope}"))
            layout.addWidget(label(f"설정 완료 {len(ready)}개 · 기본값 필요 {len(valid) - len(ready)}개 "
                                   f"· 오류로 제외 {len(plans) - len(valid)}개", "section"))
            destination = ElidedLabel()
            destination.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            destination.setTextFormat(Qt.TextFormat.PlainText)
            destination.set_text(f"저장 위치 · {directory or '각 원본 파일 폴더'}")
            destination.setToolTip(directory or "각 원본 파일 폴더")
            layout.addWidget(destination)
            table = QTreeWidget()
            table.setHeaderLabels(["파일", "상태 / 제외 이유", "레이어 · 범위", "가로 / 세로 · 방향", "접미사"])
            table.setRootIsDecorated(False)
            header = table.header()
            header.setStretchLastSection(False)
            header.resizeSection(0, 160)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for column in (2, 3, 4):
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
            for path, args, opts, notes, error in plans:
                output_hint = "확인 필요"
                if opts:
                    try:
                        target = ase_save_target(path, opts["suffix"], output_dir=directory)
                        output_hint = str(planned_copy(target, forbidden=path)) if target.parent.is_dir() else "폴더 확인 필요"
                    except (OSError, ValueError):
                        output_hint = "이름 또는 경로 확인 필요"
                state_label = error or ("기본값 필요 · " + " · ".join(notes) if notes else "설정 완료")
                extent = ("전체" if args[1] == "all" else f"태그 {len(args[2])}개") if args else ""
                direction = ("가로+세로" if opts["fix_x"] and opts["fix_y"] else
                             "가로만" if opts["fix_x"] else "세로만") if opts else ""
                item = QTreeWidgetItem(table, [Path(path).name, state_label,
                    f"{len(args[0])}개 · {extent}" if args else "",
                    f"{opts['offset_x']} / {opts['offset_y']} · {direction}" if opts else "",
                    opts["suffix"] if opts else ""])
                item.setToolTip(0, path)
                item.setToolTip(1, state_label)
                item.setData(0, ROLE, output_hint)
                if error:
                    item.setForeground(1, QColor("#B86E35") if not self.dark_theme else QColor("#FFD29B"))
            layout.addWidget(table, 1)
            reason = QPlainTextEdit(readOnly=True)
            reason.setAccessibleName("선택 파일의 사전 점검 상세")
            reason.setMaximumHeight(reason.fontMetrics().lineSpacing() * 4 + 12)
            reason.setPlaceholderText("파일을 선택하면 기본값과 제외 사유를 모두 표시합니다.")
            layout.addWidget(reason)
            table.currentItemChanged.connect(lambda item, _: reason.setPlainText(
                f"{item.text(0)} · {item.toolTip(1)}\n"
                f"레이어·범위: {item.text(2)} · 이동·방향: {item.text(3)}\n"
                f"예정 저장: {item.data(0, ROLE)}" if item else ""))
            table.setCurrentItem(table.topLevelItem(0))
            safe = QRadioButton(f"설정 완료 파일만 ({len(ready)}개)")
            include = QRadioButton(f"기본값 필요 파일도 포함 ({len(valid)}개)")
            layout.addWidget(safe)
            layout.addWidget(include)
            safe.setEnabled(bool(ready))
            include.setEnabled(len(valid) > len(ready))
            safe.setChecked(bool(ready))
            buttons = QHBoxLayout()
            cancel = QPushButton("취소 · 저장 안 함")
            run = QPushButton()
            run.setProperty("role", "primary")
            buttons.addStretch()
            buttons.addWidget(cancel)
            buttons.addWidget(run)
            layout.addLayout(buttons)
            cancel.clicked.connect(dialog.reject)
            cancel.setDefault(True)
            run.setAutoDefault(False)

            def sync():
                count = len(valid) if include.isChecked() else len(ready) if safe.isChecked() else 0
                run.setText(f"확정 · {count}개 저장")
                run.setEnabled(count > 0)

            safe.toggled.connect(sync)
            include.toggled.connect(sync)
            sync()
            run.clicked.connect(dialog.accept)
            accepted = dialog.exec()
            items = (valid if include.isChecked() else ready) if accepted else []
            if items and include.isChecked() and not self.confirm(
                    "기본값 포함 확인", f"기본값이 필요한 파일 {len(valid) - len(ready)}개를 포함합니다. "
                    "일부는 모든 레이어 또는 모든 프레임을 처리합니다."):
                items = []
            denied = [plan for plan in plans if plan not in items]
            if not items:
                rejected = not valid
                event("qt.ase.batch", "excluded" if rejected else "cancelled")
                title = "모든 파일 제외" if rejected else "일괄 저장 취소"
                reasons = [f"{Path(path).name} · {error}" for path, _, _, _, error in plans if error]
                self.cancel_save_result(title, excluded=len(plans) if rejected else 0, details=reasons)
                return
            for path, _, _, notes, error in denied:
                self.history.append(f"{Path(path).name} · 제외 · {error or '; '.join(notes)}")

            def work():
                return [(path, engine.run_aseprite_pivot_apply_copy(path, *args, **opts,
                                        output_dir=directory, history=self.file_history))
                        for path, args, opts, _, _ in items]

            def complete(results):
                self.finish_ase_results(results, epoch, "일괄 피봇 복사본", excluded=len(denied))
                summary = self.status.text()
                retained = self.retained_for_action()
                rows = []
                for path, result in results:
                    rows.append(f"{Path(path).name} · " + (f"저장 · {result['output_path']}" if result.get("ok") else
                        "잘림 위험 · 저장 안 함" if result.get("clipped_blocked") else
                        result.get("error") or "실패"))
                    if result.get("ok") and result.get("output_path") and Path(result["output_path"]) not in retained:
                        rows[-1] += " · 파일 이력 한도로 실행 취소 불가"
                rows.extend(f"{Path(path).name} · 제외 · {error or ' · '.join(notes)}"
                            for path, _, _, notes, error in denied)
                self.last_batch = (summary, "\n".join(rows),
                                   [r["output_path"] for _, r in results if r.get("output_path")])
                self.batch_report.show()

            self.begin_result("일괄 피봇 복사본 저장 중…", f"확정 {len(items)}개")
            self.start_action(f"일괄 피봇 복사본 · 확정 {len(items)}개 처리 중…", work, complete)

        self.start_action("체크 파일 사전 점검 중…", lambda: plan_pivot(engine, entries, fallback), choose)

    def add_output(self, output):
        path = str(output)
        self.output_folders.add(str(Path(path).parent))
        self.output_paths.append(path)

    def show_batch_report(self):
        if not self.last_batch:
            return
        summary, report, paths = self.last_batch
        dialog = QDialog(self)
        dialog.setWindowTitle("피봇 복사본 일괄 결과")
        dialog.resize(700, 370)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(summary, "heading"))
        layout.addWidget(QPlainTextEdit(report, readOnly=True))
        row = QHBoxLayout()
        for title, callback, enabled in (
            ("결과 폴더 열기", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(paths[0]).parent))),
             bool(paths)),
            ("성공 경로 복사", lambda: QApplication.clipboard().setText("\n".join(paths)), bool(paths)),
            ("전체 로그 복사", lambda: QApplication.clipboard().setText(f"{summary}\n{report}"), True),
            ("닫기", dialog.accept, True),
        ):
            button = QPushButton(title, enabled=enabled)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        dialog.exec()

    def cancel_save_result(self, title="저장 취소", *, excluded=0, details=()):
        state = "warning" if excluded else ""
        message = "이번 작업에서 저장한 파일이 없습니다."
        guidance = (f"{excluded}개 제외 · {message} 대상 파일의 레이어와 적용 범위를 확인하세요."
                    if excluded else message)
        self.set_status(f"{title} · {message}", state)
        self.publish_result(title, "\n".join((guidance, *details)), state=state, reason=guidance)

    @staticmethod
    def ase_save_guidance(error):
        lines = [line.strip() for line in str(error or "").splitlines() if line.strip()]
        summary = lines[0] if lines else "저장 경로에서 결과 파일을 찾지 못했습니다."
        if len(summary) > 180:
            summary = summary[:177].rstrip() + "…"
        cause = str(error or "").casefold()
        if any(term in cause for term in ("permission denied", "access denied", "access is denied",
                                          "winerror 5]", "errno 13]", "액세스가 거부")):
            return "저장할 파일 또는 폴더에 접근할 수 없습니다.", "폴더의 쓰기 권한과 파일 사용 상태를 확인하세요."
        if any(term in cause for term in ("source changed", "원본 파일이 변경")):
            return "작업 중 원본 파일이 변경됐습니다.", "파일을 다시 불러온 뒤 작업을 재시도하세요."
        if any(term in cause for term in ("no such file", "cannot find", "winerror 3]", "errno 2]", "경로를 찾을 수")):
            return "원본 파일 또는 저장 폴더를 찾을 수 없습니다.", "원본 파일과 저장 폴더의 위치를 확인하세요."
        if "레이어" in summary or "태그" in summary:
            return summary, "보정할 레이어와 적용 범위를 다시 선택하세요."
        if "aseprite" in cause:
            return summary, "Aseprite에서 원본이 열리는지 확인하고 연결을 점검하세요."
        return summary, "원본 파일과 저장 위치를 확인한 뒤 필요하면 작업 상세를 확인하세요."

    def finish_ase_results(self, results, epoch, operation, *, show_saved=False, excluded=0, overwrite=False):
        success, clipped, failure, unrecorded = 0, 0, 0, 0
        retained = self.retained_for_action()
        files, failures, blocked_reasons, error_reasons = [], [], [], []
        for path, result in results:
            output = result.get("output_path")
            if result.get("ok") and output and Path(output).is_file():
                success += 1
                files.append((path, output))
                if output:
                    self.add_output(output)
                    if Path(output) not in retained:
                        unrecorded += 1
                        self.history.append(f"{Path(output).name} · 파일 이력 한도로 실행 취소 불가")
                self.history.append(f"{Path(path).name} · 저장 · {output}")
                if overwrite:
                    self.outputs.pop(path, None)
                    self.exact_preview.pop(path, None)
                    self.metadata.pop(path, None)
                    if result.get("backup_path"):
                        self.history.append(f"백업 · {result['backup_path']}")
                elif epoch == self.settings_epoch and path in self.ase_options and output:
                    if signature := result.get("output_signature"):
                        self.outputs[path] = (output, signature)
            elif result.get("clipped_blocked"):
                clipped += 1
                frames = result.get("clipped_frames") or []
                shown = ", ".join(str(frame) for frame in frames[:3])
                if len(frames) > 3:
                    shown += f" 외 {len(frames) - 3}개"
                where = f" · 프레임 {shown}" if shown else ""
                failures.append(f"{Path(path).name} · {result.get('error') or '잘림 위험으로 저장을 차단했습니다.'} "
                                f"· 프레임 {frames}")
                blocked_reasons.append(f"{Path(path).name} · 잘림 위험으로 저장 차단{where}\n보정값 또는 적용 범위를 확인하세요.")
                self.history.append(f"{Path(path).name} · 클리핑 차단 · {result.get('clipped_frames', [])}")
            else:
                failure += 1
                failures.append(f"{Path(path).name} · {result.get('error') or '저장 경로에서 결과를 찾지 못했습니다.'}")
                cause, action = self.ase_save_guidance(result.get("error"))
                error_reasons.append(f"{Path(path).name} · {cause}\n{action}")
                self.history.append(f"{Path(path).name} · {result.get('error', '실패')}")
        if not results and excluded:
            self.cancel_save_result("모든 파일 제외", excluded=excluded)
            return
        self.set_status(f"{operation} · 저장 {success}개 · 안전 차단 {clipped}개 · 실행 오류 {failure}개"
                        + (f" · 제외 {excluded}개" if excluded else "")
                        + (f" · 파일 이력 미기록 {unrecorded}개" if unrecorded else ""),
                        "warning" if clipped or failure or unrecorded else "success")
        title = ("일부 파일만 저장" if files and (failures or excluded) else
                 "저장하지 못했습니다" if failures else "저장 대상 없음" if not files else
                 "저장 완료" if overwrite else "복사본 저장 완료")
        protection = ("덮어쓰기 · 백업과 파일별 결과는 작업 기록에서 확인" if overwrite else "원본 유지")
        reason = "\n".join((*blocked_reasons[:1], *error_reasons[:1]))
        if not reason and unrecorded:
            reason = "파일 이력 미기록 · 작업 기록에서 사유를 확인하세요."
        self.publish_result(title, "\n".join((self.status.text(), protection, *failures)), files,
                            "warning" if failures or unrecorded else "success" if files else "", reason=reason)
        self.refresh_controls()
        if (self.mode == 1 and show_saved and self.current_path() in self.outputs
                and any(source == self.current_path() for source, _ in files)):
            self.result_button.setChecked(True)
        self.invalidate_preview()

    def start_action(self, message, work, complete):
        self.stop_playback()
        self.history_checkpoint = self.file_history.serial
        self.busy = True
        self.set_status(message)
        self.refresh_controls()

        def done(result, error):
            self.busy = False
            self.refresh_controls()
            if error:
                if self.pending_result:
                    path = self.result_context[1]
                    if self.result_context[0] == 1:
                        cause, action = self.ase_save_guidance(error)
                        reason = f"{Path(path).name} · {cause}\n{action}" if path else f"{cause}\n{action}"
                    else:
                        reason = ""
                    self.publish_result("저장하지 못했습니다", str(error), state="warning", reason=reason)
                self.set_status("작업 실패 · 작업 기록을 확인하세요.", "error")
                self.history.append(str(error))
                event("qt.action", "failed", code=type(error).__name__)
            else:
                complete(result)

        self.queue.submit("action", work, done)

    def begin_result(self, title, detail):
        self.publish_result(title, detail)
        self.pending_result = True
        self.result_context = (self.mode, self.current_path(), self.settings_epoch)

    def publish_result(self, title, detail, files=(), state="", *, reason=""):
        self.result_reason = reason
        context = self.result_context if self.pending_result else (self.mode, self.current_path(), self.settings_epoch)
        self.pending_result = False
        self.operation_result = (title, detail, tuple(files), state, context)
        self.refresh_operation_result()

    def refresh_operation_result(self):
        if not hasattr(self, "latest_details"):
            return
        record = self.operation_result
        wide = self.width() >= 900 and self.height() >= 750
        self.latest_details.setVisible(bool(record) and not wide)
        self.result_panel.setVisible(bool(record) and wide)
        self.result_section.setVisible(bool(record and self.result_reason and not wide
                                            and self.preview_focus is None))
        if not record:
            return
        title, detail, files, state, context = record
        current = context == (self.mode, self.current_path(), self.settings_epoch)
        self.result_headline.setText(title if current else f"이전 작업 · {title}")
        self.result_headline.setProperty("state", state)
        self.result_headline.style().unpolish(self.result_headline)
        self.result_headline.style().polish(self.result_headline)
        path_text = files[0][1] if len(files) == 1 else ""
        self.result_path.set_text(Path(path_text).name if path_text else
                                  f"{len(files)}개 저장 · 개별 파일명과 경로는 상세" if files else "")
        self.result_path.setToolTip(path_text)
        self.result_path.setVisible(bool(files))
        lines = detail.splitlines()
        headline = title if current else f"이전 작업 · {title}"
        guidance = self.result_reason or (" · ".join(lines[:2]) if lines else "")
        self.result_detail.setText(guidance)
        self.result_detail.setToolTip(detail)
        self.result_section.setText(f"{headline} · {guidance}")
        self.result_section.setToolTip(detail)
        self.result_section.setProperty("state", state)
        self.result_section.style().unpolish(self.result_section)
        self.result_section.style().polish(self.result_section)
        self.latest_details.setToolTip(f"{headline} · 이번 작업의 저장 경로와 파일별 결과를 확인합니다.")
        self.latest_folder.setEnabled(bool(files))
        result = self.outputs.get(self.current_path())
        self.latest_view.setEnabled(bool(result and any(output == result[0] for _, output in files)))

    def open_latest_output(self):
        files = self.operation_result[2] if self.operation_result else ()
        folders = sorted({str(Path(output).parent) for _, output in files})
        if folders:
            folder, ok = (folders[0], True) if len(folders) == 1 else QInputDialog.getItem(
                self, "이번 작업 저장 폴더", "열 폴더", folders, editable=False)
            if ok:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def view_latest_output(self):
        if self.latest_view.isEnabled():
            self.result_button.setChecked(True)

    def show_operation_result(self):
        if not self.operation_result:
            return
        title, detail, files, _, _ = self.operation_result
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(590, 300)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QPlainTextEdit("\n".join((detail, *(out for _, out in files))), readOnly=True))
        buttons = QHBoxLayout()
        folder = QPushButton("이번 저장 폴더 열기", enabled=bool(files))
        folder.clicked.connect(self.open_latest_output)
        view = QPushButton("저장된 결과 보기", enabled=self.latest_view.isEnabled())
        view.clicked.connect(lambda: (self.view_latest_output(), dialog.accept()))
        close = QPushButton("닫기")
        close.clicked.connect(dialog.accept)
        copy = QPushButton("저장 경로 복사", enabled=bool(files))
        copy.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(out for _, out in files)))
        for button in (folder, copy, view, close):
            buttons.addWidget(button)
        close.setDefault(True)
        layout.addLayout(buttons)
        dialog.exec()

    def add_tooltips(self):
        tips = (
            (self.file_search, "이름으로 작업 파일 목록만 좁힙니다. 숨긴 체크 파일도 일괄 실행에 포함됩니다."),
            (self.add_button, "작업 목록에 원본을 등록합니다. 파일은 복사하거나 변경하지 않습니다."),
            (self.remove_button, "현재 행을 목록에서 제거합니다. 디스크의 원본은 삭제하지 않습니다."),
            (self.lists[0], "선택한 행은 설정 편집, 체크한 행은 저장 대상입니다."),
            (self.lists[1], "현재 행은 분석·단일 피봇, 체크한 행은 일괄 작업 대상입니다."),
            (self.layers, "보기 체크는 화면에만, 보정 체크는 실제 처리에 적용합니다."),
            (self.tags, "행을 선택하면 첫 프레임으로 이동합니다. 체크는 태그 적용 범위에만 사용합니다."),
            (self.ranges, "실제 실행에 적용할 프레임 범위를 정합니다. 미리보기 재생과는 별개입니다."),
            (self.ase_x, "픽셀 단위입니다. 위치 이동은 양수가 오른쪽이며, 피봇에서는 기준점의 가로 오프셋입니다."),
            (self.ase_y, "픽셀 단위입니다. 양수는 피봇 오프셋에서는 위, 위치 이동에서는 아래입니다."),
            (self.axis, "선택한 방향만 목표 피봇에 맞춥니다. 꺼진 방향의 위치는 바꾸지 않습니다."),
            (self.ase_suffix, "복사본 이름 끝에 붙습니다. {dx}, {dy}는 현재 입력값으로 바뀝니다."),
            (self.ase_save, "위치 이동을 복사본으로 저장하거나 백업 후에만 원본을 덮어씁니다."),
            (self.png_save, "체크 PNG를 원본 폴더 또는 지정 폴더에 저장하거나 백업 후 덮어씁니다."),
            (self.png_x, "픽셀 단위입니다. 양수는 오른쪽으로 보정합니다."),
            (self.png_y, "픽셀 단위입니다. 양수는 위쪽으로 보정합니다."),
            (self.png_center, "보이는 픽셀의 가로 중심을 기준으로 맞춥니다."),
            (self.png_trim, "좌우의 불필요한 투명 여백을 줄입니다."),
            (self.png_flip_h, "보정에 사용할 PNG를 좌우로 뒤집습니다."),
            (self.png_flip_v, "보정에 사용할 PNG를 상하로 뒤집습니다."),
            (self.png_rotate, "선택한 각도로 이미지를 회전시킵니다."),
            (self.png_order, "뒤집기와 회전을 피봇 보정 전 또는 후에 적용할지 정합니다."),
            (self.output_button, "PNG 복사본을 모을 폴더를 선택합니다. 취소하면 기존 경로를 유지합니다."),
            (self.ase_output, "복사본을 모을 폴더를 지정합니다. 폴더 선택을 취소하면 기존 경로를 유지합니다."),
            (self.ase_original, "복사본을 각 원본 파일과 같은 폴더에 저장합니다."),
            (self.host_button, "실행 파일 경로를 선택하고 CLI 연결을 확인합니다. PNG는 연결 없이 사용할 수 있습니다."),
            (self.file_history_button, "현재 세션에서 실제 저장 파일 한 개를 되돌리거나 다시 실행합니다. 편집 이력과 별개입니다."),
        )
        for widget, tip in tips:
            widget.setToolTip(tip)
            widget.setAccessibleDescription(tip)
        for button in self.zoom_buttons.buttons():
            i = self.zoom_buttons.id(button)
            button.setToolTip("두 전체 캔버스를 같은 배율로 맞춥니다." if i == 0 else
                              f"원본 픽셀 기준 {i}×로 두 화면을 확대합니다. 드래그로 이동할 수 있습니다.")

    def set_status(self, text, state=""):
        self.status.setText(text)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def confirm(self, title, message):
        dialog = QMessageBox(QMessageBox.Icon.Warning, title, message, parent=self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        yes = dialog.addButton("계속", QMessageBox.ButtonRole.AcceptRole)
        no = dialog.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(no)
        dialog.exec()
        return dialog.clickedButton() == yes

    def show_help(self, onboarding=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"도움말 - {PRODUCT_NAME}")
        dialog.resize(690, 510)
        layout = QVBoxLayout(dialog)
        pages = QTabWidget()
        layout.addWidget(pages, 1)
        for title, body in (
            ("시작하기", "① 작업 파일 추가\n② 보기와 보정 대상 확인 → 예상 미리보기 확인\n"
             "③ 저장 위치와 대상 확인 → 저장"),
            ("피봇 · 위치 이동", "피봇 보정은 픽셀의 가로 중앙과 세로 하단을 기준점에 맞춥니다. "
             "이미지 위치 이동은 입력한 거리만큼 옮깁니다. 양수 세로값은 피봇 오프셋에서 위, 위치 이동에서 아래입니다."),
            ("레이어 · 프레임", "보기 체크는 미리보기 합성에만, 보정 체크는 실제 처리에 적용됩니다. "
             "태그 행은 첫 프레임을 보여줍니다. 재생 범위는 전체 또는 선택 행이며, 보정에 쓰는 태그 체크와 별개입니다. "
             "막대를 움직여도 체크는 그대로입니다. 미리보기 집중에서 Esc를 누르면 작업 공간을 복원합니다."),
            ("저장 · 이력", "빠른 보정 예상은 보기 레이어로 계산합니다. 정밀 분석 기반 예상은 확인한 이동량을 보기 레이어에 적용합니다. "
             "실제 저장은 보정 레이어를 사용하며, ‘저장된 결과’는 저장 파일을 다시 읽었을 때만 표시합니다. "
             "분석은 파일을 저장하지 않습니다. 파일 이력과 옵션의 편집 이력은 별개입니다."),
            ("단축키 · 진단", "Ctrl+O 파일 추가 · Ctrl+1/2 작업 모드 · Ctrl+Enter 실행\n"
             "Ctrl+휠 확대/축소 · 드래그 이동\n\nAseprite가 연결되지 않으면 설정에서 경로와 연결 테스트를 확인하세요. "
             "오류의 상세 정보와 저장 경로는 작업 기록에서 확인할 수 있습니다."),
        ):
            page = QWidget()
            content = QVBoxLayout(page)
            self.add_help_example(content, pages.count())
            words = label(body)
            words.setWordWrap(True)
            content.addWidget(words)
            content.addStretch()
            pages.addTab(page, title)
        if onboarding:
            never = QCheckBox("시작 안내 다시 보지 않기", checked=True)
            layout.addWidget(never)
        done = QPushButton("닫기")
        done.clicked.connect(dialog.accept)
        layout.addWidget(done, alignment=Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        if onboarding and never.isChecked():
            self.save_preferences(onboarding_seen=True)

    @staticmethod
    def add_help_example(layout, index):
        if index == 2:
            row = QHBoxLayout()
            layers, tags = QTreeWidget(), QTreeWidget()
            for tree, headers in ((layers, ["레이어", "보기", "보정"]), (tags, ["태그", "프레임"])):
                tree.setRootIsDecorated(False)
                tree.setHeaderLabels(headers)
                tree.setUniformRowHeights(True)
                tree.setMaximumHeight(145)
                row.addWidget(tree, 1)
            for name, edit in (("Character", True), ("Guides", False)):
                item = QTreeWidgetItem(layers, [name])
                item.setCheckState(1, CHECKED)
                item.setCheckState(2, CHECKED if edit else Qt.CheckState.Unchecked)
            for name, span, start in (("Idle", "1–6", 1), ("Run", "7–12", 7)):
                item = QTreeWidgetItem(tags, [name, span])
                item.setData(0, ROLE, start)
                item.setCheckState(0, CHECKED if start == 1 else Qt.CheckState.Unchecked)
            for column in (1, 2):
                layers.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
            layout.addLayout(row)
            frame_row = QHBoxLayout()
            caption = label("미리볼 프레임 1 / 12", "muted")
            slider = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=12)
            slider.setAccessibleName("예시 프레임 탐색")
            slider.valueChanged.connect(lambda frame: caption.setText(f"미리볼 프레임 {frame} / 12"))
            tags.itemClicked.connect(lambda item, _: slider.setValue(item.data(0, ROLE)))
            frame_row.addWidget(caption)
            frame_row.addWidget(slider, 1)
            layout.addLayout(frame_row)
            return
        if index not in (0, 1, 3):
            return
        source = Image.new("RGBA", (48, 40))
        draw = ImageDraw.Draw(source)
        draw.rectangle((6, 7, 17, 16), fill="#8ED4B4")
        draw.rectangle((9, 4, 14, 7), fill="#8ED4B4")
        draw.rectangle((13, 9, 14, 10), fill="#253B36")
        pivot = shifted(source, 12, 3)
        if index == 3:
            overlay = pivot.copy()
            ImageDraw.Draw(overlay).line((6, 31, 41, 31), fill="#FFD29B", width=1)
            examples = (("보정 예상 · 보기 레이어", overlay), ("저장된 결과 · 파일에서 읽음", pivot))
        else:
            guide = pivot.copy()
            guide.alpha_composite(Image.blend(Image.new("RGBA", source.size), source, 0.27))
            arrow = ImageDraw.Draw(guide)
            arrow.line((13, 12, 24, 15), fill="#FFD29B", width=1)
            arrow.line((24, 15, 21, 12), fill="#FFD29B", width=1)
            arrow.line((24, 15, 20, 16), fill="#FFD29B", width=1)
            examples = (("원본", source), ("피봇 기준에 맞춤", guide))
            if index == 1:
                examples += (("오른쪽 5 px 이동", shifted(source, 5, 0)),)
        row = QHBoxLayout()
        for title, img in examples:
            column = QVBoxLayout()
            column.addWidget(label(title, "section"))
            canvas = PixelCanvas(dark=self.dark_theme)
            canvas.setFixedHeight(156)
            canvas.fit = False
            canvas.manual_scale = 3
            canvas.set_image(qimage(img))
            column.addWidget(canvas, 1)
            row.addLayout(column, 1)
        layout.addLayout(row)
        if index == 3:
            compare = QHBoxLayout()
            for title, message in (
                ("편집 실행 취소", "Ctrl+Z · 옵션만 되돌림\n저장 파일은 그대로"),
                ("파일 이력", "하단 파일 이력 · 실제 파일 1개씩\n검증한 복사본 또는 덮어쓰기만"),
            ):
                box, line = panel()
                line.addWidget(label(title, "section"))
                line.addWidget(label(message, "muted"))
                compare.addWidget(box, 1)
            layout.addLayout(compare)

    def show_file_history(self):
        if self.preview_focus is not None:
            return
        dialog = QDialog(QApplication.activeModalWidget() or self)
        dialog.setWindowTitle("파일 작업 이력")
        dialog.resize(600, 280)
        layout = QVBoxLayout(dialog)
        history = self.file_history
        usage = history.retained_bytes / (1024 * 1024)
        count = len(history.undo) + len(history.redo)
        layout.addWidget(label(f"현재 세션 · {count}/{history.MAX_ENTRIES}개 · "
                               f"{usage:.1f}/{history.LIMIT / (1024 * 1024):.0f} MiB", "heading"))
        notes = label("파일 작업은 저장 파일 한 개씩 적용됩니다. Ctrl+Z의 편집 이력과 별개이며, "
                      "세션을 닫으면 기록이 사라집니다. 한도 초과와 원본 이름이 바뀌는 PNG 덮어쓰기는 기록 대상에서 제외됩니다.", "muted")
        notes.setWordWrap(True)
        layout.addWidget(notes)
        for redo, title, stack in ((False, "파일 작업 실행 취소", history.undo),
                                    (True, "파일 작업 다시 실행", history.redo)):
            row = QHBoxLayout()
            button = QPushButton(title, enabled=bool(stack) and not self.busy)
            path = ElidedLabel()
            path.setTextFormat(Qt.TextFormat.PlainText)
            path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            if stack:
                item = stack[-1]
                path.set_text(f"{item.path.name} · {'덮어쓰기' if item.backup else '복사본'}")
                path.setToolTip(str(item.path))
                button.setToolTip("처리 전에 파일과 백업의 변경 여부를 확인합니다." if not self.busy else
                                  "실행 중인 작업이 끝난 뒤 사용할 수 있습니다.")
            else:
                path.set_text("기록된 파일 없음")
                button.setToolTip("이 방향으로 처리할 파일 작업 기록이 없습니다.")
            copy_path = QPushButton("경로 복사", enabled=bool(stack))
            if stack:
                copy_path.clicked.connect(lambda _=False, path=stack[-1].path: QApplication.clipboard().setText(str(path)))
            button.clicked.connect(lambda _checked=False, redo=redo: dialog.done(2 if redo else 1))
            row.addWidget(path, 1)
            row.addWidget(copy_path)
            row.addWidget(button)
            layout.addLayout(row)
        layout.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(dialog.reject)
        close.setDefault(True)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        choice = dialog.exec()
        if choice:
            self.change_saved_file(redo=choice == 2)

    def change_opacity(self, value):
        self.opacity_caption.setText(f"{value}%")
        self.setWindowOpacity(value / 100)
        if not self.opacity.isSliderDown():
            self.opacity_timer.start()

    def save_opacity(self):
        self.opacity_timer.stop()
        if self.opacity.value() != self.preferences.get("opacity", 100):
            self.save_preferences(opacity=self.opacity.value())

    def save_preferences(self, **values):
        updated = {**self.preferences, **values}
        settings, _ = self.settings_store.read()
        settings["qt_workspace"] = updated
        try:
            self.settings_store.save(settings)
        except (OSError, ValueError):
            self.set_status("현재 세션에만 적용 · 설정을 저장하지 못했습니다.", "warning")
        else:
            self.preferences.update(updated)

    def show_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"작업 공간 설정 - {PRODUCT_NAME}")
        outer = QVBoxLayout(dialog)
        tabs = QTabWidget()
        outer.addWidget(tabs, 1)
        forms = []
        for title in ("Aseprite 연결", "작업 환경", "저장 기본값", "진단 / 정보"):
            page = QWidget()
            form = QFormLayout(page)
            form.setContentsMargins(14, 12, 14, 12)
            form.setVerticalSpacing(8)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            forms.append(form)
            tabs.addTab(page, title)
        connection, layout, storage, diagnostics = forms
        layout.addRow(label("작업 환경", "heading"))
        layout.addRow(label("화면 표시와 창 동작을 설정합니다.", "muted"))
        theme_row = QHBoxLayout()
        theme_group = QButtonGroup(dialog)
        for dark, name in ((True, "다크"), (False, "라이트")):
            button = QPushButton(name, checkable=True, checked=self.dark_theme == dark)
            theme_group.addButton(button, int(dark))
            theme_row.addWidget(button)
        theme_group.idClicked.connect(lambda choice: self.set_theme(bool(choice)))
        top = QPushButton(checkable=True, checked=bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

        def show_top_state(checked):
            top.setText("켜짐" if checked else "꺼짐")
            top.setAccessibleName(f"항상 위 · {top.text()}")

        top.toggled.connect(show_top_state)
        show_top_state(top.isChecked())
        for heading, detail, control in (
            ("화면 테마", "작업 화면의 색상을 바로 변경합니다.", theme_row),
            ("항상 위", "다른 프로그램 위에 이 창을 유지합니다.", top),
        ):
            layout.addRow(label(heading, "optionSection"))
            layout.addRow(label(detail, "muted"), control)
        layout.addRow(label("창 불투명도는 메인 화면 하단에서 조절합니다.", "muted"))
        card = HostCard(self)
        connection.addRow(card)
        dialog.finished.connect(card.cancel)
        png_folder = QPushButton("PNG 지정 폴더 선택")
        png_folder.clicked.connect(self.choose_output_folder)
        ase_folder = QPushButton("Aseprite 지정 폴더 선택")
        ase_folder.clicked.connect(self.choose_ase_output_folder)
        original = QPushButton("Aseprite는 각 원본 폴더 사용")
        original.clicked.connect(self.clear_ase_output_folder)
        storage.addRow(png_folder)
        storage.addRow(ase_folder)
        storage.addRow(original)
        collect = QCheckBox("다음 실행 시 PNG를 지정 폴더에 저장", checked=self.png_save.currentIndex() == 1)
        storage.addRow(collect)
        diagnostics.addRow(label(f"{PRODUCT_NAME} {VERSION} · Qt 개발 작업 공간"))
        logs = QPushButton("진단 / 작업 기록 열기")
        logs.clicked.connect(self.show_history)
        diagnostics.addRow(logs)
        done = QPushButton("저장하고 닫기")
        done.clicked.connect(dialog.accept)
        done.setProperty("role", "primary")
        outer.addWidget(done, alignment=Qt.AlignmentFlag.AlignRight)
        dialog.setMinimumWidth(525)

        def fit_settings(index):
            content_height = tabs.widget(index).sizeHint().height()
            tabs.setFixedHeight(content_height + tabs.tabBar().sizeHint().height() + 8)
            outer.invalidate()
            outer.activate()
            dialog.resize(dialog.width(), outer.sizeHint().height())

        tabs.currentChanged.connect(fit_settings)
        dialog.resize(525, dialog.sizeHint().height())
        fit_settings(tabs.currentIndex())
        dialog.exec()
        self.save_preferences(dark=self.dark_theme, top=top.isChecked(), opacity=self.opacity.value(),
                              png_directory=self.png_directory, png_collect=collect.isChecked(),
                              ase_directory=self.ase_directory)
        if bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) != top.isChecked():
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, top.isChecked())
            self.show()

    def set_theme(self, enabled):
        self.dark_theme = enabled
        apply_theme(QApplication.instance(), dark=enabled)
        for canvas in self.findChildren(PixelCanvas):
            canvas.set_theme(enabled)
        for window in (self, *self.findChildren(QDialog)):
            if window.isVisible():
                self.apply_native_theme(window)
        for button in self.findChildren(QToolButton):
            if button.property("glyph"):
                self.style_tool(button)
        self.set_status(self.status.text(), self.status.property("state") or "")

    def show_history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"진단 / 작업 기록 - {PRODUCT_NAME}")
        dialog.resize(680, 420)
        layout = QVBoxLayout(dialog)
        directory = user_data_dir() / "logs"
        recent = read_recent_events(directory)
        history = "\n".join(self.history)
        report = "\n\n".join(part for part in (history, recent) if part) or "표시할 작업 기록이 없습니다."
        details = QPlainTextEdit(report, readOnly=True)
        layout.addWidget(details)
        row = QHBoxLayout()
        file_history = QPushButton("파일 이력")
        file_history.clicked.connect(self.show_file_history)
        row.addWidget(file_history)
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
        self.stop_playback()
        self.save_opacity()
        self.preview_timer.stop()
        self.poll_timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.queue.close()
        event_.accept()


def configure_application_identity(app):
    # Keep the existing Qt application identifier separate from the display name.
    app.setApplicationName("Pivot Fixer")
    app.setApplicationDisplayName(PRODUCT_NAME)
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(product_icon())


def main():
    app = QApplication(sys.argv)
    configure_application_identity(app)
    apply_theme(app)
    configure_logging()
    event("qt.start", "ok")
    window = PivotWorkspace()
    window.show()
    if window.should_offer_host():
        QTimer.singleShot(0, window, window.choose_host)
    code = app.exec()
    event("qt.exit", "ok", exit_code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
