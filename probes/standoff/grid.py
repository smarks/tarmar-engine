"""The 384-matchup grid (rebuilt from the driver's grid.py/grid90.py), the policy on both
sides, 60 seeds, 150 turns: per matchup W/L/U, turns, and the last turn's letters when unfinished.

usage: grid.py OUT.json
"""
import itertools
import json
import sys
from collections import Counter
from multiprocessing import Pool

from tarmar_engine import engine, policy
from tarmar_engine.state import BattleState, WeaponState
from tests.test_battle_rules_pass import DAGGER, SMALL_BOW
from tests.test_engine import SeededStubRoller
from tests.test_hth_table_and_destinations import in_hand_to_hand
from tests.test_state import make_combatant

SEEDS = 60
TURN_LIMIT = 150
BROADSWORD = WeaponState(item_id="broadsword", name="Broadsword", weapon_class="Striking", damage="2d6", str_req=12)
CROSSBOW = WeaponState(item_id="light_crossbow", name="Light Crossbow", weapon_class="Missile — Crossbows", damage="2d6", is_missile=True, reload_turns=3)
FIGURE_WEAPONS = {"sword": BROADSWORD, "bow": SMALL_BOW, "crossbow": CROSSBOW}
PARTNER_WEAPONS = {"sword": BROADSWORD, "dagger": DAGGER, "bow": SMALL_BOW, "bare": WeaponState()}
ARMOUR = {0: "None", 2: "Light", 3: "Medium", 5: "Heavy"}
CASES = list(itertools.product(FIGURE_WEAPONS, PARTNER_WEAPONS, (0, 5), (2, 5), (10, 13), (40, 12), (40, 12)))


def build(case):
    figure_weapon, partner_weapon, figure_stops, partner_stops, dexterity, figure_fatigue, partner_fatigue = case
    figure = make_combatant(1, name="Figure", q=0, r=0, facing=0, weapon=FIGURE_WEAPONS[figure_weapon], armour_tier=ARMOUR[figure_stops], stops=figure_stops, dexterity=dexterity, fatigue=figure_fatigue)
    partner = make_combatant(2, name="Partner", q=1, r=0, facing=3, weapon=PARTNER_WEAPONS[partner_weapon], armour_tier=ARMOUR[partner_stops], stops=partner_stops, fatigue=partner_fatigue, movement_modifier=1 if partner_weapon in ("dagger", "bare") else 0)
    return in_hand_to_hand(BattleState(arena_radius=8, combatants=[figure, partner]))


def evaluate(case):
    row = {"case": case, "W": 0, "L": 0, "U": 0, "D": 0, "turns": 0, "stuck": Counter(), "letters": Counter()}
    for seed in range(SEEDS):
        state = build(case)
        first, second = state.by_id(1), state.by_id(2)
        roller = SeededStubRoller(seed)
        turns = 0
        last = {}

        def choose(board, actor):
            decision = policy.choose_option(board, actor)
            last[actor.combatant_id] = decision.chosen.letter
            row["letters"][decision.chosen.letter] += 1
            return decision

        while first.active and second.active and turns < TURN_LIMIT:
            turns += 1
            last.clear()
            engine.run_turn(state, roller, lambda event: None, choose)
        outcome = "W" if first.active and not second.active else "L" if second.active and not first.active else "D" if not first.active else "U"
        row[outcome] += 1
        row["turns"] += turns
        if outcome == "U":
            row["stuck"]["".join(sorted(f"{last.get(1, '-')}{last.get(2, '-')}"))] += 1
    row["stuck"] = dict(row["stuck"]); row["letters"] = dict(row["letters"])
    return row


if __name__ == "__main__":
    with Pool(8) as pool:
        rows = pool.map(evaluate, CASES, chunksize=4)
    json.dump(rows, open(sys.argv[1], "w"))
    stuck = Counter(); letters = Counter()
    for row in rows:
        stuck.update(row["stuck"]); letters.update(row["letters"])
    fights = len(rows) * SEEDS
    print(sys.argv[1].rsplit("/", 1)[-1], "| fights", fights, "| unfinished", sum(r["U"] for r in rows), "| rows with any", sum(1 for r in rows if r["U"]), "| W", sum(r["W"] for r in rows), "L", sum(r["L"] for r in rows), "| mean turns", round(sum(r["turns"] for r in rows) / fights, 2), "| stuck", dict(stuck.most_common()), "| DODGE chosen", letters["c"] + letters["c_yield"])
