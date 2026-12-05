"""The 384-matchup grid with a stand-off called: a probe-level prototype, nothing in the engine.

A fight is called a stand-off (S) at the start of the first turn on which no active figure has
anything that gets through any enemy's armour on an ordinary hit: not its bare hands, not the
weapon in its hand, not one it carries, not one lying anywhere on the board. Every such blow
lands damage only on a natural 20's extra roll. Otherwise as grid.py (60 seeds, 150 turns).

usage: grid_standoff.py OUT.json
"""
import json
import sys
from collections import Counter
from multiprocessing import Pool

sys.path.insert(0, "/private/tmp/claude-501/s/993659706714/scratchpad/e89")
import grid
from tarmar_engine import combat_math, engine, policy
from tests.test_engine import SeededStubRoller

combat = policy.combat


def gets_through(expression, weapon_class, target):
    stops = combat.applied_armour_stops(target.stops, weapon_class, target.armour_tier)
    return combat_math.expected_damage(expression, stops) > 0


def can_hurt(state, striker, target):
    if gets_through(combat_math.bare_handed_expression(striker), "Striking", target):
        return True
    weapons = [striker.weapon, *striker.spare_weapons, *(lying.weapon for lying in state.ground_weapons)]
    return any(weapon.item_id and gets_through(weapon.damage, weapon.weapon_class, target) for weapon in weapons)


def stand_off(state):
    figures = state.active_combatants()
    return not any(can_hurt(state, striker, target) for striker in figures for target in state.enemies_of(striker) if target.active)


def evaluate(case):
    row = {"case": case, "W": 0, "L": 0, "U": 0, "D": 0, "S": 0, "turns": 0, "S_at_start": 0, "S_turns": 0, "stuck": Counter()}
    for seed in range(grid.SEEDS):
        state = grid.build(case)
        first, second = state.by_id(1), state.by_id(2)
        roller = SeededStubRoller(seed)
        turns = 0
        last = {}
        called = False

        def choose(board, actor):
            decision = policy.choose_option(board, actor)
            last[actor.combatant_id] = decision.chosen.letter
            return decision

        while first.active and second.active and turns < grid.TURN_LIMIT:
            if stand_off(state):
                called = True
                break
            turns += 1
            last.clear()
            engine.run_turn(state, roller, lambda event: None, choose)
        if called:
            outcome = "S"
            row["S_at_start"] += turns == 0
            row["S_turns"] += turns
        else:
            outcome = "W" if first.active and not second.active else "L" if second.active and not first.active else "D" if not first.active else "U"
        row[outcome] += 1
        row["turns"] += turns
        if outcome == "U":
            row["stuck"]["".join(sorted(f"{last.get(1, '-')}{last.get(2, '-')}"))] += 1
    row["stuck"] = dict(row["stuck"])
    return row


if __name__ == "__main__":
    with Pool(8) as pool:
        rows = pool.map(evaluate, grid.CASES, chunksize=4)
    json.dump(rows, open(sys.argv[1], "w"))
    stuck = Counter()
    for row in rows:
        stuck.update(row["stuck"])
    fights = len(rows) * grid.SEEDS
    total = lambda key: sum(r[key] for r in rows)
    print(sys.argv[1].rsplit("/", 1)[-1], "| fights", fights, "| W", total("W"), "L", total("L"), "| stand-offs called", total("S"), "(", total("S_at_start"), "before turn 1; the rest after a mean", round((total("S_turns")) / max(1, total("S") - total("S_at_start")), 1), "turns ) in", sum(1 for r in rows if r["S"]), "rows | unfinished", total("U"), "in", sum(1 for r in rows if r["U"]), "rows | mean turns", round(total("turns") / fights, 2), "| stuck", dict(stuck.most_common()))
