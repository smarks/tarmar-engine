"""The fight grids: every cell a probe run plays, with its sample size.

Each cell is two figures and a rule. Figure 1 is the one the row describes ("the
figure"); figure 2 is its partner. Every cell plays the same seeds,
``range(fights)``, through the tests' ``SeededStubRoller``, so a cell under two
variants faces the same dice until the outcomes diverge.

Grids:

* ``mirror``  : both sides the same weapon and armour, STR 6/9/12/15/18 a side.
* ``mirror_half_floor`` : the mirror grid's cells under variant D (``half_floor``),
  every STR pair played, none taken from B by identity.
* ``mirror_str8`` : STR 8 against STR 12 on the mirror grid's weapons and
  armour, today, E and F only (added with E; F added with F).
* ``armour``  : the figure's armour (none/leather/chainmail/plate) against a
  partner in leather, same weapon, same STR both sides.
* ``weapons`` : the figure's weapon at STR 12/15/18 against a STR 12 broadsword,
  both in leather or both in plate.
* ``missile`` : a missile figure 6 hexes from a broadsword partner of its own STR,
  both in leather, under each missile policy.
* ``builds``  : 26 points split between STR and DEX, every build against every
  other, with a broadsword or the heaviest sword-line weapon it can wield.
* ``builds_rapier`` : the STR 8/DEX 18 build with a rapier (STR 9 required, so
  it rolls at -1) against each other build with its heaviest sword-line weapon,
  both seating orders, today, E and F (added with F).
* ``beasts``  : a broadsword figure in leather at STR 9-18 against four bestiary
  creatures; natural attacks never take the bonus.

Variant E (``dex_ladder``) is one of the main variants: it is played in every
cell of every grid (and, in the missile grid, under each missile policy), because
it changes damage at every STR except 10 and 11, the STR 12 partners included.
Variant F (``shared_ladder``) is one too: it changes damage at the same scores and
moves DEX's to-hit and initiative step below DEX 10, which every figure in
chainmail or plate (DEX 12 less 3 or 5) and the low-DEX builds reach.

Variant C (``positive``) differs from A (``full``) only for a score whose
modifier is negative, below 8; a cell whose figures are all STR 8 or more would
replay A's fights exactly, so C is played only where a side is below 8 (and
:mod:`run_grid` checks the identity on a sample, ``--check-identity``).
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass

from variants import SHARED_LADDER, attribute_modifier

TURN_LIMIT = 150
ADJACENT = ((0, 0), 0, (1, 0), 3)
APART = ((-3, 0), 0, (3, 0), 3)
ARENA_RADIUS = 8

STRENGTHS = (6, 9, 12, 15, 18)
MAIN_VARIANTS = ("today", "full", "half", "dex_ladder", SHARED_LADDER)
#: The variants the STR 8 and nimble-rapier grids play: A to D add nothing there.
LADDER_VARIANTS = ("today", "dex_ladder", SHARED_LADDER)
DEFAULT_MISSILE_POLICY = "bows_and_slings"
#: The sword line by STR requirement: a figure's "fit" weapon is the heaviest it meets.
SWORD_LINE = (
    ("dagger", 0),
    ("rapier", 9),
    ("saber", 10),
    ("shortsword", 11),
    ("broadsword", 12),
    ("bastard_sword_1h", 13),
    ("two_handed_sword", 14),
    ("battle_axe", 15),
    ("great_sword", 16),
)
FIT = "fit"


def fit_weapon(strength: int) -> str:
    """The heaviest sword-line weapon whose STR requirement ``strength`` meets."""
    return [item for item, requirement in SWORD_LINE if requirement <= strength][-1]


@dataclass(frozen=True)
class Side:
    strength: int
    weapon: str
    armour: str
    dexterity: int = 12
    beast: str = ""


@dataclass(frozen=True)
class Cell:
    grid: str
    variant: str
    missile_policy: str
    figure: Side
    partner: Side
    start: str
    fights: int

    def row(self) -> dict:
        flat = {"grid": self.grid, "variant": self.variant, "missile_policy": self.missile_policy}
        for prefix, side in (("figure", self.figure), ("partner", self.partner)):
            for key, value in asdict(side).items():
                flat[f"{prefix}_{key}"] = value
        flat.update(start=self.start, fights=self.fights)
        return flat


def variants_for(*strengths: int) -> tuple[str, ...]:
    """The main variants, plus C wherever a side's modifier is negative."""
    if any(attribute_modifier(strength) < 0 for strength in strengths):
        return (*MAIN_VARIANTS, "positive")
    return MAIN_VARIANTS


def mirror(fights: int) -> list[Cell]:
    cells = []
    for weapon, armour, first, second in itertools.product(
        ("dagger", "broadsword", "great_sword", "halberd"),
        ("none", "leather_armor", "plate_armor"),
        STRENGTHS,
        STRENGTHS,
    ):
        for variant in variants_for(first, second):
            cells.append(
                Cell("mirror", variant, DEFAULT_MISSILE_POLICY, Side(first, weapon, armour), Side(second, weapon, armour), "adjacent", fights)
            )
    return cells


def mirror_half_floor(fights: int) -> list[Cell]:
    """The mirror grid's cells under variant D, every STR pair (added after review)."""
    return [
        Cell(cell.grid, "half_floor", cell.missile_policy, cell.figure, cell.partner, cell.start, cell.fights)
        for cell in mirror(fights)
        if cell.variant == "today"
    ]


