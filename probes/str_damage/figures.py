"""Weapons, armour and figures for the STR-damage probes, read from the canon.

Every weapon and armour number comes from the canon's ``equipment.json``
(``TARMAR_CANON_DIR``, default ``/Users/sam/dev/tarmar-canon``); missile rates are
parsed from its Notes through the engine's own ``weapons.missile_rate_from_note``.

A figure's derived numbers follow the published rules:

* Fatigue = CON + WIS + INT + max(DEX, STR) + 2d6, the 2d6 taken at its mean 7
  (derived-pools.md); Body = ceil(2/3 x Fatigue).
* Effective DEX = DEX + the armour's DEX penalty (attack-rolls.md).
* Movement modifier = CON + STR + DEX attribute modifiers (movement.md); gaits are
  walk 4 / jog 7 / run 12 / sprint 18 plus it, with the armour's gait limits
  (leather: no sprint; chainmail and heavier: no run or sprint).
* Not modelled: encumbrance (movement.md's load table), shields, Weapon skill
  (every figure is at level 0).
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import replace
from pathlib import Path

from tarmar_engine import weapons
from tarmar_engine.state import CombatantState, WeaponState

from variants import CANON_DIRECTORY, attribute_modifier

EQUIPMENT = json.loads((Path(CANON_DIRECTORY) / "equipment.json").read_text())
MISSILE_SUBCATEGORY = "missile"
#: Every figure's other attributes: an ordinary adventurer.
BASE_DEXTERITY = 12
CONSTITUTION = 12
INTELLIGENCE = 10
WISDOM = 10
MEAN_TWO_DICE = 7
NO_ARMOUR = "none"
GAIT_LIMITS = {None: (True, True), "no_sprint": (True, False), "no_run_sprint": (False, False)}


def weapon(item_id: str) -> WeaponState:
    """The canon's weapon ``item_id`` as the engine sees it."""
    row = EQUIPMENT["weapons"][item_id]
    is_missile = row["subcategory"] == MISSILE_SUBCATEGORY
    rate = weapons.missile_rate_from_note(row.get("notes"))
    return WeaponState(
        item_id=item_id,
        name=row["name"],
        weapon_class=row["weapon_class"],
        damage=row["damage"],
        str_req=row["str_req"] or 0,
        is_missile=is_missile,
        is_thrown=bool(row["throwable"]) and (not is_missile or item_id == "thrown_rock"),
        hth_usable=item_id == "dagger",
        double_shot_dex=rate.double_shot_dex,
        reload_turns=rate.reload_turns,
        quick_reload_dex=rate.quick_reload_dex,
        quick_reload_turns=rate.quick_reload_turns,
    )


def armour(armour_id: str) -> tuple[str, int, int, str | None]:
    """``(tier, stops, DEX penalty, movement restriction)`` for a canon armour, or none."""
    if armour_id == NO_ARMOUR:
        return "None", 0, 0, None
    row = EQUIPMENT["armor"][armour_id]
    return row["armour_tier"], row["stops"], row["dex_penalty"], row["movement_restriction"]


def fatigue_and_body(strength: int, dexterity: int = BASE_DEXTERITY) -> tuple[int, int]:
    """derived-pools.md's Fatigue (2d6 at its mean) and Body."""
    fatigue = CONSTITUTION + WISDOM + INTELLIGENCE + max(dexterity, strength) + MEAN_TWO_DICE
    return fatigue, math.ceil(fatigue * 2 / 3)


