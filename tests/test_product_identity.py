"""Focused, isolated checks for display branding and the shipped icon files."""
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

if find_spec("PySide6") is None:
    raise unittest.SkipTest("Qt development requirements are optional")

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QTabWidget

from pivot_diagnostics import APP_ID, VERSION, user_data_dir
from pivot_identity import PRODUCT_ICO, PRODUCT_NAME, PRODUCT_PNG
from pivot_qt import PivotWorkspace, configure_application_identity
from pivot_settings import SettingsStore


SIZES = (16, 24, 32, 48, 64, 128, 256)


class ProductIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        configure_application_identity(cls.app)

    def test_approved_rgba_and_ico_frames(self):
        reference = PRODUCT_PNG.parents[2] / "docs/design-references/product-identity-01/sprite-pivot-master.png"
        with Image.open(reference) as approved, Image.open(PRODUCT_PNG) as png, Image.open(PRODUCT_ICO) as ico:
            self.assertEqual(approved.mode, "RGBA")
            self.assertEqual(approved.size, (1254, 1254))
            self.assertEqual(png.mode, "RGBA")
            self.assertEqual(png.size, (256, 256))
            self.assertEqual(png.tobytes(), approved.resize(png.size, Image.Resampling.LANCZOS).tobytes())
            self.assertEqual(ico.ico.sizes(), {(size, size) for size in SIZES})
            self.assertEqual(ico.ico.getimage((256, 256)).convert("RGBA").tobytes(), png.tobytes())
            for n in SIZES:
                alpha = ico.ico.getimage((n, n)).convert("RGBA").getchannel("A")
                self.assertLessEqual(alpha.getpixel((0, 0)), 4)
                left, top, right, bottom = alpha.getbbox()
                self.assertLessEqual(max(left, top, n - right, n - bottom), 1)

    def test_final_icon_loads_on_workspace_and_dialog(self):
        sizes = {(size.width(), size.height()) for size in self.app.windowIcon().availableSizes()}
        self.assertEqual(sizes, {(n, n) for n in SIZES})
        with TemporaryDirectory(prefix="sprite-pivot-icon-") as directory:
            store = SettingsStore(Path(directory) / "pivot_fixer_settings.json")
            with patch("pivot_qt.default_store", return_value=store):
                window = PivotWorkspace()
                try:
                    window.show()
                    QTest.qWait(50)
                    self.check_window_icon(window)
                    dialog = QDialog(window)
                    dialog.setWindowTitle(PRODUCT_NAME)
                    dialog.show()
                    QTest.qWait(50)
                    self.check_window_icon(dialog)
                    dialog.close()
                finally:
                    window.close()

    def test_workspace_dialogs_and_legacy_settings(self):
        self.assertEqual(self.app.applicationDisplayName(), PRODUCT_NAME)
        self.assertEqual(self.app.applicationName(), "Pivot Fixer")
        self.assertEqual(self.app.applicationVersion(), "v0.4.0")
        self.assertEqual(APP_ID, "pivot-fixer")
        self.assertEqual(VERSION, "v0.4.0")
        self.assertEqual(user_data_dir().name, APP_ID)
        with TemporaryDirectory(prefix="sprite-pivot-identity-") as directory:
            path = Path(directory) / "pivot_fixer_settings.json"
            store = SettingsStore(path)
            legacy = {"aseprite_path": "", "qt_workspace": {"opacity": 88, "dark": True}}
            store.save(legacy)
            with patch("pivot_qt.default_store", return_value=store):
                window = PivotWorkspace()
                try:
                    window.resize(1080, 720)
                    window.show()
                    QTest.qWait(70)
                    self.assertEqual(window.windowTitle(), PRODUCT_NAME)
                    self.assertIn(PRODUCT_NAME, [label.text() for label in window.findChildren(QLabel)])
                    self.assertAlmostEqual(window.windowOpacity(), 0.88, places=2)
                    for dark in (True, False):
                        window.set_theme(dark)
                        self.check_window_icon(window)
                    self.capture(window, "workspace-light.png")
                    window.set_theme(True)
                    self.check_dialog(window, window.show_help, f"도움말 - {PRODUCT_NAME}", "help-dark.png")
                    self.check_dialog(window, window.show_history, f"진단 / 작업 기록 - {PRODUCT_NAME}")
                    self.check_dialog(window, window.choose_host, f"Aseprite 연결 - {PRODUCT_NAME}")
                    self.check_dialog(window, window.show_settings, f"작업 공간 설정 - {PRODUCT_NAME}",
                                      "settings-dark.png")
                    self.assertEqual(store.read()[0]["aseprite_path"], legacy["aseprite_path"])
                    self.assertEqual(store.read()[0]["qt_workspace"]["opacity"], 88)
                finally:
                    window.close()

    def check_dialog(self, window, open_dialog, title, capture=None):
        observed = []
        errors = []
        timer = QTimer(window, interval=40)

        def check():
            dialog = self.app.activeModalWidget()
            if not isinstance(dialog, QDialog):
                return
            timer.stop()
            try:
                self.assertEqual(dialog.windowTitle(), title)
                self.check_window_icon(dialog)
                if title.startswith("작업 공간 설정"):
                    dialog.findChild(QTabWidget).setCurrentIndex(3)
                    self.assertIn(f"{PRODUCT_NAME} {VERSION} · Qt 개발 작업 공간",
                                  [label.text() for label in dialog.findChildren(QLabel)])
                if capture:
                    self.capture(dialog, capture)
                observed.append(title)
            except Exception as exc:
                errors.append(exc)
            finally:
                dialog.reject()

        timer.timeout.connect(check)
        timer.start()
        open_dialog()
        timer.stop()
        if errors:
            raise errors[0]
        self.assertEqual(observed, [title])

    def check_window_icon(self, widget):
        icon = widget.windowIcon()
        self.assertFalse(icon.isNull())
        self.assertEqual(icon.cacheKey(), self.app.windowIcon().cacheKey())
        if self.app.platformName() == "windows":
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32")
            user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.SendMessageW.restype = ctypes.c_ssize_t
            hwnd = int(widget.winId())
            text = ctypes.create_unicode_buffer(160)
            user32.GetWindowTextW(hwnd, text, len(text))
            self.assertEqual(text.value, widget.windowTitle())
            self.assertTrue(any(user32.SendMessageW(hwnd, 0x007F, size, 0) for size in (0, 1, 2)))

    def capture(self, widget, name):
        if folder := os.environ.get("SPRITE_PIVOT_CAPTURE"):
            self.app.processEvents()
            self.assertTrue(widget.grab().save(str(Path(folder) / name)))
