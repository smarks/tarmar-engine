"""A spell aimed at a hex in place of a figure (tarmar-studio #365).

Spencer, 2026-12-15: "the player should be allowed to target the spell no
matter how many opponents there are. They should be able to just fire it into
a random hex for whatever reason." A damaging, targeted spell may name any
hex on the board; these tests check which hexes and which spells, that the
cast rolls and pays what one at a figure does, whom it strikes when it lands,
what becomes of a hex it may not name, and that a counterspell, a push, a
borrowing, a Channel, a True cast and a saved battle all keep the aim.
"""

import json
from dataclasses import replace
from itertools import product
from unittest import TestCase

from tarmar_engine import actions, engine, hexes, policy
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.profile import TARMAR
from tarmar_engine.spells import DODGE_DEX_CHECK_PENALTY, SPELLS
from tarmar_engine.state import BattleState, CombatantState

from .test_borrowing import BORROWING_PROFILE, borrower, borrowing_magic_rules
from .test_channel import CHANNEL_PROFILE, cast_payload
from .test_counterspell import (
    CASTER_LOW,
    COUNTER_PROFILE,
    DEFENDER_HIGH,
    MISSILE_FACES,
    choose_counter,
    counter_state,
    countered_cast,
    counterspell_magic_rules,
    runner,
)
from .test_craft import STEADY, choose_craft, craft, crafter, standing_craft
from .test_engine import PurposeRoller, ScriptedRoller, events_of_type, rolls_of
from .test_magic import control_payload, status_payloads, wizard_state
from .test_state import make_combatant
from .test_true_cast import TRUE_CAST_PROFILE, true_mage

#: A casting roll that succeeds (INT 14), an aim roll that hits (DEX 12) and
#: one that misses it by 1, and a Missile's damage.
CAST = [3, 3, 3]
ON_TARGET = [4, 4, 4]
MISSES_BY_ONE = [4, 4, 5]
DAMAGE = [5]

#: Every spell the rules of #365 let a player aim at a hex.
AIMED_SPELLS = tuple(
    f"{element}_{tier}"
    for element in ("water", "fire", "lightning", "earth", "wind")
    for tier in ("missile", "ball", "bolt")
)


def aim_at(
    state: BattleState, cell: hexes.Hex | None, spell: str = "fire_missile"
) -> CombatantState:
    """Mark figure 1's choice: a cast of ``spell`` at a hex and no figure."""
    caster = state.by_id(1)
    caster.chosen_letter = "h"
    caster.chosen_spell = spell
    caster.chosen_target = None
    caster.chosen_target_hex = cell
    return caster


def cast_at(
    state: BattleState,
    cell: hexes.Hex,
    faces=(CAST, ON_TARGET, DAMAGE),
    *,
    spell: str = "fire_missile",
    profile=TARMAR,
) -> list[dict]:
    """Cast figure 1's spell at a hex on scripted dice; the events."""
    caster = aim_at(state, cell, spell)
    turn_runner, events = runner(state, faces, profile)
    turn_runner.cast_spell(caster)
    return events


def refusals(events: list[dict]) -> list[dict]:
    """The payloads of the events that refuse an aimed hex."""
    return [
        event["payload"]
        for event in events_of_type(events, "info")
        if "target_hex_refused" in event["payload"]
    ]


def fire_missile_offered(state: BattleState) -> Candidate:
    """The plain Fire Missile on figure 1's menu, aimed at a figure."""
    return next(
        candidate
        for candidate in policy.choose_option(state, state.by_id(1)).candidates
        if candidate.spell_key == "fire_missile"
    )


def chooser(choices: dict[int, Candidate]):
    """Each figure takes the candidate given for it, or stands and defends."""

    def choose(_state: BattleState, actor: CombatantState) -> Decision:
        chosen = choices.get(
            actor.combatant_id, Candidate("k", "DEFEND", 0.0, "stands")
        )
        return Decision(chosen=chosen, candidates=[chosen])

    return choose


class LegalAimHexesTest(TestCase):
    def test_a_damaging_targeted_spell_may_name_every_hex_on_the_board(self):
        state = wizard_state()
        state.arena_radius = 3
        on_the_board = {
            (q, r) for q in range(-3, 4) for r in range(-3, 4) if abs(q + r) <= 3
        }
        self.assertEqual(len(on_the_board), 37)
        for spell_key in AIMED_SPELLS:
            with self.subTest(spell=spell_key):
                legal = policy.legal_aim_hexes(state, state.by_id(1), spell_key)
                self.assertEqual(len(legal), len(set(legal)))
                self.assertEqual(set(legal), on_the_board)

    def test_the_hexes_run_from_the_centre_out(self):
        state = wizard_state()
        legal = policy.legal_aim_hexes(state, state.by_id(1), "fire_missile")
        spans = [hexes.distance((0, 0), cell) for cell in legal]
        self.assertEqual(spans, sorted(spans))
        self.assertEqual(spans[-1], state.arena_radius)

    def test_no_other_spell_takes_a_hex(self):
        state = true_mage()
        others = [key for key in SPELLS if key not in AIMED_SPELLS]
        self.assertIn("wound", others)
        self.assertIn("shield", others)
        for spell_key in others:
            with self.subTest(spell=spell_key):
                self.assertEqual(
                    policy.legal_aim_hexes(state, state.by_id(1), spell_key), ()
                )

    def test_a_working_takes_no_hex(self):
        caster = choose_craft(state := crafter(), "scorch", 1)
        self.assertEqual(policy.legal_aim_hexes(state, caster, caster.chosen_spell), ())

    def test_an_unknown_key_is_an_error_not_an_empty_board(self):
        state = wizard_state()
        with self.assertRaises(KeyError):
            policy.legal_aim_hexes(state, state.by_id(1), "no_such_spell")


