"""Trace hand-to-hand: win rate and share of turns either figure spends in HTH.

Written by the reviewer (Opuslantern) to check the report's HTH claim; copied
here unchanged except for its paths. Prints (figure win rate, share of turns in
HTH, figure movement modifier, partner movement modifier) per matchup.

usage: trace_hth.py
"""
import sys
from pathlib import Path
PROBE = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE))
import run_grid, grids, figures, variants  # noqa
from tarmar_engine import engine, policy
from tarmar_engine.state import BattleState
from tests.test_engine import SeededStubRoller

def trace(first_side, second_side, seeds, variant="today"):
    variants.install(variant)
    turns_total = in_hth = wins = 0
    for seed in seeds:
        a = run_grid.seat(first_side, 1, *grids.ADJACENT[:2]); b = run_grid.seat(second_side, 2, *grids.ADJACENT[2:])
        state = BattleState(arena_radius=grids.ARENA_RADIUS, combatants=[a, b]); roller = SeededStubRoller(seed)
        t = 0
        while a.active and b.active and t < grids.TURN_LIMIT:
            t += 1
            engine.run_turn(state, roller, lambda e: None, policy.choose_option)
            in_hth += bool(a.hth_with or b.hth_with)
        turns_total += t; wins += a.active and not b.active
    return wins/len(seeds), in_hth/turns_total, a.movement_modifier, b.movement_modifier

S = grids.Side
print("dagger STR15 v broadsword STR12 leather:", trace(S(15,"dagger","leather_armor"), S(12,"broadsword","leather_armor"), range(40)))
print("broadsword STR18 v broadsword STR12 leather:", trace(S(18,"broadsword","leather_armor"), S(12,"broadsword","leather_armor"), range(40)))
print("STR12/DEX14 v STR13/DEX13 broadsword:", trace(S(12,"broadsword","leather_armor",14), S(13,"broadsword","leather_armor",13), range(60)))
print("STR18/DEX8 v STR13/DEX13 broadsword:", trace(S(18,"broadsword","leather_armor",8), S(13,"broadsword","leather_armor",13), range(60)))
