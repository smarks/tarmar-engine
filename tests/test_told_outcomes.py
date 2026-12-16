"""The line after a roll carries what the roll was for and how it came out
(tarmar-studio #363, #371).

A player may hide the dice. The lines that then stay, "X's Dart misses Y" or
"X fails to struggle free and remains held", say in prose how a roll came out,
and a game can mark one only by its payload's ``purpose`` and ``outcome``. No
sentence, roll or order changes: the recordings in
``test_event_stream_regression`` hold those.
"""

from unittest import TestCase

from tarmar_engine import engine

from .event_stream_scenarios import BATTLES, run
from .test_aimed_spells import CAST, DAMAGE, cast_at
from .test_aimed_spells import MISSES_BY_ONE as MISSES
from .test_aimed_spells import ON_TARGET as HITS
from .test_ball_burst import ball_state, throw
from .test_craft_broken import (
    HOLDS,
    KEEPS,
    SNAGS,
    UNRAVELS,
    _box_in,
    beside,
    grapple,
    hit,
    knock_prone,
    runner_on,
    steady_craft,
)
from .test_engine import ScriptedRoller, duel_state, make_combatant
from .test_hth_table_and_destinations import DAGGER, held_pair, runner_for
from .test_magic import wizard_state
from .test_runaway import anchor, running_state, with_helper

HIT = ("attack", "hit")
MISS = ("attack", "miss")
#: A 4d6 escape roll that DEX 12 makes, and one it does not.
GETS_OUT = [1, 1, 1, 1]
STAYS_IN = [6, 6, 6, 6]


def told(events: list[dict]) -> list[tuple[str, str, str]]:
    """Each line that tells how a roll came out: what it says, what the roll
    was for and how it came out. A roll's own event is not one."""
    return [
        (event["message"], event["payload"]["purpose"], event["payload"]["outcome"])
        for event in events
        if event["event_type"] != "roll" and "purpose" in event["payload"]
    ]


class AimToldTest(TestCase):
    """A spell's aim, in the words of an attack."""

    def test_a_miss_at_a_figure(self):
        state = wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell, caster.chosen_target = "fire_missile", 2
        events: list[dict] = []
        roller = ScriptedRoller([CAST, MISSES])
        engine.TurnRunner(state, roller, events.append).cast_spell(caster)
        self.assertEqual(
            told(events), [("Fighter 1's Fire Missile misses Fighter 2", *MISS)]
        )

    def test_a_miss_at_a_hex(self):
        events = cast_at(wizard_state(), (3, 0), [CAST, MISSES])
        self.assertEqual(
            told(events),
            [
                (
                    "Fighter 1's Fire Missile misses its mark, aimed 6 hexes east of "
                    "where they stand",
                    *MISS,
                )
            ],
        )

    def test_a_hit_on_an_empty_hex(self):
        events = cast_at(wizard_state(), (0, 0))
        self.assertEqual(
            told(events),
            [
                (
                    "Fighter 1's Fire Missile lands 3 hexes east of "
                    "where they stand and "
                    "strikes nobody",
                    *HIT,
                )
            ],
        )

    def test_a_hit_on_a_figure_has_no_line_but_its_damage(self):
        """What the spell then did to them is told, and is not the roll."""
        events = cast_at(wizard_state(), (3, 0), [CAST, HITS, DAMAGE])
        self.assertEqual(events[-1]["event_type"], "damage")
        self.assertEqual(told(events), [])

    def test_a_ball_on_its_mark(self):
        state = ball_state(make_combatant(2, q=0, r=0))
        events = throw(state, [HITS, [5, 4]], at=2)
        self.assertEqual(
            told(events),
            [
                (
                    "Fighter 1's Fire Ball bursts 4 hexes east of where they stand and "
                    "strikes Fighter 2",
                    *HIT,
                )
            ],
        )

    def test_a_ball_gone_wide_is_told_once(self):
        """The miss tells it; where the Ball then burst does not again."""
        state = ball_state(make_combatant(2, q=0, r=0))
        events = throw(state, [[5, 4, 4], [1], [5, 4]], at=2)
        self.assertEqual(
            told(events), [("Fighter 1's Fire Ball misses Fighter 2", *MISS)]
        )


