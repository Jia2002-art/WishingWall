#!/usr/bin/env python3
"""Build the source delivery archive from the exact set of git-tracked files.

Usage:
    python scripts/package.py
    python scripts/package.py --version 0.1.0 --date 20261217
    python scripts/package.py --output release/custom-name.zip

The archive root is ``wishingwall/``.  Everything git ignores (build output,
local env, backups, scratch directories, the Figma/PDF assignment sources and
previous release archives) is left out automatically, so the zip always
matches the committed tree rather than the working directory.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PREFIX = "wishingwall"


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    names = [n for n in result.stdout.decode("utf-8").split("\0") if n]
    paths = [ROOT / n for n in names]
    for path in paths:
        if not path.is_file():
            raise SystemExit(f"tracked path is missing on disk: {path}")
    return paths


def build(output: Path, prefix: str = DEFAULT_PREFIX) -> tuple[int, int]:
    paths = tracked_files()
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in paths:
            rel = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(f"{prefix}/{rel}", date_time=dt.datetime.now().timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (path.stat().st_mode & 0o777) << 16
            zf.writestr(info, path.read_bytes())
            count += 1

    # Integrity check: every archive entry must match the working-tree file.
    with zipfile.ZipFile(output) as zf:
        bad = zf.testzip()
        if bad:
            raise SystemExit(f"corrupt archive entry: {bad}")
        archived = {n[len(prefix) + 1 :] for n in zf.namelist()}
        expected = {p.relative_to(ROOT).as_posix() for p in paths}
        if archived != expected:
            raise SystemExit(
                f"archive contents differ from git tree: "
                f"missing={sorted(expected - archived)}, extra={sorted(archived - expected)}"
            )
        for path in paths:
            rel = path.relative_to(ROOT).as_posix()
            if zf.read(f"{prefix}/{rel}") != path.read_bytes():
                raise SystemExit(f"archive entry does not match source: {rel}")
    return count, output.stat().st_size


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.1.0")
    parser.add_argument("--date", default=dt.date.today().strftime("%Y%m%d"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    args = parser.parse_args()

    output = args.output or ROOT / "release" / f"{DEFAULT_PREFIX}-{args.version}-{args.date}.zip"
    if not output.is_absolute():
        output = ROOT / output
    count, size = build(output, args.prefix)
    print(f"archive : {output.relative_to(ROOT).as_posix()}")
    print(f"entries : {count}")
    print(f"size    : {size:,} bytes ({size / 1024:.1f} KiB)")
    print(f"root    : {args.prefix}/")
    print("verified: git tree == archive contents, CRC ok")


if __name__ == "__main__":
    main()
