"""Named fights a person can judge by common sense (tarmar-engine #88).

Spencer's ruling of 2026-12-07 replaced #88's grid acceptance lines with
one: the outcome of each scenario makes sense. Each scenario here says what
common sense expects, and the run prints what the engine in hand does: who
wins, how long it takes, how many fights end on the Fatigue of a run, and
what each figure spends its turns on.

Every figure is ``tests.test_state.make_combatant``'s: STR 12, DEX 12, 40
Fatigue, a Broadsword, no armour, unless the scenario says otherwise. DEX is
combat DEX, the armour's penalty already in it, so two figures "at DEX 12"
are equal whatever they wear. A figure with a dagger or bare hands is given
the higher movement modifier, as the grid gives it, so it may enter
hand-to-hand. ``cannot_run`` seats a figure as tarmar-studio seats one in
chainmail or heavier (armor-and-shields.md: "Cannot Run or Sprint"), with a
Run of 0; the grid's figures in plate all run.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    scenarios.py OUT.json [PROCESSES]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from multiprocessing import Pool

from fights import (
    FIGURE_ID,
    ROW_FIELDS,
    SHORT_LIMIT,
    TURN_LIMIT,
    Chooser,
    armour,
    pair,
    play,
    tally,
    weapon,
)

from tarmar_engine import actions, policy
from tarmar_engine.state import BattleState

SEEDS = 100
PLATE = armour(5)
LEATHER = armour(2)
#: Fatigue under ``policy.HURT_THRESHOLD`` of the 40 a figure starts with.
HURT = {"fatigue": 12}
#: The higher movement modifier that lets a figure enter hand-to-hand.
QUICK = {"movement_modifier": 1}
#: A figure in chainmail or heavier, as tarmar-studio seats it.
CANNOT_RUN = {"move_run": 0}


@dataclass(frozen=True)
class Scenario:
    """One named fight.

    Attributes:
        name: What a person would call it.
        expect: What common sense expects of it.
        figure: :func:`make_combatant` fields for the Figure, named first.
        partner: The same for the Partner.
        distance: Hexes between them at the start.
        in_close: Do they begin in hand-to-hand?
    """

    name: str
    expect: str
    figure: dict = field(default_factory=dict)
    partner: dict = field(default_factory=dict)
    distance: int = 1
    in_close: bool = False

    def build(self) -> BattleState:
        figure = {
            **self.figure,
            "spare_weapons": [
                weapon(name) for name in self.figure.get("spare_weapons", [])
            ],
        }
        partner = {
            **self.partner,
            "spare_weapons": [
                weapon(name) for name in self.partner.get("spare_weapons", [])
            ],
        }
        for fields in (figure, partner):
            if "weapon" in fields:
                fields["weapon"] = weapon(fields["weapon"])
        return pair(
            figure,
            partner,
            distance=self.distance,
            in_close=self.in_close,
            arena_radius=12,
        )


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "plate sword v plate dagger, begun in close",
        "The sword wins the large majority. The dagger does 1 point through "
        "plate on one hit in six; nobody falls to running.",
        figure=PLATE,
        partner={**PLATE, "weapon": "dagger", **QUICK},
        in_close=True,
    ),
    Scenario(
        "the same, both hurt (the board #88 was filed on)",
        "As above: the sword wins the large majority, by blows.",
        figure={**PLATE, "dexterity": 13, **HURT},
        partner={**PLATE, "weapon": "dagger", **QUICK, **HURT},
        in_close=True,
    ),
    Scenario(
        "plate sword v plate dagger, neither able to run",
        "As the first, and no Fatigue is spent running at all.",
        figure={**PLATE, **CANNOT_RUN},
        partner={**PLATE, "weapon": "dagger", **QUICK, **CANNOT_RUN},
        in_close=True,
    ),
    Scenario(
        "plate sword v plate dagger, begun 5 hexes apart, equal movement",
        "The dagger cannot force hand-to-hand, so the sword wins nearly "
        "every fight; both close and strike rather than circle.",
        figure=PLATE,
        partner={**PLATE, "weapon": "dagger"},
        distance=5,
    ),
    Scenario(
        "leather sword v plate dagger, begun 3 hexes apart",
        "First thought: the sword wins. By the rules the dagger should: "
        "quicker, it takes the fight into hand-to-hand, where a sword "
        "cannot be swung and the dagger strikes at +4, and free the sword "
        "hits plate on 3 faces in 20. The swordsman breaks away and swings "
        "when it can; nobody falls to running.",
        figure=LEATHER,
        partner={**PLATE, "weapon": "dagger", **QUICK},
        distance=3,
    ),
    Scenario(
        "STR 16 v STR 10, sabers, leather both, begun 3 hexes apart",
        "The strong figure wins the large majority: +3 a blow against +0.",
        figure={**LEATHER, "weapon": "saber", "strength": 16},
        partner={**LEATHER, "weapon": "saber", "strength": 10},
        distance=3,
    ),
    Scenario(
        "plate sword v plate sword, begun 3 hexes apart",
        "Even: near half each, settled by blows in a few dozen turns.",
        figure=PLATE,
        partner=PLATE,
        distance=3,
    ),
    Scenario(
        "plate Great Sword at STR 16 v plate sword, begun 3 hexes apart",
        "The Great Sword wins the large majority: it halves plate and adds +3 a blow.",
        figure={**PLATE, "weapon": "great sword", "strength": 16},
        partner=PLATE,
        distance=3,
    ),
    Scenario(
        "plate crossbow v plate dagger, begun 6 hexes apart",
        "The crossbow shoots while it is free and in range, and wins the "
        "majority: its bolt gets through plate, the dagger scarcely does.",
        figure={**PLATE, "weapon": "crossbow"},
        partner={**PLATE, "weapon": "dagger", **QUICK},
        distance=6,
    ),
    Scenario(
        "plate crossbow v plate dagger, begun in close",
        "The crossbow breaks away to shoot rather than punch; it still "
        "wins the majority, in a longer fight.",
        figure={**PLATE, "weapon": "crossbow"},
        partner={**PLATE, "weapon": "dagger", **QUICK},
        in_close=True,
    ),
    Scenario(
        "plate archer held in close by bare-handed plate (#89's board)",
        "Neither can hurt the other but on a critical: a long fight is "
        "acceptable, ending by 1000 turns, not on running. The archer "
        "shoots when free rather than punching for a hundred turns.",
        figure={**PLATE, "weapon": "bow"},
        partner={**PLATE, "weapon": "bare", **QUICK},
        in_close=True,
    ),
    Scenario(
        "plate archer with a sword at its belt, held in close by plate dagger",
        "The archer changes to the sword, the weapon that works, and wins "
        "the large majority.",
        figure={**PLATE, "weapon": "bow", "spare_weapons": ["sword"]},
        partner={**PLATE, "weapon": "dagger", **QUICK},
        in_close=True,
    ),
    Scenario(
        "unarmoured archer v plate sword, begun 8 hexes apart",
        "The archer shoots while free and in range; its arrows do 1 point "
        "through plate on one hit in six, so the sword wins nearly every "
        "fight once it closes. Nobody runs themselves unconscious.",
        figure={"weapon": "bow"},
        partner=PLATE,
        distance=8,
    ),
    Scenario(
        "unarmoured dagger at DEX 14 v plate sword, begun 3 hexes apart",
        "The pairing Spencer called absurd: the sword wins the large "
        "majority; the dagger's one route is hand-to-hand, and a long "
        "fight is acceptable.",
        figure={"weapon": "dagger", "dexterity": 14, **QUICK},
        partner=PLATE,
        distance=3,
    ),
    Scenario(
        "hurt leather sword beside an unhurt leather sword",
        "A real threat, and a blow of its own worth more than a step: the "
        "hurt figure fights on, and loses the large majority.",
        figure={**LEATHER, **HURT},
        partner=LEATHER,
    ),
    Scenario(
        "hurt unarmoured dagger beside an unhurt plate sword, equal movement",
        "A real threat and no blow worth making: the caution stays, so the "
        "hurt figure steps away rather than swing or stand, and loses.",
        figure={"weapon": "dagger", **HURT},
        partner=PLATE,
    ),
    Scenario(
        "plate dagger with a sword at its belt v plate sword, equal movement",
        "The dagger scarcely gets through plate and the sword does: the "
        "figure changes to its sword, and the fight is near even.",
        figure={**PLATE, "weapon": "dagger", "spare_weapons": ["sword"]},
        partner=PLATE,
        distance=3,
    ),
)


def evaluate(index: int, choose_option: Chooser = policy.choose_option) -> dict:
    """Every seed of one scenario: each fight's row, what each figure
    chose over all of them, and what each chose first."""
    scenario = SCENARIOS[index]
    rows = []
    choices = {"figure": Counter(), "partner": Counter()}
    first = {"figure": Counter(), "partner": Counter()}
    for seed in range(SEEDS):
        opening: dict[int, str] = {}
        fight = play(scenario.build, seed, opening=opening, choose_option=choose_option)
        rows.append(fight.as_row())
        for figure_id, chosen in fight.choices.items():
            side = "figure" if figure_id == FIGURE_ID else "partner"
            choices[side].update(chosen)
            if figure_id in opening:
                first[side][opening[figure_id]] += 1
    return {
        "name": scenario.name,
        "expect": scenario.expect,
        "fights": rows,
        "choices": {side: dict(counted) for side, counted in choices.items()},
        "first": {side: dict(counted) for side, counted in first.items()},
    }


def shares(counted: dict[str, int], most: int = 5) -> str:
    """The options a figure chose most, each with its share of its turns."""
    total = sum(counted.values())
    ranked = sorted(counted.items(), key=lambda item: -item[1])[:most]
    return ", ".join(
        f"{actions.option_name(letter)} ({letter}) {count / total:.0%}"
        for letter, count in ranked
    )


def report(result: dict) -> str:
    """One scenario's results as text."""
    lines = [result["name"], f"  expect: {result['expect']}"]
    for limit in (SHORT_LIMIT, TURN_LIMIT):
        lines.append(f"  at {limit}: {tally(result['fights'], limit).text()}")
    for side in ("figure", "partner"):
        lines.append(f"  {side} chose: {shares(result['choices'][side])}")
        lines.append(f"  {side} first: {shares(result['first'][side])}")
    return "\n".join(lines)


if __name__ == "__main__":
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with Pool(processes) as pool:
        results = pool.map(evaluate, range(len(SCENARIOS)), chunksize=1)
    with open(sys.argv[1], "w") as out:
        json.dump(
            {
                "turn_limit": TURN_LIMIT,
                "seeds": SEEDS,
                "fields": list(ROW_FIELDS),
                "scenarios": results,
            },
            out,
        )
    for result in results:
        print(report(result))
