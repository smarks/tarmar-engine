"""A figure seated as tarmar-studio seats a character (tarmar-engine #88).

The tests' ``make_combatant`` gives every figure DEX 12, Walk 4, Jog 7 and
Run 12 whatever it wears, so the first #88 measurements had figures in plate
running. A game seats what the rules give (tarmar-studio's
``battle.services.snapshot_character``, read 2026-12-07 at b8e7530a):

* combat DEX is DEX less the armour's own penalty, never under 0;
* the movement modifier is the CON, STR and DEX modifiers off the Attributes
  table (8 to 13 is +0), the armour's penalty not in it;
* each gait is its base distance plus the movement modifier plus the load's
  penalty, never under 0, and none at all when the armour or the load
  forbids it; an Overloaded figure walks its 1 hex;
* the load is every pound carried, the armour worn included, against STR;
* a gait with no distance is seated as 0, but for Walk, which is at least 1,
  and Jog, which falls back to the Walk distance;
* the shield in use adds its Stops and its DEX penalty to the armour's, and
  its bonus to the Target Number of a blow at its bearer.

Every number is read here from the engine's own published pages
(``tarmar_engine/spec``): armor-and-shields.md, weapons.md, movement.md and
attack-rolls.md's Armour Tiers. Three things those pages do not carry are
parameters of this probe: the Attributes table's modifiers, each weapon's
class, and which weapon serves in hand-to-hand.

``weigh_load=False`` seats the armour's own penalty and bars alone and
leaves the load unweighed, as the first seated re-run of #88 did.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import tarmar_engine
from tarmar_engine import weapons as weapon_rates
from tarmar_engine.state import WeaponState

SPEC = Path(tarmar_engine.__file__).resolve().parent / "spec"
ARMOUR_PAGE = SPEC / "equipment" / "armor-and-shields.md"
WEAPONS_PAGE = SPEC / "equipment" / "weapons.md"
MOVEMENT_PAGE = SPEC / "combat" / "action-options" / "movement.md"
ATTACK_ROLLS_PAGE = SPEC / "combat" / "action-options" / "attack-rolls.md"

#: The gaits, fastest first, as movement.md's Speed table names them.
GAITS: tuple[str, ...] = ("sprint", "run", "jog", "walk")
#: The Attributes table's modifiers, which the movement modifier reads
#: (movement.md: "8–13 is +0"): one a point outside that band, the nearest
#: printed row's past 3 and 18. The table is on the public Attributes page,
#: which the engine's spec folder does not carry.
ATTRIBUTE_MODIFIER_BAND = (8, 13)
ATTRIBUTE_MODIFIER_LIMIT = 5
#: Each weapon's class on attack-rolls.md's matrix, which weapons.md does
#: not print.
WEAPON_CLASSES: dict[str, str] = {
    "Dagger": "Piercing",
    "Rapier": "Piercing",
    "Saber": "Striking",
    "Shortsword": "Striking",
    "Broadsword": "Striking",
    "Bastard Sword (1 hand)": "Striking",
    "Hatchet": "Striking",
    "Hammer": "Striking",
    "Mace": "Striking",
    "Small Ax": "Striking",
    "War Ax": "Striking",
    "Morningstar": "Striking",
    "Nunchaku": "Striking",
    "Great Sword": "Heavy Striking",
    "Small Bow": "Missile — Bows",
    "Horse Bow": "Missile — Bows",
    "Longbow": "Missile — Bows",
    "Light Crossbow": "Missile — Crossbows",
}
#: The weapon the Hand-to-Hand table lets a figure strike with in close.
HTH_WEAPON = "Dagger"
#: What a missile weapon shoots, by its class: carried, so weighed.
AMMUNITION: dict[str, str] = {
    "Missile — Bows": "Arrows (20)",
    "Missile — Crossbows": "Quarrels (20)",
}
#: weapons.md's marks: †† may be thrown, † is two-handed.
THROWN_MARK = "††"
TWO_HANDED_MARK = "†"
WEAPON_MARKS = "†,"
#: The pages print a minus as U+2212 and "none" as an em dash.
MINUS = "−"
NOTHING = "—"


def pipe_tables(page: Path) -> list[list[dict[str, str]]]:
    """Every pipe table on a page: each a list of rows, a row its cells by
    the table's own column names."""
    tables: list[list[dict[str, str]]] = []
    header: list[str] | None = None
    for line in page.read_text().splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if header is None:
            header = cells
            tables.append([])
        elif not all(set(cell) <= {"-", " ", ":"} for cell in cells):
            tables[-1].append(dict(zip(header, cells, strict=True)))
    return tables


def table_with(page: Path, column: str) -> list[dict[str, str]]:
    """The rows of every table on ``page`` that has ``column``."""
    return [
        row for table in pipe_tables(page) if table for row in table if column in row
    ]


def number(cell: str) -> float:
    """A cell's number: U+2212 read as minus, an em dash as 0, thousands
    commas dropped."""
    text = cell.replace(MINUS, "-").replace(",", "").strip()
    return 0.0 if text in ("", NOTHING) else float(text)


