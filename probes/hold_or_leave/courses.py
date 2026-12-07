"""One fight of a board on one course, and what it measured.

A course is how one figure of the fight, the subject, plays its turns in
hand-to-hand: as the AI plays them, held to striking (t) or held to rolling
to break away (v). Every other choice of the fight, the partner's and the
subject's own out of hand-to-hand, is the AI's.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fights import TURN_LIMIT

from tarmar_engine import actions, engine, movement, policy
from tarmar_engine.state import BattleState, CombatantState
from tests.test_engine import SeededStubRoller

AS_THE_AI_PLAYS = "ai"
STRIKE = "t"
BREAK_AWAY = "v"
COURSES: tuple[str, ...] = (AS_THE_AI_PLAYS, STRIKE, BREAK_AWAY)
COURSE_NAMES: dict[str, str] = {
    AS_THE_AI_PLAYS: "as the AI plays it",
    STRIKE: "held to striking",
    BREAK_AWAY: "held to breaking away",
}
#: The engine's event for a blow's damage; its payload names the target
#: and the damage net of armour.
DAMAGE_EVENT = "damage"
WON = "W"
LOST = "L"
UNFINISHED = "U"
#: What a fight is worth to the subject, for comparing courses seed by seed.
OUTCOME_SCORES: dict[str, float] = {WON: 1.0, UNFINISHED: 0.5, LOST: 0.0}


@dataclass
class Span:
    """Turns of one kind in a fight, and the damage of them.

    Attributes:
        turns: How many.
        dealt: The damage the subject dealt its partner in them, as the
            engine's damage events give it, armour's stops taken off.
        taken: The damage it took, counted the same way.
    """

    turns: int = 0
    dealt: int = 0
    taken: int = 0

    def add(self, other: Span) -> None:
        self.turns += other.turns
        self.dealt += other.dealt
        self.taken += other.taken


@dataclass
class Played:
    """One fight on one course.

    Attributes:
        outcome: :data:`WON`, :data:`LOST` or :data:`UNFINISHED`, the
            subject's; a fight both fall in is lost.
        turns: The turns played.
        in_close: The turns the subject began in hand-to-hand.
        out_of_close: The turns it began out of it.
        after_first_escape: Every turn after it was first out of
            hand-to-hand, in close again or not.
        turns_to_escape: The turns it was held before it was first out of
            hand-to-hand, or ``None`` if it never was.
        times_held_again: How often it was taken back into hand-to-hand.
        choices_in_close: How often it chose each option in hand-to-hand.
    """

    outcome: str
    turns: int
    in_close: Span = field(default_factory=Span)
    out_of_close: Span = field(default_factory=Span)
    after_first_escape: Span = field(default_factory=Span)
    turns_to_escape: int | None = None
    times_held_again: int = 0
    choices_in_close: dict[str, int] = field(default_factory=dict)


def play(state: BattleState, subject_id: int, course: str, seed: int) -> Played:
    """Play ``state`` to its end or the turn limit on seeded dice.

    Args:
        state: The board, as built.
        subject_id: The figure whose turns in hand-to-hand the course sets.
        course: One of :data:`COURSES`.
        seed: Seeds the dice.
    """
    subject = state.by_id(subject_id)
    partner = next(
        figure for figure in state.combatants if figure.combatant_id != subject_id
    )
    played = Played(outcome=UNFINISHED, turns=0)
    held_now = False
    # The damage each figure took this turn, by id. A severe critical comes
    # off Fatigue and Body both, so the pools would count it twice.
    damage = {subject_id: 0, partner.combatant_id: 0}

    def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
        nonlocal held_now
        decision = policy.choose_option(board, actor)
        if actor is not subject:
            return decision
        held_now = movement.in_hand_to_hand(board, actor)
        if not held_now:
            return decision
        if course != AS_THE_AI_PLAYS:
            held = [
                candidate
                for candidate in decision.candidates
                if candidate.letter == course
            ]
            # A course that fell back to the AI's own choice would measure
            # the AI, not the course.
            assert held, f"{actor.name}'s menu in close holds no {course}"
            decision.chosen = held[0]
        letter = actions.base_option(decision.chosen.letter)
        played.choices_in_close[letter] = played.choices_in_close.get(letter, 0) + 1
        return decision

    def sink(event: dict) -> None:
        payload = event.get("payload") or {}
        if event["event_type"] == DAMAGE_EVENT and payload.get("target") in damage:
            damage[payload["target"]] += payload["net"]

    roller = SeededStubRoller(seed)
    was_held = movement.in_hand_to_hand(state, subject)
    escaped = False
    while subject.active and partner.active and played.turns < TURN_LIMIT:
        played.turns += 1
        damage = dict.fromkeys(damage, 0)
        held_now = movement.in_hand_to_hand(state, subject)
        engine.run_turn(state, roller, sink, choose)
        turn = Span(
            turns=1,
            dealt=damage[partner.combatant_id],
            taken=damage[subject_id],
        )
        if held_now:
            played.in_close.add(turn)
            if escaped and not was_held:
                played.times_held_again += 1
        else:
            played.out_of_close.add(turn)
            if not escaped:
                escaped = True
                played.turns_to_escape = played.turns - 1
        if escaped:
            played.after_first_escape.add(turn)
        was_held = held_now
    if subject.active and not partner.active:
        played.outcome = WON
    elif not subject.active:
        played.outcome = LOST
    return played
