"""Is plate's −5 DEX why it loses to no armour against Heavy Striking at STR 15–18?

Replays the armour grid's plate cells with each side's heaviest fitting weapon
(STR 15 battle axes, STR 18 great swords; the figure in plate, the partner in
leather; 500 fights, seeds 0…499), three cells per STR: the figure in
no armour and in plate as the grid plays them, and in plate with plate's DEX
penalty set to 0 in this process only. Nothing in the canon or the engine is
changed. Each is played under today's rule and, added with F, under variant F,
where the plate wearer's DEX 7 reads F's ladder (-1, not -2).

usage: plate_dex.py  (one process; prints one line per cell)
"""

from __future__ import annotations

import sys
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))

import figures  # noqa: E402
import grids  # noqa: E402
import run_grid  # noqa: E402
from variants import SHARED_LADDER  # noqa: E402

FIGHTS = grids.GRIDS["armour"][1]
PLATE = "plate_armor"
_original_armour = figures.armour


def armour_without_plate_dex_penalty(
    armour_id: str,
) -> tuple[str, int, int, str | None]:
    """``figures.armour`` with plate's DEX penalty read as 0, others as published."""
    tier, stops, dexterity_penalty, restriction = _original_armour(armour_id)
    return tier, stops, (0 if armour_id == PLATE else dexterity_penalty), restriction


def cell(strength: int, worn: str, variant: str) -> grids.Cell:
    weapon = grids.fit_weapon(strength)
    return grids.Cell(
        "armour",
        variant,
        grids.DEFAULT_MISSILE_POLICY,
        grids.Side(strength, weapon, worn),
        grids.Side(strength, weapon, "leather_armor"),
        "adjacent",
        FIGHTS,
    )


def report(label: str, played: grids.Cell) -> None:
    row = run_grid.evaluate(played)
    print(
        f"{played.variant:13} {label:20} STR {played.figure.strength} "
        f"{played.figure.weapon:12} "
        f"{played.figure.armour:13}: won {row['wins'] / row['fights']:.1%} "
        f"lost {row['losses'] / row['fights']:.1%} unfinished {row['unfinished']} "
        f"fingerprint {row['fingerprint']}"
    )


def main() -> None:
    for variant in ("today", SHARED_LADDER):
        for strength in (15, 18):
            report("as published", cell(strength, "none", variant))
            report("as published", cell(strength, PLATE, variant))
            figures.armour = armour_without_plate_dex_penalty
            try:
                report("plate DEX penalty 0", cell(strength, PLATE, variant))
            finally:
                figures.armour = _original_armour


if __name__ == "__main__":
    main()
