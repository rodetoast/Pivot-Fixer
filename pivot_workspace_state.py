"""UI-neutral document settings and Aseprite batch preflight for Qt."""
from dataclasses import dataclass, field

from PIL import Image


def png_defaults():
    return dict(offset_x=0, offset_y=0, h_align=True, trim_margin_x=False, flip_h=False,
                flip_v=False, rotate_angle="0도", transform_order="before")


@dataclass
class AseOptions:
    visible: set
    editable: set
    tags: set = field(default_factory=set)
    scope: str = "tags"
    frame: int = 1
    move_x: int = 0
    move_y: int = 0
    pivot_x: int = 0
    pivot_y: int = 0
    fix_x: bool = True
    fix_y: bool = True
    move_suffix: str = "_move"
    pivot_suffix: str = "_pivot"
    move_save: str = "copy"


def initial_ase_options(metadata):
    return AseOptions({row["path"] for row in metadata["layers"] if row["isVisible"]},
                      {row["path"] for row in metadata["layers"] if not row["isGroup"]})


def suffix_pattern(text, default, x, y):
    return (text.strip() or default).replace("{dx}", str(x)).replace("{dy}", str(y))


def selected_tags(options, metadata):
    return [tag for index, tag in enumerate(metadata["tags"]) if index in options.tags]


def ase_arguments(options, metadata, *, pivot):
    drawable = {row["path"] for row in metadata["layers"] if not row["isGroup"]}
    layers = sorted(options.editable & drawable)
    if not layers:
        raise ValueError("수정할 레이어를 체크하세요.")
    ranges = [(tag["fromFrame"], tag["toFrame"]) for tag in selected_tags(options, metadata)]
    if options.scope == "tags" and not ranges:
        raise ValueError("적용할 태그를 체크하세요.")
    if pivot and not (options.fix_x or options.fix_y):
        raise ValueError("보정할 축을 선택하세요.")
    return layers, options.scope, ranges if options.scope == "tags" else []


def pivot_kwargs(options):
    return dict(offset_x=options.pivot_x, offset_y=options.pivot_y, fix_x=options.fix_x,
                fix_y=options.fix_y)


def plan_pivot(engine, entries, fallback):
    plans = []
    for path, metadata, options in entries:
        notes = []
        if metadata is None:
            metadata = engine.inspect_aseprite_file(path)
            notes.append("파일 정보 확인")
        if metadata is None:
            plans.append((path, None, None, notes, "파일 정보를 읽을 수 없습니다."))
            continue
        if options is None:
            options = initial_ase_options(metadata)
            options.scope = "all"
            options.pivot_x, options.pivot_y = fallback.pivot_x, fallback.pivot_y
            options.fix_x, options.fix_y = fallback.fix_x, fallback.fix_y
            options.pivot_suffix = fallback.pivot_suffix
            notes.append("현재 피봇 옵션 · 모든 수정 레이어 · 모든 프레임 사용")
        try:
            args = ase_arguments(options, metadata, pivot=True)
        except ValueError as exc:
            plans.append((path, None, None, notes, str(exc)))
        else:
            kwargs = pivot_kwargs(options)
            kwargs["suffix"] = suffix_pattern(options.pivot_suffix, "_pivot",
                                               options.pivot_x, options.pivot_y)
            plans.append((path, args, kwargs, notes, ""))
    return plans


def predict_shift(source, options, *, pivot):
    if not pivot:
        return options.move_x, options.move_y
    box = source.getchannel("A").getbbox()
    if not box:
        return 0, 0
    left, _, right, bottom = box
    return (source.width // 2 + options.pivot_x - (left + (right - left) // 2) if options.fix_x else 0,
            source.height // 2 - options.pivot_y - bottom if options.fix_y else 0)


def shifted(source, dx, dy):
    after = Image.new("RGBA", source.size)
    after.paste(source, (dx, dy))
    return after