def mirror_str8(fights: int) -> list[Cell]:
    """STR 8 against STR 12 on the mirror grid's weapons and armour, today, E, F.

    Added with variant E: STR 8 is the lowest score E penalises that A to D leave
    at 0, and the mirror grid has no STR 8. A to D give neither side a bonus here,
    so they would replay today's fights and are not played. F was added with F.
    """
    loadouts = itertools.product(
        ("dagger", "broadsword", "great_sword", "halberd"),
        ("none", "leather_armor", "plate_armor"),
    )
    return [
        Cell(
            "mirror_str8",
            variant,
            DEFAULT_MISSILE_POLICY,
            Side(8, weapon, worn),
            Side(12, weapon, worn),
            "adjacent",
            fights,
        )
        for weapon, worn in loadouts
        for variant in LADDER_VARIANTS
    ]


def armour(fights: int) -> list[Cell]:
    cells = []
    for worn, loadout, strength in itertools.product(
        ("none", "leather_armor", "chainmail", "plate_armor"), ("broadsword", FIT), (9, 12, 15, 18)
    ):
        weapon = fit_weapon(strength) if loadout == FIT else loadout
        for variant in variants_for(strength):
            cells.append(
                Cell("armour", variant, DEFAULT_MISSILE_POLICY, Side(strength, weapon, worn), Side(strength, weapon, "leather_armor"), "adjacent", fights)
            )
    return cells


def weapons(fights: int) -> list[Cell]:
    cells = []
    for weapon, strength, worn in itertools.product(
        ("dagger", "shortsword", "broadsword", "morningstar", "two_handed_sword", "great_sword", "battle_axe", "halberd", "pike_axe"),
        (12, 15, 18),
        ("leather_armor", "plate_armor"),
    ):
        for variant in variants_for(strength):
            cells.append(
                Cell("weapons", variant, DEFAULT_MISSILE_POLICY, Side(strength, weapon, worn), Side(12, "broadsword", worn), "adjacent", fights)
            )
    return cells


def missile(fights: int) -> list[Cell]:
    cells = []
    for weapon, strength in itertools.product(
        ("sling", "small_bow", "longbow", "light_crossbow", "heavy_crossbow"), (9, 12, 15, 18)
    ):
        rules = [("today", DEFAULT_MISSILE_POLICY)] + [
            (variant, policy)
            for variant in MAIN_VARIANTS[1:]
            for policy in ("bows_and_slings", "all_missiles", "no_missiles")
        ]
        for variant, policy in rules:
            cells.append(
                Cell("missile", variant, policy, Side(strength, weapon, "leather_armor"), Side(strength, "broadsword", "leather_armor"), "apart", fights)
            )
    return cells


BUILDS = ((18, 8), (16, 10), (14, 12), (13, 13), (12, 14), (10, 16), (8, 18))


def builds(fights: int) -> list[Cell]:
    cells = []
    for (first, second), loadout in itertools.product(itertools.permutations(BUILDS, 2), ("broadsword", FIT)):
        sides = []
        for strength, dexterity in (first, second):
            weapon = fit_weapon(strength) if loadout == FIT else loadout
            sides.append(Side(strength, weapon, "leather_armor", dexterity=dexterity))
        for variant in MAIN_VARIANTS:  # no build is below STR 8
            cells.append(Cell("builds", variant, DEFAULT_MISSILE_POLICY, sides[0], sides[1], "adjacent", fights))
    return cells


NIMBLE = (8, 18)
NIMBLE_WEAPON = "rapier"


def builds_rapier(fights: int) -> list[Cell]:
    """The STR 8/DEX 18 build with a rapier against the field, today, E and F."""
    nimble = Side(NIMBLE[0], NIMBLE_WEAPON, "leather_armor", dexterity=NIMBLE[1])
    cells = []
    for strength, dexterity in BUILDS:
        if (strength, dexterity) == NIMBLE:
            continue
        weapon = fit_weapon(strength)
        other = Side(strength, weapon, "leather_armor", dexterity=dexterity)
        for first, second in ((nimble, other), (other, nimble)):
            for variant in LADDER_VARIANTS:
                cells.append(
                    Cell(
                        "builds_rapier",
                        variant,
                        DEFAULT_MISSILE_POLICY,
                        first,
                        second,
                        "adjacent",
                        fights,
                    )
                )
    return cells


BEASTS = ("Gray Wolf", "Black Bear", "Lion", "Tiger")


def beasts(fights: int) -> list[Cell]:
    cells = []
    for creature, strength in itertools.product(BEASTS, (9, 12, 15, 18)):
        for variant in MAIN_VARIANTS:
            cells.append(
                Cell("beasts", variant, DEFAULT_MISSILE_POLICY, Side(strength, "broadsword", "leather_armor"), Side(0, "", "", beast=creature), "adjacent", fights)
            )
    return cells


GRIDS = {
    "mirror": (mirror, 200),
    "mirror_half_floor": (mirror_half_floor, 200),
    "mirror_str8": (mirror_str8, 200),
    "armour": (armour, 500),
    "weapons": (weapons, 500),
    "missile": (missile, 500),
    "builds": (builds, 300),
    "builds_rapier": (builds_rapier, 300),
    "beasts": (beasts, 500),
}
