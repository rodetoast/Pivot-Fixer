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

    def test_retention_limit_and_oversized_output(self):
        self.history.MAX_ENTRIES = 1
        first = save_png(self.path, "first.png", self.options, history=self.history)
        second = save_png(self.path, "second.png", self.options, history=self.history)
        self.assertEqual([item.path for item in self.history.undo], [second.output_path])
        self.history.LIMIT = 1
        oversized = save_png(self.path, "oversized.png", self.options, history=self.history)
        self.assertEqual(oversized.status, "saved")
        self.assertTrue(oversized.output_path.exists())
        # The older retained action is not mistaken for the unrecorded latest save.
        self.assertEqual([item.path for item in self.history.undo], [second.output_path])
        self.assertTrue(first.output_path.exists())

    def test_unrecordable_overwrite_does_not_offer_older_action_for_same_path(self):
        first = save_png(self.path, self.path.name, self.options, overwrite=True, history=self.history)
        self.assertEqual(first.status, "saved")
        self.history.LIMIT = 1
        next_result = save_png(self.path, self.path.name, dict(self.options, offset_y=4),
                               overwrite=True, history=self.history)
        self.assertEqual(next_result.status, "saved")
        self.assertFalse(self.history.undo)
        self.assertTrue(first.backup_path.exists())
        self.assertTrue(next_result.backup_path.exists())
