import ast
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from pivot_aseprite import AsepriteEngine
from pivot_diagnostics import configure_logging, logger, read_recent_events
from pivot_png import process_image, save_png, undo_created_file
from pivot_settings import SettingsStore

BASE = "c1300de4b7b04d86b28bfa70e1a937aad736b5a0"
OPTIONS = dict(h_align=True, trim_margin_x=False, offset_x=0, offset_y=0,
               flip_h=False, flip_v=False, rotate_angle="0", transform_order="before")


def baseline_class(names, globals_for_methods):
    source = subprocess.check_output(["git", "show", f"{BASE}:main.py"], encoding="utf-8")
    node = next(item for item in ast.parse(source).body if isinstance(item, ast.ClassDef))
    node.body = [item for item in node.body if isinstance(item, ast.FunctionDef) and item.name in names]
    scope = dict(globals_for_methods)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<v0.3.3>", "exec"), scope)
    return scope[node.name]


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)


class PngTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.source = self.directory / "sprite.png"
        with Image.new("RGBA", (5, 7)) as image:
            image.putpixel((1, 2), (200, 90, 0, 128))
            image.putpixel((2, 4), (0, 90, 200, 255))
            image.save(self.source)

    def test_pixels_against_operating_baseline(self):
        legacy = baseline_class({"process_image", "get_alpha_bbox", "apply_transformations"},
                                {"Image": Image})()
        with Image.open(self.source) as sample:
            for image in (sample, Image.new("RGBA", (7, 2)), sample.convert("RGB")):
                cases = itertools.product((False, True), (False, True), ("before", "after"),
                                          (0, 90, 180, 270), ((0, 0), (-3, 5)))
                for aligned, trim, order, angle, (x, y) in cases:
                    opts = dict(OPTIONS, h_align=aligned, trim_margin_x=trim, transform_order=order,
                                rotate_angle=f"{angle}\uB3C4", flip_h=not aligned, flip_v=trim,
                                offset_x=x, offset_y=y)
                    with legacy.process_image(image, opts) as expected, process_image(image, opts) as actual:
                        self.assertEqual((expected.size, expected.tobytes()), (actual.size, actual.tobytes()))

    def test_collision_and_undo_only_owned_output(self):
        existing = self.directory / "sprite_pivotfix.png"
        existing.write_bytes(b"keep")
        before = self.source.read_bytes()
        result = save_png(self.source, self.source.name, OPTIONS)
        self.assertEqual(result.status, "saved")
        self.assertEqual(result.output_path.name, "sprite_pivotfix_001.png")
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(undo_created_file(result.created), "removed")
        result = save_png(self.source, self.source.name, OPTIONS)
        result.output_path.write_bytes(b"edited externally")
        self.assertEqual(undo_created_file(result.created), "changed")
        self.assertEqual(result.output_path.read_bytes(), b"edited externally")

    def test_overwrite_backup_and_failed_rename_collision(self):
        target = self.directory / "rename.png"
        target.write_bytes(b"keep")
        before = self.source.read_bytes()
        fail = save_png(self.source, target.name, OPTIONS, overwrite=True)
        self.assertEqual(fail.status, "failed")
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertEqual(self.source.read_bytes(), before)
        result = save_png(self.source, self.source.name, OPTIONS, overwrite=True)
        self.assertEqual(result.status, "saved")
        self.assertEqual(result.backup_path.read_bytes(), before)
        self.assertIsNone(result.created)

    def test_failed_write_keeps_source_and_leaves_no_undo(self):
        before = self.source.read_bytes()
        with patch.object(Image.Image, "save", side_effect=OSError("injected disk failure")):
            result = save_png(self.source, self.source.name, OPTIONS, overwrite=True)
        self.assertEqual(result.status, "failed")
        self.assertIsNone(result.created)
        self.assertEqual(list(self.directory.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), before)

    def test_no_change_returns_no_output(self):
        with Image.open(self.source) as image, process_image(image, OPTIONS) as normalized:
            normalized.save(self.directory / "normalized.png")
        target = self.directory / "normalized.png"
        self.assertEqual(save_png(target, target.name, OPTIONS).status, "unchanged")

    def test_png_cli_reports_verified_copy(self):
        env = dict(os.environ, LOCALAPPDATA=str(self.directory / "isolated"))
        result = subprocess.run([sys.executable, "pivot_cli.py", "png", str(self.source)],
                                capture_output=True, text=True, env=env, check=True)
        payload = json.loads(result.stdout)
        with Image.open(payload["output_path"]) as output, Image.open(self.source) as original:
            with process_image(original, OPTIONS) as expected:
                self.assertEqual(output.tobytes(), expected.tobytes())


