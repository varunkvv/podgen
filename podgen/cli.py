"""Command line: python -m podgen.cli generate --show SLUG --script ep.txt --out ep.mp3"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

from . import pipeline, store


def main() -> int:
    ap = argparse.ArgumentParser(prog="podgen")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--show", required=True)
    g.add_argument("--script", required=True)
    g.add_argument("--out", default="")
    g.add_argument("--no-tags", action="store_true")
    sub.add_parser("shows")
    args = ap.parse_args()

    if args.cmd == "shows":
        for s in store.list_shows():
            print(f"{s.slug}\t{s.name}\t{len(s.voices)} voice(s)\t{s.model_id}")
        return 0

    show = store.get_show(args.show)
    if not show:
        print(f"no such show: {args.show}", file=sys.stderr)
        return 2
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    job_id = store.new_job_id()
    result = pipeline.generate(show, open(args.script).read(), key, job_id,
                               apply_tags=not args.no_tags,
                               progress=lambda st, d="": print(f"[{st}] {d}"))
    print(result)
    if args.out:
        shutil.copy(result["audio_file"], args.out)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
