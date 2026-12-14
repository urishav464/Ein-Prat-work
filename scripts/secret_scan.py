#!/usr/bin/env python3
"""No secret Supabase key in this public repository, nor in the site it builds.

    python3 scripts/secret_scan.py [DIR ...]

Reads every file git tracks, plus each DIR given (CI passes web/dist, the
built site), and fails on either form of the key that must never leave
Supabase and Streamlit Secrets:

  sb_secret_…   the new secret key (a real one has a long tail; the bare prefix
                appears in src/env.ts and vite.config.ts, which refuse it)
  a JWT whose payload says "service_role" — the legacy service key. Every
                eyJ… token is decoded, so the publishable/anon key passes.

Prints one JSON line; exit 1 on a hit, naming the file and line — never the key.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(rb"sb_secret_[A-Za-z0-9_-]{20,}")
JWT = re.compile(rb"eyJ[A-Za-z0-9_-]{5,}\.([A-Za-z0-9_-]{5,})\.[A-Za-z0-9_-]+")


def service_role(payload: bytes) -> bool:
    try:
        raw = base64.urlsafe_b64decode(payload + b"=" * (-len(payload) % 4))
    except ValueError:
        return False
    return b"service_role" in raw


def scan(path: Path, shown: str, hits: list[dict]) -> None:
    try:
        data = path.read_bytes()
    except OSError:
        return
    for n, line in enumerate(data.splitlines(), 1):
        if SECRET.search(line):
            hits.append({"file": shown, "line": n, "kind": "sb_secret_ key"})
        for m in JWT.finditer(line):
            if service_role(m.group(1)):
                hits.append({"file": shown, "line": n, "kind": "service_role JWT"})


def main(dirs: list[str]) -> int:
    hits: list[dict] = []
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    files = [f for f in tracked.decode().split("\0") if f]
    for f in files:
        scan(ROOT / f, f, hits)
    built = 0
    for d in dirs:
        for p in sorted(Path(d).rglob("*")):
            if p.is_file():
                built += 1
                scan(p, str(p), hits)
    print(json.dumps({"ok": not hits, "tracked": len(files), "built": built, "hits": hits}, ensure_ascii=False))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
