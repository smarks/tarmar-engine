"""What the scenarios with a missile weapon in them do if its holder never
runs at its enemy (tarmar-engine #88).

Not a fix, and not policy code: the policy chooses as it stands, and where a
figure with a missile weapon in hand chose MOVE this takes its best other
option instead. The policy's own forecasts (a break-away's free plays among
them) still count that MOVE, so this bounds what pricing the run would do
rather than measuring it.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    what_if.py OUT.json [PROCESSES]
"""

from __future__ import annotations

import json
import sys
from functools import partial
from multiprocessing import Pool

from fights import ROW_FIELDS, TURN_LIMIT
from scenarios import SCENARIOS, SEEDS, evaluate, report

from tarmar_engine import actions, policy
from tarmar_engine.state import BattleState, CombatantState

MOVE = "a"
#: The scenarios with a bow or a crossbow in a figure's hand.
MISSILE_SCENARIOS = tuple(
    index
    for index, scenario in enumerate(SCENARIOS)
    if {scenario.figure.get("weapon"), scenario.partner.get("weapon")}
    & {"bow", "crossbow"}
)


def no_run_with_a_missile_weapon(
    board: BattleState, actor: CombatantState
) -> policy.Decision:
    """The policy's choice, but for a figure with a missile weapon in hand
    that chose MOVE: its best-scored other option, the first of equals."""
    decision = policy.choose_option(board, actor)
    if actor.weapon.is_missile and actions.base_option(decision.chosen.letter) == MOVE:
        others = [
            candidate
            for candidate in decision.candidates
            if actions.base_option(candidate.letter) != MOVE
        ]
        if others:
            decision.chosen = max(others, key=lambda candidate: candidate.score)
    return decision


if __name__ == "__main__":
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with Pool(processes) as pool:
        results = pool.map(
            partial(evaluate, choose_option=no_run_with_a_missile_weapon),
            MISSILE_SCENARIOS,
            chunksize=1,
        )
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
