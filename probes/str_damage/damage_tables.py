"""Exact per-hit numbers for representative weapons under each STR variant.

No sampling: every figure is the engine's own exact distribution
(``combat_math.expected_damage`` / ``expected_landed_damage`` over
``dice.sum_distribution``), the armour through ``resolution.applied_armour_stops``
(plate-cracking included), the hit chance through ``attack_numbers``'s inputs
(``resolution.target_number``, ``to_hit_bonus``, ``hit_probability``).

Per weapon, STR, variant and armour:

* ``ordinary_hit``  : E[damage after armour] of a hit that is no natural 20.
* ``gets_through``  : P(an ordinary hit does at least 1 damage).
* ``per_swing``     : P(hit) x E[landed damage, natural 20's double dice included],
  for an attacker of DEX 12 and Weapon skill 0 (STR-fit penalty applied) against a
  defender of DEX 12 wearing that armour (its DEX penalty lowers the dodge).

Under F the attacker's DEX step reads F's ladder too (``variants.install``); at the
attacker's DEX 12 and a defender's dodge, floored at 0, it gives today's numbers.

usage: damage_tables.py OUT.csv [VARIANT]  (a VARIANT's rows are appended to OUT.csv)
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))

import csv_rows  # noqa: E402
import figures  # noqa: E402
import variants  # noqa: E402

from tarmar_engine import combat_math  # noqa: E402
from tarmar_engine import resolution as combat  # noqa: E402
from tarmar_engine.dice import parse_dice_expression, sum_distribution  # noqa: E402

WEAPONS = (
    "dagger",
    "shortsword",
    "broadsword",
    "great_sword",
    "battle_axe",
    "halberd",
    "pike_axe",
    "sling",
    "small_bow",
    "longbow",
    "light_crossbow",
    "heavy_crossbow",
)
STRENGTHS = (3, 5, 8, 10, 12, 13, 14, 15, 16, 17, 18, 19, 24, 30)
ARMOURS = ("none", "leather_armor", "chainmail", "plate_armor")
ATTACKER_DEXTERITY = 12
DEFENDER_DEXTERITY = 12


def chance_through(expression: str, stops: int) -> float:
    count, sides, modifier = parse_dice_expression(expression)
    return sum(
        probability
        for total, probability in sum_distribution(count, sides).items()
        if total + modifier - stops > 0
    )


def rows(played=variants.VARIANTS):
    for weapon_id, strength, variant, missile_policy, armour_id in itertools.product(
        WEAPONS, STRENGTHS, played, ("bows_and_slings", "all_missiles"), ARMOURS
    ):
        weapon = figures.weapon(weapon_id)
        if missile_policy == "all_missiles" and not weapon.is_missile:
            continue
        variants.install(variant, missile_policy)
        attacker = figures.figure(1, strength=strength, weapon_id=weapon_id, armour_id="none", position=(0, 0), facing=0)
        bonus = variants.damage_bonus(attacker, weapon)
        expression = variants.adjusted_expression(weapon.damage, bonus)
        tier, stops, dexterity_penalty, _restriction = figures.armour(armour_id)
        applied = combat.applied_armour_stops(stops, weapon.weapon_class, tier)
        target = combat.target_number(
            weapon.weapon_class,
            tier,
            shield_bonus=0,
            defender_dodge=combat.dodge_modifier(DEFENDER_DEXTERITY + dexterity_penalty),
        )
        to_hit = combat.to_hit_bonus(
            effective_dexterity=ATTACKER_DEXTERITY,
            skill_level=0,
            effective_strength=strength,
            str_req=weapon.str_req or None,
        )
        hit = combat.hit_probability(target, to_hit)
        yield {
            "weapon": weapon_id,
            "weapon_class": weapon.weapon_class,
            "str_req": weapon.str_req,
            "strength": strength,
            "variant": variant,
            "missile_policy": missile_policy,
            "armour": armour_id,
            "stops_applied": applied,
            "expression": expression,
            "bonus": bonus,
            "ordinary_hit": round(combat_math.expected_damage(expression, applied), 4),
            "gets_through": round(chance_through(expression, applied), 4),
            "target_number": target,
            "to_hit_bonus": to_hit,
            "hit_chance": round(hit, 4),
            "per_swing": round(hit * combat_math.expected_landed_damage(expression, applied), 4),
        }


def main() -> None:
    output = Path(sys.argv[1])
    only = sys.argv[2:3]
    table = list(rows(tuple(only) or variants.VARIANTS))
    csv_rows.write_rows(output, table, append=bool(only))
    print(f"{len(table)} rows -> {output}")


if __name__ == "__main__":
    main()
