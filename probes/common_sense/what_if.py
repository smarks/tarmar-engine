"""What the scenarios with a missile weapon in them do if its holder never
runs at its enemy (tarmar-engine #88).

Not a fix, and not policy code: the policy chooses as it stands, and where a
figure with a missile weapon in hand chose MOVE this takes its best other
option instead. The policy's own forecasts (a break-away's free plays among
them) still count that MOVE, so this bounds what pricing the run would do
rather than measuring it.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    what_if.py OUT.json [PROCESSES] [--armour-only]
"""

from __future__ import annotations

from scenarios import SCENARIOS, run
from seating import AMMUNITION, WEAPON_CLASSES

from tarmar_engine import actions, policy
from tarmar_engine.state import BattleState, CombatantState

MOVE = "a"


def shoots(weapon_name: str | None) -> bool:
    """Is a sheet's weapon a bow or a crossbow?"""
    return weapon_name is not None and WEAPON_CLASSES[weapon_name] in AMMUNITION


#: The scenarios with a bow or a crossbow in a figure's hand.
MISSILE_SCENARIOS = [
    index
    for index, scenario in enumerate(SCENARIOS)
    if shoots(scenario.figure.weapon) or shoots(scenario.partner.weapon)
]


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
    run(no_run_with_a_missile_weapon, MISSILE_SCENARIOS)
