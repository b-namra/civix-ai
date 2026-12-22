#!/usr/bin/env python3
"""Fetch the passability model's road risk table from the public branch.

Downloads ``ml/passability/output/road_stretch_risk.csv.gz`` and its
``contract.json`` from the ``ml/passability-public`` branch of the project's GitHub
repository, checks the row count against the contract, and saves both under
``data/risk/`` (ignored by git). Then point the server at it::

    python scripts/fetch_risk_table.py
    ROAD_RISK_TABLE_FILE=data/risk/road_stretch_risk.csv.gz

Options: ``--dest`` (folder), ``--repo`` (owner/name), ``--branch``. A local git clone
that has the branch can be used instead of the network: ``--from-git``.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = "b-namra/civix-ai"
BRANCH = "ml/passability-public"
FOLDER = "ml/passability/output"
FILES = ("road_stretch_risk.csv.gz", "contract.json")
COLUMNS = {"road_stretch_id", "risk", "confidence", "assessed"}


def _download(repo: str, branch: str, name: str) -> bytes:
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{FOLDER}/{name}"
    request = urllib.request.Request(url, headers={"User-Agent": "civix-ai-fetch"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 (fixed https URL)
        return response.read()  # type: ignore[no-any-return]


def _from_git(branch: str, name: str) -> bytes:
    ref = f"origin/{branch}:{FOLDER}/{name}"
    return subprocess.run(["git", "show", ref], check=True, capture_output=True).stdout


def check(table: bytes, contract: dict[str, object]) -> tuple[int, int]:
    """Rows and assessed rows; raises ValueError if the file breaks the contract."""
    reader = csv.DictReader(io.StringIO(gzip.decompress(table).decode("utf-8-sig")))
    missing = COLUMNS - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"missing columns: {sorted(missing)}")
    rows = assessed = 0
    for row in reader:
        rows += 1
        assessed += row["assessed"].strip().lower() in {"true", "t", "1", "yes"}
    expected = contract.get("rows")
    if isinstance(expected, int) and expected != rows:
        raise ValueError(f"the contract says {expected} rows, the file has {rows}")
    return rows, assessed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", default="data/risk")
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--branch", default=BRANCH)
    parser.add_argument("--from-git", action="store_true", help="read from the local clone")
    args = parser.parse_args(argv)

    got = {
        name: _from_git(args.branch, name)
        if args.from_git
        else _download(args.repo, args.branch, name)
        for name in FILES
    }
    contract = json.loads(got["contract.json"])
    try:
        rows, assessed = check(got["road_stretch_risk.csv.gz"], contract)
    except ValueError as exc:
        print(f"Not saved: {exc}", file=sys.stderr)
        return 1
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    for name, data in got.items():
        (dest / name).write_bytes(data)
    print(
        f"Saved {dest / FILES[0]}: {rows} rows, {assessed} assessed "
        f"(contract version {contract.get('version')}, created {contract.get('created')}).\n"
        f"Set ROAD_RISK_TABLE_FILE={dest / FILES[0]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