def forbidden_gaits(cell: str) -> frozenset[str]:
    """The gaits a restriction cell forbids: those it names after "Cannot",
    and every gait but Walk for "Walk only"."""
    text = cell.lower()
    if text.startswith("walk only"):
        return frozenset(GAITS) - {"walk"}
    if not text.startswith("cannot"):
        return frozenset()
    return frozenset(gait for gait in GAITS if gait in text)


@dataclass(frozen=True)
class Armour:
    """One row of armor-and-shields.md, with its tier.

    Attributes:
        stops: The damage it stops.
        dex_penalty: What it takes from DEX, 0 or less.
        weight: Its weight in pounds.
        forbidden: The gaits it forbids.
        tier: Its row on attack-rolls.md's Armour Tiers table.
    """

    stops: int
    dex_penalty: int
    weight: float
    forbidden: frozenset[str]
    tier: str


@dataclass(frozen=True)
class LoadLevel:
    """One row of movement.md's Encumbrance table.

    Attributes:
        name: The level.
        max_multiplier: The most STR-pounds it holds, or ``None`` for the
            level that takes the rest.
        penalty: What it takes from every gait, 0 or less.
        forbidden: The gaits it forbids.
        walk_limit: Its cap on Walk in hexes, or ``None``.
    """

    name: str
    max_multiplier: float | None
    penalty: int
    forbidden: frozenset[str]
    walk_limit: int | None


@cache
def armour_tiers() -> dict[str, str]:
    """Each armour word attack-rolls.md's Armour Tiers table lists, to its
    tier."""
    tiers: dict[str, str] = {}
    for row in table_with(ATTACK_ROLLS_PAGE, "Armour"):
        for word in row["Armour"].split(","):
            tiers[word.strip().lower()] = row["Tier"]
    return tiers


@cache
def armours() -> dict[str, Armour]:
    """armor-and-shields.md's rows by Type."""
    tiers = armour_tiers()
    rows = {}
    for row in table_with(ARMOUR_PAGE, "Stops"):
        name = row["Type"]
        # "Plate Armor" is the tiers table's "plate", "Half-Plate" its
        # "half-plate": the longest listed word the name starts with.
        words = [word for word in tiers if name.lower().startswith(word)]
        rows[name] = Armour(
            stops=int(number(row["Stops"])),
            dex_penalty=int(number(row["DEX"])),
            weight=number(row["Wt (lbs)"]),
            forbidden=forbidden_gaits(row["Movement Restriction"]),
            tier=tiers[max(words, key=len)] if words else "None",
        )
    return rows


@cache
def weapon_rows() -> dict[str, dict[str, str]]:
    """weapons.md's rows by weapon name, its marks kept under "marks"."""
    rows = {}
    for row in table_with(WEAPONS_PAGE, "Weapon"):
        name = row["Weapon"].rstrip(WEAPON_MARKS)
        rows[name] = {**row, "marks": row["Weapon"][len(name) :]}
    return rows


@cache
def gait_bases() -> dict[str, int]:
    """Each gait's base distance off movement.md's Speed table ("12 +
    modifier")."""
    rows = {row["Speed"].lower(): row for row in table_with(MOVEMENT_PAGE, "Speed")}
    return {gait: int(rows[gait]["Distance (hexes)"].split("+")[0]) for gait in GAITS}


@cache
def load_levels() -> tuple[LoadLevel, ...]:
    """movement.md's Encumbrance table, lightest first."""
    levels = []
    for row in table_with(MOVEMENT_PAGE, "Load Level"):
        carried = row["Weight Carried"]
        bound = re.search(r"to STR(?:×([\d.]+))?", carried)
        limit = re.search(r"(\d+) hex max", row["Restrictions"])
        levels.append(
            LoadLevel(
                name=row["Load Level"],
                max_multiplier=float(bound.group(1) or 1) if bound else None,
                penalty=int(number(row["Movement Penalty"])),
                forbidden=forbidden_gaits(row["Restrictions"]),
                walk_limit=int(limit.group(1)) if limit else None,
            )
        )
    return tuple(levels)


def two_handed(name: str) -> bool:
    """Does weapons.md mark the weapon two-handed (a † that is no part of a
    ††)?"""
    marks = weapon_rows()[name]["marks"].replace(THROWN_MARK, "")
    return TWO_HANDED_MARK in marks


def attribute_modifier(score: int) -> int:
    """The Attributes table's modifier for a score."""
    low, high = ATTRIBUTE_MODIFIER_BAND
    if score < low:
        return max(-ATTRIBUTE_MODIFIER_LIMIT, score - low)
    return min(ATTRIBUTE_MODIFIER_LIMIT, max(0, score - high))


