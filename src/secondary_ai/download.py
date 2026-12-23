"""Pinned, resumable, public HTTPS downloads. No credentials or model execution."""

import argparse
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import shutil
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

MANIFEST = json.loads(Path(__file__).with_name("models.json").read_bytes())


def assets():
    for group, spec in MANIFEST.items():
        for name, meta in spec["files"].items():
            yield (
                Path(group) / name,
                f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{name}",
                meta["size"],
                meta["sha256"],
            )


def valid(path, size, expected):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def fetch(path, url, size, expected):
    if path.exists():
        if valid(path, size, expected):
            return
        raise ValueError(f"Existing file mismatch, move aside and retry: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    for trial in range(5):
        start = part.stat().st_size if part.exists() else 0
        if start == size:
            break
        if start > size:
            raise ValueError(f"Oversized partial file: {part}")
        headers = {
            "Accept-Encoding": "identity",
            "User-Agent": "career-fit-secondary/1.0",
        }
        if start:
            headers["Range"] = f"bytes={start}-"
        try:
            with urlopen(Request(url, headers=headers), timeout=180) as response:
                if not response.url.startswith("https://"):
                    raise ValueError("HTTPS required")
                if response.status == 200:
                    start = 0
                elif response.status != 206 or not response.headers.get(
                    "Content-Range", ""
                ).startswith(f"bytes {start}-"):
                    raise ValueError("Unexpected range")
                with part.open("ab" if start else "wb") as stream:
                    while buf := response.read(4 * 1024 * 1024):
                        if stream.tell() + len(buf) > size:
                            raise ValueError("Unexpected size")
                        stream.write(buf)
                if part.stat().st_size == size:
                    break
        except (OSError, IncompleteRead) as error:
            if isinstance(error, HTTPError) and error.code in (401, 403, 404):
                raise RuntimeError(f"HTTP {error.code} at {url}") from None
            print("retry", path.name, type(error).__name__, file=sys.stderr, flush=True)
        time.sleep(2**trial)
    if not valid(part, size, expected):
        raise ValueError(f"Download incomplete or SHA-256 mismatch: {part}")
    part.replace(path)


def verify(root):
    for group, spec in MANIFEST.items():
        directory = root / group
        if directory.is_symlink() or any(
            p.name not in spec["files"] or p.is_symlink() for p in directory.iterdir()
        ):
            raise ValueError(
                f"Unexpected model files in {directory}. Use a dedicated directory."
            )
    for rel, _, size, expected in assets():
        if not valid(root / rel, size, expected):
            raise ValueError(f"Missing or corrupt file: {rel}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    root = args.models.resolve()
    if args.verify_only:
        verify(root)
    else:
        root.mkdir(parents=True, exist_ok=True)
        files = list(assets())
        needed = sum(n for rel, _, n, _ in files if not (root / rel).is_file())
        partial = sum(
            min(n, p.stat().st_size)
            for rel, _, n, _ in files
            if (p := Path(str(root / rel) + ".part")).exists()
            and not (root / rel).exists()
        )
        if shutil.disk_usage(root).free < needed - partial:
            raise OSError("Insufficient model disk space")
        for i, (rel, url, size, sha) in enumerate(
            sorted(files, key=lambda row: row[2]), 1
        ):
            print(f"{i}/{len(files)} {rel} {size:,} bytes", flush=True)
            fetch(root / rel, url, size, sha)
    print("All model files verified", flush=True)


if __name__ == "__main__":
    main()
