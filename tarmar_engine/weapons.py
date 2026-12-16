"""Missile rate of fire and reload, read off weapons.md (tarmar-studio #781).

weapons.md's Missile Weapons table carries the rates in its Notes column as
prose — "2 shots/turn if adjDEX 15+", "Every other turn; every if 14+",
"Every 3rd turn; every other 16+". The engine keeps no catalog (games own
theirs), so this module reads the published note instead: a game passes the
note from its catalog row and gets the numbers back, and the engine's drift
test parses the page through the same function.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import hexes
from .state import (
    BattleState,
    CombatantState,
    GroundWeapon,
    WeaponLength,
    WeaponState,
    bare_handed_damage,
)

_DOUBLE_SHOT = re.compile(r"2 shots/turn if adjDEX (\d+)\+")
_CYCLE_WORDS = {"every": 1, "every other": 2, "every 3rd": 3}
_CYCLE = r"(every(?: other| 3rd)?)"
_RELOAD = re.compile(
    rf"^{_CYCLE} turn; {_CYCLE}(?: turn)? (?:if )?(\d+)\+$", re.IGNORECASE
)


@dataclass(frozen=True)
class MissileRate:
    """The four rate numbers a :class:`WeaponState` carries."""

    double_shot_dex: int = 0
    reload_turns: int = 1
    quick_reload_dex: int = 0
    quick_reload_turns: int = 1


def missile_rate_from_note(note: str | None) -> MissileRate:
    """The rate a weapons.md Notes cell states; the plain rate for any other.

    Args:
        note: The Notes cell, e.g. ``"Every 3rd turn; every other 16+"``.

    Returns:
        The rate numbers. A note that states no rate (``"Including rocks"``,
        empty) is one shot, every turn.
    """
    text = (note or "").strip()
    double = _DOUBLE_SHOT.search(text)
    if double:
        return MissileRate(double_shot_dex=int(double.group(1)))
    reload = _RELOAD.match(text)
    if reload:
        return MissileRate(
            reload_turns=_CYCLE_WORDS[reload.group(1).lower()],
            quick_reload_dex=int(reload.group(3)),
            quick_reload_turns=_CYCLE_WORDS[reload.group(2).lower()],
        )
    return MissileRate()


def reload_cycle(weapon: WeaponState, dexterity: int) -> int:
    """Turns per shot for this weapon in these hands (1 = every turn)."""
    if weapon.quick_reload_dex and dexterity >= weapon.quick_reload_dex:
        return weapon.quick_reload_turns
    return weapon.reload_turns


def shots_per_turn(weapon: WeaponState, dexterity: int) -> int:
    """2 for a bow in hands quick enough for its note, else 1."""
    if weapon.double_shot_dex and dexterity >= weapon.double_shot_dex:
        return 2
    return 1


def is_fired_missile(weapon: WeaponState) -> bool:
    """A bow, sling or crossbow — fired, not thrown (One Last Shot's
    "Fire missile")."""
    return weapon.is_missile and not weapon.is_thrown


def has_last_shot(combatant: CombatantState) -> bool:
    """Has the figure a One Last Shot to take, were it engaged?

    action-options.md: "l | ONE LAST SHOT | Still | Fire missile (if ready
    before engaged)". The one reading of it, for the menu that offers option
    l and for the engine that turns a charged archer's MISSILE ATTACK into
    it (tarmar-engine #71). Whether the figure is engaged is the caller's.

    Args:
        combatant: The figure whose weapon in hand is read.

    Returns:
        Whether it holds a fired missile weapon (:func:`is_fired_missile`),
        loaded, with this engagement's shot not yet spent.
    """
    return (
        is_fired_missile(combatant.weapon)
        and combatant.weapon.reload_turns_left == 0
        and not combatant.last_shot_spent
    )


def can_shoot(combatant: CombatantState) -> bool:
    """Holds a missile or throwable weapon that is ready to loose now."""
    weapon = combatant.weapon
    if not (weapon.is_missile or weapon.is_thrown):
        return False
    return weapon.reload_turns_left == 0


def bare_hands(combatant: CombatantState) -> WeaponState:
    """What the figure fights with when no weapon is in its hand."""
    return WeaponState(damage=bare_handed_damage(combatant.strength))


def is_armed(combatant: CombatantState) -> bool:
    """Holds a weapon, or fights with natural ones (a beast).

    movement.md engages "In an armed enemy's front hex" (tarmar-studio #820).
    """
    return combatant.is_beast or combatant.weapon.item_id != ""


def throw_leaves_no_hand_weapon(combatant: CombatantState) -> bool:
    """Would a MISSILE (f) throw leave the figure with no hand weapon?

    The weapon in hand can be thrown but is no missile weapon (a dagger, a
    spear, a mace), and no spare hand weapon is carried. The policy keeps
    such a weapon rather than end the turn bare-handed, offering the throw
    to a player only (tarmar-studio #812); a consuming game reads the same
    answer here rather than copying the condition.
    """
    weapon = combatant.weapon
    return (
        weapon.is_thrown
        and not weapon.is_missile
        and not carried_hand_weapons(combatant)
    )


def carried_weapons(combatant: CombatantState) -> list[WeaponState]:
    """The weapons the figure carries besides the one in hand.

    action-options.md: "e | READY WEAPON | ... | Re-sling current, ready new
    weapon". Every carried weapon, in the order carried; an empty entry is
    no weapon. The one reading for the menu that offers e, the engine that
    plays it, and :func:`carried_hand_weapons` (tarmar-engine #86).

    Args:
        combatant: The figure whose carried weapons are read.

    Returns:
        The carried weapons READY WEAPON may take up; which one it takes is
        ``policy.best_weapon``'s pick.
    """
    return [spare for spare in combatant.spare_weapons if spare.item_id]


def carried_hand_weapons(combatant: CombatantState) -> list[WeaponState]:
    """The hand weapons the figure carries besides the one in hand.

    action-options.md: "m | CHANGE WEAPON | ... | Drop current, ready new
    non-missile". Every carried weapon (:func:`carried_weapons`) that is no
    missile weapon, in the order carried. The one reading for the menu that
    offers m, the engine that plays it, and
    :func:`throw_leaves_no_hand_weapon` (tarmar-engine #86).

    Args:
        combatant: The figure whose carried weapons are read.

    Returns:
        The carried weapons CHANGE WEAPON may take up; which one it takes is
        ``policy.best_weapon``'s pick.
    """
    return [spare for spare in carried_weapons(combatant) if not spare.is_missile]


#: How far off a weapon on the ground may be picked up from: its own hex or
#: one next to it (action-options.md: "grab from hex/adjacent").
PICK_UP_REACH = 1


def ground_weapons_in_reach(
    state: BattleState, combatant: CombatantState
) -> list[GroundWeapon]:
    """The weapons lying in the figure's hex or one next to it.

    action-options.md: "q | PICK UP WEAPON | Still | Drop yours, grab from
    hex/adjacent". The one reading for the menu that offers q and the
    engine that plays it (tarmar-engine #86).

    Args:
        state: The board, whose ``ground_weapons`` are read.
        combatant: The figure reaching for them.

    Returns:
        Each weapon within reach where it lies, in the order they fell.
    """
    return [
        lying
        for lying in state.ground_weapons
        if hexes.distance(lying.position, combatant.position) <= PICK_UP_REACH
    ]


def dagger_to_draw(combatant: CombatantState) -> WeaponState | None:
    """The dagger DRAW DAGGER (u) would ready, or ``None`` with none to draw.

    action-options.md's Hand-to-Hand Combat table: "u | DRAW DAGGER | Roll
    3d6 ≤ DEX to ready dagger". A dagger only (``WeaponState.hth_usable``):
    no other weapon is drawn in hand-to-hand, and none is picked up there. A
    figure with hands (no beast) whose hand holds no dagger already may draw
    the first dagger it carries; whatever its hand holds falls to its hex
    when the draw succeeds. The one reading for the hand-to-hand menu, a held
    figure's menu, the AI that scores the draw and the engine that plays it
    (tarmar-engine #86).

    Args:
        combatant: The figure whose hand and carried weapons are read.

    Returns:
        The dagger the draw would ready, or ``None``.
    """
    if combatant.is_beast or combatant.weapon.hth_usable:
        return None
    return next((spare for spare in combatant.spare_weapons if spare.hth_usable), None)


def fits_in_close(weapon: WeaponState) -> bool:
    """Is it a short weapon, one to strike with in hand-to-hand at the +4:
    bare hands, a dagger (``WeaponState.hth_usable``, whatever its length
    says) or another the catalog calls short, the cestus on a fist
    (tarmar-studio #369)?"""
    return (
        weapon.item_id == "" or weapon.hth_usable or weapon.length == WeaponLength.SHORT
    )


def has_short_weapon(combatant: CombatantState) -> bool:
    """Has the figure a short weapon in hand, and not bare hands alone: one
    it strikes in hand-to-hand with, by its own skill and damage? A beast has
    none."""
    return (
        not combatant.is_beast
        and combatant.weapon.item_id != ""
        and fits_in_close(combatant.weapon)
    )


def length_in_hand(combatant: CombatantState) -> WeaponLength | None:
    """How far what the figure fights with reaches: bare hands are short.

    ``None`` for a beast, whose natural weapons have no length, and with a
    bow or crossbow in hand, which makes no melee attack (tarmar-studio #369).
    """
    weapon = combatant.weapon
    if combatant.is_beast or weapon.is_missile:
        return None
    return WeaponLength.SHORT if fits_in_close(weapon) else WeaponLength(weapon.length)


#: The lengths from the shortest reach to the longest.
LENGTHS_BY_REACH: tuple[WeaponLength, ...] = (
    WeaponLength.SHORT,
    WeaponLength.MEDIUM,
    WeaponLength.LONG,
)


def is_longer(enemy: CombatantState, figure: CombatantState) -> bool:
    """Does ``enemy`` fight with a longer weapon than ``figure`` does, so that
    ``figure`` may step inside it (STEP INSIDE, tarmar-studio #369)? Never
    when either has no length to compare: a beast, or a bow in hand."""
    theirs, own = length_in_hand(enemy), length_in_hand(figure)
    if theirs is None or own is None:
        return False
    return LENGTHS_BY_REACH.index(theirs) > LENGTHS_BY_REACH.index(own)


def holds_weapon_unusable_in_close(combatant: CombatantState) -> bool:
    """Has the figure a weapon in hand that is not short, one hand-to-hand
    has no use for (:func:`fits_in_close`)?

    Spencer's rulings of 2026-12-08 (tarmar-engine #116): hand-to-hand
    needs free hands or a dagger in hand. A figure holding another weapon
    drops it, free, the same turn, to make ATTEMPT HTH (o), an HTH ATTACK
    (t) or a CHARGE ATTACK into hand-to-hand (``actions.CHARGE_HTH_OPTION``);
    kept in close, a medium one swings at range zero, −4 to hit
    (``combat_math.swings_at_range_zero``), and a long one cannot strike at
    all (:func:`too_long_in_close`). A beast has no hands, and its natural
    weapons are neither dropped nor swung at range zero.
    """
    return not combatant.is_beast and not fits_in_close(combatant.weapon)


def too_long_in_close(combatant: CombatantState) -> bool:
    """Has the figure a long weapon in hand, which in hand-to-hand can neither
    strike anyone nor parry (Spencer's direction of 2026-12-15, tarmar-studio
    #369)?"""
    return length_in_hand(combatant) == WeaponLength.LONG


def swings_in_close(combatant: CombatantState) -> bool:
    """Has the figure a weapon in hand that it may swing in hand-to-hand, at
    range zero: a medium one, and no bow or crossbow?"""
    return length_in_hand(combatant) == WeaponLength.MEDIUM


def has_melee_weapon(combatant: CombatantState) -> bool:
    """Can make option j/b's "Melee attack (non-missile)".

    A beast's natural weapons count; bare hands do not (bare-handed fighting
    is HTH, option t — tarmar-studio #815), and neither does a bow or
    crossbow held in hand.
    """
    if combatant.is_beast:
        return True
    weapon = combatant.weapon
    return weapon.item_id != "" and not weapon.is_missile