class SettingsTests(WorkspaceTest):
    def test_legacy_preserved_and_current_preferred(self):
        legacy = self.directory / "legacy.json"
        legacy.write_text('{"aseprite_path": "old", "other": 123}', encoding="utf-8")
        before = legacy.read_bytes()
        store = SettingsStore(self.directory / "new" / "settings.json", [legacy])
        value, status = store.read()
        self.assertEqual(status, "legacy")
        value["aseprite_path"] = "new"
        store.save(value)
        self.assertEqual(store.read(), ({"aseprite_path": "new", "other": 123}, "configured"))
        self.assertEqual(legacy.read_bytes(), before)

    def test_invalid_settings_are_preserved(self):
        path = self.directory / "settings.json"
        path.write_bytes(b"{invalid")
        store = SettingsStore(path)
        self.assertEqual(store.read()[1], "unreadable")
        with self.assertRaises(ValueError):
            store.save({"aseprite_path": "new"})
        self.assertEqual(path.read_bytes(), b"{invalid")

    def test_diagnostics_does_not_create_data_dir(self):
        scope = self.directory / "isolated"
        result = subprocess.run([sys.executable, "pivot_cli.py", "diagnostics"], check=True,
                                capture_output=True, text=True, env=dict(os.environ, LOCALAPPDATA=str(scope)))
        self.assertEqual(json.loads(result.stdout)["aseprite_host"], "unverified")
        self.assertFalse(scope.exists())


class HostMockTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        exe = self.directory / "aseprite.exe"
        exe.touch()
        self.engine = AsepriteEngine(exe, timeout=1)
        self.sprite = self.directory / "sprite.aseprite"
        self.sprite.write_bytes(b"original")

    def test_timeout_and_log_redaction(self):
        handlers = set(logger.handlers)
        self.assertTrue(configure_logging(self.directory))
        try:
            with patch("pivot_aseprite.subprocess.run", side_effect=subprocess.TimeoutExpired(["secret"], 1)) as run:
                self.assertEqual(self.engine.run_aseprite_cli(["private-file"]),
                                 (False, "Aseprite CLI timed out"))
                self.assertEqual(run.call_args.kwargs["timeout"], 1)
            report = read_recent_events(self.directory)
            payload = json.loads(report)
            self.assertEqual(payload["code"], "HOST_TIMEOUT")
            self.assertNotIn("private-file", report)
            self.assertNotIn("secret", report)
        finally:
            for output in set(logger.handlers) - handlers:
                logger.removeHandler(output)
                output.close()

    def test_no_output_even_on_success_preserves_original(self):
        with patch.object(self.engine, "run_aseprite_cli", return_value=(True, "")):
            result = self.engine.run_aseprite_layer_move([self.sprite], 1, 0, ["Body"], "all", [], "overwrite", "")[0]
        self.assertFalse(result["ok"])
        self.assertEqual(self.sprite.read_bytes(), b"original")
        self.assertFalse((self.directory / "_aseprite_backup").exists())

    def test_invalid_pivot_json_leaves_no_copy(self):
        def cli(args):
            for arg in args:
                if arg.startswith("result_path="):
                    Path(arg.split("=", 1)[1]).write_text("[]")
            return True, ""
        with patch.object(self.engine, "run_aseprite_cli", side_effect=cli):
            result = self.engine.run_aseprite_pivot_apply_copy(self.sprite, ["Body"], "all", [])
        self.assertFalse(result["ok"])
        self.assertFalse((self.directory / "sprite_pivot.aseprite").exists())


