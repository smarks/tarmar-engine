"""How each fight a grid run left unfinished stood at the turn limit
(tarmar-engine #115).

``summarize.py`` counts the fights unfinished at 1000 turns; this replays
each one on the engine in hand and sorts it by the board it stopped on, so a
count can be read as dead ends of one kind or another. The first kind is
#115's: both figures with no weapon in hand, more than a hex apart, and
nothing chosen by either over the last :data:`LAST_TURNS` turns but DODGE.

usage (from the root of the checkout the grid was run on, ``PYTHONPATH=.``):
    unfinished.py GRID.json [PROCESSES]
"""

from __future__ import annotations

import json
import sys
from collections import Counter, deque
from multiprocessing import Pool

from fights import FIGURE_ID, PARTNER_ID, TURN_LIMIT
from grid import build

from tarmar_engine import actions, combat_math, engine, movement, policy
from tarmar_engine.state import BattleState, CombatantState
from tests.test_engine import SeededStubRoller

#: The turns before the limit whose choices say what a fight had come to.
LAST_TURNS = 100
UNFINISHED = "U"
DODGE = "c"
MISSILE_ATTACK = "f"
HTH_ATTACK = "t"
HTH_DISENGAGE = "v"

DISARMED_APART = "both disarmed, apart, both dodging at nothing (#115)"
ARCHERS_NEVER_LOOSE = (
    "two archers with their bows in hand who dodge and step away and never loose"
)
STRIKING_IN_CLOSE = "in hand-to-hand, both striking"
STRIKING_OR_ROLLING = "in hand-to-hand, striking or rolling to break away"


def ending(case: tuple, seed: int, weigh_load: bool) -> str:
    """One fight replayed to the turn limit, and the kind of board it
    stopped on."""
    state = build(case, weigh_load)
    figure, partner = state.by_id(FIGURE_ID), state.by_id(PARTNER_ID)
    chosen: deque[str] = deque(maxlen=2 * LAST_TURNS)

    def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
        decision = policy.choose_option(board, actor)
        chosen.append(actions.base_option(decision.chosen.letter))
        return decision

    roller = SeededStubRoller(seed)
    turns = 0
    while figure.active and partner.active and turns < TURN_LIMIT:
        turns += 1
        engine.run_turn(state, roller, lambda _event: None, choose)
    if not (figure.active and partner.active):
        return f"ended on turn {turns}"
    options = set(chosen)
    hands = [fighter.weapon for fighter in (figure, partner)]
    apart = combat_math.figure_distance(figure, partner) > 1
    in_close = movement.in_hand_to_hand(state, figure)
    if all(weapon.item_id == "" for weapon in hands) and apart and options == {DODGE}:
        return DISARMED_APART
    if all(weapon.is_missile for weapon in hands) and MISSILE_ATTACK not in options:
        return ARCHERS_NEVER_LOOSE
    if in_close and options == {HTH_ATTACK}:
        return STRIKING_IN_CLOSE
    if in_close and options <= {HTH_ATTACK, HTH_DISENGAGE}:
        return STRIKING_OR_ROLLING
    held = " and ".join(weapon.name or "bare hands" for weapon in hands)
    names = ", ".join(sorted(actions.option_name(letter) for letter in options))
    return f"other: {held}, {'apart' if apart else 'beside'}, choosing {names}"


def replay(job: tuple[tuple, int, bool]) -> str:
    """:func:`ending` of one job, for the pool."""
    return ending(*job)


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        run = json.load(source)
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    jobs = [
        (tuple(row["case"]), seed, run["weigh_load"])
        for row in run["rows"]
        for seed, fight in enumerate(row["fights"])
        if fight[0] == UNFINISHED
    ]
    with Pool(processes) as pool:
        endings = pool.map(replay, jobs, chunksize=4)
    print(f"{len(endings)} unfinished at {TURN_LIMIT} turns")
    for kind, count in Counter(endings).most_common():
        print(f"  {count:4d}  {kind}")
