"""Play one grid of grids.py and write one CSV row per cell.

The fight loop is grid.py's (probes/standoff): the policy on both sides, one
``engine.run_turn`` per turn, a fight ending when a side is down or at
``TURN_LIMIT`` turns. Outcomes are grid.py's letters: W (the figure stands, the
partner is down), L, D (both down), U (both still up at the turn limit).

usage: run_grid.py GRID OUT.csv [--fights N] [--processes N] [--check-identity]
                   [--variant NAME]

``--variant`` plays only that variant's cells and appends their rows to OUT.csv,
leaving the rows already there untouched (added with F, so F joins the committed
results without replaying the other variants).

``--check-identity`` plays variant C on the first 40 cells whose sides are all
STR 8 or more and fails unless every one matches variant A fight for fight
(grids.py explains why C is not played there).
"""

from __future__ import annotations

import argparse
import sys
import zlib
from multiprocessing import Pool
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))
sys.path.insert(0, str(PROBE_DIRECTORY.parents[1]))  # the worktree, for tests.*

import csv_rows  # noqa: E402
import figures  # noqa: E402
import grids  # noqa: E402
import variants  # noqa: E402

from tarmar_engine import engine, policy  # noqa: E402
from tarmar_engine.state import BattleState  # noqa: E402
from tests.test_engine import SeededStubRoller  # noqa: E402

MAX_PROCESSES = 4
STARTS = {"adjacent": grids.ADJACENT, "apart": grids.APART}


def seat(side: grids.Side, combatant_id: int, position, facing):
    if side.beast:
        return figures.beast(combatant_id, side.beast, position=position, facing=facing)
    return figures.figure(
        combatant_id,
        strength=side.strength,
        dexterity=side.dexterity,
        weapon_id=side.weapon,
        armour_id=side.armour,
        position=position,
        facing=facing,
    )


def play(cell: grids.Cell, seed: int) -> tuple[str, int]:
    """One fight: its outcome letter and the turns it ran."""
    first_position, first_facing, second_position, second_facing = STARTS[cell.start]
    first = seat(cell.figure, 1, first_position, first_facing)
    second = seat(cell.partner, 2, second_position, second_facing)
    state = BattleState(arena_radius=grids.ARENA_RADIUS, combatants=[first, second])
    roller = SeededStubRoller(seed)
    turns = 0
    while first.active and second.active and turns < grids.TURN_LIMIT:
        turns += 1
        engine.run_turn(state, roller, lambda event: None, policy.choose_option)
    if first.active and not second.active:
        return "W", turns
    if second.active and not first.active:
        return "L", turns
    return ("D" if not first.active else "U"), turns


def evaluate(cell: grids.Cell) -> dict:
    variants.install(cell.variant, cell.missile_policy)
    counts = {"W": 0, "L": 0, "D": 0, "U": 0}
    turns_sum = 0
    turns_squared_sum = 0
    finished_turns_sum = 0
    outcomes = []
    for seed in range(cell.fights):
        outcome, turns = play(cell, seed)
        counts[outcome] += 1
        turns_sum += turns
        turns_squared_sum += turns * turns
        if outcome != "U":
            finished_turns_sum += turns
        outcomes.append(f"{outcome}{turns}")
    row = cell.row()
    row.update(
        seed_first=0,
        seed_last=cell.fights - 1,
        wins=counts["W"],
        losses=counts["L"],
        draws=counts["D"],
        unfinished=counts["U"],
        turns_sum=turns_sum,
        turns_squared_sum=turns_squared_sum,
        finished_turns_sum=finished_turns_sum,
        fingerprint=zlib.crc32(" ".join(outcomes).encode()),
    )
    return row


def check_identity(grid_cells: list[grids.Cell], processes: int) -> None:
    full_cells = [
        cell
        for cell in grid_cells
        if cell.variant == "full" and min(cell.figure.strength or 99, cell.partner.strength or 99) >= 8
    ][:40]
    positive_cells = [
        grids.Cell(cell.grid, "positive", cell.missile_policy, cell.figure, cell.partner, cell.start, cell.fights)
        for cell in full_cells
    ]
    with Pool(processes) as pool:
        full_rows = pool.map(evaluate, full_cells)
        positive_rows = pool.map(evaluate, positive_cells)
    mismatches = [
        (full["fingerprint"], positive["fingerprint"])
        for full, positive in zip(full_rows, positive_rows, strict=True)
        if full["fingerprint"] != positive["fingerprint"]
    ]
    print(f"identity check: {len(full_cells)} cells, {len(mismatches)} mismatches")
    if mismatches:
        raise SystemExit("variant C differs from A where every STR is 8 or more")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("grid", choices=sorted(grids.GRIDS))
    parser.add_argument("output", type=Path)
    parser.add_argument("--fights", type=int, default=None)
    parser.add_argument("--processes", type=int, default=MAX_PROCESSES)
    parser.add_argument("--check-identity", action="store_true")
    parser.add_argument("--variant", choices=variants.VARIANTS, default=None)
    arguments = parser.parse_args()
    if arguments.processes > MAX_PROCESSES:
        raise SystemExit(f"at most {MAX_PROCESSES} processes on this machine")
    build, default_fights = grids.GRIDS[arguments.grid]
    cells = build(arguments.fights or default_fights)
    if arguments.check_identity:
        check_identity(cells, arguments.processes)
        return
    if arguments.variant:
        cells = [cell for cell in cells if cell.variant == arguments.variant]
    with Pool(arguments.processes) as pool:
        rows = pool.map(evaluate, cells, chunksize=1)
    csv_rows.write_rows(arguments.output, rows, append=bool(arguments.variant))
    fights = sum(row["fights"] for row in rows)
    print(f"{arguments.grid}: {len(rows)} cells, {fights} fights -> {arguments.output}")


if __name__ == "__main__":
    main()
