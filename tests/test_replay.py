"""Replay guards: seeded battles recorded on v0.9.4 must replay unchanged.

Spencer's "no regressions" instruction for the 2026-09-29 battle-rules pass:
a seeded battle must replay identically before and after a fix wherever the
rule the fix changed is not exercised. ``tests/replay_scenarios.py`` holds
the builders and the one stated carve-out (the decision menu may gain
options). Each fixture here was recorded before the pass's first change.
"""

import json
import re
from unittest import TestCase

from tarmar_engine import combat_math, engine
from tarmar_engine.dice import with_added_modifier

from .replay_scenarios import RECORDED, SCENARIOS, SEEDS, fixture_path, record
from .test_engine import SeededStubRoller

#: The ground covered, added to every movement line after the fixtures were
#: recorded (tarmar-engine #37), and named by its bearing since #97: ",
#: ending 3 hexes north-east of their start", or ", ending where they started".
NET_DISTANCE_SUFFIX = re.compile(r", ending (where they started|.+ of their start)$")
#: A movement line's count of steps as the fixtures recorded it, "9 hex(es)",
#: which tarmar-engine #97 words as every distance is ("9 hexes", "1 hex").
RECORDED_STEP_COUNT = re.compile(r"\b(\d+) hex\(es\)")
#: The payload keys a movement line gained after the fixtures were recorded:
#: the ground covered (#37) and the bearing it ended at (#97).
ADDED_MOVEMENT_KEYS = frozenset({"net_hexes", "bearing"})
#: The payload keys the line after a roll gained after the fixtures were
#: recorded: what the roll was for and how it came out (tarmar-studio #363).
ADDED_TOLD_KEYS = frozenset({engine.ROLL_PURPOSE_KEY, engine.ROLL_OUTCOME_KEY})
#: How the bleeding status ended when the fixtures were recorded, before
#: tarmar-studio #198 named the Game Master in it.
BLEEDING_ENDING_BEFORE_198 = (
    "(severe critical; GM-adjudicated, not ticked by the engine)"
)
BLEEDING_ENDING = f"(severe critical; {engine.BLEEDING_ADJUDICATION})"


def _comparable(event: dict) -> dict:
    """What happened: every event, decision events down to what was chosen.

    A decision's prose is the AI's forecast of a candidate, and the pass
    changed one forecast input on purpose — a critical's expected damage now
    counts the modifier once (#824) — so weapons with a damage modifier
    forecast slightly differently. The choice itself, and everything the
    dice then did, must not move.

    A movement line gained the ground it covered (#37), in its message and
    as the payload's ``net_hexes``, and the bearing it ended at (#97), in
    both too. All are additive and are set aside; the steps taken and the
    hexes moved from and to must not move.

    The line after a roll gained the roll's purpose and outcome, which are set
    aside where it carries both: a roll's own are compared, and so is the
    outcome a grapple's line has always had alone.
    """
    if event["event_type"] != "roll" and ADDED_TOLD_KEYS <= event["payload"].keys():
        event = event | {
            "payload": {
                key: value
                for key, value in event["payload"].items()
                if key not in ADDED_TOLD_KEYS
            }
        }
    if event["event_type"] == "movement":
        payload = {
            key: value
            for key, value in event["payload"].items()
            if key not in ADDED_MOVEMENT_KEYS
        }
        message = NET_DISTANCE_SUFFIX.sub("", event["message"])
        return event | {"message": message, "payload": payload}
    if event["event_type"] != "decision":
        return event
    chosen = event["payload"]["chosen"]
    return {
        key: value for key, value in event.items() if key not in ("message", "payload")
    } | {
        "chosen": (chosen["letter"], chosen["target_id"], chosen["spell_key"]),
    }


def as_logged_now(recorded: dict) -> dict:
    """A recorded event in today's wording: its bleeding status, and a
    movement line's count of steps.

    The fixtures keep the wording they were recorded with, so a bleeding line
    recorded before tarmar-studio #198 is read in the Game Master wording,
    and a movement line's "9 hex(es)" as tarmar-engine #97 counts it, "9
    hexes". Only the recorded side is rewritten: a replay that still logs
    "GM-adjudicated" or "hex(es)" diverges.
    """
    message = recorded["message"]
    if recorded["event_type"] == "movement":
        return recorded | {
            "message": RECORDED_STEP_COUNT.sub(
                lambda count: combat_math.hexes_text(int(count[1])), message
            )
        }
    if recorded["event_type"] != "status" or not message.endswith(
        BLEEDING_ENDING_BEFORE_198
    ):
        return recorded
    stem = message.removesuffix(BLEEDING_ENDING_BEFORE_198)
    return recorded | {"message": stem + BLEEDING_ENDING}


def same_event(recorded: dict, replayed: dict) -> bool:
    """Whether a replayed event is the recorded one, as the guards compare."""
    return _comparable(as_logged_now(recorded)) == _comparable(replayed)


