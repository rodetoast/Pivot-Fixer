"""Developer source entry point for diagnostics and processing without Tk."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from pivot_aseprite import AsepriteEngine
from pivot_diagnostics import APP_ID, VERSION, configure_logging, user_data_dir
from pivot_settings import default_store


def frame_range(value):
    try:
        start, end = map(int, value.split(":"))
        if 1 <= start <= end:
            return start, end
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a one-based inclusive range START:END")


def emit(result, exit_code):
    print(json.dumps(result, default=str, ensure_ascii=True))
    return exit_code


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", action="version", version=f"{APP_ID} {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("diagnostics", help="Read status without writing files or starting a host")
    png = commands.add_parser("png", help="Save a PNG copy")
    png.add_argument("source")
    png.add_argument("--output-dir")
    png.add_argument("--x", type=int, default=0)
    png.add_argument("--y", type=int, default=0)
    png.add_argument("--rotate", type=int, choices=(0, 90, 180, 270), default=0)
    for flag in ("keep-x", "trim-x", "flip-h", "flip-v", "transform-after"):
        png.add_argument("--" + flag, action="store_true")
    for action in ("ase-inspect", "ase-analyze", "ase-pivot", "ase-move"):
        command = commands.add_parser(action)
        command.add_argument("source")
        command.add_argument("--aseprite")
        command.add_argument("--timeout", type=int, default=60, choices=range(1, 601), metavar="SECONDS")
        if action != "ase-inspect":
            command.add_argument("--layer", action="append", required=True)
            command.add_argument("--frames", type=frame_range, action="append", default=[])
            command.add_argument("--x", type=int, default=0)
            command.add_argument("--y", type=int, default=0)
        if action in {"ase-analyze", "ase-pivot"}:
            command.add_argument("--axis", choices=("x", "y", "xy"), default="xy")
        if action in {"ase-move", "ase-pivot"}:
            command.add_argument("--suffix", default="_move" if action == "ase-move" else "_pivot")
    args = parser.parse_args(argv)
    if args.command == "diagnostics":
        from importlib.util import find_spec

        settings, status = default_store().read()
        return emit({"app_id": APP_ID, "version": VERSION, "python": sys.version.split()[0],
                     "settings": status, "pillow": find_spec("PIL") is not None,
                     "tkinterdnd2": find_spec("tkinterdnd2") is not None,
                     "aseprite_path_valid": AsepriteEngine.validate_aseprite_path(settings.get("aseprite_path")),
                     "aseprite_host": "unverified",
                     "log_file_present": (user_data_dir() / "logs" / "events.jsonl").is_file()}, 0)
    configure_logging()
    if args.command == "png":
        from pivot_png import save_png

        options = {"offset_x": args.x, "offset_y": args.y, "h_align": not args.keep_x,
                   "trim_margin_x": args.trim_x, "flip_h": args.flip_h, "flip_v": args.flip_v,
                   "rotate_angle": f"{args.rotate}\uB3C4",
                   "transform_order": "after" if args.transform_after else "before"}
        result = asdict(save_png(args.source, Path(args.source).name, options, output_dir=args.output_dir))
        result.pop("created")
        return emit(result, {"saved": 0, "unchanged": 0, "partial": 3}.get(result["status"], 2))
    settings, _ = default_store().read()
    engine = AsepriteEngine(args.aseprite or settings.get("aseprite_path"), timeout=args.timeout)
    if args.command == "ase-inspect":
        metadata = engine.inspect_aseprite_file(args.source)
        return emit({"ok": metadata is not None, "metadata": metadata}, 0 if metadata is not None else 2)
    mode = "tags" if args.frames else "all"
    if args.command == "ase-move":
        result = engine.run_aseprite_layer_move([args.source], args.x, args.y, args.layer,
                                                mode, args.frames, "copy", args.suffix)[0]
    else:
        options = {"offset_x": args.x, "offset_y": args.y, "fix_x": "x" in args.axis,
                   "fix_y": "y" in args.axis}
        if args.command == "ase-pivot":
            options["suffix"] = args.suffix
            run = engine.run_aseprite_pivot_apply_copy
        else:
            run = engine.analyze_aseprite_pivot
        result = run(args.source, args.layer, mode, args.frames, **options)
    return emit(result, 0 if result.get("ok") else 2)


if __name__ == "__main__":
    sys.exit(main())
