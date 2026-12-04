"""Qt workflow checks and reproducible captures using synthetic input only."""
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from importlib.util import find_spec

if find_spec("PySide6") is None:
    raise unittest.SkipTest("Qt prototype requirements are optional")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from pivot_aseprite import AsepriteEngine
from pivot_qt import PivotWorkspace, apply_theme, process_image


def make_sprite(path, variant=0):
    image = Image.new("RGBA", (32 + variant, 28))
    draw = ImageDraw.Draw(image)
    draw.rectangle((5, 20, 22, 22), fill="#556378")
    draw.rectangle((7, 10, 22, 19), fill="#27465F")
    draw.rectangle((8, 7, 21, 16), fill="#446D8C")
    draw.rectangle((10, 5, 19, 7), fill="#86B4B6")
    draw.rectangle((10, 9, 20, 14), fill="#A2D9C5")
    draw.rectangle((13, 10, 14, 12), fill="#172A3C")
    draw.rectangle((17, 10, 18, 12), fill="#172A3C")
    draw.rectangle((7, 17, 10, 19), fill="#FFD191")
    draw.rectangle((18, 17, 21, 19), fill="#FFD191")
    image.save(path)


class QtWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-qt-test-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.window = PivotWorkspace(host=os.environ.get("PIVOT_TEST_ASEPRITE", ""))
        self.addCleanup(self.close_window)
        self.window.show()
        self.app.processEvents()

    def close_window(self):
        self.wait(lambda: self.window.queue.active is None and not self.window.busy
                  and not self.window.preview_timer.isActive())
        self.window.close()
        self.app.processEvents()

    def wait(self, condition):
        deadline = monotonic() + 20
        while not condition():
            self.assertLess(monotonic(), deadline, self.window.preview_text.text())
            QTest.qWait(20)

    def drop(self, paths):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        point = QPoint(25, 70)
        enter = QDragEnterEvent(point, Qt.DropAction.CopyAction, mime,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(self.window, enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(point), Qt.DropAction.CopyAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(self.window, drop)
        self.assertTrue(drop.isAccepted())

    def capture(self, filename):
        folder = os.environ.get("PIVOT_CAPTURE_DIR")
        if folder:
            path = Path(folder) / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            self.app.processEvents()
            grabbed = self.window.grab()
            self.assertFalse(grabbed.isNull())
            self.assertTrue(grabbed.save(str(path)))
            print(f"{filename}: {grabbed.width()} × {grabbed.height()} px, DPR {grabbed.devicePixelRatio()}")

    def test_png_drop_keyboard_pixels_save(self):
        first, second = [self.directory / name for name in ("Scout - Idle.png", "Scout - Step.png")]
        make_sprite(first)
        make_sprite(second, 1)
        source_hash = sha256(first.read_bytes()).digest()
        self.drop([first, second, first])
        self.assertEqual(self.window.lists[0].count(), 2)
        self.window.lists[0].setFocus()
        QTest.keyClick(self.window.lists[0], Qt.Key.Key_Down)
        self.assertEqual(self.window.current_path(), str(second.resolve()))
        QTest.keyClick(self.window.lists[0], Qt.Key.Key_Space)
        self.assertIn("체크 1개", self.window.file_count.text())
        QTest.keyClick(self.window.lists[0], Qt.Key.Key_Up)
        self.window.png_trim.setChecked(True)
        self.window.png_y.setValue(2)
        self.wait(lambda: self.window.canvases[1].image is not None)
        with Image.open(first) as original, process_image(original, self.window.png_options()) as expected:
            after = self.window.canvases[1].image
            self.assertEqual((after.width(), after.height()), expected.size)
            self.assertEqual(bytes(after.constBits()), expected.tobytes())
        first_canvas, second_canvas = self.window.canvases
        self.assertEqual(first_canvas.image_rect().width() / first_canvas.image.width(),
                         second_canvas.image_rect().width() / second_canvas.image.width())
        QTest.keyClick(self.window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.wait(lambda: "PNG 저장 1개" in self.window.status.text())
        self.assertTrue(first.with_name("Scout - Idle_pivotfix.png").is_file())
        self.assertFalse(second.with_name("Scout - Step_pivotfix.png").exists())
        self.assertEqual(sha256(first.read_bytes()).digest(), source_hash)
        self.capture("png-workspace.png")

        report = []

        def read_dialog():
            dialog = self.app.activeModalWidget()
            if dialog:
                report.append(dialog.findChild(QPlainTextEdit).toPlainText())
                dialog.accept()

        QTimer.singleShot(100, read_dialog)
        self.window.show_history()
        self.assertIn("Scout - Idle.png · saved", report[0])

    def test_latest_preview_and_responsive_split(self):
        names = ("First.png", "Second.png", "Latest.png")
        paths = [self.directory / name for name in names]
        for index, path in enumerate(paths):
            make_sprite(path, index)
        started, release = Event(), Event()

        def delayed(image, options):
            if image.width == 32:
                started.set()
                release.wait(5)
            return process_image(image, options)

        try:
            with patch("pivot_qt.process_image", side_effect=delayed):
                self.drop(paths)
                self.wait(started.is_set)
                self.window.lists[0].setCurrentRow(1)
                self.wait(lambda: self.window.queue.preview is not None)
                self.window.lists[0].setCurrentRow(2)
                self.assertIsNone(self.window.canvases[0].image)
                self.wait(lambda: self.window.queue.preview is not None)
                self.window.resize(720, 610)
                self.app.processEvents()
                self.assertEqual(self.window.work.orientation(), Qt.Orientation.Vertical)
                self.assertEqual(self.window.width(), 720)
                self.assertTrue(self.window.action.isVisible())
                release.set()
                self.wait(lambda: self.window.canvases[0].image is not None)
                self.assertEqual(self.window.canvases[0].image.width(), 34)
        finally:
            release.set()

    @unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "real Aseprite not requested")
    def test_ase_inspect_analyze_save_and_preview(self):
        engine = AsepriteEngine(os.environ["PIVOT_TEST_ASEPRITE"])
        sprite = self.directory / "Scout - Animation.aseprite"
        art = self.directory / "art.png"
        make_sprite(art)
        script = self.directory / "fixture.lua"
        script.write_text("""
local sprite = Sprite(48, 48)
local layer = sprite.layers[1]
layer.name = "Character"
local image = Image{ fromFile = app.params["img"] }
sprite:newCel(layer, 1, image, Point(3, 1))
sprite:newEmptyFrame()
sprite:newCel(layer, 2, image, Point(4, 2))
local tag = sprite:newTag(1, 2)
tag.name = "Idle"
local overlay = sprite:newLayer()
overlay.name = "Guides"
sprite:saveAs(app.params["out"])
""", encoding="utf-8")
        ok, message = engine.run_aseprite_cli(["--script-param", f"img={art}", "--script-param",
                                               f"out={sprite}", "--script", script])
        self.assertTrue(ok, message)
        source_hash = sha256(sprite.read_bytes()).digest()
        self.drop([art, sprite])
        QTest.keyClick(self.window, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
        self.wait(lambda: self.window.mode == 1 and self.window.canvases[0].image is not None)
        self.assertEqual(self.window.frame.maximum(), 2)
        self.assertEqual(self.window.ranges.itemText(2), "Idle")
        self.window.layers.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.window.ranges.setCurrentIndex(2)
        self.window.axis.setCurrentIndex(0)
        self.assertEqual(self.window.checked_layers(), ["Character"])
        QTest.mouseClick(self.window.analysis_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: "분석 완료" in self.window.status.text())
        self.assertIn("2프레임", self.window.status.text())
        QTest.mouseClick(self.window.action, Qt.MouseButton.LeftButton)
        self.wait(lambda: "복사본 저장" in self.window.status.text()
                  and self.window.canvases[1].image is not None)
        destination = Path(self.window.outputs[str(sprite.resolve())])
        self.assertTrue(destination.is_file())
        self.assertEqual(engine.inspect_aseprite_file(destination)["frames"], 2)
        self.assertEqual(sha256(sprite.read_bytes()).digest(), source_hash)
        self.window.resize(760, 675)
        self.app.processEvents()
        self.assertEqual(self.window.work.orientation(), Qt.Orientation.Vertical)
        self.capture("aseprite-workspace-narrow.png")
        self.window.set_zoom(1)
        canvas = self.window.canvases[0]
        self.assertAlmostEqual(canvas.image_rect().width() * canvas.devicePixelRatioF(),
                               canvas.image.width(), delta=1)