def first_divergence(scenario: str, seed: int) -> tuple[int, str] | None:
    """``None`` when the replay matches its fixture, else where and how not.

    Replayed with tarmar-rules#4's STR damage term held at 0, as the
    fixtures predate it (``replay_scenarios`` module docstring).
    """
    recorded = json.loads(fixture_path(scenario, seed).read_text())
    replayed = record(scenario, seed, SeededStubRoller)
    for index, (before, after) in enumerate(zip(recorded, replayed, strict=False)):
        if not same_event(before, after):
            return index, (
                f"event {index}: {before['message']!r} became {after['message']!r}"
            )
    if len(recorded) != len(replayed):
        return min(len(recorded), len(replayed)), (
            f"{len(recorded)} events recorded, {len(replayed)} replayed"
        )
    return None


def replay_diverges(scenario: str, seed: int) -> str | None:
    """``None`` when the replay matches its fixture, else the first difference."""
    found = first_divergence(scenario, seed)
    return None if found is None else found[1]


#: Fixtures the pass changes, each because it exercises a changed rule; the
#: first differing event must say which. Every other fixture replays exactly.
EXERCISED: dict[tuple[str, int], tuple[str, str]] = {
    ("duel", 3): ("#817", "initiative 1d6: [3] -1"),
    ("teams", 3): ("#817", "initiative 1d6: [6] = 6"),
    **{("skirmish", seed): ("#776/#815", "ONE LAST SHOT") for seed in SEEDS},
    # These two reach a charge at an archer about to step back first.
    **{
        ("skirmish", seed): (
            "tarmar-engine #140",
            "became 'Forecast — Sword chooses CHARGE ATTACK (YIELD: MOVE IN FINAL "
            "MOVEMENT)",
        )
        for seed in (3, 5)
    },
    ("teams", 1): ("#779", "forces Blue Two back a hex"),
    ("teams", 4): ("#779", "forces Red Two back a hex"),
    ("armoured", 7): ("#817", "initiative 1d6: [3] = 3"),
    ("teams", 5): ("#779", "forces Red One back a hex"),
    ("teams", 6): ("#779", "forces Blue One back a hex"),
    ("standoff", 1): ("#814", "breaks (second fumble)"),
    ("standoff", 3): ("#824", "dice only: the modifier counts once"),
}

#: For each issue, the recorded seeds that replay unchanged, and the part of
#: the battle each shows the fix left alone.
GUARDS: dict[str, list[tuple[str, int, str]]] = {
    "#776": [("standoff", 2, "an archer shooting disengaged")],
    "#777": [("duel", 1, "engaged fighters trading blows")],
    "#778": [("standoff", 4, "a sword running 11 hexes, paying 1 Fatigue")],
    "#779": [("duel", 1, "a push straight back, the pusher advancing")],
    "#780": [("duel", 6, "an off-balance fumble, no weapon dropped")],
    "#781": [("standoff", 6, "a bow with no rate note shooting once a turn")],
    "#811": [("duel", 6, "an off-balance fumble")],
    "#812": [("standoff", 4, "a bow's megahex range penalty")],
    "#813": [("duel", 2, "a push earned by damaging hits")],
    "#814": [("standoff", 4, "a weapon taking its first stress")],
    "#815": [("duel", 4, "armed fighters in melee")],
    "#816": [("standoff", 2, "a successful cast paying its mana")],
    "#817": [("duel", 1, "uninjured initiative rolls")],
    "#818": [("standoff", 5, "a figure with no sprint distance running")],
    "#819": [("teams", 2, "every figure moving in Initial Movement")],
    "#820": [("teams", 2, "armed, standing engagers")],
    "#821": [("standoff", 6, "a free caster casting")],
    "#822": [("duel", 5, "no grapple")],
    "#823": [("duel", 5, "no HTH")],
    "#824": [("duel", 2, "a critical with a +0 weapon")],
    "#826": [("standoff", 2, "the spell and missile numbers as they were")],
}


#: Long fixtures that guard a fix over a prefix: the replay must match for at
#: least this many events. Fixtures are checked only to their first
#: divergence, so everything after it is unguarded.
PREFIX_GUARDS: dict[tuple[str, int], tuple[int, str, str]] = {
    # 12 turns of chainmail against leather, whole blows stopped and pushes
    # earned, before #817's first injured initiative roll. Before the
    # review's #813 ruling this fixture diverged at event 48, a push after a
    # blow the armour had stopped entirely.
    ("armoured", 7): (194, "#813", "armour stopping whole blows; pushes on damage"),
}


class BleedingWordingTest(TestCase):
    """The bleeding line recorded before tarmar-studio #198 matches today's
    wording of the same line, and nothing else."""

    def status(self, message: str) -> dict:
        return {
            "turn": 1,
            "phase": 5,
            "sequence": 9,
            "event_type": "status",
            "actor": "Aldo",
            "payload": {"bleeding": True},
            "message": message,
        }

    def recorded_line(self, name: str) -> dict:
        return self.status(f"{name} is bleeding {BLEEDING_ENDING_BEFORE_198}")

    def test_the_recorded_line_matches_todays_wording(self):
        replayed = self.status(f"Aldo is bleeding {BLEEDING_ENDING}")
        self.assertTrue(same_event(self.recorded_line("Aldo"), replayed))

    def test_another_figure_bleeding_does_not_match(self):
        replayed = self.status(f"Brin is bleeding {BLEEDING_ENDING}")
        self.assertFalse(same_event(self.recorded_line("Aldo"), replayed))

    def test_a_different_ending_does_not_match(self):
        replayed = self.status(
            "Aldo is bleeding (severe critical; for the Game Master to adjudicate, "
            "ticked by the engine)"
        )
        self.assertFalse(same_event(self.recorded_line("Aldo"), replayed))

    def test_a_replay_still_saying_gm_adjudicated_diverges(self):
        self.assertFalse(
            same_event(self.recorded_line("Aldo"), self.recorded_line("Aldo"))
        )