def weapon(name: str) -> WeaponState:
    """A weapon as weapons.md prints it, with its class off
    :data:`WEAPON_CLASSES` and its rate read from its note as the engine
    reads one (``weapons.missile_rate_from_note``)."""
    row = weapon_rows()[name]
    weapon_class = WEAPON_CLASSES[name]
    is_missile = weapon_class in AMMUNITION
    rate = weapon_rates.missile_rate_from_note(row.get("Notes"))
    return WeaponState(
        item_id=name.lower().replace(" ", "_"),
        name=name,
        weapon_class=weapon_class,
        damage=row["Damage"].replace(MINUS, "-"),
        str_req=int(number(row["STR"])),
        is_missile=is_missile,
        is_thrown=THROWN_MARK in row["marks"],
        hth_usable=name == HTH_WEAPON,
        double_shot_dex=rate.double_shot_dex,
        reload_turns=rate.reload_turns,
        quick_reload_dex=rate.quick_reload_dex,
        quick_reload_turns=rate.quick_reload_turns,
    )


@dataclass(frozen=True)
class Sheet:
    """What a character sheet says of a figure before it is seated.

    Attributes:
        strength: STR.
        dexterity: DEX, the armour's penalty not yet taken.
        constitution: CON.
        armour: armor-and-shields.md's Type, or ``None`` for no armour.
        shield: The shield in use, by the same table's Type (a Main-Gauche
            is one), or ``None``.
        weapon: The weapon in hand by weapons.md's name, or ``None`` for
            bare hands.
        weapon_skill: Its Weapon-skill level with that weapon.
        spares: The weapons carried besides, by name.
        fatigue: The Fatigue it begins with, of ``max_fatigue``.
        max_fatigue: Its whole Fatigue.
    """

    strength: int = 12
    dexterity: int = 12
    constitution: int = 12
    armour: str | None = None
    shield: str | None = None
    weapon: str | None = "Broadsword"
    weapon_skill: int = 0
    spares: tuple[str, ...] = ()
    fatigue: int = 40
    max_fatigue: int = 40

    @property
    def carried_weight(self) -> float:
        """Every pound carried: the armour worn, the shield, each weapon,
        and a missile weapon's ammunition."""
        rows = weapon_rows()
        carried = [name for name in (self.weapon, *self.spares) if name]
        ammunition = {
            AMMUNITION[WEAPON_CLASSES[name]]
            for name in carried
            if WEAPON_CLASSES[name] in AMMUNITION
        }
        weight = sum(number(rows[name]["Wt (lbs)"]) for name in carried)
        weight += sum(number(rows[name]["Wt (lbs)"]) for name in ammunition)
        for piece in (self.armour, self.shield):
            if piece:
                weight += armours()[piece].weight
        return weight

    @property
    def load(self) -> LoadLevel:
        """The Encumbrance level its carried weight puts it at."""
        levels = load_levels()
        for level in levels:
            if (
                level.max_multiplier is None
                or self.carried_weight <= self.strength * level.max_multiplier
            ):
                return level
        return levels[-1]

    @property
    def movement_modifier(self) -> int:
        """movement.md's CON, STR and DEX modifiers, summed."""
        return sum(
            attribute_modifier(score)
            for score in (self.constitution, self.strength, self.dexterity)
        )


def seat(sheet: Sheet, *, weigh_load: bool = True) -> dict:
    """The ``make_combatant`` fields of a sheet's figure, seated as the
    module docstring says.

    Args:
        sheet: The figure.
        weigh_load: Weigh what it carries? ``False`` seats the armour's own
            DEX penalty and gait bars and no load.
    """
    worn = armours()[sheet.armour] if sheet.armour else None
    shield = armours()[sheet.shield] if sheet.shield else None
    forbidden = worn.forbidden if worn else frozenset()
    penalty = 0
    walk_limit = None
    if weigh_load:
        load = sheet.load
        forbidden |= load.forbidden
        penalty = load.penalty
        walk_limit = load.walk_limit
    modifier = sheet.movement_modifier
    distances = {
        gait: 0 if gait in forbidden else max(0, base + modifier + penalty)
        for gait, base in gait_bases().items()
    }
    if walk_limit is not None:
        distances["walk"] = walk_limit
    walk = distances["walk"] or 1
    pieces = [piece for piece in (worn, shield) if piece]
    # A shield adds its Stops to the armour's and the same number to the
    # Target Number of a blow at its bearer (attack-rolls.md's Shield bonus
    # prints the figures armor-and-shields.md's Stops column does), but for
    # the Target Number beside a two-handed weapon.
    shield_bonus = shield.stops if shield else 0
    if sheet.weapon and two_handed(sheet.weapon):
        shield_bonus = 0
    return {
        "strength": sheet.strength,
        "dexterity": max(
            0, sheet.dexterity + sum(piece.dex_penalty for piece in pieces)
        ),
        "constitution": sheet.constitution,
        "armour_tier": worn.tier if worn else "None",
        "stops": sum(piece.stops for piece in pieces),
        "shield_bonus": shield_bonus,
        "weapon": weapon(sheet.weapon) if sheet.weapon else WeaponState(),
        "weapon_skill_level": sheet.weapon_skill,
        "spare_weapons": [weapon(name) for name in sheet.spares],
        "move_walk": walk,
        "move_jog": distances["jog"] or walk,
        "move_run": distances["run"],
        "move_sprint": distances["sprint"],
        "movement_modifier": modifier,
        "fatigue": sheet.fatigue,
        "max_fatigue": sheet.max_fatigue,
    }