class FeetAndHoldsToldTest(TestCase):
    def test_a_retreat_save(self):
        self.assertEqual(
            told(knock_prone(beside())),
            [("Fighter 1 has no retreat hex and falls", "retreat save", "falls")],
        )
        state = beside()
        state.by_id(1).position, state.by_id(2).position = (6, 0), (5, 0)
        _box_in(state, (6, -1), (5, 1))
        turn_runner, events = runner_on(state, [[1, 1, 1]])
        turn_runner.push_back(state.by_id(2), state.by_id(1))
        self.assertEqual(
            told(events),
            [
                (
                    "Fighter 1 has no retreat hex but keeps their feet",
                    "retreat save",
                    "keeps their feet",
                )
            ],
        )

    def test_a_survival_save(self):
        """A save that fails is told by the death, an event of its own."""
        state = duel_state()
        for combatant in state.combatants:
            combatant.conscious = False
            combatant.fatigue = -25
        turn_runner, events = runner_on(state, [[2, 2, 2], [6, 6, 6]])
        turn_runner.survival_saves()
        self.assertEqual(
            told(events),
            [
                (
                    "Fighter 1 clings to life (survival save made)",
                    "survival",
                    "clings to life",
                )
            ],
        )
        self.assertEqual(events[-1]["event_type"], "death")

    def test_struggling_free(self):
        for faces, message, outcome in (
            (GETS_OUT, "Fighter 1 struggles free of Fighter 2", "struggles free"),
            (
                STAYS_IN,
                "Fighter 1 fails to struggle free and remains held",
                "still held",
            ),
        ):
            with self.subTest(outcome=outcome):
                state = duel_state()
                state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
                turn_runner, events = runner_on(state, [faces])
                turn_runner.grapple_struggle_free(state.by_id(1))
                self.assertEqual(told(events), [(message, "escape", outcome)])

    def test_a_hold_let_go_tells_of_no_roll(self):
        state = duel_state()
        state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
        turn_runner, events = runner_on(state, [])
        turn_runner._release_grapples_involving(state.by_id(2))
        self.assertTrue(events[-1]["payload"]["grapple_ended"])
        self.assertEqual(told(events), [])

    def test_breaking_away_from_hand_to_hand(self):
        for faces, outcome, starts in (
            (GETS_OUT, "breaks away", "Fighter 1 disengages from hand-to-hand"),
            (STAYS_IN, "still in", "Fighter 1 fails to disengage and remains"),
        ):
            with self.subTest(outcome=outcome):
                state = duel_state()
                state.by_id(1).hth_with, state.by_id(2).hth_with = [2], [1]
                turn_runner, events = runner_on(state, [faces])
                turn_runner.hth_disengage(state.by_id(1))
                ((message, purpose, word),) = told(events)
                self.assertTrue(message.startswith(starts), message)
                self.assertEqual((purpose, word), ("escape", outcome))

    def test_drawing_a_dagger_in_close(self):
        for faces, outcome, verb in (
            ([2, 2, 2], "draws it", "draws the"),
            ([6, 6, 6], "fumbles the draw", "fails to draw the"),
        ):
            with self.subTest(outcome=outcome):
                state = held_pair({"spare_weapons": [DAGGER]}, {})
                figure = state.by_id(1)
                events: list[dict] = []
                runner_for(state, [faces], events).draw_dagger(figure)
                self.assertEqual(
                    told(events),
                    [(f"{figure.name} {verb} {DAGGER.name}", "draw dagger", outcome)],
                )


class MagicToldTest(TestCase):
    def test_keeping_a_craft_through_a_hit(self):
        for faces in (KEEPS, SNAGS, UNRAVELS):
            with self.subTest(faces=faces):
                events, _turn_runner = hit(steady_craft(), [faces])
                self.assert_told_in_the_rolls_words(events, "concentration")

    def test_anchoring(self):
        for helper, faces, outcome in (
            (1, [1, 1], "held"),
            (1, [7, 6], "failed"),
            (2, [1, 1], "held"),
            (2, [7, 7], "failed"),
        ):
            with self.subTest(helper=helper, outcome=outcome):
                events = anchor(with_helper(running_state()), helper, [faces])
                ((_message, purpose, word),) = told(events)
                self.assertEqual((purpose, word), ("anchor", outcome))
                self.assert_told_in_the_rolls_words(events, "anchor")

    def assert_told_in_the_rolls_words(self, events: list[dict], purpose: str):
        (roll,) = [
            event["payload"]
            for event in events
            if event["event_type"] == "roll" and event["payload"]["purpose"] == purpose
        ]
        self.assertEqual(
            [(line[1], line[2]) for line in told(events)], [(purpose, roll["outcome"])]
        )


class EveryBattleToldTest(TestCase):
    """Over whole battles of every magic mechanic."""

    #: The rolls whose own line is told for them: a blow's and a grapple's by
    #: ``attack_roll``, a cast's by ``success``, a death by its event; a
    #: spell's aim in an attack's words, and only where something but damage
    #: says it; a counter once, by the caster's roll.
    TOLD = ("control", "debt", "anchor", "concentration", "retreat save", "escape")

    def test_each_roll_is_told_once_in_its_own_words(self):
        seen: set[tuple[str, str]] = set()
        for battle in BATTLES:
            events, _final_state = run(battle)
            with self.subTest(battle=battle.key):
                rolled = [
                    (event["actor"], event["payload"])
                    for event in events
                    if event["event_type"] == "roll"
                ]
                for purpose in self.TOLD:
                    self.assertEqual(
                        [
                            (event["actor"], event["payload"]["outcome"])
                            for event in events
                            if event["event_type"] != "roll"
                            and event["payload"].get("purpose") == purpose
                        ],
                        [
                            (actor, roll["outcome"])
                            for actor, roll in rolled
                            if roll["purpose"] == purpose
                        ],
                    )
                for event in events:
                    if event["payload"].get("counter_result"):
                        through = not event["payload"]["countered"]
                        self.assertEqual(
                            (event["payload"]["purpose"], event["payload"]["outcome"]),
                            ("counter", "gets through" if through else "countered"),
                        )
                        seen.add(("counter", event["payload"]["outcome"]))
                seen.update((purpose, word) for _line, purpose, word in told(events))
        self.assertLessEqual(
            {
                HIT,
                MISS,
                ("control", "held"),
                ("debt", "held"),
                ("debt", "failed"),
                ("counter", "gets through"),
                ("counter", "countered"),
            },
            seen,
        )

    def test_lines_that_told_it_already_say_it_as_they_did(self):
        """A blow, a grapple and a cast keep their own keys: a ``purpose``
        beside a grapple's "hit" would name a roll that has no such word."""
        events = grapple(beside(), [HOLDS])
        (action,) = [event for event in events if event["event_type"] == "action"]
        self.assertEqual(action["payload"]["outcome"], "hit")
        self.assertIn("attack_roll", action["payload"])
        self.assertNotIn("purpose", action["payload"])
