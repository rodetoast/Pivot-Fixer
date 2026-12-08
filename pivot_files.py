"""Safe publishing and backup helpers shared by both engines."""
from contextlib import contextmanager
from hashlib import file_digest
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def same_path(left, right):
    return os.path.normcase(os.path.realpath(left)) == os.path.normcase(os.path.realpath(right))


def fingerprint(path):
    path = Path(path)
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        digest = file_digest(stream, "sha256").hexdigest()
        after = path.stat()
    identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    if identity(before) != identity(after):
        raise OSError("File changed during inspection")
    return (*identity(after), digest)


@contextmanager
def staged_output(target):
    target = Path(target)
    with TemporaryDirectory(prefix=".pivot-fixer-", dir=target.parent, ignore_cleanup_errors=True) as directory:
        yield Path(directory) / target.name


def publish_new(staged, target):
    # Windows rename fails on collision. POSIX rename would overwrite.
    if os.name == "nt":
        os.rename(staged, target)
    else:
        os.link(staged, target)


def copy_candidates(target, forbidden=None):
    target = Path(target)
    for index in range(10000):
        candidate = target if not index else target.with_name(f"{target.stem}_{index:03d}{target.suffix}")
        if forbidden is None or not same_path(candidate, forbidden):
            yield candidate


def planned_copy(target, *, forbidden):
    """Read the current collision state without creating or reserving a file."""
    for candidate in copy_candidates(target, forbidden):
        if not os.path.lexists(candidate):
            return candidate
    raise FileExistsError("No unique output name available")


def publish_copy(staged, target, *, forbidden=None):
    for candidate in copy_candidates(target, forbidden):
        try:
            publish_new(staged, candidate)
            return candidate
        except FileExistsError:
            continue
    raise FileExistsError("No unique output name available")


def backup_source(source, directory_name):
    source = Path(source)
    directory = source.parent / directory_name
    directory.mkdir(exist_ok=True)
    with staged_output(directory / source.name) as staged:
        shutil.copy2(source, staged)
        return publish_copy(staged, directory / source.name)


def safe_filename(name):
    if not name or name in {".", ".."} or any(char in name for char in '/\\:*?"<>|\0'):
        raise ValueError("Invalid output filename")
    if name.endswith((" ", ".")) or getattr(os.path, "isreserved", lambda _: False)(name):
        raise ValueError("Invalid output filename")
    return name
