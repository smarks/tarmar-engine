"""STR-to-damage variants for the analysis probes: a probe-level patch, nothing in the engine.

Six rules for what Strength adds to a weapon's damage:

* ``today``    : nothing (attack-rolls.md as published).
* ``full``     : variant A, the whole attribute modifier.
* ``half``     : variant B, half the modifier, rounded toward zero.
* ``positive`` : variant C, the modifier when it is above 0, else nothing.
* ``half_floor``: variant D, B's half with C's floor: ``max(0, int(modifier / 2))``.
* ``dex_ladder``: variant E, DEX's to-hit ladder applied to STR:
  ``tarmar_rules.combat.dex_modifier(strength)``, ``floor((STR - 10) / 2)``,
  unclamped, negative below 10. It ignores the attribute modifier table.
* ``shared_ladder``: variant F, one ladder for STR and DEX (:func:`shared_ladder`):
  STR adds it to damage, DEX reads it for to-hit, dodge and initiative in place of
  ``tarmar_rules``' ``dex_modifier``, and a Piercing weapon (the class read from
  the weapon) adds the larger of the STR and DEX steps instead of the STR step
  (finesse). DEX's step is read from the figure's combat DEX, its armour's
  penalty included, as the engine's ``dex_bonus`` reads it.

A to D read the modifier from the canon's ``skill-rules.json`` (``attribute_modifier``,
the table attributes.md prints, clamped at 3 and 18), the same table
tarmar-studio's ``calculate_attribute_modifier`` reads; set ``TARMAR_CANON_DIR``
to point at a canon checkout other than ``/Users/sam/dev/tarmar-canon``.

Which blows take it (``MISSILE_POLICIES``):

* every melee and thrown weapon in a hand (``item_id`` set);
* bows and slings under ``bows_and_slings`` (the default), every missile
  weapon under ``all_missiles``, no missile weapon under ``no_missiles``;
  crossbows only under ``all_missiles``;
* never bare hands or a beast's natural attack (``item_id`` empty): the
  bare-handed table already prices STR in, and the bestiary's figures are the
  creature's whole blow.

The bonus joins the damage modifier: added once, with the first damage roll, so a
critical's extra dice rolls do not repeat it (the engine's #824 reading of
"the damage modifier counts once").

How it is wired, with no edit to ``tarmar_engine``:

* Engine: :meth:`TurnRunner.resolve_attack` is wrapped to note the expression the
  weapon rolls and its STR-adjusted form; :meth:`TurnRunner.roll` swaps the
  first ``purpose="damage"`` roll of that expression for the adjusted one. The
  seeded roller throws the same dice for ``2d6`` and ``2d6+3``, so a fight's
  random stream stays aligned across variants until the outcomes diverge.
* Policy: ``policy._attack_forecast`` and ``policy._hth_strike_forecast`` are
  wrapped to hold an adjusted copy of the actor's weapon in its hand while the
  forecast is computed, then put the original back. The AI therefore scores
  blows with the damage the engine will roll.
* DEX under F: :func:`install` rebinds every module attribute in ``tarmar_rules``
  and ``tarmar_engine`` that holds the published ``dex_modifier`` (the function
  itself in ``tarmar_rules.combat``, which its ``to_hit_bonus`` and
  ``dodge_modifier`` call; the package's and ``tarmar_engine.resolution``'s
  re-exports; ``tarmar_engine.state``'s import, which ``dex_bonus`` and so
  initiative read) to :func:`shared_ladder`, and back for every other variant.
  ``check_patch.py`` checks the engine's rolls and the policy's forecasts read it.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from tarmar_rules.combat import dex_modifier

from tarmar_engine import engine, policy
from tarmar_engine.dice import parse_dice_expression
from tarmar_engine.state import CombatantState, WeaponState

CANON_DIRECTORY = Path(os.environ.get("TARMAR_CANON_DIR", "/Users/sam/dev/tarmar-canon"))
_MODIFIER_TABLE = json.loads((CANON_DIRECTORY / "skill-rules.json").read_text())[
    "attribute_modifier"
]
LOWEST_SCORE: int = _MODIFIER_TABLE["lowest_score"]
MODIFIERS: tuple[int, ...] = tuple(_MODIFIER_TABLE["modifiers"])

SHARED_LADDER = "shared_ladder"
VARIANTS = (
    "today",
    "full",
    "half",
    "positive",
    "half_floor",
    "dex_ladder",
    SHARED_LADDER,
)
VARIANT_LABELS = {
    "today": "today (no STR)",
    "full": "A: full modifier",
    "half": "B: half, toward zero",
    "positive": "C: positive side only",
    "half_floor": "D: half of the positive side",
    "dex_ladder": "E: DEX's ladder",
    SHARED_LADDER: "F: shared ladder + finesse",
}
MISSILE_POLICIES = ("bows_and_slings", "all_missiles", "no_missiles")
BOW_CLASS = "Missile — Bows"
CROSSBOW_CLASS = "Missile — Crossbows"
FINESSE_CLASS = "Piercing"
#: The packages whose ``dex_modifier`` bindings F replaces.
ENGINE_PACKAGES = ("tarmar_rules", "tarmar_engine")


def attribute_modifier(score: int) -> int:
    """attributes.md's modifier, clamped to the printed table (canon ruling #806)."""
    index = min(max(score - LOWEST_SCORE, 0), len(MODIFIERS) - 1)
    return MODIFIERS[index]