class AimedCandidateTest(TestCase):
    def test_the_payload_names_the_hex_only_when_one_is_named(self):
        state = wizard_state()
        offered = fire_missile_offered(state)
        self.assertNotIn("target_hex", offered.to_payload())
        aimed = policy.aimed_at_hex(state, state.by_id(1), offered, (2, -1))
        self.assertEqual(aimed.to_payload()["target_hex"], [2, -1])
        self.assertIsNone(aimed.to_payload()["target_id"])

    def test_a_candidate_names_a_figure_or_a_hex_not_both(self):
        with self.assertRaisesRegex(ValueError, "one or the other"):
            Candidate("h", "CAST", 0.0, "", target_id=0, target_hex=(0, 0))

    def test_a_hex_given_as_a_list_is_taken_as_a_tuple(self):
        """JSON has no tuples, and a list equals no hex on the board."""
        named: list = json.loads("[2, -1]")
        candidate = Candidate("h", "CAST", 0.0, "", target_hex=named)  # type: ignore[arg-type]
        self.assertEqual(candidate.target_hex, (2, -1))
        self.assertIsInstance(candidate.target_hex, tuple)

    def test_anything_but_two_whole_numbers_is_refused_in_words(self):
        state = wizard_state()
        caster = state.by_id(1)
        offered = fire_missile_offered(state)
        for named in (
            (0.5, 0),
            (1.0, 0),
            (1, 2, 3),
            (1,),
            (),
            ("1", 0),
            "10",
            (True, 0),
            (None, 0),
            {"q": 1, "r": 0},
            7,
        ):
            with self.subTest(named=named):
                self.assertEqual(
                    policy.aim_refusal(state, caster, "fire_missile", named),
                    "a hex is named by two whole numbers",
                )
                with self.assertRaisesRegex(ValueError, "two whole numbers"):
                    Candidate("h", "CAST", 0.0, "", target_hex=named)  # type: ignore[arg-type]
                with self.assertRaisesRegex(ValueError, "two whole numbers"):
                    policy.aimed_at_hex(state, caster, offered, named)

    def test_the_menu_names_no_hex(self):
        state = wizard_state()
        decision = policy.choose_option(state, state.by_id(1), every_target=True)
        self.assertEqual({c.target_hex for c in decision.candidates}, {None})


class AimedAtHexTest(TestCase):
    """:func:`policy.aimed_at_hex`, the one way to aim a menu's cast."""

    def test_nothing_the_menu_worked_out_for_the_figure_is_left(self):
        state = wizard_state()
        offered = fire_missile_offered(state)
        self.assertIsNotNone(offered.forecast)
        self.assertGreater(offered.score, 0)
        before = replace(offered)
        aimed = policy.aimed_at_hex(state, state.by_id(1), offered, (-3, 2))
        self.assertIsNone(aimed.target_id)
        self.assertIsNone(aimed.forecast)
        self.assertEqual(aimed.score, policy.PLAYER_ONLY_SCORE)
        self.assertEqual(
            aimed.rationale,
            "Aimed 2 hexes south-east of "
            "where they stand and at no figure, so no damage "
            "is forecast; the AI aims at no hex = 0.000",
        )
        self.assertFalse(aimed.escalate)
        self.assertEqual(offered, before)

    def test_with_a_shift_it_counts_from_where_they_will_stand(self):
        """The decision is logged before the Shift chosen with the cast, so a
        caller that aims from the hex of that Shift is told so."""
        state = wizard_state()
        caster = state.by_id(1)
        offered = fire_missile_offered(state)
        start = caster.position
        shifted_to = hexes.neighbors(start)[0]
        for destination, stands_in, place in (
            (None, start, "where they stand"),
            (shifted_to, shifted_to, "where they will stand"),
            # A Shift the board refuses is never made, so nobody puts the
            # caster there, and the count is from where they are.
            (shifted_to, start, "where they stand"),
        ):
            with self.subTest(destination=destination, stands_in=stands_in):
                caster.position = stands_in
                aimed = policy.aimed_at_hex(
                    state,
                    caster,
                    replace(offered, destination=destination),
                    (stands_in[0] + 2, stands_in[1]),
                )
                self.assertIn(
                    f"Aimed 2 hexes east of {place} and at no figure", aimed.rationale
                )

    def test_every_variant_stays_the_cast_it_was(self):
        state = borrower()
        menu = policy.choose_option(state, state.by_id(1), borrowing_magic_rules())
        variants = [c for c in menu.candidates if c.spell_key in AIMED_SPELLS]
        self.assertTrue(any(c.borrow for c in variants))
        self.assertTrue(any(c.push_mana for c in variants))
        for candidate in variants:
            with self.subTest(candidate=candidate.name):
                aimed = policy.aimed_at_hex(state, state.by_id(1), candidate, (0, 0))
                self.assertEqual(aimed.target_hex, (0, 0))
                self.assertNotIn(state.by_id(2).name, aimed.rationale)
                self.assertEqual(
                    replace(
                        aimed,
                        target_id=candidate.target_id,
                        target_hex=None,
                        score=candidate.score,
                        rationale=candidate.rationale,
                        forecast=candidate.forecast,
                    ),
                    candidate,
                )

    def test_a_true_cast_keeps_its_mark_and_the_bounds_it_passes(self):
        state = wizard_state()
        offered = replace(
            fire_missile_offered(state), true_cast=True, lifted_bounds=("channel",)
        )
        aimed = policy.aimed_at_hex(state, state.by_id(1), offered, (0, 0))
        self.assertTrue(aimed.true_cast)
        self.assertEqual(aimed.lifted_bounds, ("channel",))

    def test_what_may_not_be_aimed_at_the_hex_is_refused_in_words(self):
        state = wizard_state()
        offered = fire_missile_offered(state)
        shield = Candidate("h", "CAST SPELL Shield", 0.0, "", spell_key="shield")
        strike = Candidate("j", "MELEE ATTACK", 0.0, "", target_id=2)
        for candidate, cell, words in (
            (offered, (9, 0), "it is off the board"),
            (shield, (0, 0), "Shield is not a spell that is aimed at a hex"),
            (strike, (0, 0), "only a spell is aimed at a hex"),
        ):
            with (
                self.subTest(candidate=candidate.name),
                self.assertRaisesRegex(ValueError, words),
            ):
                policy.aimed_at_hex(state, state.by_id(1), candidate, cell)


