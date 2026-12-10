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

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QHelpEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QMessageBox, QPlainTextEdit, QScrollArea,
                               QLabel, QPushButton, QRadioButton, QSlider, QStyle, QStyleOptionComboBox,
                               QStyleOptionSpinBox, QTabWidget, QToolTip, QTreeWidget)

from pivot_aseprite import AsepriteEngine
from pivot_identity import PRODUCT_NAME
from pivot_qt import PixelCanvas, PivotWorkspace, apply_theme, process_image, qimage
from pivot_settings import SettingsStore
from pivot_qt_host import HostCard
from pivot_playback import read_frame_pairs, stamp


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
        capture = os.environ.get("PIVOT_UX04_CAPTURE")
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-qt-test-", dir=Path("build").resolve() if capture else None)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        store = patch("pivot_qt.default_store", return_value=SettingsStore(self.directory / "settings.json"))
        store.start()
        self.addCleanup(store.stop)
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

    def review_dialog(self, title, review):
        timer = QTimer(self.window, interval=25)
        errors = []
        finished = []
        deadline = monotonic() + 15

        def visit():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QDialog) and dialog.windowTitle() == title:
                timer.stop()
                try:
                    review(dialog)
                except Exception as exc:
                    errors.append(exc)
                finally:
                    finished.append(True)
                    dialog.reject()
            elif monotonic() > deadline:
                timer.stop()
                errors.append(AssertionError(f"Dialog not shown: {title}"))
                finished.append(True)
        timer.timeout.connect(visit)
        timer.start()

        def check():
            self.wait(lambda: bool(finished))
            if errors:
                raise errors[0]
        return check

    def capture_dialog(self, dialog, name):
        folder = os.environ.get("PIVOT_UX02_FOLLOWUP_CAPTURE")
        if folder:
            self.app.processEvents()
            self.assertTrue(dialog.grab().save(str(Path(folder) / name)))

    def test_help_button_opens_all_tabs_in_both_themes(self):
        help_button = next(button for button in self.window.findChildren(QPushButton)
                           if button.text() == "도움말")
        for dark, background, tiles, edge, guide, muted in (
            (True, "#191c2a", ("#272c3b", "#303548"), "#393e51", "#7cbce8", "#b7b9cb"),
            (False, "#f0f1f5", ("#d4d7e0", "#e9eaf0"), "#c5c9d4", "#397baa", "#515b72"),
        ):
            with self.subTest(dark=dark):
                self.window.set_theme(dark)

                def review(dialog):
                    tabs = dialog.findChild(QTabWidget)
                    self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                                     ["시작하기", "피봇 · 위치 이동", "레이어 · 프레임",
                                      "저장 · 이력", "단축키 · 진단"])
                    for index, count in enumerate((2, 3, 0, 2, 0)):
                        tabs.setCurrentIndex(index)
                        self.app.processEvents()
                        page = tabs.currentWidget()
                        self.assertTrue(page.isVisible())
                        self.assertTrue(any(widget.isVisible() and widget.text()
                                            for widget in page.findChildren(QLabel)))
                        canvases = page.findChildren(PixelCanvas)
                        self.assertEqual(len(canvases), count)
                        for canvas in canvases:
                            self.assertTrue(canvas.isVisible())
                            rendered = canvas.grab().toImage()
                            self.assertEqual(rendered.pixelColor(4, 4).name(), background)
                            self.assertEqual((canvas.tile.pixelColor(0, 0).name(),
                                              canvas.tile.pixelColor(8, 0).name()), tiles)
                            self.assertEqual((canvas.edge.name(), canvas.guide.name(),
                                              canvas.muted.name()), (edge, guide, muted))

                check = self.review_dialog(f"도움말 - {PRODUCT_NAME}", review)
                QTest.mouseClick(help_button, Qt.MouseButton.LeftButton)
                check()

    def test_followup_help_and_settings_dialogs(self):
        def help_review(dialog):
            tabs = dialog.findChild(QTabWidget)
            self.assertEqual(tabs.count(), 5)
            tabs.setCurrentIndex(1)
            self.assertEqual(len(tabs.currentWidget().findChildren(PixelCanvas)), 3)
            self.capture_dialog(dialog, "help-pivot-move.png")
            tabs.setCurrentIndex(2)
            page = tabs.currentWidget()
            _, tags = page.findChildren(QTreeWidget)
            item = tags.topLevelItem(1)
            tags.itemClicked.emit(item, 0)
            self.assertEqual(page.findChild(QSlider).value(), 7)
            self.assertEqual(item.checkState(0), Qt.CheckState.Unchecked)
            self.capture_dialog(dialog, "help-layers-frames.png")
            tabs.setCurrentIndex(3)
            self.assertEqual(len(tabs.currentWidget().findChildren(PixelCanvas)), 2)
            self.capture_dialog(dialog, "help-saved-history.png")

        check = self.review_dialog(f"도움말 - {PRODUCT_NAME}", help_review)
        self.window.show_help()
        check()

        def settings_review(dialog):
            tabs = dialog.findChild(QTabWidget)
            self.assertEqual(tabs.count(), 4)
            full_height = dialog.height()
            tabs.setCurrentIndex(1)
            self.app.processEvents()
            self.assertLess(dialog.height(), full_height)
            page = tabs.currentWidget()
            buttons = {b.text(): b for b in page.findChildren(QPushButton)}
            self.assertTrue(buttons["다크"].isChecked())
            self.assertFalse(buttons["라이트"].isChecked())
            self.capture_dialog(dialog, "settings-refined-dark.png")
            buttons["라이트"].click()
            self.assertTrue(buttons["라이트"].isChecked())
            self.assertFalse(buttons["다크"].isChecked())
            self.assertFalse(self.window.dark_theme)
            buttons["꺼짐"].click()
            self.assertEqual(buttons["꺼짐"].text(), "켜짐")
            self.capture_dialog(dialog, "settings-refined-light.png")
        check = self.review_dialog(f"작업 공간 설정 - {PRODUCT_NAME}", settings_review)
        self.window.show_settings()
        check()
        saved = self.window.settings_store.read()[0]["qt_workspace"]
        self.assertFalse(saved["dark"])
        self.assertTrue(saved["top"])

    def test_ux04_host_opacity_and_hover(self):
        w = self.window
        w.resize(1220, 790)
        w.injected_host = False
        w.set_host("")
        self.assertTrue(w.should_offer_host())
        check = self.review_dialog(f"Aseprite 연결 - {PRODUCT_NAME}", lambda dialog: self.assertIsNotNone(dialog.findChild(HostCard)))
        w.choose_host()
        check()
        self.assertFalse(w.should_offer_host())
        self.assertEqual(w.settings_store.read()[0]["qt_workspace"]["host_setup"], "deferred")
        candidate = self.directory / "Aseprite.exe"
        candidate.touch()
        profile = {"key": "keep"}
        w.settings_store.save({**w.settings_store.read()[0], "legacy": profile})
        card = HostCard(w)
        with patch.object(w, "find_host", return_value=str(candidate)):
            card.discover()
        self.assertIn("실행 파일 발견", card.status.text())
        self.assertFalse(card.commit.isEnabled())
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            card.select()
        self.assertEqual(card.candidate, str(candidate))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(candidate), "")):
            card.select()
        with patch.object(AsepriteEngine, "run_aseprite_cli", return_value=(False, "Aseprite CLI timed out")):
            card.probe()
            self.wait(lambda: "연결 실패" in card.status.text())
        with patch.object(AsepriteEngine, "run_aseprite_cli", return_value=(True, "Aseprite 1.3.18.6")):
            card.probe()
            self.wait(card.commit.isEnabled)
        self.assertEqual(card.state, "verified")
        self.assertEqual(card.progress.value(), 1)
        with patch.object(w.settings_store, "save", side_effect=OSError("denied")):
            card.save()
            self.assertIn("설정 저장 실패", card.status.text())
            self.assertEqual(card.state, "save_failed")
            self.assertEqual(card.progress.value(), 1)
            self.assertTrue(card.commit.isEnabled())
        self.assertEqual(w.host, "")
        card.save()
        self.assertIn("설정 저장 완료", card.status.text())
        self.assertEqual(w.settings_store.read()[0]["aseprite_path"], str(candidate))
        self.assertEqual(w.settings_store.read()[0]["legacy"], profile)

        with patch.object(w.settings_store, "save", wraps=w.settings_store.save) as save:
            w.opacity.setValue(85)
            w.opacity.setValue(73)
            self.assertEqual(w.opacity_caption.text(), "73%")
            self.assertAlmostEqual(w.windowOpacity(), 0.73, places=2)
            save.assert_not_called()
            self.wait(lambda: save.call_count == 1)
        restored = PivotWorkspace()
        try:
            self.assertEqual(restored.opacity.value(), 73)
            self.assertFalse(restored.should_offer_host())
        finally:
            restored.close()
        for dark in (True, False):
            w.set_theme(dark)
            for control in (w.add_button, w.opacity, w.file_history_button,
                            w.focus_preview_button, w.zoom_buttons.button(2), w.action):
                point = control.rect().center()
                self.app.sendEvent(control, QHelpEvent(QEvent.Type.ToolTip, point, control.mapToGlobal(point)))
                self.assertTrue(QToolTip.isVisible())
                self.assertEqual(QToolTip.text(), control.toolTip())
                QToolTip.hideText()

    def test_ux05_preview_paths_and_result_outcomes(self):
        from pivot_aseprite import ase_save_target
        from pivot_files import planned_copy
        from pivot_workspace_state import suffix_pattern

        w = self.window
        path = self.directory / "Sample.png"
        make_sprite(path)
        w.add_files([str(path)])
        self.wait(lambda: w.canvases[0].image is not None)
        (self.directory / "Sample_pivotfix.png").write_bytes(b"existing")
        expected = self.directory / "Sample_pivotfix_001.png"
        name, planned = w.current_save_plan()
        self.assertEqual((name, Path(planned)), (expected.name, expected))
        self.assertFalse(expected.exists())
        w.run_copy()
        self.wait(lambda: bool(w.operation_result and w.operation_result[2]))
        self.assertEqual(Path(w.operation_result[2][0][1]), expected)

        ase = self.directory / "Sample.aseprite"
        suffix = suffix_pattern("_x{dx}_y{dy}", "_pivot", 2, -3)
        base = ase_save_target(ase, suffix, output_dir=self.directory)
        self.assertEqual(base.name, "Sample_x2_y-3.aseprite")
        base.touch()
        self.assertEqual(planned_copy(base, forbidden=ase).name, "Sample_x2_y-3_001.aseprite")
        self.assertEqual(ase_save_target(ase, suffix, output_dir=self.directory, overwrite=True), ase)

        w.finish_ase_results([(str(ase), {"ok": True, "output_path": str(base)}),
                              ("Blocked.aseprite", {"clipped_blocked": True, "clipped_frames": [1, 2, 4, 7]}),
                              ("Failed.aseprite", {"error": "access denied"})],
                             w.settings_epoch, "일괄 저장", excluded=1)
        self.assertIn("일부 파일", w.operation_result[0])
        for text in ("저장 1개", "안전 차단 1개", "실행 오류 1개", "제외 1개", "파일 이력 미기록"):
            self.assertIn(text, w.operation_result[1])
        self.assertIn("프레임 1, 2, 4 외 1개", w.result_reason)
        w.finish_ase_results([], w.settings_epoch, "일괄 저장", excluded=2)
        self.assertEqual(w.operation_result[0], "모든 파일 제외")
        self.assertFalse(w.operation_result[2])
        self.assertIn("2개 제외", w.result_reason)
        self.assertIn("저장한 파일이 없습니다", w.status.text())
        self.assertFalse(w.latest_view.isEnabled())
        w.resize(842, 770)
        w.cancel_save_result()
        self.assertTrue(w.result_section.isVisible())
        self.assertIn("저장 취소", w.result_section.text())
        self.assertFalse(w.latest_folder.isEnabled())
        self.assertNotIn(expected.name, w.result_section.text())
        self.capture("cancelled-narrow.png")

    def test_ux04_master_check_preserves_scope_and_undo(self):
        w = self.window
        sprite = self.directory / "Layer Test.aseprite"
        sprite.touch()
        self.drop([sprite])
        key = w.current_path()
        metadata = {"width": 32, "height": 32, "frames": 12,
                    "layers": [{"path": "Group", "name": "Group", "isGroup": True, "isVisible": True},
                               {"path": "Group/One", "name": "One", "isGroup": False, "isVisible": True},
                               {"path": "Group/Two", "name": "Two", "isGroup": False, "isVisible": False}],
                    "tags": [{"name": "Idle", "fromFrame": 1, "toFrame": 4},
                             {"name": "Run", "fromFrame": 5, "toFrame": 12}]}
        w.metadata[key] = metadata
        w.populate_metadata(metadata)
        w.tags.setCurrentItem(w.tags.topLevelItem(1))
        w.inspector_filters[w.layers].setText("One")
        group = w.layers.topLevelItem(0)
        group.setExpanded(False)
        view, edit = (w.layers.header().boxes[col] for col in (1, 2))
        master = w.tags.header().boxes[0]
        self.assertEqual(view.checkState(), Qt.CheckState.PartiallyChecked)
        self.assertEqual(edit.checkState(), Qt.CheckState.Checked)
        count = len(w.edit_undo)
        view.click()
        self.assertEqual(view.checkState(), Qt.CheckState.Checked)
        self.assertEqual(group.child(1).checkState(1), Qt.CheckState.Checked)
        self.assertEqual(len(w.edit_undo), count + 1)
        w.apply_edit()
        self.assertEqual(view.checkState(), Qt.CheckState.PartiallyChecked)
        master.click()
        self.assertEqual(master.checkState(), Qt.CheckState.Checked)
        self.assertEqual(w.tags.currentItem().text(0), "Run")
        self.assertEqual(w.checked_paths(), [key])
        edit.click()
        self.assertEqual(edit.checkState(), Qt.CheckState.Unchecked)
        self.assertIsNone(w.layers.topLevelItem(0).data(2, Qt.ItemDataRole.CheckStateRole))

    def test_ux04_late_preview_and_probe_are_discarded(self):
        w = self.window
        host = self.directory / "Aseprite.exe"
        host.touch()
        w.set_host(str(host))
        sprite = self.directory / "Mock.aseprite"
        sprite.touch()
        self.drop([sprite])
        key = w.current_path()
        info = {"width": 32, "height": 32, "frames": 2, "durations_ms": [120, 250], "tags": [],
                "layers": [{"path": "Body", "name": "Body", "isGroup": False, "isVisible": True}]}
        w.metadata[key] = info
        w.populate_metadata(info)
        w.preview_timer.stop()
        ready, resume = Event(), Event()
        picture = Image.new("RGBA", (32, 32), "red")

        def slow(*args):
            ready.set()
            resume.wait(3)
            return {1: (picture, picture)}

        with patch("pivot_qt.read_frame_pairs", side_effect=slow):
            try:
                w.toggle_playback()
                self.wait(ready.is_set)
                w.set_mode(0)
            finally:
                resume.set()
            self.wait(lambda: w.queue.active is None)
        self.assertIsNone(w.playback)
        self.assertIsNone(w.canvases[0].image)

        ready.clear()
        resume.clear()
        card = HostCard(w)
        old_path = card.candidate

        def slow_version(*args):
            ready.set()
            resume.wait(3)
            return True, "Aseprite 1.3.18.6"

        with patch.object(AsepriteEngine, "run_aseprite_cli", side_effect=slow_version):
            try:
                card.probe()
                self.wait(ready.is_set)
                card.set_candidate("")
            finally:
                resume.set()
            self.wait(lambda: not w.busy)
        self.assertIn("미연결", card.status.text())
        self.assertFalse(card.commit.isEnabled())
        self.assertEqual(w.host, old_path)

    @unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "real Aseprite not requested")
    def test_ux04_real_playback_and_results(self):
        w = self.window
        w.resize(1440, 900)
        sprite = self.directory / "Scout.aseprite"
        art = self.directory / "Art.png"
        script = self.directory / "play.lua"
        make_sprite(art)
        script.write_text("""
local s=Sprite(320, 320)
local layer=s.layers[1]
layer.name="Body"
local image=Image{fromFile=app.params["png"]}
for i=2,5 do s:newEmptyFrame() end
for i=1,5 do
  s.frames[i].duration=(i+1)*0.09
  if i~=4 then s:newCel(layer,i,image,Point(i*20,25)) end
end
local tag=s:newTag(2,4)
tag.name="Run"
s:saveAs(app.params["out"])
""", encoding="utf-8")
        engine = AsepriteEngine(w.host)
        ok, detail = engine.run_aseprite_cli(["--script-param", f"png={art}", "--script-param",
                                             f"out={sprite}", "--script", script])
        self.assertTrue(ok, detail)
        self.drop([sprite])
        self.wait(lambda: w.mode == 1 and w.canvases[0].image is not None)
        path = w.current_path()
        info = w.metadata[path]
        self.assertEqual(len(info["durations_ms"]), 5)
        for actual, expected in zip(info["durations_ms"], [180, 270, 360, 450, 540]):
            self.assertAlmostEqual(actual, expected, delta=1)
        state = w.ase_options[path]
        w.ranges.setCurrentIndex(1)
        pairs = read_frame_pairs(w.host, path, 2, 4, info, state, True, {}, None, None, stamp(path))
        self.assertEqual(pairs[2][0].getchannel("A").getbbox()[0], 45)
        self.assertFalse(pairs[4][0].getchannel("A").getbbox())
        w.tags.setCurrentItem(w.tags.topLevelItem(0))
        w.play_scope.setCurrentIndex(1)
        target_tags, edit_count = state.tags.copy(), len(w.edit_undo)
        w.play_button.click()
        self.wait(lambda: w.playback and w.playback["current"] == 2)
        self.ux04_capture(w, "controls.png")
        self.assertGreater(w.playback_timer.remainingTime(), 100)
        self.wait(lambda: w.playback and w.playback["current"] == 4)
        self.wait(lambda: w.playback and w.playback["current"] == 2)
        w.play_button.click()
        self.assertIsNone(w.playback)
        self.assertEqual(w.frame.value(), 2)
        self.assertEqual(state.tags, target_tags)
        self.assertEqual(len(w.edit_undo), edit_count)
        w.play_scope.setCurrentIndex(0)
        w.frame_slider.setValue(5)
        w.play_button.click()
        self.wait(lambda: w.playback and w.playback["current"] == 5)
        self.wait(lambda: w.playback and w.playback["current"] == 1)
        w.frame_slider.setValue(3)
        self.assertIsNone(w.playback)
        before = sprite.read_bytes()
        w.run_copy()
        self.wait(lambda: w.operation_result and "저장 완료" in w.operation_result[0])
        output = Path(w.operation_result[2][0][1])
        self.assertEqual(output.name, f"{sprite.stem}_pivot{sprite.suffix}")
        self.assertTrue(output.is_file())
        self.assertIsNotNone(engine.inspect_aseprite_file(str(output)))
        self.assertEqual(sprite.read_bytes(), before)
        self.wait(lambda: w.image_labels[1].text() == "저장된 결과 · 파일에서 읽음"
                  and all(canvas.image is not None for canvas in w.canvases))
        source_frames = read_frame_pairs(w.host, path, 1, 2, info, state, True, {}, str(output),
                                         w.outputs[path][1], stamp(path))
        self.assertNotEqual(source_frames[1][1].getchannel("A").getbbox(),
                            source_frames[1][0].getchannel("A").getbbox())
        self.ux04_capture(w, "saved-result.png")
        self.capture("saved-result.png")
        def review_saved_file(dialog):
            commands = {b.text(): b for b in dialog.findChildren(QPushButton) if "파일 작업" in b.text()}
            self.assertTrue(commands["파일 작업 실행 취소"].isEnabled())
            self.assertFalse(commands["파일 작업 다시 실행"].isEnabled())
            labels = dialog.findChildren(QLabel)
            self.assertTrue(any(f"{output.name} · 복사본" in item.text() for item in labels))
            self.capture_dialog(dialog, "file-history.png")
        check = self.review_dialog("파일 작업 이력", review_saved_file)
        w.file_history_button.click()
        check()
        w.ase_x.setValue(999)
        w.run_copy()
        self.wait(lambda: w.operation_result and w.operation_result[0] == "저장하지 못했습니다")
        self.assertIn("안전 차단 1개", w.operation_result[1])
        self.assertIn("잘림 위험으로 저장 차단", w.result_reason)
        self.assertFalse(w.operation_result[2])
        self.assertEqual(sprite.read_bytes(), before)
        self.wait(lambda: w.canvases[0].image is not None)
        self.ux04_capture(w, "blocked-result.png")
        original_width = w.width()
        w.files_toggle.setChecked(False)
        QTest.qWait(125)
        w.resize(842, 770)
        QTest.qWait(125)
        self.assertTrue(w.result_section.isVisible())
        self.capture("blocked-narrow.png")
        w.resize(original_width, 820)
        w.ase_x.setValue(0)
        w.ase_directory = str(self.directory / "Missing Folder")
        w.run_copy()
        self.wait(lambda: w.operation_result and w.operation_result[0] == "저장하지 못했습니다")
        self.assertIn("실행 오류 1개", w.operation_result[1])
        self.assertFalse(w.operation_result[2])
        self.assertTrue(output.is_file())
        self.assertIn("저장 폴더를 찾을 수 없습니다", w.result_detail.text())
        self.assertIn("Missing Folder", w.operation_result[1])
        self.assertIn("원본 파일과 저장 폴더", w.result_detail.text())
        self.wait(lambda: all(canvas.image is not None for canvas in w.canvases))
        self.capture("execution-error.png")
        w.resize(842, 770)
        self.wait(w.result_section.isVisible)
        self.assertIn("저장 폴더를 찾을 수 없습니다", w.result_section.text())
        self.assertIn("원본 파일과 저장 폴더", w.result_section.text())
        self.capture("execution-error-narrow.png")

        def host_review(dialog):
            card = dialog.findChild(HostCard)
            self.assertIn("실행 파일 발견", card.status.text())
            self.capture_dialog(dialog, "host-found.png")
            card.probe()
            self.wait(card.commit.isEnabled)
            self.assertEqual(card.progress.value(), 1)
            self.capture_dialog(dialog, "host-unsaved.png")
            card.save()
            self.assertIn("설정 저장 완료", card.status.text())
            self.assertEqual(card.progress.value(), 2)
            self.ux04_capture(dialog, "host-setup.png")
            self.capture_dialog(dialog, "host-complete.png")
        check = self.review_dialog(f"Aseprite 연결 - {PRODUCT_NAME}", host_review)
        w.choose_host()
        check()

    def ux04_capture(self, widget, name):
        folder = os.environ.get("PIVOT_UX04_CAPTURE")
        if folder:
            self.app.processEvents()
            self.assertTrue(widget.grab().save(str(Path(folder) / name)))

    def test_followup_compact_preview_preserves_split(self):
        w = self.window
        w.set_mode(1)
        w.resize(842, 770)
        w.compact_toggle.setChecked(True)
        QTest.qWait(100)
        def show_images():
            for canvas in w.canvases:
                canvas.set_image(qimage(Image.new("RGBA", (320, 320), "#8ED4B4")))
        show_images()
        before = w.canvases[0].display_scale()
        w.files_toggle.setChecked(False)
        QTest.qWait(100)
        show_images()
        after = w.canvases[0].display_scale()
        print(f"Compact 320px fit: {before:.3f}x -> {after:.3f}x after folding file panel")
        self.assertGreaterEqual(after, before)
        self.assertFalse(w.options_panel.findChildren(QScrollArea))
        w.work.moveSplitter(w.work.sizes()[0] - 30, 1)
        sizes = w.work.sizes()
        current = w.options_stack.currentWidget()
        self.assertIn(current, w.compact_split_sizes)
        w.storage_toggle.setChecked(True)
        w.compact_toggle.setChecked(True)
        QTest.qWait(100)
        self.assertEqual(w.options_stack.currentWidget(), current)
        self.assertAlmostEqual(w.work.sizes()[0], sizes[0], delta=10)
        w.files_toggle.setChecked(True)
        self.assertTrue(w.files_panel.isVisible())

    def test_followup_file_history_warns_and_exposes_only_retained_files(self):
        w = self.window
        source = self.directory / "Scout.png"
        make_sprite(source)
        self.drop([source])
        w.png_y.setValue(2)
        w.png_documents[str(source.resolve())]["name"] = "Renamed.png"
        w.png_save.setCurrentIndex(2)
        with patch.object(w, "confirm", return_value=False) as confirm:
            w.run_copy()
        self.assertIn("이름도 바뀌는 1개", confirm.call_args.args[1])
        self.assertTrue(source.exists())
        w.png_save.setCurrentIndex(0)
        with patch.object(w.file_history, "LIMIT", 1):
            w.run_copy()
            self.wait(lambda: "파일 이력 미기록 1개" in w.status.text())
        self.assertTrue((self.directory / "Renamed.png").exists())
        self.assertFalse(w.file_history.undo)

        def history_review(dialog):
            summary = " ".join(item.text() for item in dialog.findChildren(QLabel))
            self.assertIn("현재 세션 · 0/50개", summary)
            self.assertIn("원본 이름이 바뀌는", summary)
            commands = [b for b in dialog.findChildren(QPushButton) if b.text() != "닫기"]
            self.assertFalse(any(button.isEnabled() for button in commands))
        check = self.review_dialog("파일 작업 이력", history_review)
        w.file_history_button.click()
        check()

    @unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "real Aseprite not requested")
    def test_followup_real_analysis_and_preflight_dialogs(self):
        engine = AsepriteEngine(self.window.host)
        art = self.directory / "Art.png"
        make_sprite(art)
        sprite = self.directory / "Scout.aseprite"
        other = self.directory / "Runner.aseprite"
        script = self.directory / "dialog_fixture.lua"
        script.write_text("""
local sprite = Sprite(320, 320)
local layer = sprite.layers[1]
layer.name = "Character"
local image = Image{ fromFile = app.params["png"] }
sprite:newCel(layer, 1, image, Point(4, 5))
sprite:newEmptyFrame()
sprite:newCel(layer, 2, image, Point(110, 15))
local tag = sprite:newTag(1, 2)
tag.name = "Idle"
sprite:saveAs(app.params["output"])
""", encoding="utf-8")
        ok, detail = engine.run_aseprite_cli(["--script-param", f"png={art}", "--script-param",
                                             f"output={sprite}", "--script", script])
        self.assertTrue(ok, detail)
        other.write_bytes(sprite.read_bytes())
        source = sprite.read_bytes()
        self.drop([sprite, other])
        w = self.window
        self.wait(lambda: w.mode == 1 and bool(w.ase_options.get(w.current_path())))
        w.ranges.setCurrentIndex(1)

        def analysis_review(dialog):
            table = dialog.findChild(QTreeWidget)
            self.assertEqual(table.topLevelItemCount(), 2)
            self.assertTrue(all(table.topLevelItem(i).text(4) for i in range(2)))
            self.capture_dialog(dialog, "frame-analysis.png")
        check = self.review_dialog("프레임별 보정 분석 · 파일 변경 없음", analysis_review)
        w.analysis_button.click()
        check()

        def batch_review(dialog):
            table = dialog.findChild(QTreeWidget)
            self.assertEqual(table.topLevelItemCount(), 2)
            self.assertTrue(any("기본값 필요" in table.topLevelItem(i).text(1) for i in range(2)))
            row = next(table.topLevelItem(i) for i in range(2) if "기본값 필요" in table.topLevelItem(i).text(1))
            table.setCurrentItem(row)
            self.assertIn(row.toolTip(1), dialog.findChild(QPlainTextEdit).toPlainText())
            self.capture_dialog(dialog, "batch-preflight.png")
        check = self.review_dialog("피봇 복사본 사전 점검", batch_review)
        w.batch.click()
        check()
        self.assertFalse(list(self.directory.glob("*_pivot.aseprite")))
        self.assertEqual(sprite.read_bytes(), source)

    @unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "real Aseprite not requested")
    def test_workspace_balance_real_rows_and_resize(self):
        w = self.window
        engine = AsepriteEngine(w.host)
        art = self.directory / "Source.png"
        make_sprite(art)
        with Image.open(art) as small:
            enlarged = small.resize((112, 98), Image.Resampling.NEAREST)
        enlarged.save(art)
        script = self.directory / "balance.lua"
        script.write_text("""
local sprite = Sprite(320, 320)
local total = tonumber(app.params["count"])
local layer = sprite.layers[1]
layer.name = "Body"
local group
if total > 4 then
  group = sprite:newGroup()
  group.name = "Character"
  layer.parent = group
end
for i = 2, total do
  local extra = sprite:newLayer()
  extra.name = i == 2 and "Outline" or string.format("Detail %02d", i)
  if group and i <= 7 then extra.parent = group end
end
for i = 2, total * 8 do sprite:newEmptyFrame() end
local art = Image{fromFile = app.params["image"]}
sprite:newCel(layer, 1, art, Point(31, 48))
sprite:newCel(layer, 17, art, Point(38, 44))
local names = {"Idle", "Walk", "Run", "Jump", "Land", "Turn", "Dash", "Attack",
               "Recover", "Block", "Slide", "Rest"}
for i = 1, total do
  local tag = sprite:newTag((i-1)*8+1, i*8)
  tag.name = names[i]
end
sprite:saveAs(app.params["out"])
""", encoding="utf-8")
        paths = []
        for count, name in ((12, "Scout Motion.aseprite"), (4, "Four Groups.aseprite")):
            path = self.directory / name
            ok, detail = engine.run_aseprite_cli(["--script-param", f"count={count}", "--script-param",
                f"image={art}", "--script-param", f"out={path}", "--script", script])
            self.assertTrue(ok, detail)
            paths.append(path)
        w.resize(1440, 900)
        self.drop(paths)
        self.wait(lambda: w.mode == 1 and w.canvases[0].image is not None)
        first = w.current_path()
        self.assertGreaterEqual(w.frame.maximum(), 80)
        self.assertTrue(any(row.childCount() for row in w.tree_items(w.layers)))
        self.assertGreaterEqual(len(list(w.tree_items(w.layers))), 12)
        self.assertGreaterEqual(w.tags.topLevelItemCount(), 12)
        w.frame.setValue(17)
        w.ranges.setCurrentIndex(1)
        w.ase_x.setValue(6)
        w.layers.topLevelItem(0).setExpanded(True)
        w.layers.topLevelItem(0).child(1).setCheckState(2, Qt.CheckState.Unchecked)
        w.tags.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
        w.tags.topLevelItem(1).setCheckState(0, Qt.CheckState.Checked)
        w.tags.topLevelItem(2).setCheckState(0, Qt.CheckState.Checked)
        state = w.ase_options[first]
        expected = (state.frame, state.scope, state.pivot_x, state.visible.copy(), state.editable.copy(), state.tags.copy())

        def row_count(tree):
            return sum(tree.viewport().rect().contains(rect) for item in w.tree_items(tree)
                       if (rect := tree.visualItemRect(item)).isValid())

        def check_layout(width, height, target, capture=None):
            w.resize(width, height)
            QTest.qWait(125)
            self.assertEqual((w.width(), w.height()), (width, height))
            self.wait(lambda: all(canvas.image is not None for canvas in w.canvases))
            visible = tuple(row_count(tree) for tree in (w.layers, w.tags))
            viewport = tuple(tree.viewport().height() for tree in (w.layers, w.tags))
            canvases = tuple((c.width(), c.height(), round(c.display_scale(), 3)) for c in w.canvases)
            split = w.work.sizes() if w.compact_inspector else w.center.sizes()
            print(f"BALANCE {width}x{height}: rows={visible} viewport={viewport} canvas={canvases} split={split}")
            self.assertGreaterEqual(min(visible), target)
            columns = w.inspector_split.sizes()
            self.assertAlmostEqual(columns[0] / sum(columns), 0.5, delta=0.05)
            self.assertAlmostEqual(w.canvases[0].display_scale(), w.canvases[1].display_scale())
            self.assert_unclipped((w.ranges, w.action, w.analysis_button, w.batch, w.frame_slider))
            self.assertFalse(w.options_panel.findChildren(QScrollArea))
            if capture and (folder := os.environ.get("PIVOT_WORKSPACE_BALANCE_CAPTURE")):
                self.assertTrue(w.grab().save(str(Path(folder) / capture)))

        check_layout(1440, 900, 8, "wide.png")
        check_layout(1360, 860, 6)
        w.files_toggle.setChecked(False)
        w.resize(842, 770)
        w.compact_toggle.setChecked(True)
        QTest.qWait(125)
        check_layout(842, 770, 6, "compact.png")
        work_sizes = w.work.sizes()
        state_before = (w.current_path(), w.frame.value(), w.options_stack.currentWidget(), w.checked_paths())
        w.focus_preview_button.click()
        QTest.qWait(125)
        self.assertFalse(w.options_panel.isVisible())
        self.assertFalse(w.files_panel.isVisible())
        self.assertGreaterEqual(w.canvases[0].image_rect().width(), 240)
        print(f"UX05 focus 842×770: {w.canvases[0].image_rect().width()} logical px")
        self.capture("focus-842.png")
        QTest.keyClick(w, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(w.busy)
        self.assertIn("작업 공간", w.status.text())
        QTest.keyClick(w, Qt.Key.Key_Escape)
        QTest.qWait(125)
        self.assertIsNone(w.preview_focus)
        self.assertEqual(w.work.sizes(), work_sizes)
        self.assertEqual((w.current_path(), w.frame.value(), w.options_stack.currentWidget(), w.checked_paths()),
                         state_before)
        check_layout(842, 770, 6)
        self.capture("restored-842.png")
        w.set_zoom(2)
        w.canvases[0].pan = w.canvases[1].pan = QPoint(8, 5)
        for tree in (w.layers, w.tags):
            self.assertGreater(tree.verticalScrollBar().maximum(), 0)
            last = list(w.tree_items(tree))[-1]
            tree.scrollToItem(last, QTreeWidget.ScrollHint.PositionAtBottom)
            self.assertTrue(tree.viewport().rect().contains(tree.visualItemRect(last)))
            tree.verticalScrollBar().setValue(0)
        self.assertEqual(w.ase_options[first].frame, 17)
        w.resize(1440, 900)
        w.files_toggle.setChecked(True)
        QTest.qWait(100)
        w.center.moveSplitter(425, 1)
        ratio = w.center_ratio
        w.inspector_split.moveSplitter(320, 1)
        inspector_ratio = w.inspector_ratio
        w.resize(842, 770)
        QTest.qWait(100)
        w.set_mode(0)
        w.set_mode(1)
        w.resize(1440, 900)
        QTest.qWait(100)
        self.assertEqual(w.current_path(), first)
        current = w.ase_options[first]
        self.assertEqual(expected, (current.frame, current.scope, current.pivot_x, current.visible,
                                    current.editable, current.tags))
        self.assertEqual(w.canvases[0].manual_scale, 2)
        self.assertEqual(w.canvases[0].pan, QPoint(8, 5))
        split = w.center.sizes()
        self.assertAlmostEqual(split[1] / sum(split), ratio, delta=0.03)
        columns = w.inspector_split.sizes()
        self.assertAlmostEqual(columns[0] / sum(columns), inspector_ratio, delta=0.03)
        QTest.mouseDClick(w.center.handle(1), Qt.MouseButton.LeftButton)
        self.assertIsNone(w.center_ratio)
        for compact in (False, True):
            if compact:
                w.files_toggle.setChecked(False)
                w.resize(842, 770)
                w.compact_toggle.setChecked(True)
            w.lists[1].setCurrentRow(1)
            self.wait(lambda: w.tags.topLevelItemCount() == 4)
            QTest.qWait(100)
            for tree in (w.layers, w.tags):
                self.assertEqual(row_count(tree), 4)
                self.assertEqual(tree.verticalScrollBar().maximum(), 0)
        w.lists[1].setCurrentRow(0)
        self.wait(lambda: w.tags.topLevelItemCount() >= 12)
        QTest.qWait(100)
        # Width and wrapped labels settle in successive layout events.
        for _ in range(5):
            w.resize(640, 666)
            QTest.qWait(85)
            if (w.width(), w.height()) == (640, 666):
                break
        self.assertLessEqual(w.minimumHeight(), 666)
        self.assertEqual((w.width(), w.height()), (640, 666))
        self.wait(lambda: all(canvas.image is not None for canvas in w.canvases))
        print(f"BALANCE minimum {w.width()}x{w.height()}: "
              f"rows={(row_count(w.layers), row_count(w.tags))} "
              f"viewport={(w.layers.viewport().height(), w.tags.viewport().height())} "
              f"canvas={tuple((canvas.width(), canvas.height()) for canvas in w.canvases)} "
              f"fit={w.canvases[0].display_scale():.3f} split={w.work.sizes()}")
        self.assert_unclipped((w.ranges, w.action, w.analysis_button, w.batch))
        for tree in (w.layers, w.tags):
            self.assertGreaterEqual(row_count(tree), 4)
            self.assertGreater(tree.verticalScrollBar().maximum(), 0)
        w.set_zoom(0)
        w.focus_preview_button.click()
        QTest.qWait(150)
        w.resize(640, 666)
        QTest.qWait(150)
        self.assertEqual((w.width(), w.height()), (640, 666))
        self.assertGreaterEqual(w.canvases[0].image_rect().width(), 240)
        print(f"UX05 focus 640×666: {w.canvases[0].image_rect().width()} logical px")
        w.focus_preview_button.click()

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
        self.assertIn("체크 1", self.window.file_count.text())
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
        self.wait(lambda: self.window.canvases[1].image is not None)
        self.assertFalse(self.window.options_panel.findChildren(QScrollArea))
        self.capture("png-workspace.png")
        self.wheel(first_canvas, 120, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(first_canvas.fit)
        self.assertGreater(first_canvas.manual_scale, 1)
        self.assertIn("×", self.window.zoom_label.text())

        report = []

        def read_dialog():
            dialog = self.app.activeModalWidget()
            if dialog:
                report.append(dialog.findChild(QPlainTextEdit).toPlainText())
                dialog.accept()

        QTimer.singleShot(100, read_dialog)
        self.window.show_history()
        self.assertIn("Scout - Idle.png · saved", report[0])
        self.window.zoom_buttons.button(0).click()
        self.window.resize(640, 1)
        QTest.qWait(30)
        self.window.resize(1, 1)
        QTest.qWait(30)
        self.capture("png-minimum.png")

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
                self.assertLess(self.window.width(), 900)
                self.assertTrue(self.window.action.isVisible())
                release.set()
                self.wait(lambda: self.window.canvases[0].image is not None)
                self.assertEqual(self.window.canvases[0].image.width(), 34)
        finally:
            release.set()

    def test_png_file_settings_collection_and_safe_undo(self):
        first = self.directory / "first.png"
        second = self.directory / "second.png"
        make_sprite(first)
        make_sprite(second)
        self.drop([first, second])
        self.window.png_flip_h.setChecked(True)
        self.window.png_y.setValue(7)
        QTest.keyClick(self.window.lists[0], Qt.Key.Key_Down)
        self.assertFalse(self.window.png_flip_h.isChecked())
        self.window.png_flip_v.setChecked(True)
        self.window.png_order.setCurrentIndex(1)
        QTest.keyClick(self.window.lists[0], Qt.Key.Key_Up)
        self.assertTrue(self.window.png_flip_h.isChecked())
        self.assertEqual(self.window.png_y.value(), 7)
        output = self.directory / "collected"
        output.mkdir()
        self.window.png_directory = str(output)
        self.window.png_save.setCurrentIndex(1)
        self.window.run_copy()
        self.wait(lambda: "PNG 저장 2개" in self.window.status.text())
        for source in (first, second):
            actual_path = output / f"{source.stem}_pivotfix.png"
            with Image.open(source) as image, Image.open(actual_path) as actual:
                with process_image(image, self.window.png_documents[str(source.resolve())]["opts"]) as expected:
                    self.assertEqual(actual.tobytes(), expected.tobytes())
        kept = output / "first_pivotfix.png"
        kept.write_bytes(b"updated externally")
        with patch.object(self.window, "confirm", return_value=True):
            self.window.change_saved_file()
            self.wait(lambda: "실행 취소 완료" in self.window.status.text())
            self.window.change_saved_file()
            self.wait(lambda: "실행 취소 차단" in self.window.status.text())
        self.assertEqual(kept.read_bytes(), b"updated externally")
        self.assertFalse((output / "second_pivotfix.png").exists())

    def test_nested_inspector_filters_do_not_change_checks(self):
        self.window.resize(1120, 730)
        self.app.processEvents()
        path = self.directory / "layer-stack.aseprite"
        path.touch()
        self.drop([path])
        names = ["Group"] + [f"Group/Layer-{index:02d}-detail-and-long-name" for index in range(35)]
        metadata = {"width": 32, "height": 32, "frames": 30,
                    "layers": [{"name": name.split("/")[-1], "path": name,
                                "isVisible": True, "isGroup": index == 0}
                               for index, name in enumerate(names)],
                    "tags": [{"name": f"Tag {index}", "fromFrame": index, "toFrame": index}
                             for index in range(1, 31)]}
        self.window.metadata[str(path.resolve())] = metadata
        self.window.populate_metadata(metadata)
        self.window.inspector_filters[self.window.layers].setText("layer-19")
        root = self.window.layers.topLevelItem(0)
        self.assertFalse(root.isHidden())
        self.assertEqual(sum(not root.child(i).isHidden() for i in range(root.childCount())), 1)
        target = root.child(19)
        target.setCheckState(1, Qt.CheckState.Unchecked)
        self.assertEqual(target.checkState(2), Qt.CheckState.Checked)
        self.window.inspector_filters[self.window.tags].setText("Tag 23")
        match = self.window.tags.topLevelItem(22)
        self.window.tags.setCurrentItem(match)
        self.assertEqual(self.window.frame.value(), 23)
        self.assertEqual(match.checkState(0), Qt.CheckState.Unchecked)
        self.window.frame_slider.setValue(30)
        self.assertEqual(self.window.frame.value(), 30)
        self.assertEqual(self.window.ranges.currentIndex(), 0)
        self.assertEqual(match.checkState(0), Qt.CheckState.Unchecked)
        self.window.frame.setValue(23)
        path_before = self.window.current_path()
        self.window.center.moveSplitter(320, 1)
        before = self.window.center.sizes()
        self.window.resize(760, 580)
        self.app.processEvents()
        self.window.compact_toggle.click()
        self.assertTrue(self.window.tags.isVisible())
        self.window.resize(1120, 730)
        QTest.qWait(80)
        self.assertEqual(self.window.current_path(), path_before)
        self.assertEqual(self.window.frame.value(), 23)
        self.assertEqual(target.checkState(1), Qt.CheckState.Unchecked)
        self.assertEqual(target.checkState(2), Qt.CheckState.Checked)
        after = self.window.center.sizes()
        self.assertAlmostEqual(before[0] / sum(before), after[0] / sum(after), delta=0.08)
        self.window.inspector_filters[self.window.layers].clear()
        self.window.inspector_filters[self.window.tags].clear()
        self.app.processEvents()
        self.assertGreater(self.window.layers.verticalScrollBar().maximum(), 0)
        self.assertGreater(self.window.tags.verticalScrollBar().maximum(), 0)

    def wheel(self, widget, delta=-120, modifiers=Qt.KeyboardModifier.NoModifier):
        center = widget.rect().center()
        event = QWheelEvent(QPointF(center), QPointF(widget.mapToGlobal(center)), QPoint(),
                            QPoint(0, delta), Qt.MouseButton.NoButton, modifiers,
                            Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(widget, event)

    def test_wheel_controls_popup_and_theme(self):
        self.window.resize(760, 540)
        self.app.processEvents()
        spin, combo = self.window.png_x, self.window.png_rotate
        for widget, before in ((spin, spin.value()), (combo, combo.currentIndex())):
            widget.setFocus()
            self.wheel(widget)
            self.assertEqual(spin.value() if widget is spin else combo.currentIndex(), before)
        spin.setFocus()
        QTest.keyClick(spin, Qt.Key.Key_Up)
        self.assertEqual(spin.value(), 1)

        combo.addItems([str(index) for index in range(35)])
        combo.showPopup()
        view = combo.view()
        popup_scroll = view.verticalScrollBar()
        self.app.processEvents()
        self.assertTrue(view.isVisible())
        self.assertGreater(popup_scroll.maximum(), 0)
        self.wheel(view.viewport())
        self.assertGreater(popup_scroll.value(), 0)
        self.assertEqual(combo.currentIndex(), 0)
        combo.hidePopup()

        try:
            for dark in (True, False):
                self.window.set_theme(dark)
                self.app.processEvents()
                for widget, option, control, parts in (
                    (combo, QStyleOptionComboBox(), QStyle.ComplexControl.CC_ComboBox,
                     [QStyle.SubControl.SC_ComboBoxArrow]),
                    (spin, QStyleOptionSpinBox(), QStyle.ComplexControl.CC_SpinBox,
                     [QStyle.SubControl.SC_SpinBoxUp, QStyle.SubControl.SC_SpinBoxDown]),
                ):
                    widget.initStyleOption(option)
                    for part in parts:
                        rect = widget.style().subControlRect(control, option, part, widget)
                        self.assertFalse(rect.isEmpty())
                        self.assertTrue(widget.rect().contains(rect), (widget.rect(), rect))
        finally:
            self.window.set_theme(True)

    def test_folder_cancel_preserves_save_plan(self):
        destination = self.directory / ("long-folder-name-" * 4) / "Exports"
        destination.mkdir(parents=True)
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(destination)):
            self.window.choose_output_folder()
        self.assertEqual(self.window.png_save.currentIndex(), 1)
        self.assertEqual(self.window.output_path_label.toolTip(), str(destination))
        self.assertIn("…", self.window.output_path_label.text())
        with patch.object(QFileDialog, "getExistingDirectory", return_value=""):
            self.window.choose_output_folder()
        self.assertEqual(self.window.png_directory, str(destination))
        self.assertEqual(self.window.output_path_label.toolTip(), str(destination))
        self.assertEqual(self.window.png_save.currentIndex(), 1)
        with patch.object(QFileDialog, "getExistingDirectory", side_effect=[str(destination), ""]):
            self.window.choose_ase_output_folder()
            self.window.choose_ase_output_folder()
        self.assertEqual(self.window.ase_directory, str(destination))
        self.assertEqual(self.window.ase_path_label.toolTip(), str(destination))

    def test_large_preview_and_edit_history(self):
        w = self.window
        w.resize(1360, 860)
        source = self.directory / "Scout 320.png"
        art = self.directory / "scout.png"
        make_sprite(art)
        with Image.open(art) as image:
            frame = Image.new("RGBA", (320, 320))
            frame.paste(image.resize((160, 140), Image.Resampling.NEAREST), (31, 40))
            frame.save(source)
        self.drop([source])
        self.wait(lambda: w.canvases[0].image is not None)
        self.assertGreaterEqual(w.canvases[0].image_rect().width(), 300)
        w.set_zoom(2)
        self.assertEqual(w.canvases[0].manual_scale, 2)
        self.assertEqual(w.canvases[1].manual_scale, 2)
        w.png_y.setValue(7)
        w.png_y.setValue(8)
        w.apply_edit()
        self.assertEqual(w.png_y.value(), 0)
        w.apply_edit(True)
        self.assertEqual(w.png_y.value(), 8)
        w.set_zoom(0)
        self.wait(lambda: w.canvases[1].image is not None)
        capture = os.environ.get("PIVOT_UX02_CAPTURE")
        if capture:
            self.assertTrue(w.grab().save(str(Path(capture) / "png-preview-320.png")))

    def test_settings_keep_legacy_keys_and_initialize_workspace(self):
        w = self.window
        legacy = {"dark_mode": True, "other_tool_setting": {"keep": True}}
        w.settings_store.save(legacy)
        w.save_preferences(dark=False, top=False, opacity=80, png_collect=True,
                           png_directory=str(self.directory), ase_directory=str(self.directory))
        stored, _ = w.settings_store.read()
        self.assertEqual({key: stored[key] for key in legacy}, legacy)
        restored = PivotWorkspace(host="")
        try:
            self.assertFalse(restored.dark_theme)
            self.assertAlmostEqual(restored.windowOpacity(), 0.8, places=2)
            self.assertEqual(restored.png_save.currentIndex(), 1)
            self.assertEqual(restored.ase_directory, str(self.directory))
        finally:
            restored.close()
            w.set_theme(True)

    def test_search_preserves_hidden_batch_targets(self):
        w = self.window
        visible, hidden = self.directory / "Idle.png", self.directory / "Run.png"
        make_sprite(visible)
        make_sprite(hidden)
        self.drop([visible, hidden])
        w.file_search.setText("Idle")
        self.assertEqual(w.filter_count.text(), "검색 결과 1개")
        self.assertIn("체크 2", w.file_count.text())
        self.assertIn("숨긴 체크 1개 포함", w.hidden_checks.text())
        self.assertEqual(w.checked_paths(hidden_only=True), [str(hidden.resolve())])
        w.png_save.setCurrentIndex(2)
        with patch.object(w, "confirm", return_value=False) as confirm:
            w.run_copy()
        self.assertIn("체크 파일 2개 · 검색으로 숨겨진 1개 포함", confirm.call_args.args[1])
        self.assertFalse((self.directory / "_pivotfix_backup").exists())
        w.png_save.setCurrentIndex(0)
        w.run_copy()
        self.wait(lambda: "PNG 저장 2개" in w.status.text())
        self.assertTrue((self.directory / "Idle_pivotfix.png").exists())
        self.assertTrue((self.directory / "Run_pivotfix.png").exists())
        w.file_search.clear()
        self.assertFalse(w.hidden_checks.isVisible())
        self.assertEqual(len(w.checked_paths()), 2)

    def assert_unclipped(self, controls):
        for control in controls:
            with self.subTest(control=control.accessibleName() or type(control).__name__):
                self.assertTrue(control.isVisible())
                self.assertFalse(control.rect().isEmpty())
                self.assertEqual(control.visibleRegion().boundingRect(), control.rect())

    def test_fixed_options_at_window_and_splitter_minimum(self):
        w = self.window
        w.set_host("")
        png = (w.png_x, w.png_y, w.png_center, w.png_trim, w.png_flip_h, w.png_flip_v,
               w.png_rotate, w.png_order, w.png_save, w.output_button, w.action)
        ase = (w.ase_x, w.ase_y, w.axis, w.host_button, w.action)
        storage = (w.ase_suffix, w.pivot_save_only, w.ase_output)
        for dark in (True, False):
            w.set_theme(dark)
            for width in (1120, 640):
                for mode, controls in ((0, png), (1, ase)):
                    w.set_mode(mode)
                    w.resize(width, 300)
                    QTest.qWait(30)
                    if width == 640:
                        # At high DPI the compact toolbar can lower the minimum
                        # after the first resize. A second resize can use that space.
                        for _ in range(5):
                            w.resize(1, 1)
                            QTest.qWait(30)
                            if w.size() == w.minimumSize():
                                break
                        self.assertEqual(w.size(), w.minimumSize())
                    self.assertFalse(w.options_panel.findChildren(QScrollArea))
                    w.work.setSizes([10000, 0])
                    w.shell.setSizes([10000, 0])
                    self.app.processEvents()
                    self.assert_unclipped(controls)
                    if mode == 1:
                        if w.compact_inspector:
                            w.storage_toggle.click()
                            QTest.qWait(40)
                            self.assert_unclipped(storage)
                            w.storage_toggle.click()
                            QTest.qWait(40)
                        else:
                            self.assert_unclipped(storage)
                    for button in w.files_panel.findChildren(QPushButton):
                        self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
                    for spin in ((w.png_x, w.png_y) if mode == 0 else (w.ase_x, w.ase_y)):
                        required = max(spin.fontMetrics().horizontalAdvance(str(value))
                                       for value in (spin.minimum(), spin.maximum()))
                        self.assertGreaterEqual(spin.lineEdit().width(), required + 4)
                    for combo in ((w.png_rotate, w.png_order, w.png_save) if mode == 0 else (w.axis, w.ase_save)):
                        option = QStyleOptionComboBox()
                        combo.initStyleOption(option)
                        field = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                                             QStyle.SubControl.SC_ComboBoxEditField, combo)
                        required = max(combo.fontMetrics().horizontalAdvance(combo.itemText(i))
                                       for i in range(combo.count()))
                        self.assertGreaterEqual(field.width(), required)
                    if mode == 1:
                        w.ase_operation.setCurrentIndex(1)
                        QTest.qWait(30)
                        self.assert_unclipped(ase)
                        w.ase_operation.setCurrentIndex(0)
                        QTest.qWait(30)
                        self.assert_unclipped((w.analysis_button, w.batch))
                        if width == 640:
                            w.compact_toggle.click()
                            QTest.qWait(30)
                            self.assert_unclipped((w.tags.viewport(), w.layers.viewport(),
                                                   w.frame_total, w.ranges, w.action))
                            w.compact_toggle.click()
                            QTest.qWait(30)
                            self.assert_unclipped(ase)
        w.set_theme(True)

    @unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "real Aseprite not requested")
    def test_ase_inspect_analyze_save_and_preview(self):
        engine = AsepriteEngine(os.environ["PIVOT_TEST_ASEPRITE"])
        sprite = self.directory / "Scout - Animation.aseprite"
        art = self.directory / "art.png"
        make_sprite(art)
        with Image.open(art) as small:
            enlarged = small.resize((128, 112), Image.Resampling.NEAREST)
        enlarged.save(art)
        script = self.directory / "fixture.lua"
        script.write_text("""
local sprite = Sprite(320, 320)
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
        tag = self.window.tags.topLevelItem(0)
        self.assertEqual(tag.text(0), "Idle")
        self.window.layers.topLevelItem(1).setCheckState(2, Qt.CheckState.Unchecked)
        self.window.tags.setCurrentItem(tag)
        tag.setCheckState(0, Qt.CheckState.Checked)
        self.window.axis.setCurrentIndex(0)
        self.assertEqual(self.window.checked_layers(), ["Character"])
        self.dismiss_dialog("프레임별 보정 분석 · 파일 변경 없음", "선택 프레임을 미리보기에서 확인")
        QTest.mouseClick(self.window.analysis_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: "분석 완료" in self.window.status.text())
        self.assertIn("2프레임", self.window.status.text())
        self.wait(lambda: "정밀 이동량" in self.window.preview_text.text())
        self.assertEqual(self.window.analysis_button.text(), "프레임별 보정 분석")
        self.assertEqual(self.window.action.text(), "피봇 보정 후 복사본 저장")
        self.window.set_file_checks(False)
        self.assertFalse(self.window.batch.isEnabled())
        self.assertTrue(self.window.action.isEnabled())
        self.window.resize(1360, 860)
        collected = self.directory / "지정 폴더"
        collected.mkdir()
        self.window.ase_directory = str(collected)
        QTest.mouseClick(self.window.action, Qt.MouseButton.LeftButton)
        self.wait(lambda: "피봇 복사본 · 저장 1개" in self.window.status.text()
                  and self.window.canvases[1].image is not None)
        destination = Path(self.window.outputs[str(sprite.resolve())][0])
        self.assertTrue(destination.is_file())
        self.assertEqual(destination.parent, collected)
        self.assertEqual(engine.inspect_aseprite_file(destination)["frames"], 2)
        self.assertEqual(sha256(sprite.read_bytes()).digest(), source_hash)
        self.assertGreaterEqual(self.window.canvases[0].image_rect().width(), 250)
        capture = os.environ.get("PIVOT_UX02_CAPTURE")
        self.window.ase_directory = None
        self.window.refresh_controls()
        if capture:
            self.assertTrue(self.window.grab().save(str(Path(capture) / "aseprite-preview-320.png")))
        self.window.set_file_checks(True)
        self.capture("aseprite-workspace.png")
        self.window.resize(760, 675)
        QTest.qWait(100)
        self.assertEqual(self.window.work.orientation(), Qt.Orientation.Vertical)
        original = self.window.canvases[0]
        self.assertLessEqual(original.mapToGlobal(original.rect().bottomLeft()).y(),
                             self.window.preview_text.mapToGlobal(QPoint()).y())
        self.window.compact_toggle.click()
        QTest.qWait(100)
        self.assertEqual(self.window.option_title.text(), "작업 대상 설정")
        self.assertEqual(self.window.inspector_mode.text(), "피봇 보정")
        self.assertFalse(self.window.operation_panel.isVisible())
        self.assertTrue(original.rect().contains(original.image_rect()))
        self.assertGreater(original.display_scale(), 0)
        self.assertEqual(self.window.checked_layers(), ["Character"])
        self.assertEqual(tag.checkState(0), Qt.CheckState.Checked)
        self.assertEqual(self.window.frame.value(), 1)
        self.assertTrue(self.window.frame_bar.isVisible())
        self.assertTrue(self.window.analysis_button.isVisible())
        self.assertTrue(self.window.batch.isVisible())
        if capture:
            self.window.set_theme(False)
            self.assertTrue(self.window.grab().save(str(Path(capture) / "aseprite-compact-light.png")))
            self.window.set_theme(True)
        if os.environ.get("PIVOT_CAPTURE_DIR"):
            self.window.set_theme(False)
            self.capture("aseprite-inspector-light.png")
            self.window.set_theme(True)
        self.window.compact_toggle.click()
        self.app.processEvents()
        self.assertEqual(self.window.option_title.text(), "보정 옵션")
        self.assertTrue(self.window.operation_panel.isVisible())
        self.window.resize(1, 1)
        QTest.qWait(30)
        self.capture("aseprite-minimum.png")
        self.window.set_zoom(1)
        canvas = self.window.canvases[0]
        self.assertAlmostEqual(canvas.image_rect().width() * canvas.devicePixelRatioF(),
                               canvas.image.width(), delta=1)
        self.window.ase_x.setValue(3)
        self.assertFalse(self.window.result_button.isChecked())
        self.assertNotIn(str(sprite.resolve()), self.window.outputs)

        second = self.directory / "Unconfigured.aseprite"
        second.write_bytes(sprite.read_bytes())
        self.drop([second])
        self.window.file_search.setText("Scout")
        self.assertIn("체크 2개", self.window.batch.text())
        summary = []
        self.dismiss_dialog("피봇 복사본 사전 점검", "확정 · 1개 저장", summary)
        self.window.run_pivot_batch()
        self.wait(lambda: "일괄 피봇 복사본 · 저장 1개" in self.window.status.text())
        self.assertIn("제외 1개", self.window.status.text())
        self.assertIn("체크 파일 2개 · 검색으로 숨겨진 1개 포함", summary[0])
        self.assertFalse(second.with_name("Unconfigured_pivot.aseprite").exists())
        self.dismiss_dialog("피봇 복사본 사전 점검", "확정 · 2개 저장", radio="기본값 필요 파일도 포함")
        with patch.object(self.window, "confirm", return_value=True):
            self.window.run_pivot_batch()
            self.wait(lambda: "일괄 피봇 복사본 · 저장 2개" in self.window.status.text())
        self.assertTrue(second.with_name("Unconfigured_pivot.aseprite").is_file())

        self.window.ase_operation.setCurrentIndex(1)
        self.assertEqual(self.window.ase_x.value(), 0)
        self.window.ase_x.setValue(2)
        self.window.ase_suffix.setText("_shift_{dx}")
        self.window.set_file_checks(False)
        self.window.lists[1].item(0).setCheckState(Qt.CheckState.Checked)
        with patch.object(self.window, "confirm", return_value=True):
            self.window.run_copy()
        self.wait(lambda: "이미지 위치 이동 · 저장 1개" in self.window.status.text())
        self.assertTrue(sprite.with_name(f"{sprite.stem}_shift_2.aseprite").is_file())
        self.assertEqual(sha256(sprite.read_bytes()).digest(), source_hash)
        self.window.ase_operation.setCurrentIndex(0)
        self.assertEqual(self.window.ase_x.value(), 3)

    def dismiss_dialog(self, title, button_text, summary=None, radio=None):
        timer = QTimer(self.window, interval=25)
        deadline = monotonic() + 10

        def dismiss():
            if monotonic() > deadline:
                timer.stop()
                dialog = self.app.activeModalWidget()
                if isinstance(dialog, QDialog) and dialog.windowTitle() == title:
                    dialog.reject()
                return
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QDialog) and dialog.windowTitle() == title:
                for choice in dialog.findChildren(QRadioButton):
                    if radio and radio in choice.text():
                        choice.setChecked(True)
                for button in dialog.findChildren(QPushButton):
                    if button_text in button.text() and button.isEnabled():
                        timer.stop()
                        if summary is not None:
                            summary.append("\n".join(widget.text() for widget in dialog.findChildren(QLabel)))
                        button.click()
                        return

        timer.timeout.connect(dismiss)
        timer.start()
