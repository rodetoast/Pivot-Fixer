from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from pivot_file_history import FileHistory
from pivot_png import save_png
from pivot_workspace_state import png_defaults


class FileHistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "source.png"
        im = Image.new("RGBA", (16, 16))
        im.paste((1, 2, 3, 255), (2, 2, 6, 7))
        im.save(self.path)
        self.original = self.path.read_bytes()
        self.options = dict(png_defaults(), offset_y=2)
        self.history = FileHistory()

    def test_copy_collision_external_change_and_exact_redo(self):
        result = save_png(self.path, "copy.png", self.options, history=self.history)
        self.assertEqual(result.status, "saved")
        output = result.output_path
        saved = output.read_bytes()
        self.assertEqual(self.history.apply(), (output, ""))
        self.assertFalse(output.exists())
        output.write_bytes(b"an external file")
        self.assertTrue(self.history.apply(redo=True)[1])
        self.assertEqual(output.read_bytes(), b"an external file")
        output.unlink()
        self.assertEqual(self.history.apply(redo=True), (output, ""))
        self.assertEqual(output.read_bytes(), saved)
        output.write_bytes(b"external replacement")
        self.assertTrue(self.history.apply()[1])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_overwrite_backup_and_exact_redo_with_repeated_saves(self):
        first = save_png(self.path, self.path.name, self.options, overwrite=True, history=self.history)
        intermediate = self.path.read_bytes()
        second = save_png(self.path, self.path.name, dict(self.options, offset_y=4),
                          overwrite=True, history=self.history)
        saved = self.path.read_bytes()
        self.assertEqual((first.status, second.status), ("saved", "saved"))
        self.assertEqual(self.history.apply()[1], "")
        self.assertEqual(self.path.read_bytes(), intermediate)
        self.assertEqual(self.history.apply()[1], "")
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.history.apply(redo=True)[1], "")
        self.assertEqual(self.history.apply(redo=True)[1], "")
        self.assertEqual(self.path.read_bytes(), saved)
        second.backup_path.write_bytes(b"damaged backup")
        self.assertTrue(self.history.apply()[1])
        self.assertEqual(self.path.read_bytes(), saved)
