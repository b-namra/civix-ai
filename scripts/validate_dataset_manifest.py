"""Dependency-free structural validation for the Civix dataset manifest."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REQUIRED = {
    "id",
    "source",
    "license",
    "geographic_region",
    "captured_at",
    "category",
    "annotation_version",
    "privacy_status",
    "split",
    "sha256",
}
PRIVACY = {"RAW_PRIVATE", "REDACTED", "APPROVED_RESEARCH"}
SPLITS = {"TRAIN", "VALIDATION", "TEST", "UNASSIGNED"}


def validate(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if payload.get("manifest_version") != "1.0":
        errors.append("manifest_version must be 1.0")
    items = payload.get("items")
    if not isinstance(items, list):
        return [*errors, "items must be a list"]
    seen_ids: set[str] = set()
    group_splits: dict[str, str] = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"items[{index}] must be an object")
            continue
        missing = REQUIRED - item.keys()
        if missing:
            errors.append(f"items[{index}] missing {sorted(missing)}")
        item_id = str(item.get("id", ""))
        if item_id in seen_ids:
            errors.append(f"duplicate id: {item_id}")
        seen_ids.add(item_id)
        if item.get("privacy_status") not in PRIVACY:
            errors.append(f"items[{index}] has invalid privacy_status")
        if item.get("split") not in SPLITS:
            errors.append(f"items[{index}] has invalid split")
        checksum = str(item.get("sha256", ""))
        if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
            errors.append(f"items[{index}] has invalid sha256")
        group = item.get("group_id")
        split = item.get("split")
        if group and split and split != "UNASSIGNED":
            previous = group_splits.setdefault(str(group), str(split))
            if previous != split:
                errors.append(f"group {group} leaks across {previous} and {split}")
    return errors


def main() -> int:
    source = Path(sys.argv[1] if len(sys.argv) > 1 else "datasets/metadata/manifest.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    errors = validate(payload)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    report = {"valid": not errors, "errors": errors, "manifest_sha256": digest}
    output = source.with_name("validation-report.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