class CastAtAHexTest(TestCase):
    def test_it_strikes_the_figure_in_the_hex_and_names_the_hex_in_the_roll(self):
        state = wizard_state()
        events = cast_at(state, (3, 0))
        (aim,) = rolls_of(events, "spell aim")
        self.assertEqual(aim["payload"]["target_hex"], [3, 0])
        self.assertEqual(aim["payload"]["target_number"], 12)
        (damage,) = events_of_type(events, "damage")
        self.assertEqual(damage["payload"]["target"], 2)
        self.assertEqual(state.by_id(2).fatigue, 35)
        self.assertEqual(state.by_id(1).mana, 9)

    def test_a_cast_at_a_figure_names_no_hex_in_its_roll(self):
        state = wizard_state()
        caster = aim_at(state, None)
        caster.chosen_target = 2
        turn_runner, events = runner(state, [CAST, ON_TARGET, DAMAGE], TARMAR)
        turn_runner.cast_spell(caster)
        (aim,) = rolls_of(events, "spell aim")
        self.assertNotIn("target_hex", aim["payload"])

    def test_an_empty_hex_costs_the_mana_strikes_nobody_and_says_so(self):
        state = wizard_state()
        events = cast_at(state, (0, 0))
        self.assertEqual(state.by_id(1).mana, 9)
        self.assertEqual(rolls_of(events, "spell damage"), [])
        self.assertEqual(events_of_type(events, "damage"), [])
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1's Fire Missile lands 3 hexes east of "
            "where they stand and strikes nobody",
        )
        self.assertEqual(
            events[-1]["payload"],
            {
                "spell": "fire_missile",
                "struck": [],
                "purpose": "attack",
                "outcome": "hit",
            },
        )

    def test_a_miss_at_a_hex_strikes_nobody_there(self):
        state = wizard_state()
        events = cast_at(state, (3, 0), [CAST, MISSES_BY_ONE])
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1's Fire Missile misses its mark, aimed 6 hexes east of "
            "where they stand",
        )
        self.assertEqual(state.by_id(2).fatigue, 40)
        self.assertEqual(state.by_id(1).mana, 9)

    def test_aiming_at_the_hex_never_gets_round_a_dodge(self):
        """A dodging figure's dodge comes off the aim whether it or its hex
        is named: 9 hits DEX 12 and misses it less the dodge's 4."""
        for name, cell, figure in (
            ("the figure", None, 2),
            ("its hex", (3, 0), None),
            ("another hex of a large one", (4, 0), None),
        ):
            for dodging, left in ((True, 40), (False, 35)):
                with self.subTest(named=name, dodging=dodging):
                    state = wizard_state()
                    state.by_id(2).size_hexes = 7
                    state.by_id(2).dodging = dodging
                    caster = aim_at(state, cell)
                    caster.chosen_target = figure
                    turn_runner, events = runner(state, [CAST, [3, 3, 3], DAMAGE])
                    turn_runner.cast_spell(caster)
                    (aim,) = rolls_of(events, "spell aim")
                    self.assertEqual(
                        aim["payload"]["target_number"],
                        12 - (DODGE_DEX_CHECK_PENALTY if dodging else 0),
                    )
                    self.assertEqual(state.by_id(2).fatigue, left)

    def test_nobody_else_dodges_for_the_hex(self):
        """A figure that fell after it dodged, a dead one, and one dodging in
        the next hex take nothing off the aim."""
        for name, cell, changes in (
            ("unconscious", (3, 0), {"conscious": False}),
            ("dead", (3, 0), {"alive": False}),
            ("next hex", (2, 0), {}),
        ):
            with self.subTest(dodger=name):
                state = wizard_state()
                dodger = state.by_id(2)
                dodger.dodging = True
                for field, value in changes.items():
                    setattr(dodger, field, value)
                (aim,) = rolls_of(cast_at(state, cell), "spell aim")
                self.assertEqual(aim["payload"]["target_number"], 12)

    def test_the_casters_own_injury_still_comes_off_the_aim(self):
        state = wizard_state(fatigue=9)
        events = cast_at(state, (3, 0), [CAST, [2, 2, 2], DAMAGE])
        (aim,) = rolls_of(events, "spell aim")
        penalty = TARMAR.reactions.injury_penalty(state.by_id(1))
        self.assertGreater(penalty, 0)
        self.assertEqual(aim["payload"]["target_number"], 12 - penalty)

    def test_a_friend_the_caster_and_a_fallen_figure_are_all_struck(self):
        friend = wizard_state(team="red")
        friend.by_id(2).team = "red"
        fallen = wizard_state()
        fallen.by_id(2).conscious = False
        for name, state, cell, struck in (
            ("a friend", friend, (3, 0), 2),
            ("a figure down unconscious", fallen, (3, 0), 2),
            ("the caster", wizard_state(), (-3, 0), 1),
        ):
            with self.subTest(struck=name):
                cast_at(state, cell)
                self.assertEqual(state.by_id(struck).fatigue, 35)

    def test_the_casters_own_hex_is_named_so(self):
        events = cast_at(wizard_state(), (-3, 0), [CAST, MISSES_BY_ONE])
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1's Fire Missile misses its mark, aimed at their own hex",
        )

    def test_the_dead_are_not_struck(self):
        state = wizard_state()
        state.by_id(2).alive = False
        events = cast_at(state, (3, 0))
        self.assertEqual(events_of_type(events, "damage"), [])
        self.assertIn("strikes nobody", events[-1]["message"])

    def test_any_hex_of_a_large_figure_will_do_and_strikes_it_once(self):
        # A megahex beast headed at (3, 0) covers (4, 0) too, and not (5, 0).
        for cell, expected in (((4, 0), 35), ((5, 0), 40)):
            with self.subTest(cell=cell):
                state = wizard_state()
                state.by_id(2).size_hexes = 7
                cast_at(state, cell)
                self.assertEqual(state.by_id(2).fatigue, expected)

    def test_the_rim_of_the_board_may_be_aimed_at(self):
        state = wizard_state()
        state.by_id(2).position = (8, 0)
        events = cast_at(state, (8, 0))
        self.assertEqual(refusals(events), [])
        self.assertEqual(state.by_id(2).fatigue, 35)

    def test_armour_stops_its_share(self):
        state = wizard_state()
        state.by_id(2).stops = 2
        cast_at(state, (3, 0))
        self.assertEqual(state.by_id(2).fatigue, 37)


