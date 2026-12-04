"""Read legacy settings without modifying them and save replacements atomically."""
import json
import os
from pathlib import Path
import sys

from pivot_diagnostics import event, user_data_dir
from pivot_files import staged_output


class SettingsStore:
    def __init__(self, path, legacy_paths=()):
        self.path = Path(path)
        self.legacy_paths = tuple(map(Path, legacy_paths))

    def read(self):
        for path in (self.path, *self.legacy_paths):
            try:
                with path.open(encoding="utf-8-sig") as stream:
                    value = json.load(stream)
                if not isinstance(value, dict):
                    raise ValueError("Invalid settings document")
                return value, "configured" if path == self.path else "legacy"
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                event("settings.read", "failed", code=type(exc).__name__)
                return {}, "unreadable"
        return {}, "missing"

    def save(self, value):
        if self.read()[1] == "unreadable":
            raise ValueError("Existing settings are unreadable and have been preserved")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with staged_output(self.path) as staged:
            staged.write_text(json.dumps(value, indent=4), encoding="utf-8")
            os.replace(staged, self.path)


def default_store():
    legacy = Path(__file__).with_name("pivot_fixer_settings.json")
    if getattr(sys, "frozen", False):
        return SettingsStore(user_data_dir() / legacy.name,
                             (legacy, Path(sys.executable).with_name(legacy.name)))
    return SettingsStore(legacy)
