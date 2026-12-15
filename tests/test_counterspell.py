"""Probe tests for injected Counterspell (tarmar-engine #31, split from
tarmar-studio #825).

Every number here is invented, as in ``test_magic`` and ``test_runaway``: a
2d8 opposed roll on WIS, one bonus step per 2 mana invested, ties to the
defender, and a commitment of 1 to 4 mana. The tests check the engine's
*structure*: who is offered a counter and for how much, where the opposed
roll is made whatever the DEX order, what a countered spell costs and
leaves standing, the caster's escalation and its end, and the snapshot.
"""

import functools
import json
from dataclasses import replace
from unittest import TestCase

from tarmar_engine import actions, engine, policy
from tarmar_engine.magic import (
    WORKING_KEY_PREFIX,
    WORKING_KEY_SEPARATOR,
    CounterspellRules,
    MagicRules,
)
from tarmar_engine.profile import TARMAR, TarmarProfile
from tarmar_engine.state import (
    BattleState,
    ContestState,
    CounterState,
    CraftState,
    WeaponState,
)

from .replay_scenarios import SCENARIOS
from .test_borrowing import borrowing_magic_rules
from .test_engine import (
    PurposeRoller,
    ScriptedRoller,
    SeededStubRoller,
    events_of_type,
    roll_purposes,
    rolls_of,
)
from .test_magic import (
    example_magic_rules,
    status_payloads,
    with_casting_failure,
    wizard_state,
)
from .test_runaway import RUNAWAY_TOTAL_FACES, example_runaway_rules
from .test_state import make_combatant


def example_counterspell_rules(**changes) -> CounterspellRules:
    """Invented Counterspell rules for the tests. Not Tarmar's numbers."""
    rules = CounterspellRules(
        opposed_dice="2d8",
        opposed_attribute="WIS",
        mana_per_bonus=2,
        ties_go_to_caster=False,
        defender_min_mana=1,
        defender_max_mana=4,
    )
    return replace(rules, **changes)


def counterspell_magic_rules(**changes) -> MagicRules:
    """The example magic rules with Counterspell, some of its fields changed."""
    return replace(
        example_magic_rules(), counterspell=example_counterspell_rules(**changes)
    )


COUNTER_PROFILE = TarmarProfile(magic=counterspell_magic_rules())
#: Counterspell where each level of familiarity adds 3 to a side's total.
FAMILIARITY_RULES = example_counterspell_rules(familiarity_per_level=3)
FAMILIARITY_PROFILE = TarmarProfile(
    magic=replace(example_magic_rules(), counterspell=FAMILIARITY_RULES)
)
TIES_TO_CASTER_PROFILE = TarmarProfile(
    magic=counterspell_magic_rules(ties_go_to_caster=True)
)

# The caster's opposed roll (WIS 12 + its bonus), then the defender's (WIS 11
# + its bonus), as 2d8 faces.
CASTER_LOW = [1, 1]
DEFENDER_HIGH = [8, 8]
# Fire Missile after the opposed roll: a natural 9 casting roll (no tier), on
# target, 5 damage.
MISSILE_FACES = [[3, 3, 3], [2, 2, 2], [5]]


def counter_state(**defender_overrides) -> BattleState:
    """The test wizard (WIS 12, 10 mana) casting Fire Missile (level 1) at
    combatant 2, a mage (Shield known, WIS 11, 6 mana)."""
    state = wizard_state()
    caster = state.by_id(1)
    caster.chosen_letter = "h"
    caster.chosen_spell = "fire_missile"
    caster.chosen_target = 2
    defender = state.by_id(2)
    defender.spells = ["shield"]
    defender.wisdom = 11
    defender.mana = 6
    defender.max_mana = 6
    for name, value in defender_overrides.items():
        setattr(defender, name, value)
    return state


def choose_counter(state, mana, defender_id=2, caster_id=1) -> None:
    """Make the defender's chosen action a counter of ``mana``."""
    defender = state.by_id(defender_id)
    defender.chosen_letter = actions.COUNTER_OPTION
    defender.chosen_counter = (caster_id, mana)


def runner(state, faces=(), profile=COUNTER_PROFILE):
    """A turn runner on scripted faces; its events list."""
    events: list[dict] = []
    return (
        engine.TurnRunner(state, ScriptedRoller(faces), events.append, profile=profile),
        events,
    )


def countered_cast(state, faces, *, mana=3, profile=COUNTER_PROFILE, push=0):
    """The defender declares first, then the caster casts; the events."""
    choose_counter(state, mana)
    state.by_id(1).chosen_push_mana = push
    turn_runner, events = runner(state, faces, profile)
    turn_runner.declare_counter(state.by_id(2))
    turn_runner.cast_spell(state.by_id(1))
    return events


def counter_rolls(events) -> list[dict]:
    return rolls_of(events, "counter")


def result_payload(events) -> dict:
    return status_payloads(events, "counter_result")[0]


def opposed_result(events) -> tuple[dict, list[int]]:
    """The result of the one opposed roll in an event stream, and each
    side's modifier on it: the caster's first, then each defender's in the
    order they rolled."""
    (result,) = status_payloads(events, "counter_result")
    modifiers = [roll["payload"]["modifier"] for roll in counter_rolls(events)]
    return result, modifiers


def decide(state, actor_id, magic=None) -> policy.Decision:
    return policy.choose_option(
        state, state.by_id(actor_id), magic=magic or counterspell_magic_rules()
    )


def counters(decision) -> list[policy.Candidate]:
    return [c for c in decision.candidates if c.letter == actions.COUNTER_OPTION]


