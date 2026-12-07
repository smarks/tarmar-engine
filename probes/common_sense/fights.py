"""Seeded fights with the AI on both sides, and how each one ended.

Shared by the probes beside it (tarmar-engine #88). A probe runs against
whichever engine is importable: run it from the root of the checkout to
measure, with that root on ``PYTHONPATH`` (the figures are built with the
tests' own helpers), for example::

    cd <checkout> && PYTHONPATH=. uv run python <this folder>/grid.py OUT.json

A fight is two figures, the Figure (id 1) and the Partner (id 2). It is
played to :data:`TURN_LIMIT` turns once; a shorter limit is read off the
turn it ended on, because the dice are seeded and a fight cut short at 150
turns is the first 150 turns of the same fight.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from tarmar_engine import actions, engine, policy
from tarmar_engine.state import BattleState, CombatantState, WeaponState
from tests.test_battle_rules_pass import DAGGER, SMALL_BOW
from tests.test_engine import SeededStubRoller
from tests.test_hth_table_and_destinations import in_hand_to_hand
from tests.test_state import make_combatant

#: The most turns a fight is played.
TURN_LIMIT = 1000
#: The shorter limit the earlier #88 measurements were taken at.
SHORT_LIMIT = 150
#: How a fall is named when the Fatigue of a run caused it: the reason the
#: engine's own event gives (``movement.GAIT_FATIGUE``).
RUNNING = "running"
#: How a fall is named when no pool cost preceded it: a blow landed.
BLOW = "blow"

FIGURE_ID = 1
PARTNER_ID = 2

#: What chooses a figure's option: ``policy.choose_option``'s own shape.
Chooser = Callable[[BattleState, CombatantState], policy.Decision]

BROADSWORD = WeaponState(
    item_id="broadsword",
    name="Broadsword",
    weapon_class="Striking",
    damage="2d6",
    str_req=12,
)
SABER = WeaponState(
    item_id="saber",
    name="Saber",
    weapon_class="Striking",
    damage="2d6-2",
    str_req=10,
)
GREAT_SWORD = WeaponState(
    item_id="great_sword",
    name="Great Sword",
    weapon_class="Heavy Striking",
    damage="3d6+1",
    str_req=16,
)
LIGHT_CROSSBOW = WeaponState(
    item_id="light_crossbow",
    name="Light Crossbow",
    weapon_class="Missile — Crossbows",
    damage="2d6",
    is_missile=True,
    reload_turns=3,
)
BARE_HANDS = WeaponState()
WEAPONS: dict[str, WeaponState] = {
    "sword": BROADSWORD,
    "saber": SABER,
    "great sword": GREAT_SWORD,
    "dagger": DAGGER,
    "bow": SMALL_BOW,
    "crossbow": LIGHT_CROSSBOW,
    "bare": BARE_HANDS,
}
#: Armour by its stops, as the grid names it: the tier the engine reads.
ARMOUR_TIERS: dict[int, str] = {0: "None", 2: "Light", 3: "Medium", 5: "Heavy"}


def weapon(name: str) -> WeaponState:
    """A fresh copy of a named weapon, so no two figures share one."""
    return WeaponState(**vars(WEAPONS[name]))


def armour(stops: int) -> dict:
    """The :func:`make_combatant` fields for armour of ``stops`` stops."""
    return {"armour_tier": ARMOUR_TIERS[stops], "stops": stops}


def pair(
    figure: dict,
    partner: dict,
    *,
    distance: int = 1,
    in_close: bool = False,
    arena_radius: int = 8,
) -> BattleState:
    """The Figure and the Partner on one row, facing each other.

    Args:
        figure: :func:`make_combatant` fields for the Figure.
        partner: The same for the Partner.
        distance: Hexes between them.
        in_close: Do they begin in hand-to-hand? Needs ``distance`` 1.
        arena_radius: The board's radius.
    """
    first = make_combatant(FIGURE_ID, name="Figure", q=0, r=0, facing=0, **figure)
    second = make_combatant(
        PARTNER_ID, name="Partner", q=distance, r=0, facing=3, **partner
    )
    state = BattleState(arena_radius=arena_radius, combatants=[first, second])
    return in_hand_to_hand(state) if in_close else state


@dataclass
class Fight:
    """One seeded fight as it ended.

    Attributes:
        outcome: ``W`` the Figure stands and the Partner is down, ``L`` the
            reverse, ``D`` both down, ``U`` both up at :data:`TURN_LIMIT`.
        turns: The turns played.
        fell_by: For each figure that went down, by id: :data:`RUNNING` when
            a run's Fatigue took its last, else :data:`BLOW` (or the reason
            of whatever other pool cost did).
        fatigue_lost: The Fatigue each figure lost over the fight, by id.
        fatigue_run: How much of it each spent running, by id.
        choices: How often each figure chose each option, by id then by the
            option's letter (a yielded option counted as the option).
    """

    outcome: str
    turns: int
    fell_by: dict[int, str] = field(default_factory=dict)
    fatigue_lost: dict[int, int] = field(default_factory=dict)
    fatigue_run: dict[int, int] = field(default_factory=dict)
    choices: dict[int, Counter] = field(default_factory=dict)

    def as_row(self) -> list:
        """The fight as a JSON row (:func:`row_fields` names the columns)."""
        return [
            self.outcome,
            self.turns,
            self.fell_by.get(FIGURE_ID, ""),
            self.fell_by.get(PARTNER_ID, ""),
            self.fatigue_lost[FIGURE_ID],
            self.fatigue_lost[PARTNER_ID],
            self.fatigue_run[FIGURE_ID],
            self.fatigue_run[PARTNER_ID],
        ]


#: The columns of :meth:`Fight.as_row`.
ROW_FIELDS: tuple[str, ...] = (
    "outcome",
    "turns",
    "figure_fell_by",
    "partner_fell_by",
    "figure_fatigue_lost",
    "partner_fatigue_lost",
    "figure_fatigue_run",
    "partner_fatigue_run",
)


def play(
    build: Callable[[], BattleState],
    seed: int,
    turn_limit: int = TURN_LIMIT,
    opening: dict[int, str] | None = None,
    choose_option: Chooser = policy.choose_option,
) -> Fight:
    """Play one fight on seeded dice, the AI choosing for both figures.

    Args:
        build: Builds the fight's starting state.
        seed: Seeds the dice.
        turn_limit: The most turns played.
        opening: When given, filled with the first option each figure chose,
            by id.
        choose_option: What chooses for both figures: the policy, unless a
            probe asks what a changed choice would do (``what_if.py``).
    """
    state = build()
    figures = {
        figure_id: state.by_id(figure_id) for figure_id in (FIGURE_ID, PARTNER_ID)
    }
    by_name = {figure.name: figure_id for figure_id, figure in figures.items()}
    started = {figure_id: figure.fatigue for figure_id, figure in figures.items()}
    fell_by: dict[int, str] = {}
    fatigue_run = dict.fromkeys(figures, 0)
    choices: dict[int, Counter] = {figure_id: Counter() for figure_id in figures}
    last_cost: dict[int, str] = {}

    def sink(event: dict) -> None:
        figure_id = by_name.get(event.get("actor") or "")
        payload = event.get("payload") or {}
        if figure_id is None or event["event_type"] != "status":
            last_cost.clear()
            return
        if payload.get("unconscious"):
            fell_by.setdefault(figure_id, last_cost.get(figure_id, BLOW))
            return
        last_cost.clear()
        if "reason" in payload and "cost" in payload:
            last_cost[figure_id] = payload["reason"]
            if payload["reason"] == RUNNING:
                fatigue_run[figure_id] += payload["cost"]

    def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
        decision = choose_option(board, actor)
        chosen = actions.base_option(decision.chosen.letter)
        choices[actor.combatant_id][chosen] += 1
        if opening is not None:
            opening.setdefault(actor.combatant_id, chosen)
        return decision

    roller = SeededStubRoller(seed)
    turns = 0
    while all(figure.active for figure in figures.values()) and turns < turn_limit:
        turns += 1
        engine.run_turn(state, roller, sink, choose)
    figure, partner = figures[FIGURE_ID], figures[PARTNER_ID]
    if figure.active and partner.active:
        outcome = "U"
    elif figure.active:
        outcome = "W"
    elif partner.active:
        outcome = "L"
    else:
        outcome = "D"
    return Fight(
        outcome=outcome,
        turns=turns,
        fell_by=fell_by,
        fatigue_lost={
            figure_id: started[figure_id] - figures[figure_id].fatigue
            for figure_id in figures
        },
        fatigue_run=fatigue_run,
        choices=choices,
    )


@dataclass
class Tally:
    """Fights counted at one turn limit.

    Attributes:
        wins: The Figure's.
        losses: The Figure's.
        draws: Both down.
        unfinished: Both up at the limit.
        ended_on_a_run: Finished fights in which a figure that went down
            fell to the Fatigue of a run.
        loser_fatigue_lost: The Fatigue the figures that went down lost.
        loser_fatigue_run: How much of it they spent running.
        turns: Turns played, an unfinished fight counted at the limit.
    """

    wins: int = 0
    losses: int = 0
    draws: int = 0
    unfinished: int = 0
    ended_on_a_run: int = 0
    loser_fatigue_lost: int = 0
    loser_fatigue_run: int = 0
    turns: int = 0

    @property
    def fights(self) -> int:
        return self.wins + self.losses + self.draws + self.unfinished

    @property
    def finished(self) -> int:
        return self.wins + self.losses + self.draws

    def add(self, row: list, turn_limit: int) -> None:
        """Count one :meth:`Fight.as_row` at ``turn_limit``."""
        fight = dict(zip(ROW_FIELDS, row, strict=True))
        if fight["outcome"] == "U" or fight["turns"] > turn_limit:
            self.unfinished += 1
            self.turns += turn_limit
            return
        self.turns += fight["turns"]
        if fight["outcome"] == "W":
            self.wins += 1
        elif fight["outcome"] == "L":
            self.losses += 1
        else:
            self.draws += 1
        fallen = [side for side in ("figure", "partner") if fight[f"{side}_fell_by"]]
        if any(fight[f"{side}_fell_by"] == RUNNING for side in fallen):
            self.ended_on_a_run += 1
        for side in fallen:
            self.loser_fatigue_lost += fight[f"{side}_fatigue_lost"]
            self.loser_fatigue_run += fight[f"{side}_fatigue_run"]

    def text(self) -> str:
        """One line: W/L/D/U, the share ended on a run, mean turns."""
        finished = self.finished
        on_a_run = self.ended_on_a_run / finished if finished else 0.0
        run_share = (
            self.loser_fatigue_run / self.loser_fatigue_lost
            if self.loser_fatigue_lost
            else 0.0
        )
        return (
            f"W{self.wins} L{self.losses} D{self.draws} U{self.unfinished} | "
            f"ended on a run {self.ended_on_a_run}/{finished} ({on_a_run:.0%}) | "
            f"losers' Fatigue spent running {run_share:.0%} | "
            f"mean turns {self.turns / self.fights:.1f}"
        )


def tally(rows: list[list], turn_limit: int) -> Tally:
    """Count :meth:`Fight.as_row` rows at ``turn_limit``."""
    counted = Tally()
    for row in rows:
        counted.add(row, turn_limit)
    return counted
