"""CSV cells that a spreadsheet won't run as a formula.

A cell that starts with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return can be
read as a formula by Excel or LibreOffice (CSV injection). Text such as a staff member's
reason, a ward name from OpenStreetMap or a road name could start that way, so such
text gets a leading apostrophe. Numbers are left as they are.
"""

from __future__ import annotations

from typing import Any

_RISKY = ("=", "+", "-", "@", "\t", "\r")


def cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(_RISKY):
        return "'" + value
    return value