class ToldOutcomeTest(TestCase):
    """What a line gained by telling of its roll is set aside, and a roll's
    own outcome and a grapple's are not."""

    def line(self, event_type: str, **payload) -> dict:
        return {"event_type": event_type, "message": "A line", "payload": payload}

    def test_only_a_line_that_gained_both_has_them_set_aside(self):
        told = {"purpose": "attack", "outcome": "miss"}
        self.assertTrue(
            same_event(self.line("info", target=2), self.line("info", target=2, **told))
        )
        for recorded, replayed in (
            (self.line("roll", **told), self.line("roll", **told | {"outcome": "hit"})),
            (self.line("action", outcome="hit"), self.line("action", outcome="miss")),
            (self.line("info", target=2), self.line("info", target=3, **told)),
        ):
            with self.subTest(recorded=recorded):
                self.assertFalse(same_event(recorded, replayed))


class ReplayTest(TestCase):
    def test_every_fixture_replays_or_names_the_rule_it_exercises(self):
        for scenario, seed in RECORDED:
            with self.subTest(scenario=scenario, seed=seed):
                divergence = replay_diverges(scenario, seed)
                expected = EXERCISED.get((scenario, seed))
                if expected is None:
                    self.assertIsNone(divergence)
                else:
                    self.assertIsNotNone(divergence)
                    self.assertIn(expected[1], divergence or "")

    def test_the_long_armoured_duel_holds_until_its_named_divergence(self):
        for (scenario, seed), (least, _issue, _shows) in PREFIX_GUARDS.items():
            with self.subTest(scenario=scenario, seed=seed):
                found = first_divergence(scenario, seed)
                self.assertIsNotNone(found)
                self.assertGreaterEqual(found[0] if found else 0, least)
        prefix = json.loads(fixture_path("armoured", 7).read_text())[:194]
        messages = " ".join(event["message"] for event in prefix)
        self.assertIn("all of it stopped", messages)
        self.assertIn("forces", messages)

    def test_each_fix_has_a_recorded_seed_that_replays_unchanged(self):
        for issue, guards in GUARDS.items():
            for scenario, seed, _shows in guards:
                with self.subTest(issue=issue, scenario=scenario, seed=seed):
                    self.assertNotIn((scenario, seed), EXERCISED)
                    self.assertIsNone(replay_diverges(scenario, seed))

    def test_with_the_strength_term_on_a_damage_roll_moves_first(self):
        """tarmar-rules#4's STR damage term is the one rule the replays hold
        at 0. With it on, the first event to move in each fixture that
        otherwise replays is a damage roll on the same faces, its dice
        carrying exactly the wielder's bonus."""
        for scenario, seed in RECORDED:
            if (scenario, seed) in EXERCISED:
                continue
            with self.subTest(scenario=scenario, seed=seed):
                recorded = json.loads(fixture_path(scenario, seed).read_text())
                replayed = record(
                    scenario, seed, SeededStubRoller, strength_damage=True
                )
                index = next(
                    index
                    for index, (before, after) in enumerate(
                        zip(recorded, replayed, strict=False)
                    )
                    if not same_event(before, after)
                )
                before, after = recorded[index]["payload"], replayed[index]["payload"]
                self.assertEqual((before["purpose"], after["purpose"]), ("damage",) * 2)
                self.assertEqual(before["faces"], after["faces"])
                figure = next(
                    figure
                    for figure in SCENARIOS[scenario]().combatants
                    if figure.name == replayed[index]["actor"]
                )
                bonus = combat_math.blow_damage_bonus(figure, figure.weapon)
                self.assertEqual(bonus, 1)
                self.assertEqual(
                    after["specification"],
                    with_added_modifier(before["specification"], bonus),
                )

    def test_the_guards_show_what_they_claim(self):
        """Spot-check that a guard seed holds the situation it is cited for."""

        def purposes(scenario, seed):
            return {
                event["payload"].get("purpose")
                for event in json.loads(fixture_path(scenario, seed).read_text())
                if event["event_type"] == "roll"
            }

        def messages(scenario, seed):
            return " ".join(
                event["message"]
                for event in json.loads(fixture_path(scenario, seed).read_text())
            )

        self.assertIn("casting", purposes("standoff", 2))
        self.assertIn("confirm", purposes("duel", 2))
        self.assertIn("off-balance", messages("duel", 6))
        self.assertIn("takes stress", messages("standoff", 4))
        self.assertIn("forces Brin back a hex and advances", messages("duel", 1))
