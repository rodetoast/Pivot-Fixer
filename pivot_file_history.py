"""Bounded, session-only history of verified file writes."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path

from pivot_files import fingerprint, publish_new, staged_output


@dataclass
class FileChange:
    path: Path
    data: bytes
    current: tuple
    backup: Path | None
    backup_hash: str | None
    serial: int

    def apply(self, *, redo):
        try:
            if self.path.is_symlink():
                return "대상 경로가 바뀌었습니다."
            if self.backup:
                if self.backup.is_symlink():
                    return "백업 경로가 바뀌었습니다."
                with self.backup.open("rb") as stream:
                    original = stream.read(FileHistory.LIMIT + 1)
                if len(original) > FileHistory.LIMIT:
                    return "백업이 세션 이력 크기 한도를 초과합니다."
                if sha256(original).hexdigest() != self.backup_hash:
                    return "백업이 변경되었습니다."
            if not self.backup and not redo:
                if fingerprint(self.path) != self.current:
                    return "파일이 외부에서 변경되었습니다."
                self.path.unlink()
                return ""
            with staged_output(self.path) as staged:
                staged.write_bytes(self.data if redo else original)
                signature = fingerprint(staged)
                if self.backup:
                    if fingerprint(self.path) != self.current:
                        return "파일이 외부에서 변경되었습니다."
                    os.replace(staged, self.path)
                else:
                    publish_new(staged, self.path)
                self.current = signature
            return ""
        except FileExistsError:
            return "같은 경로에 파일이 있어 다시 저장하지 않았습니다."
        except FileNotFoundError:
            return "대상 또는 백업 파일이 없습니다."
        except OSError:
            return "파일에 접근할 수 없습니다."


class FileHistory:
    LIMIT = 64 * 1024 * 1024
    MAX_ENTRIES = 50

    def __init__(self):
        self.undo = []
        self.redo = []
        self.serial = 0

    def snapshot(self, staged):
        signature = fingerprint(staged)
        if signature[2] > self.LIMIT:
            return None, signature
        with staged.open("rb") as stream:
            data = stream.read(self.LIMIT + 1)
        if sha256(data).hexdigest() != signature[-1] or fingerprint(staged) != signature:
            raise OSError("Saved output changed before history capture")
        return data, signature

    def record(self, path, snapshot, backup=None, before=None):
        self.redo.clear()
        data, signature = snapshot
        path = Path(path)
        if data is None or (backup is not None and before[2] > self.LIMIT):
            if backup is not None:
                self.undo[:] = [item for item in self.undo if item.path != path]
            return
        self.serial += 1
        self.undo.append(FileChange(path, data, signature, backup, before[-1] if before else None, self.serial))
        while len(self.undo) > self.MAX_ENTRIES or self.retained_bytes > self.LIMIT:
            self.undo.pop(0)

    @property
    def retained_bytes(self):
        return sum(len(item.data) for stack in (self.undo, self.redo) for item in stack)

    def apply(self, *, redo=False):
        src, dst = (self.redo, self.undo) if redo else (self.undo, self.redo)
        item = src[-1]
        error = item.apply(redo=redo)
        if not error:
            dst.append(src.pop())
            if item.backup:
                for earlier in reversed(src):
                    if earlier.path == item.path:
                        if earlier.current[-1] == item.current[-1]:
                            earlier.current = item.current
                        break
        return item.path, error
