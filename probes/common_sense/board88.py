"""The board tarmar-engine #88 was filed on, the AI on both sides.

A swordsman in plate at DEX 13 and a knife fighter in plate, each down to 12
Fatigue of 40 and begun in hand-to-hand: the grid's case below, on 300 seeds
as the issue measured it.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    board88.py OUT.json [PROCESSES]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from multiprocessing import Pool

from fights import PARTNER_ID, ROW_FIELDS, SHORT_LIMIT, TURN_LIMIT, play, tally
from grid import build

SEEDS = 300
CASE = ("sword", "dagger", 5, 5, 13, 12, 12)


def fight(seed: int) -> tuple[list, dict[str, dict[str, int]]]:
    """One seeded fight: its row, and what each figure chose."""
    played = play(lambda: build(CASE), seed)
    return played.as_row(), {
        "partner" if figure_id == PARTNER_ID else "figure": dict(chosen)
        for figure_id, chosen in played.choices.items()
    }


if __name__ == "__main__":
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with Pool(processes) as pool:
        played = pool.map(fight, range(SEEDS), chunksize=10)
    rows = [row for row, _choices in played]
    choices = {"figure": Counter(), "partner": Counter()}
    for _row, chosen in played:
        for side, counted in chosen.items():
            choices[side].update(counted)
    with open(sys.argv[1], "w") as out:
        json.dump(
            {
                "case": list(CASE),
                "seeds": SEEDS,
                "fields": list(ROW_FIELDS),
                "fights": rows,
                "choices": {side: dict(counted) for side, counted in choices.items()},
            },
            out,
        )
    for limit in (SHORT_LIMIT, TURN_LIMIT):
        print(f"at {limit}: {tally(rows, limit).text()}")
    for side, counted in choices.items():
        print(side, dict(counted.most_common()))
