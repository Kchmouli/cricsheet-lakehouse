import argparse
import json
from pathlib import Path
from zipfile import BadZipFile

from .landing import FEEDS, land


def main():
    parser = argparse.ArgumentParser(description="Land a Cricsheet JSON archive")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--feed", choices=sorted(FEEDS), default="added-7")
    group.add_argument("--archive", type=Path)
    parser.add_argument("--root", type=Path, default=Path("data/landing"))
    args = parser.parse_args()
    try:
        path = land(args.root, args.feed, args.archive)
    except (OSError, ValueError, BadZipFile) as error:
        parser.error(str(error))
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    print(f"{manifest['match_count']} matches landed in {path}")


if __name__ == "__main__":
    main()
