"""Command line: `tsumegolab serve` for the web UI, `tsumegolab render` for batch jobs."""

from __future__ import annotations

import argparse
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="tsumegolab")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web UI")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")

    render = sub.add_parser("render", help="render post assets for SGF files")
    render.add_argument("sgf", nargs="+", type=Path)
    render.add_argument("--out", type=Path, default=Path("out"))
    render.add_argument("--kind", choices=["auto", "tsumego", "replay"], default="auto")
    render.add_argument("--format", choices=["square", "portrait", "reel"], default=None)
    render.add_argument("--no-comments", action="store_true")
    render.add_argument("--no-wrong", action="store_true", help="skip the wrong-answers video")
    render.add_argument("--speed", type=float, default=6.0, help="replay moves per second")

    args = parser.parse_args(argv)
    if args.command == "serve":
        import uvicorn

        uvicorn.run("tsumegolab.app:app", host=args.host, port=args.port, reload=args.reload)
        return

    from .analysis import guess_kind
    from .app import decode_sgf
    from .posts import make_replay_post, make_tsumego_post
    from .timeline import ReplayOptions, TsumegoOptions
    from .tree import load_sgf

    for path in args.sgf:
        record = load_sgf(decode_sgf(path.read_bytes()))
        kind = guess_kind(record) if args.kind == "auto" else args.kind
        out = args.out / path.stem
        if kind == "tsumego":
            opts = TsumegoOptions(
                fmt=args.format or "portrait", show_comments=not args.no_comments
            )
            assets = make_tsumego_post(record, opts, out, wrong=not args.no_wrong)
        else:
            opts = ReplayOptions(
                fmt=args.format or "reel",
                moves_per_second=args.speed,
                show_comments=not args.no_comments,
            )
            assets = make_replay_post(record, opts, out)
        files = ", ".join(assets.files.values())
        print(f"{path.name}: {kind} -> {out}/ ({files})")


if __name__ == "__main__":
    main()
