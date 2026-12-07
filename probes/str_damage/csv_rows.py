"""Write a probe's rows to CSV, or append them to a committed CSV (added with F).

Appending is how a new variant's cells join a results file without replaying the
variants already in it: the file's existing lines are left byte for byte, and the
new rows must carry exactly the file's columns.
"""

from __future__ import annotations

import csv
from pathlib import Path


def write_rows(path: Path, rows: list[dict], *, append: bool = False) -> None:
    """Write ``rows`` to ``path``; with ``append``, add them after its rows."""
    columns = list(rows[0])
    if append:
        with path.open(newline="") as handle:
            existing = next(csv.reader(handle))
        if existing != columns:
            raise SystemExit(
                f"{path}: columns {existing} differ from the rows' {columns}"
            )
        with path.open("a", newline="") as handle:
            csv.DictWriter(handle, fieldnames=columns).writerows(rows)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
