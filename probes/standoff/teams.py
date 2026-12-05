"""Team fights with throwable hand weapons, the policy on every figure: how often DODGE is chosen and how long fights run."""
import sys
from collections import Counter

from tarmar_engine import engine, policy
from tarmar_engine.state import BattleState, WeaponState
from tests.test_battle_rules_pass import DAGGER
from tests.test_engine import SeededStubRoller
from tests.test_state import make_combatant

SPEAR = WeaponState(item_id="spear", name="Spear", weapon_class="Piercing", damage="1d6+1", str_req=11, is_thrown=True)
SWORD = make_combatant().weapon
ARMOUR = {"none": ("None", 0), "light": ("Light", 2), "plate": ("Heavy", 5)}


def board(per_side, weapon, armour, spare):
    tier, stops = ARMOUR[armour]
    figures = []
    for index in range(per_side):
        for team, q, facing in (("near", -4, 0), ("far", 4, 3)):
            figures.append(make_combatant(len(figures) + 1, name=f"{team}{index}", q=q, r=index * 2 - per_side + 1, facing=facing, team=team, weapon=weapon, armour_tier=tier, stops=stops, spare_weapons=[SWORD] if spare else []))
    return BattleState(arena_radius=8, combatants=figures)


for per_side in (1, 3, 4):
    for weapon in (DAGGER, SPEAR):
        for armour in ("none", "plate"):
            for spare in (False, True):
                letters = Counter(); turns_total = 0; unfinished = 0
                for seed in range(20):
                    state = board(per_side, weapon, armour, spare); roller = SeededStubRoller(seed)
                    def choose(game, figure):
                        decision = policy.choose_option(game, figure); letters[decision.chosen.letter.removesuffix("_yield")] += 1; return decision
                    for turn in range(1, 121):
                        engine.run_turn(state, roller, lambda event: None, choose)
                        if len({f.team for f in state.active_combatants()}) <= 1:
                            break
                    else:
                        unfinished += 1
                    turns_total += turn
                total = sum(letters.values())
                print(f"{per_side}v{per_side} {weapon.name:6} {armour:5} spare sword={spare!s:5}: mean turns {turns_total / 20:5.1f} unfinished {unfinished:2}/20 | DODGE {letters['c'] / total:5.1%} MOVE {letters['a'] / total:5.1%} CHARGE {letters['b'] / total:5.1%} ATTACK {letters['j'] / total:5.1%} THROW {letters['f'] / total:5.1%} DEFEND {letters['k'] / total:5.1%} n {letters['n'] / total:5.1%}")
