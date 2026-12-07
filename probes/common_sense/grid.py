"""The 384-matchup grid of tarmar-engine #88 and #89, the AI on both sides.

Rebuilt from ``probes/standoff/grid.py`` on branch
``89-endless-fight-in-close-breaks``: the same cases, figures and seeds, each
fight begun in hand-to-hand. It differs in playing every fight to
:data:`fights.TURN_LIMIT` once and writing each fight's ending, so the 150-turn
and 1000-turn counts, and how many fights ended on the Fatigue of a run, are
all read from one run (``summarize.py``).

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    grid.py OUT.json [PROCESSES]
"""

from __future__ import annotations

import itertools
import json
import sys
from collections import Counter
from functools import partial
from multiprocessing import Pool

from fights import (
    PARTNER_ID,
    ROW_FIELDS,
    TURN_LIMIT,
    armour,
    pair,
    play,
    weapon,
)

from tarmar_engine.state import BattleState

SEEDS = 60
FIGURE_WEAPONS = ("sword", "bow", "crossbow")
PARTNER_WEAPONS = ("sword", "dagger", "bow", "bare")
#: figure weapon, partner weapon, figure stops, partner stops, figure DEX,
#: figure Fatigue, partner Fatigue.
CASES = list(
    itertools.product(
        FIGURE_WEAPONS, PARTNER_WEAPONS, (0, 5), (2, 5), (10, 13), (40, 12), (40, 12)
    )
)


def build(case: tuple) -> BattleState:
    """One grid case's two figures, in hand-to-hand. The Partner with a
    dagger or bare hands has the higher movement modifier, so it may enter
    hand-to-hand again."""
    (
        figure_weapon,
        partner_weapon,
        figure_stops,
        partner_stops,
        dexterity,
        figure_fatigue,
        partner_fatigue,
    ) = case
    return pair(
        {
            "weapon": weapon(figure_weapon),
            **armour(figure_stops),
            "dexterity": dexterity,
            "fatigue": figure_fatigue,
        },
        {
            "weapon": weapon(partner_weapon),
            **armour(partner_stops),
            "fatigue": partner_fatigue,
            "movement_modifier": 1 if partner_weapon in ("dagger", "bare") else 0,
        },
        in_close=True,
    )


def evaluate(case: tuple) -> dict:
    """Every seed of one case: each fight's row, and what each figure chose."""
    rows = []
    choices = {"figure": Counter(), "partner": Counter()}
    for seed in range(SEEDS):
        fight = play(partial(build, case), seed)
        rows.append(fight.as_row())
        for figure_id, chosen in fight.choices.items():
            choices["partner" if figure_id == PARTNER_ID else "figure"].update(chosen)
    return {
        "case": list(case),
        "fights": rows,
        "choices": {side: dict(counted) for side, counted in choices.items()},
    }


if __name__ == "__main__":
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with Pool(processes) as pool:
        results = pool.map(evaluate, CASES, chunksize=2)
    with open(sys.argv[1], "w") as out:
        json.dump(
            {
                "turn_limit": TURN_LIMIT,
                "seeds": SEEDS,
                "fields": list(ROW_FIELDS),
                "rows": results,
            },
            out,
        )
    print(sys.argv[1], "written:", len(results), "rows of", SEEDS, "fights")
