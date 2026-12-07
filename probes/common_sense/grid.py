"""The 384-matchup grid of tarmar-engine #88 and #89, the AI on both sides.

Rebuilt from ``probes/standoff/grid.py`` on branch
``89-endless-fight-in-close-breaks``: the same cases and seeds, each fight
begun in hand-to-hand. It differs in two ways. Every fight is played to
:data:`fights.TURN_LIMIT` once and its ending written, so the 150-turn and
1000-turn counts, and how many fights ended on the Fatigue of a run, are
all read from one run (``summarize.py``). And each figure is seated from a
character sheet as tarmar-studio seats one (``seating.py``), where the old
grid's figures all had DEX 12 and a Run of 12 whatever they wore.

A case's armour is by its stops: 0 none, 2 Leather Armor, 5 Plate Armor. A
Partner with a dagger or bare hands had a movement modifier of 1 given it,
so it might enter hand-to-hand again; here it has CON 14, which is that
modifier by the rules.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    grid.py OUT.json [PROCESSES] [--armour-only]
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
    pair,
    play,
    someone_gets_through,
)
from seating import Sheet

from tarmar_engine.state import BattleState

SEEDS = 60
#: The flag that leaves the load unweighed (``seating.seat``).
ARMOUR_ONLY = "--armour-only"
WEAPONS: dict[str, str | None] = {
    "sword": "Broadsword",
    "dagger": "Dagger",
    "bow": "Small Bow",
    "crossbow": "Light Crossbow",
    "bare": None,
}
ARMOURS: dict[int, str | None] = {0: None, 2: "Leather Armor", 5: "Plate Armor"}
#: The CON whose modifier, +1, lets a figure enter hand-to-hand with one of
#: CON 12.
QUICK_CONSTITUTION = 14
FIGURE_WEAPONS = ("sword", "bow", "crossbow")
PARTNER_WEAPONS = ("sword", "dagger", "bow", "bare")
#: figure weapon, partner weapon, figure stops, partner stops, figure DEX,
#: figure Fatigue, partner Fatigue.
CASES = list(
    itertools.product(
        FIGURE_WEAPONS, PARTNER_WEAPONS, (0, 5), (2, 5), (10, 13), (40, 12), (40, 12)
    )
)


def build(case: tuple, weigh_load: bool = True) -> BattleState:
    """One grid case's two figures, seated, in hand-to-hand."""
    (
        figure_weapon,
        partner_weapon,
        figure_stops,
        partner_stops,
        dexterity,
        figure_fatigue,
        partner_fatigue,
    ) = case
    quick = partner_weapon in ("dagger", "bare")
    return pair(
        Sheet(
            weapon=WEAPONS[figure_weapon],
            armour=ARMOURS[figure_stops],
            dexterity=dexterity,
            fatigue=figure_fatigue,
        ),
        Sheet(
            weapon=WEAPONS[partner_weapon],
            armour=ARMOURS[partner_stops],
            constitution=QUICK_CONSTITUTION if quick else Sheet.constitution,
            fatigue=partner_fatigue,
        ),
        in_close=True,
        arena_radius=8,
        weigh_load=weigh_load,
    )


def evaluate(case: tuple, weigh_load: bool = True) -> dict:
    """Every seed of one case: each fight's row, what each figure chose, and
    whether either can get through the other's armour."""
    rows = []
    choices = {"figure": Counter(), "partner": Counter()}
    for seed in range(SEEDS):
        fight = play(partial(build, case, weigh_load), seed)
        rows.append(fight.as_row())
        for figure_id, chosen in fight.choices.items():
            choices["partner" if figure_id == PARTNER_ID else "figure"].update(chosen)
    return {
        "case": list(case),
        "gets_through": someone_gets_through(build(case, weigh_load)),
        "fights": rows,
        "choices": {side: dict(counted) for side, counted in choices.items()},
    }


if __name__ == "__main__":
    arguments = [argument for argument in sys.argv[1:] if argument != ARMOUR_ONLY]
    weigh_load = ARMOUR_ONLY not in sys.argv
    processes = int(arguments[1]) if len(arguments) > 1 else 8
    with Pool(processes) as pool:
        results = pool.map(partial(evaluate, weigh_load=weigh_load), CASES, chunksize=2)
    with open(arguments[0], "w") as out:
        json.dump(
            {
                "turn_limit": TURN_LIMIT,
                "seeds": SEEDS,
                "weigh_load": weigh_load,
                "fields": list(ROW_FIELDS),
                "rows": results,
            },
            out,
        )
    print(arguments[0], "written:", len(results), "rows of", SEEDS, "fights")
