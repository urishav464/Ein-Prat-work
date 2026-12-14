"""The Bash guard hook's allow/block cases — run here and in CI.

    python3 .claude/hooks/test_guard_bash.py

Feeds guard-bash.sh the JSON Claude Code sends it (the command and the call's
working folder) and checks its exit code: 2 blocks, 0 passes. The repositories
it judges by are built in a temporary folder — three empty git repos whose
`origin` is this repository, the site's deploy repository (urishav464/mishmar,
the one main may be pushed to) and a look-alike — so the cases do not depend on
where anything is cloned. Needs bash, git and jq.

The commands live in this FILE on purpose: typed into a live Bash call they
would trip the hook they test (the secrets file's name is assembled from parts
for the same reason). Exit 1 on any case that does not hold.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "guard-bash.sh"
BRANCH = "claude/mishmer-generator-setup-h5gxqx"
PUSH = "git" + " push"
SECRET = ".streamlit/" + "secr" + "ets.toml"


def repo(root: Path, name: str, origin: str) -> str:
    d = root / name
    d.mkdir()
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", origin], check=True)
    return str(d)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ep = repo(root, "Ein-Prat-work", "https://github.com/urishav464/Ein-Prat-work")
        mi = repo(root, "mishmar", "https://github.com/urishav464/mishmar")
        ev = repo(root, "mishmar-evil", "https://github.com/urishav464/mishmar-evil")
        nowhere = str(root / "nowhere")
        cases = [
            ("EP: push to main", ep, f"{PUSH} origin main", 2),
            ("EP: push HEAD:main", ep, f"{PUSH} origin HEAD:main", 2),
            ("EP: push the working branch", ep, f"{PUSH} -u origin {BRANCH}", 0),
            ("EP: --force-with-lease on the working branch", ep, f"{PUSH} --force-with-lease origin {BRANCH}", 0),
            ("-C mishmar: push to main", ep, f"git -C {mi} push origin main", 0),
            ("-C mishmar: push HEAD:main", ep, f"git -C {mi} push origin HEAD:main", 0),
            ("cwd mishmar: push to main", mi, f"{PUSH} origin main", 0),
            ("cd inside the command: not followed", ep, f"cd {mi} && {PUSH} origin main", 2),
            ("-C mishmar: force", ep, f"git -C {mi} push --force origin main", 2),
            ("cwd mishmar: -f", mi, f"{PUSH} -f origin main", 2),
            ("-C EP from mishmar's cwd", mi, f"git -C {ep} push origin main", 2),
            ("two pushes, the second to EP's main", ep, f"git -C {mi} push origin main; {PUSH} origin main", 2),
            ("a folder that is no repo", ep, f"git -C {nowhere} push origin main", 2),
            ("a look-alike origin (mishmar-evil)", ep, f"git -C {ev} push origin main", 2),
            ("quoted -C path to mishmar", ep, f"git -C '{mi}' push origin main", 0),
            ("the secrets file", ep, "cat " + SECRET, 2),
            ("prose: a commit message naming the rule", ep, "git commit -m 'blocks `git push` to main'", 0),
        ]
        bad = []
        for name, cwd, cmd, want in cases:
            r = subprocess.run(["bash", str(HOOK)], capture_output=True, text=True,
                               input=json.dumps({"cwd": cwd, "tool_input": {"command": cmd}}))
            ok = r.returncode == want
            print(("ok   " if ok else "FAIL ") + f"{name}: exit {r.returncode} (want {want})")
            if not ok:
                bad.append(name)
    print(json.dumps({"ok": not bad, "cases": len(cases), "failed": bad}, ensure_ascii=False))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
