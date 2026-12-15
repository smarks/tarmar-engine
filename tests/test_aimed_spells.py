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
        offered = next(
            candidate
            for candidate in policy.choose_option(state, state.by_id(1)).candidates
            if candidate.spell_key == "fire_missile"
        )
        self.assertNotIn("target_hex", offered.to_payload())
        aimed = replace(offered, target_id=None, target_hex=(2, -1))
        self.assertEqual(aimed.to_payload()["target_hex"], [2, -1])
        self.assertIsNone(aimed.to_payload()["target_id"])

    def test_a_candidate_names_a_figure_or_a_hex_not_both(self):
        with self.assertRaisesRegex(ValueError, "one or the other"):
            Candidate("h", "CAST", 0.0, "", target_id=0, target_hex=(0, 0))

    def test_the_menu_names_no_hex(self):
        state = wizard_state()
        decision = policy.choose_option(state, state.by_id(1), every_target=True)
        self.assertEqual({c.target_hex for c in decision.candidates}, {None})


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
            "Fighter 1's Fire Missile lands in the hex 3 hexes east and strikes nobody",
        )
        self.assertEqual(events[-1]["payload"], {"spell": "fire_missile", "struck": []})

    def test_a_miss_at_a_hex_strikes_nobody_there(self):
        state = wizard_state()
        events = cast_at(state, (3, 0), [CAST, MISSES_BY_ONE])
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1's Fire Missile misses the hex 6 hexes east",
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
            events[-1]["message"], "Fighter 1's Fire Missile misses their own hex"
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
            "Fighter 1 cannot aim at the hex 12 hexes east: it is off the board",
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
        offered = next(
            candidate
            for candidate in policy.choose_option(state, state.by_id(1)).candidates
            if candidate.spell_key == "fire_missile"
        )
        aimed = replace(offered, target_id=None, target_hex=(3, 0))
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


class BorrowingMenuTest(TestCase):
    def test_every_variant_of_a_cast_can_be_aimed_at_a_hex(self):
        """A caller aims any cast on the menu by naming the hex in place of
        the figure; nothing else about the variant changes."""
        state = borrower()
        menu = policy.choose_option(state, state.by_id(1), borrowing_magic_rules())
        variants = [c for c in menu.candidates if c.spell_key in AIMED_SPELLS]
        self.assertTrue(any(c.borrow for c in variants))
        self.assertTrue(any(c.push_mana for c in variants))
        for candidate in variants:
            with self.subTest(candidate=candidate.name):
                aimed = replace(candidate, target_id=None, target_hex=(0, 0))
                self.assertEqual(
                    replace(aimed, target_id=2, target_hex=None), candidate
                )