def figure(
    combatant_id: int,
    *,
    strength: int,
    weapon_id: str | None,
    armour_id: str,
    position: tuple[int, int],
    facing: int,
    dexterity: int = BASE_DEXTERITY,
) -> CombatantState:
    """A figure seated as the studio seats a character, at the given STR."""
    tier, stops, dexterity_penalty, restriction = armour(armour_id)
    fatigue, body = fatigue_and_body(strength, dexterity)
    movement_modifier = (
        attribute_modifier(CONSTITUTION)
        + attribute_modifier(strength)
        + attribute_modifier(dexterity)
    )
    may_run, may_sprint = GAIT_LIMITS[restriction]
    held = weapon(weapon_id) if weapon_id else WeaponState()
    return CombatantState(
        combatant_id=combatant_id,
        name=f"Figure {combatant_id}",
        strength=strength,
        dexterity=dexterity + dexterity_penalty,
        intelligence=INTELLIGENCE,
        wisdom=WISDOM,
        constitution=CONSTITUTION,
        max_fatigue=fatigue,
        max_body=body,
        fatigue=fatigue,
        body=body,
        q=position[0],
        r=position[1],
        facing=facing,
        weapon=replace(held),
        armour_tier=tier,
        stops=stops,
        move_walk=max(1, 4 + movement_modifier),
        move_jog=max(1, 7 + movement_modifier),
        move_run=max(1, 12 + movement_modifier) if may_run else 0,
        move_sprint=max(1, 18 + movement_modifier) if may_sprint else 0,
        movement_modifier=movement_modifier,
    )


# --------------------------------------------------------------------- beasts
# A mirror of tarmar-studio's battle/adaptation.py ``snapshot_beast`` and
# ``beast_attack`` pass 1 (the first melee attack whose damage opens on a dice
# expression), with movement.md's 4:7:12 gait proportions. Passes 2 and 3 are not
# mirrored: the probe only seats beasts that pass 1 arms.
BESTIARY = Path(os.environ.get("TARMAR_STUDIO_DIR", "/Users/sam/dev/tarmar-studio")) / (
    "bestiary/fixtures/beasts.json"
)
DICE_PREFIX = re.compile(r"^\s*(\d+d\d+(?:\s*[+-]\s*\d+)?)")
GAIT_PROPORTIONS = {"walk": 4 / 12, "jog": 7 / 12}
RUN_BASE = 12


def beasts() -> dict[str, dict]:
    """The studio's bestiary fixture, by name."""
    return {row["fields"]["name"]: row["fields"] for row in json.loads(BESTIARY.read_text())}


def natural_attack(fields: dict) -> WeaponState | None:
    """``beast_attack``'s pass 1: the first melee entry with a leading dice expression."""
    for attack in fields.get("attacks") or []:
        weapon_class = attack.get("weapon_class") or ""
        if not weapon_class or weapon_class.startswith("Missile"):
            continue
        match = DICE_PREFIX.match(attack.get("damage") or "")
        if match:
            return WeaponState(
                item_id="",
                name=attack.get("name") or "natural attack",
                weapon_class=weapon_class,
                damage=match.group(1).replace(" ", ""),
            )
    return None


def beast(combatant_id: int, name: str, *, position: tuple[int, int], facing: int) -> CombatantState:
    """A bestiary creature seated as the studio seats it."""
    fields = beasts()[name]
    attack = natural_attack(fields)
    if attack is None:
        raise ValueError(f"{name} has no natural attack the probe can seat")
    movement = fields["movement"]
    return CombatantState(
        combatant_id=combatant_id,
        name=name,
        strength=fields["strength"],
        dexterity=fields["dexterity"],
        intelligence=fields["intelligence"],
        wisdom=fields["wisdom"],
        constitution=fields["constitution"],
        max_fatigue=fields["fatigue_pool"],
        max_body=fields["body_pool"],
        fatigue=fields["fatigue_pool"],
        body=fields["body_pool"],
        q=position[0],
        r=position[1],
        facing=facing,
        weapon=attack,
        armour_tier=fields["armour_tier"],
        stops=fields["stops"],
        move_walk=max(1, round(movement * GAIT_PROPORTIONS["walk"])),
        move_jog=max(1, round(movement * GAIT_PROPORTIONS["jog"])),
        move_run=movement,
        move_sprint=0,
        movement_modifier=movement - RUN_BASE,
        size_hexes=fields["size_hexes"],
        is_beast=True,
    )