@unittest.skipUnless(os.environ.get("PIVOT_TEST_ASEPRITE"), "Aseprite integration host not selected")
class RealAsepriteTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.engine = AsepriteEngine(os.environ["PIVOT_TEST_ASEPRITE"], timeout=15)
        self.sprite = self.directory / "sprite sample.aseprite"
        script = self.directory / "fixture.lua"
        script.write_text("""
local sprite = Sprite(16, 16)
local layer = sprite.layers[1]
layer.name = "Body"
local image = Image(2, 2, ColorMode.RGB)
image:clear(Color{r=220,g=30,b=10,a=255})
sprite:newCel(layer, 1, image, Point(3, 4))
sprite:newEmptyFrame()
sprite:newCel(layer, 2, image, Point(6, 9))
local tag = sprite:newTag(1, 1)
tag.name = "first"
sprite:saveAs(app.params["out"])
""", encoding="utf-8")
        ok, log = self.engine.run_aseprite_cli(["--script-param", f"out={self.sprite}", "--script", script])
        self.assertTrue(ok, log)
        self.assertTrue(self.sprite.is_file())
        self.source_hash = sha256(self.sprite.read_bytes()).digest()

    def assert_source_preserved(self):
        self.assertEqual(sha256(self.sprite.read_bytes()).digest(), self.source_hash)

    def frame_bbox(self, path, frame):
        import shutil

        preview = self.engine.export_aseprite_preview_png_with_visible_layers(path, frame, ["Body"])
        self.assertIsNotNone(preview)
        try:
            with Image.open(preview) as image:
                return image.convert("RGBA").getchannel("A").getbbox()
        finally:
            shutil.rmtree(Path(preview).parent)

    def test_tag_pivot_matches_baseline_and_reopened_pixels(self):
        import tempfile
        from types import SimpleNamespace

        meta = self.engine.inspect_aseprite_file(self.sprite)
        self.assertEqual((meta["width"], meta["height"], meta["frames"]), (16, 16, 2))
        self.assertEqual(meta["tags"][0]["name"], "first")
        baseline = baseline_class({"analyze_aseprite_pivot", "create_aseprite_pivot_analyze_lua",
                                   "create_temp_lua_script"}, {"os": os, "tempfile": tempfile, "json": json})()
        baseline.aseprite_path = SimpleNamespace(get=lambda: self.engine.exe_path)
        baseline.validate_aseprite_path = self.engine.validate_aseprite_path
        baseline.run_aseprite_cli = self.engine.run_aseprite_cli
        args = (str(self.sprite), ["Body"], "tags", [(1, 1)])
        options = dict(fix_y=False)
        analysis = self.engine.analyze_aseprite_pivot(*args, **options)
        self.assertTrue(analysis["ok"], analysis)
        self.assertEqual(analysis, baseline.analyze_aseprite_pivot(*args, **options))
        result = self.engine.run_aseprite_pivot_apply_copy(*args, **options)
        self.assertTrue(result["ok"], result)
        moved = analysis["per_frame"][0]
        self.assertEqual((moved["dx"], moved["dy"]), (4, 0))
        self.assertEqual(self.frame_bbox(result["output_path"], 1), (7, 4, 9, 6))
        self.assertEqual(self.frame_bbox(result["output_path"], 2), (6, 9, 8, 11))
        self.assertEqual(self.engine.inspect_aseprite_file(result["output_path"])["tags"], meta["tags"])
        self.assert_source_preserved()

    def test_clipping_blocks_publish_and_move_layer_respects_range(self):
        clipped = self.engine.run_aseprite_pivot_apply_copy(self.sprite, ["Body"], "all", [], offset_x=100)
        self.assertTrue(clipped["clipped_blocked"], clipped)
        self.assertNotIn("output_path", clipped)
        self.assertFalse(list(self.directory.glob("*_pivot.aseprite")))
        self.assert_source_preserved()
        args = ([self.sprite], 2, -1, ["Body"], "tags", [(1, 1)])
        copied = self.engine.run_aseprite_layer_move(*args, "copy", "_move")[0]
        self.assertTrue(copied["ok"], copied)
        self.assertEqual(self.frame_bbox(copied["output_path"], 1), (5, 3, 7, 5))
        self.assertEqual(self.frame_bbox(copied["output_path"], 2), (6, 9, 8, 11))
        self.assert_source_preserved()
        overwritten = self.engine.run_aseprite_layer_move(*args, "overwrite", "")[0]
        self.assertTrue(overwritten["ok"], overwritten)
        self.assertEqual(sha256(Path(overwritten["backup_path"]).read_bytes()).digest(), self.source_hash)
        self.assertEqual(self.frame_bbox(self.sprite, 1), (5, 3, 7, 5))


if __name__ == "__main__":
    unittest.main()
