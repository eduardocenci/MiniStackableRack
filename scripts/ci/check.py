#!/usr/bin/env python3
"""Checks run by .github/workflows/ci.yml on every PR, and by hand:

    pip install -r scripts/ci/requirements.txt
    python scripts/ci/check.py

1. syntax    every tracked .py, .sh, .yml/.yaml and .json parses
2. secrets   no credential file is tracked and no file holds a known token shape
             (prints path:line only, never the value)
3. tests     every tracked test_*.py, each in its own process and folder (several
             share module names). None of them may need a device or the network.

Exit 0 = all good. Submodules are not checked here: each has its own CI.
"""
import ast
import concurrent.futures
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

SECRET_FILES = re.compile(
    r"(^|/)(\.env(\..+)?|id_(rsa|ed25519|ecdsa)|rclone\.conf|secrets\.ya?ml|.+\.(pem|key|p12|pfx))$")
SECRET_FILES_OK = re.compile(r"(^|/)\.env(\..+)?\.example$|(^|/)\.env\.example$")
SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bgh[pousr]_[A-Za-z0-9]{36}"
    r"|\bgithub_pat_[A-Za-z0-9_]{60}"
    r"|\bsk-(?:ant|proj)-[A-Za-z0-9_-]{30}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bAIza[0-9A-Za-z_-]{35}"
    r"|\btskey-[a-z]+-[A-Za-z0-9-]{20}"
    r"|\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{20,}")


class AnyTagLoader(yaml.SafeLoader):
    """Accepts application tags (!secret, !include, !input of Home Assistant)."""


AnyTagLoader.add_multi_constructor("", lambda loader, suffix, node: None)


def tracked():
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode()
    return [f for f in out.split("\0") if f and (ROOT / f).is_file()]


def syntax(files):
    for f in files:
        p = ROOT / f
        try:
            if f.endswith(".py"):
                ast.parse(p.read_text(encoding="utf-8-sig"), f)
            elif f.endswith((".yml", ".yaml")):
                for _ in yaml.load_all(p.read_text(encoding="utf-8-sig"), AnyTagLoader):
                    pass
            elif f.endswith(".json"):
                json.loads(p.read_text(encoding="utf-8-sig"))
            elif f.endswith(".sh"):
                r = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
                if r.returncode:
                    yield f"{f}: {r.stderr.strip()}"
        except (SyntaxError, ValueError, yaml.YAMLError) as e:
            yield f"{f}: {e}"


def secrets(files):
    for f in files:
        if SECRET_FILES.search(f) and not SECRET_FILES_OK.search(f):
            yield f"{f}: credential file must not be tracked"
        data = (ROOT / f).read_bytes()
        if b"\0" in data[:8192]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if SECRET_TEXT.search(line):
                yield f"{f}:{n}: looks like a credential (value not shown)"


def run_test(f):
    p = ROOT / f
    # Files without test functions are plain scripts that exit 1 on failure.
    is_pytest = re.search(r"^\s*def test_", p.read_text(encoding="utf-8"), re.M)
    cmd = [sys.executable] + (["-m", "pytest", "-q", "-p", "no:cacheprovider"] if is_pytest else []) + [p.name]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        r = subprocess.run(cmd, cwd=p.parent, env=env, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return f, False, "timed out after 180 s"
    return f, r.returncode == 0, (r.stderr + r.stdout).strip()


def main():
    files = tracked()
    failed = False
    for name, found in (("syntax", list(syntax(files))), ("secrets", list(secrets(files)))):
        print(f"{'FAIL' if found else 'ok  '} {name} ({len(files)} files)")
        for line in found:
            print(f"     {line}")
        failed |= bool(found)

    tests = [f for f in files if re.search(r"(^|/)test_[^/]*\.py$", f)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
        for f, ok, out in pool.map(run_test, tests):
            last = out.splitlines()[-1] if out else ""
            print(f"{'ok  ' if ok else 'FAIL'} {f}: {last}")
            if not ok:
                print(out)
                failed = True
    if not tests:
        print("FAIL no tests found")
        failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