class RefusedHexTest(TestCase):
    def assert_nothing_happened(self, state: BattleState, events: list[dict]) -> None:
        self.assertEqual(len(events), 1, events)
        self.assertEqual(state.by_id(1).mana, 10)
        self.assertEqual(state.by_id(2).fatigue, 40)

    def test_a_hex_off_the_board_is_refused_in_words(self):
        state = wizard_state()
        events = cast_at(state, (9, 0))
        self.assert_nothing_happened(state, events)
        self.assertEqual(
            events[0]["message"],
            "Fighter 1 cannot aim 12 hexes east of "
            "where they stand: it is off the board",
        )
        (refused,) = refusals(events)
        self.assertEqual(refused["target_hex_refused"], [9, 0])
        self.assertEqual(refused["spell"], "fire_missile")
        self.assertEqual(refused["reason"], "it is off the board")
        self.assertEqual(refused["bearing"]["distance"], 12)

    def test_a_spell_that_is_not_aimed_takes_no_hex(self):
        for spell, spell_name in (("shield", "Shield"), ("wound", "Wound")):
            with self.subTest(spell=spell):
                state = wizard_state()
                events = cast_at(state, (3, 0), spell=spell)
                self.assert_nothing_happened(state, events)
                self.assertIn(
                    f"{spell_name} is not a spell that is aimed at a hex",
                    events[0]["message"],
                )
                self.assertEqual(state.by_id(1).active_spells, [])

    def test_a_craft_that_names_a_hex_gathers_nothing(self):
        state = crafter()
        choose_craft(state, **STEADY, target=None).chosen_target_hex = (3, 0)
        events = craft(state)
        self.assert_nothing_happened(state, events)
        self.assertIn("a working is aimed at a figure", events[0]["message"])
        self.assertIsNone(state.by_id(1).crafting)

    def test_a_craft_that_stands_is_left_as_it_was(self):
        state = crafter()
        choose_craft(state, **STEADY)
        craft(state)
        before = replace(standing_craft(state.by_id(1)))
        mana = state.by_id(1).mana
        choose_craft(state, **STEADY, target=None).chosen_target_hex = (3, 0)
        events = craft(state)
        self.assertEqual(len(refusals(events)), 1)
        self.assertEqual(standing_craft(state.by_id(1)), before)
        self.assertEqual(state.by_id(1).mana, mana)

    def test_an_option_that_casts_nothing_takes_no_hex(self):
        """The action is lost: an attack falls back on no nearest enemy."""
        for letter in ("j", "b", "f", "k", "c", "a", "o", "v", actions.COUNTER_OPTION):
            with self.subTest(letter=letter):
                state = wizard_state()
                state.by_id(2).position = (-2, 0)
                caster = aim_at(state, (0, 0), spell="")
                caster.chosen_letter = letter
                events: list[dict] = []
                turn_runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
                turn_runner.execute_action(caster)
                self.assert_nothing_happened(state, events)
                self.assertEqual(
                    events[0]["message"],
                    "Fighter 1 cannot aim 3 hexes east of "
                    "where they stand: only a spell is "
                    "aimed at a hex",
                )
                self.assertEqual(refusals(events)[0]["target_hex_refused"], [0, 0])
                self.assertFalse(caster.defending or caster.dodging)


