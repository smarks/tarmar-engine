"""The kits tarmar-studio's battle generator deals (tarmar-engine #88).

A fight between figures in Plate Armor at STR 12 is a board no game deals:
by the published weights plate alone is an Overloaded load under STR 22.
The studio's generator (``battle/generation.py``, read 2026-12-07 at
b8e7530a) gives each archetype a kit and lightens it until the figure's STR
bears it at a Medium load or less: the shield steps down first, then the
weapon to a lighter one of its class and hands, then the armour. This module
deals the same kits from the engine's own published weights, so the probes
can be run on boards a game would seat.

The archetypes' weapons, armour and step-down tables below are the studio's
design choices, copied as parameters; if the generator changes they must be
read again. Its casters (the wizard and the fighter-mage) are left out: the
probes play no magic.
"""

from __future__ import annotations

from dataclasses import replace

from seating import (
    AMMUNITION,
    WEAPON_CLASSES,
    Sheet,
    load_levels,
    number,
    two_handed,
    weapon_rows,
)

#: The generator's weapon candidates by archetype, strongest first: the first
#: whose STR requirement the figure meets is dealt, the last whatever it
#: needs.
WEAPON_CANDIDATES: dict[str, tuple[str, ...]] = {
    "armoured fighter": ("Bastard Sword (1 hand)", "Broadsword", "War Ax", "Mace"),
    "unarmoured duelist": ("Saber", "Rapier", "Dagger"),
    "brawler": ("Dagger",),
    "archer": ("Longbow", "Horse Bow", "Small Bow"),
}
#: Each archetype's armour, its shield, and the piece it always keeps.
ARMOUR: dict[str, str | None] = {
    "armoured fighter": "Chainmail",
    "unarmoured duelist": None,
    "brawler": None,
    "archer": "Leather Armor",
}
SHIELD: dict[str, str | None] = {
    "armoured fighter": "Large Shield",
    "unarmoured duelist": "Main-Gauche",
    "brawler": None,
    "archer": None,
}
#: What an armour and a shield step down to, heaviest first; ``None`` is
#: going without. A piece in neither (the duelist's Main-Gauche) is kept.
ARMOUR_STEPS: dict[str, tuple[str | None, ...]] = {
    "Chainmail": ("Chainmail", "Leather Armor", "Cloth Armor", None),
    "Leather Armor": ("Leather Armor", "Cloth Armor", None),
}
SHIELD_STEPS: dict[str, tuple[str | None, ...]] = {
    "Large Shield": ("Large Shield", "Small Shield", None),
}
#: The heaviest load a generated figure carries, by movement.md's name.
HEAVIEST_DEALT_LOAD = "Medium"
#: The Weapon-skill level the generator gives the first figure of an
#: archetype with the weapon in hand (it rotates 4, 3, 5), and the least of
#: those.
DEALT_WEAPON_SKILL = 4
LEAST_DEALT_WEAPON_SKILL = 3


def pick_weapon(archetype: str, strength: int) -> str:
    """The archetype's first candidate weapon the figure's STR meets, the
    last when it meets none."""
    candidates = WEAPON_CANDIDATES[archetype]
    rows = weapon_rows()
    for name in candidates:
        if strength >= number(rows[name]["STR"]):
            return name
    return candidates[-1]


def lighter_weapons(name: str, strength: int) -> list[str]:
    """The lighter weapons that fight as ``name`` does, heaviest first: the
    same class and hands, one the STR meets. A missile weapon steps down to
    none."""
    weapon_class = WEAPON_CLASSES[name]
    if weapon_class in AMMUNITION:
        return []
    rows = weapon_rows()
    weight = number(rows[name]["Wt (lbs)"])
    lighter = [
        (number(rows[other]["Wt (lbs)"]), other)
        for other, other_class in WEAPON_CLASSES.items()
        if other_class == weapon_class
        and two_handed(other) == two_handed(name)
        and number(rows[other]["Wt (lbs)"]) < weight
        and number(rows[other]["STR"]) <= strength
    ]
    # Heaviest first, equal weights by name, as the generator orders them.
    ranked = sorted(lighter, key=lambda row: (-row[0], row[1].lower()))
    return [other for _weight, other in ranked]


def kit_steps(
    archetype: str, weapon_name: str, strength: int
) -> list[tuple[str, str | None, str | None]]:
    """The archetype's full kit, then each lighter one in the order the
    generator sheds them, as (weapon, armour, shield): for each armour, the
    weapon with each shield, then each lighter weapon with the least
    shield."""
    armour = ARMOUR[archetype]
    shield = SHIELD[archetype]
    armours = ARMOUR_STEPS.get(armour or "", (armour,))
    shields = SHIELD_STEPS.get(shield or "", (shield,))
    weapons = [weapon_name, *lighter_weapons(weapon_name, strength)]
    steps = []
    for worn in armours:
        steps += [(weapons[0], worn, carried) for carried in shields]
        steps += [(lighter, worn, shields[-1]) for lighter in weapons[1:]]
    return steps


def deal(archetype: str, **sheet_fields: int) -> Sheet:
    """The sheet of a figure the generator deals: the archetype's kit,
    lightened until its STR bears it at :data:`HEAVIEST_DEALT_LOAD` or less,
    the lightest kit when none is.

    Args:
        archetype: A key of :data:`WEAPON_CANDIDATES`.
        **sheet_fields: The figure's own :class:`seating.Sheet` fields: its
            attributes and its Fatigue.
    """
    figure = replace(Sheet(weapon_skill=DEALT_WEAPON_SKILL), **sheet_fields)
    names = [level.name for level in load_levels()]
    heaviest = names.index(HEAVIEST_DEALT_LOAD)
    steps = kit_steps(
        archetype, pick_weapon(archetype, figure.strength), figure.strength
    )
    dealt = [
        Sheet(
            **{
                **vars(figure),
                "weapon": weapon_name,
                "armour": armour,
                "shield": shield,
            }
        )
        for weapon_name, armour, shield in steps
    ]
    for sheet in dealt:
        if names.index(sheet.load.name) <= heaviest:
            return sheet
    return dealt[-1]
