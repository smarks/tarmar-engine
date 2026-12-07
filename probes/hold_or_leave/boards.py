"""The boards tarmar-engine #89 is judged on: fights that are, or come to
be, in hand-to-hand, where a figure chooses each turn between striking in
close and rolling to break away.

Three kinds, as ``probes/common_sense/scenarios.py`` names them. A "dealt"
board seats kits tarmar-studio's generator deals, and those carry the most
weight. A "hand-built" board is one the hand-to-hand tests pin, built with
the tests' own helpers and seated as they seat it: every figure has the
tests' Run of 12, the swordsman in chainmail among them, whom a game would
seat with none. An "absurd" board
has a figure in Plate Armor at a STR that cannot bear it, #89's own board
among them, and is held only to ending legitimately and making sense.

Run with ``probes/common_sense`` on the path beside this folder: the seating
and the dealt kits are that folder's, imported, not copied.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from fights import pair
from scenarios import (
    ARCHER,
    BRAWLER,
    FIGHTER,
    HURT_FATIGUE,
    RUNNING_ARCHER,
    SCENARIOS,
    STRONG_FIGHTER,
)

from tarmar_engine.state import BattleState, WeaponState
from tests.test_battle_rules_pass import DAGGER, SMALL_BOW
from tests.test_hth_table_and_destinations import (
    LIGHT_CROSSBOW,
    fighter_and_archer,
    held_pair,
)

DEALT = "dealt"
HAND_BUILT = "hand-built, as the tests pin it"
ABSURD = "absurd"
#: The knife fighter and the brawler the hand-to-hand tests hold an archer
#: and a crossbowman with: leather, quicker than the figure they hold.
KNIFE_FIGHTER = {
    "weapon": DAGGER,
    "armour_tier": "Light",
    "stops": 2,
    "fatigue": 12,
    "movement_modifier": 1,
}
TEST_BRAWLER = {
    "weapon": WeaponState(),
    "armour_tier": "Light",
    "stops": 2,
    "movement_modifier": 1,
}
#: The Fatigue the hurt archer of the swordsman's board is given, either
#: side of where the forecast has the swordsman strike or break away.
HURT_ARCHER_FATIGUES = (2, 3, 5, 8)
#: The seated scenarios of ``probes/common_sense`` re-measured here, by the
#: number each report prints.
SEATED_SCENARIOS = (1, 2, 9, 10, 11, 12)


@dataclass(frozen=True)
class Board:
    """One board.

    Attributes:
        name: What a person would call it; the figure named first is id 1.
        kind: :data:`DEALT`, :data:`HAND_BUILT` or :data:`ABSURD`.
        build: Builds its starting state, afresh each call.
        in_close: Does it begin in hand-to-hand? Only such a board has a
            forecast to read at its first turn.
    """

    name: str
    kind: str
    build: Callable[[], BattleState]
    in_close: bool = True


def hurt_archer(fatigue: int) -> BattleState:
    """The #38 board at DEX 10 with the archer down to ``fatigue``."""
    state = fighter_and_archer(fighter_dexterity=10)
    state.by_id(2).fatigue = fatigue
    return state


def scenario_board(number: int) -> Board:
    """A ``probes/common_sense`` scenario as a board here."""
    scenario = SCENARIOS[number - 1]
    return Board(
        f"scenario {number}: {scenario.name}",
        scenario.kind,
        scenario.build,
        in_close=scenario.in_close,
    )


def dealt(figure, partner, *, distance: int = 1, in_close: bool = True) -> Callable:
    """A builder of two dealt figures, in close unless told otherwise."""
    return lambda: pair(figure, partner, distance=distance, in_close=in_close)


BOARDS: tuple[Board, ...] = (
    Board(
        "fighter held in close by a brawler",
        DEALT,
        dealt(FIGHTER, BRAWLER),
    ),
    Board(
        "fighter v brawler, begun 6 hexes apart (scenario 32)",
        DEALT,
        dealt(FIGHTER, BRAWLER, distance=6, in_close=False),
        in_close=False,
    ),
    Board(
        "archer who can run held in close by a brawler (scenario 44)",
        DEALT,
        dealt(RUNNING_ARCHER, BRAWLER),
    ),
    Board(
        "archer held in close by a brawler",
        DEALT,
        dealt(ARCHER, BRAWLER),
    ),
    Board(
        "hurt fighter at STR 18 held in close by a hurt brawler (scenario 41)",
        DEALT,
        dealt(
            replace(STRONG_FIGHTER, fatigue=HURT_FATIGUE),
            replace(BRAWLER, fatigue=HURT_FATIGUE),
        ),
    ),
    Board(
        "fighter at STR 18 held in close by a brawler",
        DEALT,
        dealt(STRONG_FIGHTER, BRAWLER),
    ),
    Board(
        "fighter held in close by an archer who can run",
        DEALT,
        dealt(FIGHTER, RUNNING_ARCHER),
    ),
    *(
        Board(
            f"swordsman in chainmail at DEX {dexterity} held with a leather "
            "archer (the #38 board)",
            HAND_BUILT,
            lambda dexterity=dexterity: fighter_and_archer(fighter_dexterity=dexterity),
        )
        for dexterity in (10, 11, 12)
    ),
    *(
        Board(
            f"the #38 board at DEX 10, the archer down to {fatigue} Fatigue",
            HAND_BUILT,
            lambda fatigue=fatigue: hurt_archer(fatigue),
        )
        for fatigue in HURT_ARCHER_FATIGUES
    ),
    *(
        Board(
            f"archer at STR {strength}, DEX 13, held by a leather knife fighter",
            HAND_BUILT,
            lambda strength=strength: held_pair(
                {"weapon": SMALL_BOW, "dexterity": 13, "strength": strength},
                KNIFE_FIGHTER,
            ),
        )
        for strength in (11, 12)
    ),
    Board(
        "crossbow at DEX 10 held by a leather brawler",
        HAND_BUILT,
        lambda: held_pair({"weapon": LIGHT_CROSSBOW, "dexterity": 10}, TEST_BRAWLER),
    ),
    *(scenario_board(number) for number in SEATED_SCENARIOS),
)