class StepBackTest(TestCase):
    """The engine's own step back before a cast keeps out of the aimed hex
    (house reading ``step_back_shuns_the_aim``)."""

    def step_back(
        self,
        cell: hexes.Hex | None,
        *,
        size_hexes: int = 1,
        facing: int = 0,
        friends=(),
    ) -> CombatantState:
        """A caster at the centre, with an enemy beside it to the east, after
        its step back from a cast aimed at ``cell``; a friend stands in each
        of the hexes ``friends``."""
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=0, r=0, size_hexes=size_hexes, facing=facing),
                make_combatant(2, q=2 if size_hexes > 1 else 1, r=0, facing=3),
                *(
                    make_combatant(index, q=q, r=r, team="Fighter 1")
                    for index, (q, r) in enumerate(friends, start=3)
                ),
            ],
        )
        caster = aim_at(state, cell)
        caster.team = "Fighter 1"
        caster.yielded = True
        engine.TurnRunner(state, ScriptedRoller(), [].append).phase_final_movement(
            [caster]
        )
        return caster

    def stepped(self, cell: hexes.Hex | None, **placing) -> hexes.Hex:
        """The hex :meth:`step_back` leaves the caster in."""
        return self.step_back(cell, **placing).position

    def test_with_nothing_aimed_at_it_steps_straight_back(self):
        self.assertEqual(self.stepped(None), (-2, 0))

    def test_it_steps_round_the_hex_it_aims_at(self):
        # Straight back from the east is (-1, 0); the flank comes next.
        self.assertEqual(self.stepped((-1, 0)), (-2, 1))

    def test_its_second_step_keeps_out_too(self):
        self.assertEqual(self.stepped((-2, 0)), (-2, 1))

    def test_with_nowhere_else_it_stands(self):
        self.assertEqual(self.stepped((-1, 0), friends=[(-1, 1), (0, -1)]), (0, 0))

    def test_no_part_of_a_large_body_steps_into_it(self):
        """Neither as it steps nor once it has turned to the enemy, or not
        turned where a friend leaves it no room to."""
        moved = stood = kept_its_facing = 0
        for size_hexes, facing, cell, friends in product(
            (3, 7), range(6), hexes.arena_hexes(4), ((), ((-2, 0),), ((-1, -1),))
        ):
            body = hexes.footprint((0, 0), facing, size_hexes)
            if cell in body or not set(friends).isdisjoint(body):
                continue
            caster = self.step_back(
                cell, size_hexes=size_hexes, facing=facing, friends=friends
            )
            self.assertNotIn(cell, caster.footprint, (size_hexes, facing, friends))
            if caster.position == (0, 0):
                stood += 1
                continue
            moved += 1
            kept_its_facing += caster.facing == facing != 0
        self.assertGreater(moved, 100)
        self.assertGreater(stood, 0)
        self.assertGreater(kept_its_facing, 0)


