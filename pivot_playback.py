"""Bounded read-only frame blocks for the Qt animation viewer."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from pivot_aseprite import AsepriteEngine
from pivot_files import fingerprint
from pivot_workspace_state import predict_shift, selected_tags, shifted

FRAME_MEMORY = 32 * 1024 * 1024


def block_length(width, height):
    return max(1, min(12, 8192 // width, FRAME_MEMORY // (16 * width * height)))


def duration_ms(info, frame):
    durations = info.get("durations_ms", [])
    value = durations[frame - 1] if 1 <= frame <= len(durations) else 0
    return max(1, value) if isinstance(value, int) and value > 0 else 100


def stamp(path):
    value = Path(path).stat()
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def read_frame_pairs(host, path, first, last, info, options, pivot, exact, output, signature, source_stamp):
    size = info["width"], info["height"]
    width, height = size
    if width * height * 16 > FRAME_MEMORY:
        raise ValueError("캔버스가 재생 메모리 한도를 초과합니다. 프레임 탐색을 이용하세요.")
    visible = tuple(sorted(options.visible))
    engine = AsepriteEngine(host, timeout=12)

    def verify():
        if stamp(path) != source_stamp:
            raise OSError("재생 중 원본이 변경되었습니다.")
        if output and (Path(output).is_symlink() or fingerprint(output) != signature):
            raise OSError("저장된 결과가 변경되었습니다.")

    def sheet(document, target):
        if not visible:
            return Image.new("RGBA", (width * count, height))
        args = ["--frame-range", f"{first - 1},{last - 1}"]
        for layer in visible:
            args += ["--layer", layer]
        args += [document, "--sheet-type", "horizontal",
                 "--sheet", str(target)]
        ok, reason = engine.run_aseprite_cli(args)
        if not ok or not target.is_file():
            raise ValueError("재생 프레임을 읽지 못했습니다." if not reason else reason)
        with Image.open(target) as image:
            if image.size != (width * count, height):
                raise ValueError(f"재생 시트 크기 불일치: {image.width}×{image.height}, "
                                 f"예상 {width * count}×{height}")
            return image.convert("RGBA")

    verify()
    count = last - first + 1
    tags = selected_tags(options, info)
    pairs = {}
    with TemporaryDirectory(prefix="pivot-playback-") as tmp, ExitStack() as images:
        before = images.enter_context(sheet(path, Path(tmp) / "source.png"))
        after = images.enter_context(sheet(output, Path(tmp) / "saved.png")) if output else None
        for i, frame in enumerate(range(first, last + 1)):
            rect = i * width, 0, (i + 1) * width, height
            source = before.crop(rect)
            if after is not None:
                result = after.crop(rect)
            else:
                covered = options.scope == "all" or any(tag["fromFrame"] <= frame <= tag["toFrame"] for tag in tags)
                offset = exact.get(frame)
                delta = (offset if offset is not None else predict_shift(source, options, pivot=pivot)) if covered else (0, 0)
                result = shifted(source, *delta)
            pairs[frame] = (source, result)
    verify()
    return pairs