class CounterspellRulesValidationTest(TestCase):
    """Malformed Counterspell rules are refused when built, not mid-battle."""

    def test_the_dice_attribute_step_and_bounds_are_checked(self):
        for changes in (
            {"opposed_dice": "lots"},
            {"opposed_attribute": "STR"},
            {"mana_per_bonus": 0},
            {"defender_min_mana": -1},
            {"defender_max_mana": 0},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                example_counterspell_rules(**changes)

    def test_no_cap_and_a_free_counter_are_allowed(self):
        rules = example_counterspell_rules(defender_min_mana=0, defender_max_mana=None)
        self.assertEqual(list(rules.commitments(6)), [0, 1, 2, 3, 4, 5, 6])

    def test_the_arithmetic(self):
        rules = example_counterspell_rules()
        self.assertEqual(
            [rules.bonus_for(mana) for mana in range(6)], [0, 0, 1, 1, 2, 2]
        )
        self.assertEqual(list(rules.commitments(10)), [1, 2, 3, 4])
        self.assertEqual(list(rules.commitments(2)), [1, 2])
        self.assertEqual(list(rules.commitments(0)), [])
        self.assertTrue(rules.caster_gets_through(12, 11))
        self.assertFalse(rules.caster_gets_through(11, 12))
        self.assertFalse(rules.caster_gets_through(12, 12))
        self.assertTrue(
            example_counterspell_rules(ties_go_to_caster=True).caster_gets_through(
                12, 12
            )
        )

    def test_the_default_magic_rules_inject_no_counterspell(self):
        self.assertIsNone(example_magic_rules().counterspell)
        self.assertIsNone(TARMAR.magic)

    def test_the_counter_is_keyed_outside_the_lettered_tables(self):
        self.assertNotIn(actions.COUNTER_OPTION, actions.ALL_OPTIONS)
        self.assertEqual(actions.option_name(actions.COUNTER_OPTION), "COUNTER SPELL")


class CounterMenuTest(TestCase):
    """A mage is offered a counter against each enemy that could cast, by
    name."""

    def test_each_affordable_commitment_is_offered(self):
        offered = counters(decide(counter_state(), 2))
        self.assertEqual([c.counter_mana for c in offered], [1, 2, 3, 4])
        self.assertEqual({c.target_id for c in offered}, {1})
        self.assertEqual({c.score for c in offered}, {policy.PLAYER_ONLY_SCORE})
        self.assertIn("+2 on the opposed roll 2d8 + WIS 11", offered[3].rationale)
        self.assertEqual(offered[0].to_payload()["counter_mana"], 1)
        short = counters(decide(counter_state(mana=2), 2))
        self.assertEqual([c.counter_mana for c in short], [1, 2])

    def test_the_ai_never_counters(self):
        decision = decide(counter_state(), 2)
        self.assertNotEqual(decision.chosen.letter, actions.COUNTER_OPTION)
        self.assertIsNone(decision.chosen.counter_mana)

    def test_a_counter_names_a_caster_not_a_cast(self):
        # A mage the cast is not aimed at may counter its caster, and any
        # other enemy mage; a fighter who knows no spell is not offered.
        bystander = counter_state()
        bystander.combatants.append(
            make_combatant(3, q=0, r=3, spells=["shield"], mana=6)
        )
        bystander.combatants.append(make_combatant(4, q=0, r=-3))
        offered = counters(decide(bystander, 3))
        self.assertEqual({c.target_id for c in offered}, {1, 2})
        self.assertIn("Oppose Fighter 1's Fire Missile", offered[0].rationale)
        # A caster that has chosen nothing yet is countered blind.
        undecided = counter_state()
        undecided.by_id(1).chosen_letter = ""
        blind = counters(decide(undecided, 2))
        self.assertEqual([c.counter_mana for c in blind], [1, 2, 3, 4])
        self.assertIn("(not yet known)", blind[0].rationale)

    def test_a_counter_against_a_crafting_caster_is_countered_blind(self):
        # The menu says nothing of a craft in progress: before the caster
        # has chosen, and once it has chosen to go on crafting, the note is
        # the one a caster with no cast chosen gets, and names no working.
        working = WORKING_KEY_SEPARATOR.join((WORKING_KEY_PREFIX, "scorch", "2"))
        for chosen_letter in ("", actions.CRAFT_OPTION):
            with self.subTest(chosen_letter=chosen_letter):
                crafting = counter_state()
                caster = crafting.by_id(1)
                caster.crafting = CraftState(
                    spell_key=working,
                    push_mana=0,
                    borrow=False,
                    turns_done=1,
                    borrowed=0,
                    target_id=2,
                )
                caster.chosen_letter = chosen_letter
                caster.chosen_spell = working
                blind = counters(decide(crafting, 2))
                self.assertEqual([c.counter_mana for c in blind], [1, 2, 3, 4])
                for offered in blind:
                    self.assertTrue(
                        offered.rationale.startswith(
                            "Oppose whatever Fighter 1 casts this turn "
                            "(not yet known): "
                        )
                    )
                    self.assertNotIn("scorch", offered.rationale.lower())
                    self.assertNotIn(WORKING_KEY_PREFIX, offered.rationale.lower())

    def test_no_counter_for_a_non_mage_or_an_empty_purse(self):
        self.assertEqual(counters(decide(counter_state(spells=[]), 2)), [])
        self.assertEqual(counters(decide(counter_state(mana=0), 2)), [])
        caster_without_spells = counter_state()
        caster_without_spells.by_id(1).spells = []
        self.assertEqual(counters(decide(caster_without_spells, 2)), [])

    def test_a_recorded_spell_skill_is_enough(self):
        state = counter_state(spells=[], spell_skill_levels={"shield": 1})
        self.assertEqual(len(counters(decide(state, 2))), 4)

    def test_a_generic_counter_alone_makes_a_mage_with_nothing_to_cast(self):
        # A figure whose only spells are Counter rungs may counter, and
        # casts nothing for another to counter, whatever spell skill is
        # recorded beside them.
        for skills in ({}, {"shield": 2}):
            with self.subTest(spell_skill_levels=skills):
                state = counter_state(
                    spells=["counter_2", "counter_4"], spell_skill_levels=skills
                )
                self.assertEqual(len(counters(decide(state, 2))), 4)
                self.assertEqual(counters(decide(state, 1)), [])
        # A spell beside the rung is something to cast.
        castable = counter_state(spells=["counter_2", "shield"])
        named = counters(decide(castable, 1))
        self.assertEqual({candidate.target_id for candidate in named}, {2})

    def test_a_spell_skill_with_no_spell_known_is_no_caster_to_counter(self):
        # A recorded spell skill makes a mage, who may counter (above), but
        # with no spell known it has nothing to cast, so no counter names it
        # (tarmar-engine #79): one would only lapse.
        state = counter_state()
        caster = state.by_id(1)
        caster.chosen_letter = ""
        caster.spells = []
        caster.spell_skill_levels = {"fire_missile": 3}
        self.assertEqual(counters(decide(state, 2)), [])
        by_it = counters(decide(state, 1))
        self.assertEqual({candidate.target_id for candidate in by_it}, {2})
        # The same figure with the spell known is named.
        caster.spells = ["fire_missile"]
        against = counters(decide(state, 2))
        self.assertEqual({candidate.target_id for candidate in against}, {1})
        self.assertEqual(len(against), 4)

    def test_a_counter_names_only_a_figure_that_could_cast_this_turn(self):
        # tarmar-engine #79: the gate the caster's own cast letters stand
        # behind decides it, and a choice already made that is no cast.
        def named(state, magic=None) -> set[int | str | None]:
            return {
                candidate.target_id for candidate in counters(decide(state, 2, magic))
            }

        empty_purse = counter_state()
        empty_purse.by_id(1).chosen_letter = ""
        empty_purse.by_id(1).mana = 0
        self.assertEqual(named(empty_purse), set())
        # With Borrowing rules it may begin a cast on debt, until the cap.
        borrowing = replace(
            counterspell_magic_rules(), borrowing=borrowing_magic_rules().borrowing
        )
        self.assertEqual(named(empty_purse, borrowing), {1})
        empty_purse.by_id(1).debt = 4
        self.assertEqual(named(empty_purse, borrowing), set())
        # A craft standing is completed by its continuation, whatever the
        # purse holds.
        empty_purse.by_id(1).crafting = CraftState(
            spell_key=WORKING_KEY_SEPARATOR.join((WORKING_KEY_PREFIX, "scorch", "2")),
            push_mana=0,
            borrow=False,
            turns_done=1,
            borrowed=0,
            target_id=2,
        )
        self.assertEqual(named(empty_purse, borrowing), {1})
        # A figure that has already chosen something other than a cast or a
        # craft casts nothing this turn; one that chose a cast is named.
        for chosen_letter, expected in (
            ("c", set()),
            ("c" + actions.YIELD_SUFFIX, set()),
            (actions.COUNTER_OPTION, set()),
            ("h", {1}),
            ("h" + actions.YIELD_SUFFIX, {1}),
            (actions.CRAFT_OPTION, {1}),
        ):
            with self.subTest(chosen_letter=chosen_letter):
                chosen = counter_state()
                chosen.by_id(1).chosen_letter = chosen_letter
                self.assertEqual(named(chosen), expected)

    def test_a_spell_the_catalog_lacks_is_looked_up_no_sooner_than_it_was(self):
        # A figure that knows a key the catalog does not hold is refused
        # where its own cast letter is built, as it always was. Naming it as
        # a caster to counter looks nothing up.
        state = counter_state()
        caster = state.by_id(1)
        caster.spells = ["no_such_spell"]
        caster.chosen_letter = ""
        against = counters(decide(state, 2))
        self.assertEqual({candidate.target_id for candidate in against}, {1})
        with self.assertRaises(KeyError):
            decide(state, 1)
        # A defender with nothing to commit looks up no cast either, even
        # one the caster has chosen: it is offered no counter to name it in.
        caster.chosen_letter = "h"
        caster.chosen_spell = "no_such_spell"
        state.by_id(2).mana = 0
        self.assertEqual(counters(decide(state, 2)), [])
        state.by_id(2).mana = 6
        with self.assertRaises(KeyError):
            decide(state, 2)
        caster.chosen_letter = ""
        # Prone, it has no cast letter, and its menu is built.
        caster.prone = True
        letters = [candidate.letter for candidate in decide(state, 1).candidates]
        self.assertEqual(letters, ["g", *[actions.COUNTER_OPTION] * 4])

    #: The defender (WIS 11, 6 mana) committing 3 against the Fire Missile
    #: its caster has chosen, and against a caster that has chosen nothing.
    AGAINST_THE_MISSILE = (
        "Oppose Fighter 1's Fire Missile: commit 3 mana (3 left) for +1 on the "
        "opposed roll 2d8 + WIS 11 less 0 injury"
    )
    BLIND = (
        "Oppose whatever Fighter 1 casts this turn (not yet known): commit 3 "
        "mana (3 left) for +1 on the opposed roll 2d8 + WIS 11 less 0 injury"
    )
    NOT_THE_AIS = "; the AI does not counter = 0.000"

    def forecast(self, state, magic=None) -> str:
        """The rationale of the defender's counter of 3 mana."""
        (committing_three,) = (
            offered
            for offered in counters(decide(state, 2, magic))
            if offered.counter_mana == 3
        )
        return committing_three.rationale

    def test_with_no_familiarity_bonus_the_forecast_is_as_it_was(self):
        # Whatever either side knows of the spell.
        state = counter_state(
            spell_skill_levels={"fire_missile": 2}, spells=["shield", "counter_4"]
        )
        state.by_id(1).spell_skill_levels = {"fire_missile": 5}
        self.assertEqual(
            self.forecast(state), self.AGAINST_THE_MISSILE + self.NOT_THE_AIS
        )
        state.by_id(1).chosen_letter = ""
        self.assertEqual(self.forecast(state), self.BLIND + self.NOT_THE_AIS)

    def test_the_forecast_adds_the_defenders_own_familiarity(self):
        familiarity = FAMILIARITY_PROFILE.magic
        state = counter_state(spell_skill_levels={"fire_missile": 2})
        knows_the_spell = (
            self.AGAINST_THE_MISSILE
            + ", and +6 for familiarity (spell level 2)"
            + self.NOT_THE_AIS
        )
        self.assertEqual(self.forecast(state, familiarity), knows_the_spell)
        # The caster's own familiarity is no part of it: the defender
        # counters it blind.
        state.by_id(1).spell_skill_levels = {"fire_missile": 5}
        self.assertEqual(self.forecast(state, familiarity), knows_the_spell)
        # The highest of what the defender has, not their sum: Counter 4
        # reaches the level-1 Missile.
        state.by_id(2).spells = ["shield", "counter_4"]
        self.assertEqual(
            self.forecast(state, familiarity),
            self.AGAINST_THE_MISSILE
            + ", and +12 for familiarity (generic level 4)"
            + self.NOT_THE_AIS,
        )

    def test_a_defender_with_no_familiarity_reads_as_it_did(self):
        familiarity = FAMILIARITY_PROFILE.magic
        # A level in another spell, and a Counter rung below the spell cast.
        state = counter_state(
            spell_skill_levels={"shield": 3}, spells=["shield", "counter_2"]
        )
        caster = state.by_id(1)
        caster.spells = ["lightning_bolt"]
        caster.chosen_spell = "lightning_bolt"
        self.assertEqual(
            self.forecast(state, familiarity),
            self.forecast(state),
        )
        self.assertIn("Lightning Bolt", self.forecast(state, familiarity))

    def test_a_blind_counter_forecasts_only_what_it_is_sure_of(self):
        # A level in a spell and a Counter rung count only for the spells
        # they reach, and the cast is not yet known.
        state = counter_state(
            spell_skill_levels={"fire_missile": 2}, spells=["shield", "counter_4"]
        )
        state.by_id(1).chosen_letter = ""
        self.assertEqual(
            self.forecast(state, FAMILIARITY_PROFILE.magic),
            self.BLIND + self.NOT_THE_AIS,
        )

    def test_no_counter_without_counterspell_rules(self):
        self.assertEqual(
            counters(decide(counter_state(), 2, example_magic_rules())), []
        )
        self.assertNotIn("counter_mana", decide(counter_state(), 2).chosen.to_payload())


class DeclareCounterTest(TestCase):
    def test_a_declaration_pays_and_stands(self):
        state = counter_state()
        choose_counter(state, 3)
        turn_runner, events = runner(state)
        turn_runner.declare_counter(state.by_id(2))
        defender = state.by_id(2)
        self.assertEqual(defender.mana, 6 - 3)
        self.assertEqual(defender.counter, CounterState(1, 3, state.turn))
        self.assertEqual(
            status_payloads(events, "counter_declared"),
            [{"counter_declared": True, "caster": 1, "mana": 3, "mana_left": 3}],
        )

    def test_a_defender_short_of_the_mana_declares_nothing(self):
        state = counter_state(mana=2)
        choose_counter(state, 3)
        turn_runner, events = runner(state)
        turn_runner.declare_counter(state.by_id(2))
        self.assertIsNone(state.by_id(2).counter)
        self.assertEqual(state.by_id(2).mana, 2)
        self.assertEqual(events_of_type(events, "info")[0]["payload"], {"caster": 1})

    def test_a_commitment_outside_the_bounds_or_rules_is_refused(self):
        for mana in (0, 5):
            state = counter_state()
            choose_counter(state, mana)
            with self.subTest(mana=mana), self.assertRaises(ValueError):
                runner(state)[0].declare_counter(state.by_id(2))
        state = counter_state()
        choose_counter(state, 3)
        with self.assertRaises(ValueError):
            runner(state, profile=TarmarProfile(magic=example_magic_rules()))[
                0
            ].declare_counter(state.by_id(2))
        state = counter_state()
        state.by_id(2).chosen_letter = actions.COUNTER_OPTION
        with self.assertRaises(ValueError):
            runner(state)[0].declare_counter(state.by_id(2))


class OpposedRollTest(TestCase):
    def test_a_countered_spell_makes_no_casting_roll_and_stays_paid(self):
        state = counter_state()
        events = countered_cast(state, [CASTER_LOW, DEFENDER_HIGH, *MISSILE_FACES])
        self.assertEqual(roll_purposes(events), ["counter", "counter"])
        self.assertEqual(events_of_type(events, "action"), [])
        caster, defender = state.by_id(1), state.by_id(2)
        self.assertEqual(caster.mana, 10 - 1)
        self.assertEqual(defender.mana, 6 - 3)
        self.assertIsNone(defender.counter)
        self.assertEqual(defender.fatigue, 40)
        self.assertEqual(caster.contest, ContestState("fire_missile", 2, [2], 1))
        countered = status_payloads(events, "spell_countered")[0]
        self.assertEqual(
            countered,
            {
                "spell_countered": True,
                "spell": "fire_missile",
                "defenders": [2],
                "contest_turns": 1,
                "mana_left": 9,
                "push_mana": 0,
            },
        )
        self.assertTrue(result_payload(events)["countered"])

    def test_the_bonus_arithmetic(self):
        # Cost 1 buys nothing; pushed by 3 (cost 4) it buys +2. The defender's
        # 3 mana buys +1.
        for push, caster_bonus in ((0, 0), (1, 1), (3, 2)):
            state = counter_state()
            events = countered_cast(state, [CASTER_LOW, DEFENDER_HIGH], push=push)
            caster_roll, defender_roll = counter_rolls(events)
            with self.subTest(push=push):
                self.assertEqual(caster_roll["payload"]["modifier"], 12 + caster_bonus)
                self.assertEqual(defender_roll["payload"]["modifier"], 11 + 1)
                self.assertEqual(result_payload(events)["caster_bonus"], caster_bonus)
                self.assertEqual(state.by_id(1).mana, 10 - 1 - push)

    def test_each_side_takes_its_injury_band(self):
        state = counter_state(fatigue=1)
        state.by_id(1).fatigue = 1
        caster_injury = TARMAR.reactions.injury_penalty(state.by_id(1))
        defender_injury = TARMAR.reactions.injury_penalty(state.by_id(2))
        self.assertGreater(caster_injury, 0)
        events = countered_cast(state, [CASTER_LOW, DEFENDER_HIGH])
        caster_roll, defender_roll = counter_rolls(events)
        self.assertEqual(caster_roll["payload"]["modifier"], 12 - caster_injury)
        self.assertEqual(defender_roll["payload"]["modifier"], 12 - defender_injury)

    def test_the_tie_rule_both_ways(self):
        # 8 + 12 + 1 pushed bonus = 21 against 9 + 11 + 1 = 21.
        tie = [[4, 4], [5, 4], *MISSILE_FACES]
        to_defender = counter_state()
        events = countered_cast(to_defender, tie, push=1)
        self.assertEqual(
            (
                result_payload(events)["caster_total"],
                result_payload(events)["defender_totals"][0]["total"],
            ),
            (21, 21),
        )
        self.assertTrue(result_payload(events)["countered"])
        to_caster = counter_state()
        events = countered_cast(to_caster, tie, push=1, profile=TIES_TO_CASTER_PROFILE)
        self.assertFalse(result_payload(events)["countered"])
        self.assertIn("casting", roll_purposes(events))

    def test_a_caster_who_gets_through_casts_as_ever(self):
        state = counter_state()
        events = countered_cast(state, [DEFENDER_HIGH, CASTER_LOW, *MISSILE_FACES])
        self.assertEqual(
            roll_purposes(events),
            ["counter", "counter", "casting", "spell aim", "spell damage"],
        )
        self.assertIsNone(state.by_id(1).contest)
        self.assertIsNone(state.by_id(2).counter)
        self.assertEqual(state.by_id(2).mana, 6 - 3)
        self.assertEqual(
            result_payload(events)["defender_totals"],
            [{"defender": 2, "total": 14, "mana": 3, "bonus": 1, "roll": 3}],
        )

    def test_the_caster_must_beat_the_highest_of_two_defenders(self):
        state = counter_state()
        state.combatants.append(
            make_combatant(3, q=0, r=3, spells=["shield"], mana=6, max_mana=6)
        )
        choose_counter(state, 2, defender_id=2)
        choose_counter(state, 2, defender_id=3)
        turn_runner, events = runner(state, [[4, 4], [1, 1], [8, 8]])
        turn_runner.cast_spell(state.by_id(1))
        result = result_payload(events)
        # 8 + WIS 12 = 20 beats 2 + 11 + 1 = 14, not 16 + 10 + 1 = 27.
        self.assertEqual(result["caster_total"], 20)
        self.assertEqual(
            [
                (entry["defender"], entry["total"])
                for entry in result["defender_totals"]
            ],
            [(2, 14), (3, 27)],
        )
        self.assertTrue(result["countered"])
        self.assertEqual(
            state.by_id(1).contest, ContestState("fire_missile", 2, [2, 3], 1)
        )
        self.assertEqual((state.by_id(2).mana, state.by_id(3).mana), (4, 4))

    def test_a_countered_cast_starts_no_runaway(self):
        # The invented casting Runaway total waits next in the dice; no casting
        # roll is made to reach it.
        profile = TarmarProfile(
            magic=with_casting_failure(
                replace(counterspell_magic_rules(), runaway=example_runaway_rules())
            )
        )
        state = counter_state()
        countered_cast(
            state, [CASTER_LOW, DEFENDER_HIGH, RUNAWAY_TOTAL_FACES], profile=profile
        )
        self.assertIsNone(state.by_id(1).runaway)

    def test_a_countered_borrowing_cast_borrows_and_rolls_its_debt(self):
        profile = TarmarProfile(
            magic=replace(
                borrowing_magic_rules(), counterspell=example_counterspell_rules()
            )
        )
        state = counter_state()
        caster = state.by_id(1)
        caster.mana = 0
        caster.chosen_borrow = True
        events = countered_cast(
            state, [CASTER_LOW, DEFENDER_HIGH, [1, 1]], profile=profile
        )
        self.assertEqual((caster.mana, caster.debt), (0, 1))
        self.assertEqual(roll_purposes(events), ["counter", "counter", "debt"])
        countered = status_payloads(events, "spell_countered")[0]
        self.assertEqual((countered["borrowed"], countered["debt"]), (1, 1))

    def test_without_counterspell_rules_a_chosen_counter_is_not_consulted(self):
        state = counter_state()
        state.by_id(2).counter = CounterState(1, 3, 0)
        turn_runner, events = runner(
            state, MISSILE_FACES, TarmarProfile(magic=example_magic_rules())
        )
        turn_runner.cast_spell(state.by_id(1))
        self.assertEqual(
            roll_purposes(events), ["casting", "spell aim", "spell damage"]
        )


class FamiliarityTest(TestCase):
    """With a familiarity bonus injected, each side of the opposed roll adds
    it for each level of its familiarity with the spell cast, and the result
    names both levels. No True Magic rules are injected here, so no figure
    holds a True level: ``test_true_cast`` and ``test_craft_completion`` have
    the True casts and the workings."""

    def versed_state(self, caster_level: int, defender_level: int) -> BattleState:
        """The counter state with each side's level in Fire Missile."""
        state = counter_state(spell_skill_levels={"fire_missile": defender_level})
        state.by_id(1).spell_skill_levels = {"fire_missile": caster_level}
        return state

    def test_each_side_adds_the_bonus_for_its_level_in_the_spell(self):
        state = self.versed_state(caster_level=2, defender_level=5)
        events = countered_cast(
            state, [CASTER_LOW, DEFENDER_HIGH], profile=FAMILIARITY_PROFILE
        )
        result, modifiers = opposed_result(events)
        # WIS 12 and 3 x 2; WIS 11, 1 for the 3 mana and 3 x 5.
        self.assertEqual(modifiers, [12 + 6, 11 + 1 + 15])
        self.assertEqual((result["caster_total"], result["caster_bonus"]), (2 + 18, 0))
        self.assertEqual(result["caster_familiarity"], 2)
        self.assertEqual(
            result["defender_totals"],
            [
                {
                    "defender": 2,
                    "total": 16 + 27,
                    "mana": 3,
                    "bonus": 1,
                    "roll": 3,
                    "familiarity": 5,
                    "familiarity_source": "spell",
                }
            ],
        )
        # The source is written as a plain string, as every payload value is.
        self.assertIs(type(result["defender_totals"][0]["familiarity_source"]), str)

    def test_familiarity_can_turn_the_contest_either_way(self):
        # 8 + WIS 12 against 9 + WIS 11 + 1 for the mana: 20 against 21.
        faces = [[4, 4], [5, 4], *MISSILE_FACES]
        for caster_level, defender_level, countered in (
            (0, 0, True),
            (1, 0, False),
            (1, 1, True),
        ):
            with self.subTest(caster=caster_level, defender=defender_level):
                state = self.versed_state(caster_level, defender_level)
                events = countered_cast(state, faces, profile=FAMILIARITY_PROFILE)
                result = result_payload(events)
                self.assertEqual(result["caster_total"], 20 + 3 * caster_level)
                self.assertEqual(
                    result["defender_totals"][0]["total"], 21 + 3 * defender_level
                )
                self.assertIs(result["countered"], countered)

    def test_a_generic_counter_helps_against_a_spell_at_or_below_its_level(self):
        # Counter 1 reaches Fire Missile (level 1) and not Fire Ball (level 2).
        for spell, familiarity, source in (
            ("fire_missile", 1, "generic"),
            ("fire_ball", 0, None),
        ):
            with self.subTest(spell=spell):
                state = counter_state(spells=["shield", "counter_1"])
                caster = state.by_id(1)
                caster.spells = [*caster.spells, "fire_ball"]
                caster.chosen_spell = spell
                events = countered_cast(
                    state, [CASTER_LOW, DEFENDER_HIGH], profile=FAMILIARITY_PROFILE
                )
                result, modifiers = opposed_result(events)
                self.assertEqual(modifiers[1], 11 + 1 + 3 * familiarity)
                (entry,) = result["defender_totals"]
                self.assertEqual(
                    (entry["familiarity"], entry["familiarity_source"]),
                    (familiarity, source),
                )
                self.assertEqual(result["caster_familiarity"], 0)

    def test_each_of_two_defenders_brings_its_own(self):
        state = counter_state(spell_skill_levels={"fire_missile": 2})
        state.combatants.append(
            make_combatant(
                3, q=0, r=3, spells=["shield", "counter_4"], mana=6, max_mana=6
            )
        )
        choose_counter(state, 2, defender_id=2)
        choose_counter(state, 2, defender_id=3)
        turn_runner, events = runner(
            state, [[4, 4], [1, 1], [1, 1]], FAMILIARITY_PROFILE
        )
        turn_runner.cast_spell(state.by_id(1))
        result, modifiers = opposed_result(events)
        self.assertEqual(
            [
                (entry["defender"], entry["familiarity"], entry["familiarity_source"])
                for entry in result["defender_totals"]
            ],
            [(2, 2, "spell"), (3, 4, "generic")],
        )
        # WIS 11 and 10, each with 1 for its 2 mana, and 3 a level.
        self.assertEqual(modifiers[1:], [11 + 1 + 6, 10 + 1 + 12])

    def versed_in_everything(self) -> BattleState:
        """Both sides with a level in the spell, and the defender knowing a
        generic counter."""
        state = self.versed_state(caster_level=4, defender_level=2)
        state.by_id(2).spells = ["shield", "counter_3"]
        return state

    def test_with_no_bonus_injected_the_roll_and_its_result_are_as_ever(self):
        faces = [[4, 4], [5, 4], *MISSILE_FACES]
        versed = countered_cast(self.versed_in_everything(), faces)
        unversed = countered_cast(counter_state(), faces)
        self.assertEqual(versed, unversed)
        result = result_payload(versed)
        self.assertEqual(
            list(result),
            [
                "counter_result",
                "spell",
                "caster_total",
                "caster_bonus",
                "caster_roll",
                "defender_totals",
                "countered",
                "purpose",
                "outcome",
            ],
        )
        self.assertEqual(
            [list(entry) for entry in result["defender_totals"]],
            [["defender", "total", "mana", "bonus", "roll"]],
        )
        self.assertEqual(
            (result["caster_total"], result["defender_totals"][0]["total"]),
            (20, 21),
        )

    def test_with_no_bonus_injected_no_familiarity_is_read(self):
        # A spell the catalog does not hold cannot be read for a generic
        # counter: it stops the roll only where familiarity counts.
        def countered_by_a_stranger(profile: TarmarProfile) -> list[dict]:
            state = counter_state(spells=["shield", "a spell of the table's own"])
            return countered_cast(state, [CASTER_LOW, DEFENDER_HIGH], profile=profile)

        events = countered_by_a_stranger(COUNTER_PROFILE)
        self.assertTrue(result_payload(events)["countered"])
        with self.assertRaises(KeyError):
            countered_by_a_stranger(FAMILIARITY_PROFILE)


class ActionsPhaseTest(TestCase):
    """The counter meets the cast at the cast, whatever the DEX order."""

    def run_actions(self, state, faces) -> list[dict]:
        turn_runner, events = runner(state, faces)
        turn_runner.phase_actions()
        return events

    def test_a_faster_and_a_slower_defender_both_resolve_at_the_cast(self):
        for defender_dexterity in (16, 8):
            state = counter_state(dexterity=defender_dexterity)
            choose_counter(state, 3)
            events = self.run_actions(state, [CASTER_LOW, DEFENDER_HIGH])
            declared = next(e for e in events if "counter_declared" in e["payload"])
            first_roll = counter_rolls(events)[0]
            with self.subTest(dexterity=defender_dexterity):
                self.assertLess(declared["sequence"], first_roll["sequence"])
                self.assertEqual(state.by_id(2).mana, 6 - 3)
                self.assertIsNotNone(state.by_id(1).contest)
                taken = [e for e in events if e["payload"].get("counter_taken_at_cast")]
                # The slower defender declared at the cast; its own action
                # comes after and pays nothing more.
                self.assertEqual(len(taken), 1 if defender_dexterity == 8 else 0)

    def test_committed_mana_is_spent_when_no_spell_comes(self):
        state = counter_state()
        state.by_id(1).chosen_letter = "c"
        choose_counter(state, 3)
        events = self.run_actions(state, [])
        self.assertEqual(state.by_id(2).mana, 6 - 3)
        self.assertIsNone(state.by_id(2).counter)
        self.assertEqual(
            status_payloads(events, "counter_lapsed"),
            [{"counter_lapsed": True, "caster": 1, "mana": 3}],
        )


class BlindCounterTurnTest(TestCase):
    """A defender that chooses before its caster counters blind; the roll is
    made at the cast, or the mana lapses if no cast comes."""

    def turn(self, caster_letter, faces_by_purpose):
        state = counter_state()
        for combatant in state.combatants:
            combatant.reset_for_turn()
        rules = counterspell_magic_rules()

        def choose(battle, actor):
            decision = policy.choose_option(battle, actor, magic=rules)
            wanted = next(
                c
                for c in decision.candidates
                if (actor.combatant_id == 2 and c.counter_mana == 3)
                or (
                    actor.combatant_id == 1
                    and c.letter == caster_letter
                    and c.spell_key in ("", "fire_missile")
                    and not c.push_mana
                )
            )
            return policy.Decision(chosen=wanted, candidates=decision.candidates)

        events: list[dict] = []
        engine.run_turn(
            state,
            # The defender wins initiative and chooses first.
            PurposeRoller({"initiative": [[1], [6]], **faces_by_purpose}),
            events.append,
            choose,
            profile=COUNTER_PROFILE,
        )
        decisions = {
            event["actor"]: event for event in events_of_type(events, "decision")
        }
        self.assertLess(
            decisions["Fighter 2"]["sequence"], decisions["Fighter 1"]["sequence"]
        )
        self.assertIn(
            "(not yet known)", decisions["Fighter 2"]["payload"]["chosen"]["rationale"]
        )
        return state, events

    def test_a_blind_counter_resolves_at_the_cast(self):
        state, events = self.turn("h", {"counter": [CASTER_LOW, DEFENDER_HIGH]})
        self.assertEqual(roll_purposes(events)[-2:], ["counter", "counter"])
        self.assertTrue(result_payload(events)["countered"])
        self.assertEqual(
            state.by_id(1).contest, ContestState("fire_missile", 2, [2], 1)
        )
        self.assertEqual(state.by_id(2).mana, 6 - 3)

    def test_a_blind_counter_against_no_cast_lapses_spent(self):
        state, events = self.turn("c", {})
        self.assertEqual(
            status_payloads(events, "counter_lapsed"),
            [{"counter_lapsed": True, "caster": 1, "mana": 3}],
        )
        self.assertEqual(state.by_id(2).mana, 6 - 3)
        self.assertIsNone(state.by_id(2).counter)
        self.assertNotIn("counter", roll_purposes(events))


class EscalationTest(TestCase):
    """The caster presses a countered spell; the defender may oppose again."""

    def contested(self, **defender_overrides) -> BattleState:
        state = counter_state(**defender_overrides)
        state.by_id(1).contest = ContestState("fire_missile", 2, [2], 1)
        for combatant in state.combatants:
            combatant.reset_for_turn()
        return state

    def test_the_menu_flags_the_escalation_and_the_ai_does_not_take_it(self):
        # Bare-handed, the caster's best choice is Fire Missile at its target.
        plain = counter_state()
        plain.by_id(1).weapon = WeaponState()
        self.assertEqual(decide(plain, 1).chosen.spell_key, "fire_missile")
        state = self.contested()
        state.by_id(1).weapon = WeaponState()
        decision = decide(state, 1)
        pressed = [c for c in decision.candidates if c.escalate]
        self.assertTrue(pressed)
        self.assertEqual(
            {(c.spell_key, c.target_id) for c in pressed}, {("fire_missile", 2)}
        )
        self.assertEqual({c.score for c in pressed}, {policy.PLAYER_ONLY_SCORE})
        self.assertTrue(pressed[0].to_payload()["escalate"])
        self.assertFalse(decision.chosen.escalate)
        self.assertEqual(decision.chosen.spell_key, "shield")

    def turn(self, state, faces_by_purpose, *, escalate, counter_mana):
        rules = counterspell_magic_rules()

        def choose(battle, actor):
            decision = policy.choose_option(battle, actor, magic=rules)
            wanted = None
            if actor.combatant_id == 1 and escalate:
                wanted = next(c for c in decision.candidates if c.escalate)
            if actor.combatant_id == 2 and counter_mana is not None:
                wanted = next(
                    c for c in decision.candidates if c.counter_mana == counter_mana
                )
            if wanted is None:
                return decision
            return policy.Decision(chosen=wanted, candidates=decision.candidates)

        events: list[dict] = []
        engine.run_turn(
            state,
            PurposeRoller({"initiative": [[6], [1]], **faces_by_purpose}),
            events.append,
            choose,
            profile=COUNTER_PROFILE,
        )
        return events

    def test_pressed_and_countered_again(self):
        state = self.contested()
        events = self.turn(
            state,
            {"counter": [CASTER_LOW, DEFENDER_HIGH]},
            escalate=True,
            counter_mana=2,
        )
        caster = state.by_id(1)
        self.assertEqual(caster.contest, ContestState("fire_missile", 2, [2], 2))
        self.assertEqual(caster.mana, 10 - 1)
        self.assertEqual(state.by_id(2).mana, 6 - 2)
        self.assertNotIn("casting", roll_purposes(events))
        decision = next(
            e for e in events_of_type(events, "decision") if e["actor"] == "Fighter 1"
        )
        self.assertTrue(decision["payload"]["chosen"]["escalate"])

    def test_the_defender_lets_it_through(self):
        state = self.contested()
        events = self.turn(
            state,
            {"casting": [[3, 3, 3]], "spell aim": [[2, 2, 2]]},
            escalate=True,
            counter_mana=None,
        )
        self.assertIsNone(state.by_id(1).contest)
        self.assertEqual(
            [p["reason"] for p in status_payloads(events, "contest_ended")],
            ["unopposed"],
        )
        self.assertIn("casting", roll_purposes(events))
        self.assertNotIn("counter", roll_purposes(events))

    def test_any_other_action_ends_the_contest(self):
        state = self.contested()
        events = self.turn(state, {}, escalate=False, counter_mana=None)
        self.assertIsNone(state.by_id(1).contest)
        ended = next(e for e in events if "contest_ended" in e["payload"])
        self.assertEqual(
            (ended["phase"], ended["payload"]["reason"]), (3, "another_action")
        )


class CounterspellSnapshotTest(TestCase):
    def test_a_counter_a_contest_and_a_choice_round_trip(self):
        state = counter_state()
        state.by_id(2).counter = CounterState(1, 3, 4)
        state.by_id(2).chosen_counter = (1, 3)
        state.by_id(1).contest = ContestState("fire_missile", 2, [2], 2)
        data = json.loads(json.dumps(state.to_dict()))
        restored = BattleState.from_dict(data)
        self.assertEqual(restored, state)
        self.assertEqual(
            data["combatants"][1]["counter"],
            {"caster_id": 1, "mana_committed": 3, "declared_turn": 4},
        )
        self.assertEqual(
            data["combatants"][0]["contest"],
            {
                "spell_key": "fire_missile",
                "target_id": 2,
                "defender_ids": [2],
                "turns": 2,
            },
        )
        self.assertEqual(data["combatants"][1]["chosen_counter"], [1, 3])

    def test_the_choice_lasts_one_turn_and_unset_nothing_is_written(self):
        state = counter_state()
        state.by_id(2).chosen_counter = (1, 3)
        state.by_id(2).reset_for_turn()
        for combatant in state.to_dict()["combatants"]:
            for name in ("counter", "contest", "chosen_counter"):
                self.assertNotIn(name, combatant)


class DefaultPathTest(TestCase):
    """With the AI choosing for everyone, Counterspell rules change nothing
    but the menu: the player's counters and flagged escalations."""

    def battle(self, scenario, seed, magic) -> tuple[list[dict], dict]:
        state = SCENARIOS[scenario]()
        roller = SeededStubRoller(seed)
        events: list[dict] = []
        chooser = functools.partial(policy.choose_option, magic=magic)
        for _ in range(8):
            engine.run_turn(
                state,
                roller,
                events.append,
                chooser,
                profile=TarmarProfile(magic=magic),
            )
        for event in events:
            event["payload"].pop("candidates", None)
        return events, state.to_dict()

    def test_the_ai_battles_the_same_with_or_without_counterspell(self):
        for scenario in sorted(SCENARIOS):
            for seed in (1, 2, 3):
                with self.subTest(scenario=scenario, seed=seed):
                    self.assertEqual(
                        self.battle(scenario, seed, counterspell_magic_rules()),
                        self.battle(scenario, seed, example_magic_rules()),
                    )