class FelledByTheirOwnSpellTest(TestCase):
    """House reading ``felled_by_their_own_spell``."""

    def test_a_borrowed_bolt_on_their_own_hex_leaves_the_debt_unrolled(self):
        for fatigue, debt_rolls in ((10, 0), (40, 1)):
            with self.subTest(fatigue=fatigue):
                state = borrower()
                caster = aim_at(state, state.by_id(1).position, "lightning_bolt")
                caster.fatigue = fatigue
                caster.chosen_borrow = True
                turn_runner, events = runner(
                    state, [CAST, [2, 2, 2], [6, 6, 6], [1, 1]], BORROWING_PROFILE
                )
                turn_runner.cast_spell(caster)
                self.assertIs(caster.conscious, bool(debt_rolls))
                self.assertEqual(len(rolls_of(events, "debt")), debt_rolls)
                self.assertEqual(caster.debt, 1)

    def test_a_true_casts_drain_is_still_taken(self):
        state = true_mage()
        caster = aim_at(state, state.by_id(1).position)
        caster.chosen_true_cast = True
        caster.chosen_push_mana = 1
        caster.fatigue = 5
        turn_runner, events = runner(
            state, [CAST, [3, 3], [2, 2, 2], [6]], TRUE_CAST_PROFILE
        )
        turn_runner.cast_spell(caster)
        self.assertFalse(caster.conscious)
        drained = [
            event["payload"]
            for event in events_of_type(events, "status")
            if event["payload"].get("reason") == engine.DRAIN_REASON
        ]
        self.assertEqual(len(drained), 1)
        self.assertGreater(drained[0]["cost"], 0)


class CastFromATightSpotTest(TestCase):
    """A caster held, in hand-to-hand or prone aims at a hex as it casts at a
    figure: what its place forbids or costs is the same."""

    def beside_an_enemy(self, **caster_fields) -> BattleState:
        state = wizard_state(**caster_fields)
        state.by_id(2).position = (-2, 0)
        return state

    def cast_off_the_menu(self, state: BattleState, cell: hexes.Hex) -> list[dict]:
        """Take the Fire Missile the menu offers, aim it at ``cell`` and act."""
        caster = state.by_id(1)
        aimed = policy.aimed_at_hex(state, caster, fire_missile_offered(state), cell)
        aim_at(state, aimed.target_hex).chosen_letter = aimed.letter
        turn_runner, events = runner(state, [CAST, ON_TARGET, DAMAGE], TARMAR)
        turn_runner.execute_action(caster)
        return events

    def test_held_or_holding_a_mage_of_the_spell_may_aim_at_a_hex(self):
        for held in (True, False):
            for cell, struck in (((-2, 0), 2), ((-3, 0), 1), ((0, 0), None)):
                with self.subTest(held=held, aimed_at=cell):
                    state = self.beside_an_enemy(spell_mastery={"fire_missile": 3})
                    captor, captive = (2, 1) if held else (1, 2)
                    state.by_id(captor).grappling = captive
                    state.by_id(captive).grappled_by = captor
                    events = self.cast_off_the_menu(state, cell)
                    damage = events_of_type(events, "damage")
                    self.assertEqual(
                        [event["payload"]["target"] for event in damage],
                        [] if struck is None else [struck],
                    )
                    self.assertEqual(state.by_id(1).mana, 9)

    def test_held_without_the_mastery_the_hex_changes_nothing(self):
        state = self.beside_an_enemy()
        state.by_id(1).grappled_by = 2
        state.by_id(2).grappling = 1
        caster = aim_at(state, (0, 0))
        turn_runner, events = runner(state, [], TARMAR)
        turn_runner.execute_action(caster)
        self.assertEqual(len(events), 1)
        self.assertIn("locked in a grapple", events[0]["message"])
        self.assertEqual(caster.mana, 10)

    def test_in_hand_to_hand_the_weapon_drops_for_the_cast_alone(self):
        for cell, casts in (((-2, 0), True), ((9, 0), False)):
            with self.subTest(aimed_at=cell):
                state = self.beside_an_enemy()
                caster = state.by_id(1)
                caster.hth_with, state.by_id(2).hth_with = [2], [1]
                armed = caster.weapon.item_id
                self.assertTrue(armed)
                if casts:
                    events = self.cast_off_the_menu(state, cell)
                    self.assertTrue(events[0]["payload"][engine.DROPPED_TO_CAST])
                    self.assertEqual(state.by_id(2).fatigue, 35)
                else:
                    events = cast_at(state, cell)
                    self.assertEqual(len(refusals(events)), 1)
                self.assertEqual(caster.weapon.item_id, "" if casts else armed)

    def test_a_caster_knocked_down_since_it_chose_still_casts_at_the_hex(self):
        state = wizard_state(prone=True)
        # Down, its menu is to stand; only a cast already chosen comes here.
        menu = policy.choose_option(state, state.by_id(1)).candidates
        self.assertEqual([c.spell_key for c in menu], [""])
        events = cast_at(state, (3, 0))
        (aim,) = rolls_of(events, "spell aim")
        self.assertEqual(aim["payload"]["target_number"], 12)
        self.assertEqual(state.by_id(2).fatigue, 35)
        self.assertTrue(state.by_id(1).prone)

    def test_down_in_hand_to_hand_the_menus_cast_takes_a_hex(self):
        state = self.beside_an_enemy(prone=True)
        state.by_id(1).hth_with, state.by_id(2).hth_with = [2], [1]
        events = self.cast_off_the_menu(state, (-2, 0))
        self.assertTrue(events[0]["payload"][engine.DROPPED_TO_CAST])
        self.assertEqual(state.by_id(2).fatigue, 35)
        self.assertTrue(state.by_id(1).prone)


