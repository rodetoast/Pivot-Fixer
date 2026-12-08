"""Pillow pixel processing and headless PNG jobs."""
from dataclasses import dataclass
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PIL import Image

from pivot_diagnostics import event
from pivot_files import (backup_source, fingerprint, publish_copy, publish_new,
                         safe_filename, same_path, staged_output)


def get_alpha_bbox(img):
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return img.split()[-1].getbbox()

def apply_transformations(img, flip_h, flip_v, rot_val):
    if flip_h:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    if flip_v:
        img = img.transpose(Image.FLIP_TOP_BOTTOM)

    if "90도" in rot_val:
        img = img.transpose(Image.ROTATE_270)
    elif "180도" in rot_val:
        img = img.transpose(Image.ROTATE_180)
    elif "270도" in rot_val:
        img = img.transpose(Image.ROTATE_90)

    return img

def process_image(img, s):
    if img.mode != "RGBA":
        img = img.convert("RGBA")

    if s["transform_order"] == "before":
        img = apply_transformations(img, s["flip_h"], s["flip_v"], s["rotate_angle"])

    W, H = img.size
    bbox = get_alpha_bbox(img)

    if bbox is None:
        left, upper, right, lower = 0, 0, W, H
        crop_img = img.copy()
    else:
        left, upper, right, lower = bbox
        crop_img = img.crop(bbox)

    cW, cH = crop_img.size

    if s["h_align"]:
        rel_x = -(cW // 2) + s["offset_x"]
    else:
        rel_x = left - (W // 2) + s["offset_x"]

    rel_y = -cH - s["offset_y"]

    need_left = max(0, -rel_x)
    need_right = max(0, rel_x + cW)
    need_top = max(0, -rel_y)
    need_bottom = max(0, rel_y + cH)

    if not s.get("trim_margin_x", False):
        # 기본 모드: 정사각형 캔버스 강제
        half_size = max(need_left, need_right, need_top, need_bottom)
        nW = half_size * 2
        nH = half_size * 2
    else:
        # 여백 최소화 모드: 세로는 안정 높이 유지, 가로는 필요한 만큼만 할당 (직사각형 가능)
        half_h = max(need_left, need_right, need_top, need_bottom)
        half_w = max(need_left, need_right)
        nW = half_w * 2
        nH = half_h * 2

    nW = max(nW, 2)
    nH = max(nH, 2)

    if nW % 2 != 0:
        nW += 1
    if nH % 2 != 0:
        nH += 1

    pivot_x = nW // 2
    pivot_y = nH // 2

    paste_x = pivot_x + rel_x
    paste_y = pivot_y + rel_y

    new_img = Image.new("RGBA", (nW, nH), (0, 0, 0, 0))
    new_img.paste(crop_img, (paste_x, paste_y))

    if s["transform_order"] == "after":
        new_img = apply_transformations(new_img, s["flip_h"], s["flip_v"], s["rotate_angle"])

    return new_img


@dataclass(frozen=True)
class CreatedFile:
    path: Path
    signature: tuple


@dataclass(frozen=True)
class PngResult:
    status: str
    output_path: Path | None = None
    backup_path: Path | None = None
    created: CreatedFile | None = None
    error: str = ""


def png_save_target(source, target_name, *, output_dir=None, overwrite=False):
    source = Path(source).absolute()
    safe_filename(target_name)
    directory = source.parent if overwrite or output_dir is None else Path(output_dir).absolute()
    target = directory / target_name
    if not overwrite and target_name == source.name:
        return target.with_name(f"{target.stem}_pivotfix.png")
    return target


def save_png(source, target_name, options, *, output_dir=None, overwrite=False, history=None):
    source = Path(source).absolute()
    backup = None
    start = monotonic()
    job = uuid4().hex

    def finish(status, output=None, created=None, error=""):
        event("png.save", status, job_id=job, elapsed_ms=round((monotonic() - start) * 1000),
              backup=backup is not None, code=status.upper())
        return PngResult(status, output, backup, created, error)

    try:
        target = png_save_target(source, target_name, output_dir=output_dir, overwrite=overwrite)
        if overwrite and source.is_symlink():
            raise OSError("Cannot overwrite a symbolic link")
        signature = fingerprint(source)
        with Image.open(source) as image, process_image(image, options) as result:
            if target_name == source.name and result.size == image.size:
                with image.convert("RGBA") as rgba:
                    if rgba.tobytes() == result.tobytes():
                        return finish("unchanged")
            image.close()
            with staged_output(target) as staged:
                result.save(staged, "PNG")
                with Image.open(staged) as check:
                    check.load()
                    if check.mode != "RGBA" or check.size != result.size or check.tobytes() != result.tobytes():
                        raise ValueError("PNG verification failed")
                if fingerprint(source) != signature:
                    raise OSError("Source changed during processing")
                snapshot = history.snapshot(staged) if history else None
                if not overwrite:
                    created_signature = fingerprint(staged)
                    output = publish_copy(staged, target, forbidden=source)
                    if history:
                        history.record(output, snapshot)
                    return finish("saved", output, CreatedFile(output, created_signature))
                backup = backup_source(source, "_pivotfix_backup")
                if fingerprint(source) != signature:
                    raise OSError("Source changed before replacement")
                if same_path(source, target):
                    os.replace(staged, target)
                    if history:
                        history.record(target, snapshot, backup, signature)
                else:
                    publish_new(staged, target)
                    try:
                        source.unlink()
                    except OSError:
                        return finish("partial", target, error="Saved output; could not remove old original.")
                    if history:
                        history.redo.clear()
                return finish("saved", target)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return finish("failed", error=str(exc))


def undo_created_file(record):
    if record.path.is_symlink():
        return "changed"
    try:
        if fingerprint(record.path) != record.signature:
            return "changed"
        record.path.unlink()
        return "removed"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "failed"