def shared_ladder(score: int) -> int:
    """Variant F's one ladder for STR and DEX.

    3 -> -3, 4-5 -> -2, 6-7 -> -1, 8-11 -> 0, 12-13 -> +1, 14-15 -> +2,
    16-17 -> +3, 18-19 -> +4, then +1 for every 2 points above 18. Below 3 the
    same two-point steps continue (2 -> -3, 1 -> -4); the rule names no score
    below 3.
    """
    if score >= 10:
        return (score - 10) // 2
    return -((9 - score) // 2)


def dexterity_modifier(variant: str, dexterity: int) -> int:
    """DEX's to-hit step under ``variant``: F's shared ladder, else the published."""
    if variant == SHARED_LADDER:
        return shared_ladder(dexterity)
    return dex_modifier(dexterity)


def variant_bonus(variant: str, strength: int) -> int:
    """The damage a variant adds for ``strength``, before asking whether the weapon takes it."""
    if variant == "today":
        return 0
    if variant == "dex_ladder":
        return dex_modifier(strength)  # DEX's to-hit ladder, from the rules package
    if variant == SHARED_LADDER:
        return shared_ladder(strength)
    modifier = attribute_modifier(strength)
    if variant == "full":
        return modifier
    if variant == "half":
        return int(modifier / 2)  # int() truncates toward zero: +5 -> +2, -5 -> -2
    if variant == "positive":
        return max(0, modifier)
    if variant == "half_floor":
        return max(0, int(modifier / 2))
    raise ValueError(f"unknown variant {variant!r}")


def weapon_takes_strength(weapon: WeaponState, missile_policy: str) -> bool:
    """Does this weapon's damage take a STR bonus under ``missile_policy``?"""
    if not weapon.item_id:
        return False  # bare hands (table has STR) or a beast's natural attack
    if weapon.is_missile and not weapon.is_thrown:
        if missile_policy == "all_missiles":
            return True
        if missile_policy == "no_missiles":
            return False
        if missile_policy == "bows_and_slings":
            return weapon.weapon_class == BOW_CLASS
        raise ValueError(f"unknown missile policy {missile_policy!r}")
    return True  # melee, and thrown weapons whatever their row


def adjusted_expression(expression: str, bonus: int) -> str:
    """``expression`` with ``bonus`` folded into its modifier: ``2d6-1`` +3 -> ``2d6+2``."""
    count, sides, modifier = parse_dice_expression(expression)
    total = modifier + bonus
    return f"{count}d{sides}" if total == 0 else f"{count}d{sides}{total:+d}"


def weapon_damage_bonus(
    variant: str, strength: int, dexterity: int, weapon_class: str
) -> int:
    """``variant_bonus``, with F's finesse: a Piercing weapon takes the larger step."""
    bonus = variant_bonus(variant, strength)
    if variant == SHARED_LADDER and weapon_class == FINESSE_CLASS:
        return max(bonus, shared_ladder(dexterity))
    return bonus


def damage_bonus(combatant: CombatantState, weapon: WeaponState) -> int:
    """The bonus the active variant gives ``combatant`` with ``weapon``."""
    if not weapon_takes_strength(weapon, ACTIVE["missile_policy"]):
        return 0
    return weapon_damage_bonus(
        ACTIVE["variant"], combatant.strength, combatant.dexterity, weapon.weapon_class
    )


ACTIVE: dict[str, str] = {"variant": "today", "missile_policy": "bows_and_slings"}
_PENDING: dict[str, str] = {}

_original_resolve_attack = engine.TurnRunner.resolve_attack
_original_roll = engine.TurnRunner.roll
_original_attack_forecast = policy._attack_forecast
_original_hth_strike_forecast = policy._hth_strike_forecast


def _resolve_attack(self, attacker, defender, *, ranged, weapon_override=None, **keywords):
    weapon = weapon_override or attacker.weapon
    bonus = damage_bonus(attacker, weapon)
    _PENDING.clear()
    if bonus:
        _PENDING["from"] = weapon.damage
        _PENDING["to"] = adjusted_expression(weapon.damage, bonus)
    try:
        return _original_resolve_attack(
            self, attacker, defender, ranged=ranged, weapon_override=weapon_override, **keywords
        )
    finally:
        _PENDING.clear()


def _roll(self, specification, *, purpose, **keywords):
    if purpose == "damage" and _PENDING and specification == _PENDING["from"]:
        specification = _PENDING["to"]
        _PENDING.clear()  # once: a critical's later rolls are dice only
    return _original_roll(self, specification, purpose=purpose, **keywords)


def _with_adjusted_weapon(actor: CombatantState, forecast, *arguments, **keywords):
    bonus = damage_bonus(actor, actor.weapon)
    if not bonus:
        return forecast(*arguments, **keywords)
    held = actor.weapon
    actor.weapon = replace(held, damage=adjusted_expression(held.damage, bonus))
    try:
        return forecast(*arguments, **keywords)
    finally:
        actor.weapon = held


def _attack_forecast(actor, defender, **keywords):
    return _with_adjusted_weapon(actor, _original_attack_forecast, actor, defender, **keywords)


def _hth_strike_forecast(state, actor, defender, **keywords):
    return _with_adjusted_weapon(
        actor, _original_hth_strike_forecast, state, actor, defender, **keywords
    )


def dex_modifier_bindings() -> list[tuple[object, str]]:
    """Every ``(module, name)`` in :data:`ENGINE_PACKAGES` bound to DEX's step.

    Matches the published ``dex_modifier`` and :func:`shared_ladder` alike, so the
    bindings F replaced are found again to put back.
    """
    return [
        (module, name)
        for module_name, module in list(sys.modules.items())
        if module is not None and module_name.split(".")[0] in ENGINE_PACKAGES
        for name, value in list(vars(module).items())
        if value is dex_modifier or value is shared_ladder
    ]


def install(variant: str, missile_policy: str = "bows_and_slings") -> None:
    """Make ``variant`` the rule for every attack and forecast in this process."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}")
    if missile_policy not in MISSILE_POLICIES:
        raise ValueError(f"unknown missile policy {missile_policy!r}")
    ACTIVE["variant"] = variant
    ACTIVE["missile_policy"] = missile_policy
    engine.TurnRunner.resolve_attack = _resolve_attack
    engine.TurnRunner.roll = _roll
    policy._attack_forecast = _attack_forecast
    policy._hth_strike_forecast = _hth_strike_forecast
    ladder = shared_ladder if variant == SHARED_LADDER else dex_modifier
    for module, name in dex_modifier_bindings():
        setattr(module, name, ladder)