class EveryKindOfCastKeepsTheAimTest(TestCase):
    def test_a_pushed_cast(self):
        state = wizard_state()
        caster = aim_at(state, (3, 0))
        caster.chosen_push_mana = 2
        turn_runner, events = runner(
            state, [CAST, [3, 3], ON_TARGET, DAMAGE], CHANNEL_PROFILE
        )
        # The example Channel gives 2 x level - 1: 3 mana at level 2.
        caster.spell_skill_levels = {"fire_missile": 2}
        turn_runner.cast_spell(caster)
        self.assertTrue(control_payload(events))
        self.assertEqual(cast_payload(events)["channel"], 3)
        self.assertEqual(
            rolls_of(events, "spell aim")[0]["payload"]["target_hex"], [3, 0]
        )
        self.assertLess(state.by_id(2).fatigue, 35)
        self.assertEqual(caster.mana, 7)

    def test_a_borrowing_cast(self):
        state = borrower()
        caster = aim_at(state, (3, 0), "lightning_bolt")
        caster.chosen_borrow = True
        turn_runner, events = runner(
            state, [CAST, ON_TARGET, [5, 5, 5], [1, 1]], BORROWING_PROFILE
        )
        turn_runner.cast_spell(caster)
        self.assertEqual(caster.debt, 1)
        self.assertEqual(state.by_id(2).fatigue, 25)
        self.assertEqual(len(rolls_of(events, "debt")), 1)

    def test_a_true_cast_of_a_catalog_spell(self):
        state = true_mage()
        caster = aim_at(state, (3, 0))
        caster.chosen_true_cast = True
        turn_runner, events = runner(
            state, [CAST, ON_TARGET, DAMAGE], TRUE_CAST_PROFILE
        )
        turn_runner.cast_spell(caster)
        self.assertEqual(state.by_id(2).fatigue, 35)
        self.assertTrue(cast_payload(events)["true_cast"])

    def test_the_players_aimed_choice_runs_through_a_whole_turn(self):
        state = wizard_state()
        offered = fire_missile_offered(state)
        # As JSON brings it, a list.
        aimed = policy.aimed_at_hex(state, state.by_id(1), offered, [3, 0])
        events: list[dict] = []
        roller = PurposeRoller(
            {"casting": [CAST], "spell aim": [ON_TARGET], "spell damage": [DAMAGE]}
        )
        engine.run_turn(state, roller, events.append, chooser({1: aimed}))
        self.assertEqual(state.by_id(1).chosen_target_hex, (3, 0))
        self.assertEqual(state.by_id(2).fatigue, 35)
        (decision, _other) = events_of_type(events, "decision")
        self.assertEqual(decision["payload"]["chosen"]["target_hex"], [3, 0])

    def test_the_next_turn_forgets_the_hex(self):
        state = wizard_state()
        aim_at(state, (3, 0))
        state.by_id(1).reset_for_turn()
        self.assertIsNone(state.by_id(1).chosen_target_hex)

    def test_an_engaged_caster_that_shifts_turns_to_the_hex_it_aims_at(self):
        state = BattleState(
            arena_radius=6,
            combatants=[make_combatant(1, q=0, r=0), make_combatant(2, q=1, r=0)],
        )
        for cell, facing in (((0, -4), 2), ((-4, 0), 3), ((1, -1), 4)):
            with self.subTest(aimed_at=cell):
                caster = aim_at(state, cell)
                caster.position, caster.facing = (0, 0), 4
                caster.chosen_destination = (1, -1)
                engine.TurnRunner(state, ScriptedRoller(), [].append).shift_to(caster)
                self.assertEqual(caster.position, (1, -1))
                # Aimed at the hex it stands in, it has nowhere to turn to.
                self.assertEqual(caster.facing, facing)


class ContestedAimTest(TestCase):
    def countered_at(self, cell: hexes.Hex) -> BattleState:
        state = counter_state()
        aim_at(state, cell)
        events = countered_cast(state, [CASTER_LOW, DEFENDER_HIGH])
        self.assertEqual(len(status_payloads(events, "spell_countered")), 1)
        return state

    def test_a_countered_cast_keeps_its_hex(self):
        contest = self.countered_at((3, 0)).by_id(1).contest
        assert contest is not None
        self.assertEqual(contest.target_hex, (3, 0))
        self.assertIsNone(contest.target_id)

    def test_one_that_gets_past_the_counter_lands_on_the_hex(self):
        state = counter_state()
        aim_at(state, (3, 0))
        events = countered_cast(state, [DEFENDER_HIGH, CASTER_LOW, *MISSILE_FACES])
        self.assertEqual(
            rolls_of(events, "spell aim")[0]["payload"]["target_hex"], [3, 0]
        )
        self.assertEqual(state.by_id(2).fatigue, 35)

    def test_only_the_same_hex_presses_the_spell_again(self):
        state = self.countered_at((3, 0))
        caster = state.by_id(1)
        for cell, figure, presses in (
            ((3, 0), None, True),
            ((2, 0), None, False),
            (None, 2, False),
            (None, None, False),
        ):
            with self.subTest(hex=cell, figure=figure):
                caster.chosen_target_hex = cell
                caster.chosen_target = figure
                self.assertIs(engine.TurnRunner._escalates(caster), presses)

    def test_pressed_at_the_same_hex_the_contest_counts_on(self):
        state = self.countered_at((3, 0))
        aimed = Candidate(
            "h", "CAST", 0.0, "", spell_key="fire_missile", target_hex=(3, 0)
        )
        counter = Candidate(
            actions.COUNTER_OPTION, "COUNTER", 0.0, "", target_id=1, counter_mana=1
        )
        roller = PurposeRoller({"counter": [CASTER_LOW, DEFENDER_HIGH]})
        engine.run_turn(
            state,
            roller,
            [].append,
            chooser({1: aimed, 2: counter}),
            profile=COUNTER_PROFILE,
        )
        contest = state.by_id(1).contest
        assert contest is not None
        self.assertEqual((contest.turns, contest.target_hex), (2, (3, 0)))

    def test_a_cast_aimed_at_a_hex_presses_only_that_hexes_contest(self):
        """``escalate`` follows the contest's own hex, never the mark the cast
        carried off the menu for a figure."""
        at_the_hex = self.countered_at((3, 0))
        at_the_figure = counter_state()
        aim_at(at_the_figure, None).chosen_target = 2
        countered_cast(at_the_figure, [CASTER_LOW, DEFENDER_HIGH])
        for name, state, cell, presses in (
            ("the contest's hex", at_the_hex, (3, 0), True),
            ("another hex", at_the_hex, (2, 0), False),
            ("the hex of a contest's figure", at_the_figure, (3, 0), False),
        ):
            with self.subTest(aimed_at=name):
                caster = state.by_id(1)
                menu = policy.choose_option(
                    state, caster, counterspell_magic_rules(), every_target=True
                )
                offered = next(
                    c for c in menu.candidates if c.spell_key == "fire_missile"
                )
                self.assertIs(offered.escalate, state is at_the_figure)
                aimed = policy.aimed_at_hex(state, caster, offered, cell)
                self.assertIs(aimed.escalate, presses)
                self.assertIs(
                    aimed.rationale.startswith(
                        "Press the countered Fire Missile again (countered 1 time(s))"
                    ),
                    presses,
                )
                caster.chosen_letter = aimed.letter
                caster.chosen_target = aimed.target_id
                caster.chosen_target_hex = aimed.target_hex
                self.assertIs(engine.TurnRunner._escalates(caster), presses)

    def test_a_contest_over_another_spell_is_not_pressed_at_its_hex(self):
        state = self.countered_at((3, 0))
        ball = Candidate("h", "CAST", 0.0, "", target_id=2, spell_key="fire_ball")
        aimed = policy.aimed_at_hex(state, state.by_id(1), ball, (3, 0))
        self.assertFalse(aimed.escalate)

    def test_the_menu_flags_no_cast_at_a_figure_as_pressing_one_at_a_hex(self):
        state = self.countered_at((3, 0))
        menu = policy.choose_option(
            state, state.by_id(1), counterspell_magic_rules(), every_target=True
        )
        self.assertFalse([c.name for c in menu.candidates if c.escalate])

    def test_a_refused_hex_meets_no_counter(self):
        state = counter_state()
        aim_at(state, (9, 0))
        choose_counter(state, 3)
        turn_runner, events = runner(state)
        turn_runner.declare_counter(state.by_id(2))
        turn_runner.cast_spell(state.by_id(1))
        self.assertEqual(len(refusals(events)), 1)
        self.assertIsNotNone(state.by_id(2).counter)


class SavedAimTest(TestCase):
    def round_trip(self, state: BattleState) -> BattleState:
        return BattleState.from_dict(json.loads(json.dumps(state.to_dict())))

    def test_the_hex_survives_a_saved_battle_as_a_tuple(self):
        state = wizard_state()
        aim_at(state, (3, -1))
        self.assertEqual(self.round_trip(state).by_id(1).chosen_target_hex, (3, -1))

    def test_a_contests_hex_survives_and_can_still_be_pressed(self):
        state = counter_state()
        aim_at(state, (3, 0))
        countered_cast(state, [CASTER_LOW, DEFENDER_HIGH])
        caster = self.round_trip(state).by_id(1)
        assert caster.contest is not None
        self.assertEqual(caster.contest.target_hex, (3, 0))
        self.assertTrue(engine.TurnRunner._escalates(caster))

    def test_a_battle_with_no_aimed_hex_saves_as_it_always_has(self):
        state = counter_state()
        countered_cast(state, [CASTER_LOW, DEFENDER_HIGH])
        saved = state.to_dict()["combatants"][0]
        self.assertNotIn("chosen_target_hex", saved)
        self.assertEqual(
            set(saved["contest"]), {"spell_key", "target_id", "defender_ids", "turns"}
        )

    def test_a_battle_saved_before_this_loads_with_no_hex(self):
        state = counter_state()
        countered_cast(state, [CASTER_LOW, DEFENDER_HIGH])
        caster = self.round_trip(state).by_id(1)
        assert caster.contest is not None
        self.assertIsNone(caster.chosen_target_hex)
        self.assertIsNone(caster.contest.target_hex)
