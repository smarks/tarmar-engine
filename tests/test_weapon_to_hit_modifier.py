"""A weapon's own modifier to hit (tarmar-studio #431).

A magic or granted bonus an item carries, ``WeaponState.to_hit_modifier``, is
added to the bonus of every blow struck with the weapon in which the striker's
skill counts: a swing, a swing at range zero, a dagger's strike in close, a
free strike, a missile, a thrown weapon, a strike back with a dagger. A blow
made bare-handed, with the weapon dropped first, takes nothing from it, nor do
the grapple and the Squeeze, which no weapon skill reaches. Each path is run
twice, the weapon bare and then carrying the modifier, on the same dice.

The modifier is a field added since v0.9.32, so it is saved apart from the
figure and a rolled-back battle loads without it (``snapshot_baseline``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from unittest import TestCase

from tarmar_engine import combat_math, engine, policy
from tarmar_engine.state import (
    FIGURE_ADDITIONS_KEY,
    GROUND_WEAPON_ADDITIONS_KEY,
    LATER_ADDITIONS_KEY,
    LATER_FIGURE_ADDITIONS_KEY,
    LATER_GROUND_WEAPON_ADDITIONS_KEY,
    BattleState,
    GroundWeapon,
    WeaponState,
)

from .test_battle_rules_pass import BROADSWORD, DAGGER, SMALL_BOW
from .test_cast_pieces import runner_on
from .test_engine import duel_state, events_of_type
from .test_snapshot_rollback import FIELDS_OF_V0_9_38, refused_in_v0_9_38
from .test_state import make_combatant
from .test_weapon_reach import MISS, PIKE, STEP, acts, armed_duel, stepping

#: A modifier no other number in these duels comes to, so a blow that took it
#: twice, or took another's, shows.
MODIFIER = 3
#: What the grapple attempt's roll is logged as.
GRAPPLE_PURPOSE = "grapple attempt"


def carrying(weapon: WeaponState, modifier: int) -> WeaponState:
    """``weapon`` with its own modifier to hit set to ``modifier``."""
    return replace(weapon, to_hit_modifier=modifier)


def first_d20_modifier(events: list[dict]) -> int:
    """The modifier of the first attack or grapple roll among the events."""
    return next(
        event["payload"]["modifier"]
        for event in events_of_type(events, "roll")
        if event["payload"]["purpose"] in (engine.ATTACK_PURPOSE, GRAPPLE_PURPOSE)
    )


def gained(blow: Callable[[int], list[dict]]) -> int:
    """How much more a blow's d20 takes with the weapon carrying
    :data:`MODIFIER` than with it bare, on the same dice."""
    return first_d20_modifier(blow(MODIFIER)) - first_d20_modifier(blow(0))


def held_pair(captive_weapon: WeaponState, captor_weapon: WeaponState) -> BattleState:
    """The duel, the first fighter held by the second."""
    state = duel_state()
    captive, captor = state.by_id(1), state.by_id(2)
    captive.weapon, captor.weapon = captive_weapon, captor_weapon
    captive.grappled_by, captor.grappling = 2, 1
    return state


def at_range(weapon: WeaponState) -> BattleState:
    """The first fighter four hexes from the second, ``weapon`` in hand and a
    broadsword slung, its target chosen."""
    state = BattleState(
        arena_radius=8,
        combatants=[
            make_combatant(1, q=-4, r=0, weapon=weapon, spare_weapons=[BROADSWORD]),
            make_combatant(2, q=0, r=0),
        ],
    )
    state.by_id(1).chosen_target = 2
    return state


class EveryBlowWithTheWeaponTakesItTest(TestCase):
    """The blows in which the striker's skill counts."""

    def test_a_swing_at_weapons_length(self):
        self.assertEqual(
            gained(
                lambda modifier: acts(
                    armed_duel(carrying(BROADSWORD, modifier), inside=False), "j"
                )
            ),
            MODIFIER,
        )

    def test_a_swing_at_range_zero_in_hand_to_hand(self):
        self.assertEqual(
            gained(
                lambda modifier: acts(
                    armed_duel(carrying(BROADSWORD, modifier), inside=True), "j"
                )
            ),
            MODIFIER,
        )

    def test_a_dagger_in_close_swung_or_struck(self):
        for letter in ("j", "t"):
            with self.subTest(letter=letter):
                self.assertEqual(
                    gained(
                        lambda modifier, letter=letter: acts(
                            armed_duel(carrying(DAGGER, modifier), inside=True),
                            letter,
                        )
                    ),
                    MODIFIER,
                )

    def test_the_free_strike_at_one_stepping_inside(self):
        """The pike's holder, the second fighter, strikes the stepper."""
        self.assertEqual(
            gained(
                lambda modifier: acts(
                    stepping(longer=carrying(PIKE, modifier)), STEP, faces=[MISS]
                )
            ),
            MODIFIER,
        )

    def test_a_missile_and_a_thrown_weapon(self):
        for weapon in (SMALL_BOW, DAGGER):
            with self.subTest(weapon=weapon.name):

                def shoots(modifier: int, weapon: WeaponState = weapon) -> list[dict]:
                    state = at_range(carrying(weapon, modifier))
                    runner, events = runner_on(state, [[18], [3]])
                    runner.missile_attack(state.by_id(1))
                    return events

                self.assertEqual(gained(shoots), MODIFIER)

    def test_a_strike_back_with_a_dagger(self):
        def strikes_back(modifier: int) -> list[dict]:
            state = held_pair(carrying(DAGGER, modifier), BROADSWORD)
            runner, events = runner_on(state, [[10], [4]])
            runner.grapple_strike_back(state.by_id(1))
            return events

        self.assertEqual(gained(strikes_back), MODIFIER)

    def test_a_thrown_weapon_keeps_it_where_it_lands(self):
        state = at_range(carrying(DAGGER, MODIFIER))
        runner, _events = runner_on(state, [[18], [3]])
        runner.missile_attack(state.by_id(1))
        (lying,) = state.ground_weapons
        self.assertEqual(lying.weapon.to_hit_modifier, MODIFIER)


class NoBlowWithoutTheWeaponTakesItTest(TestCase):
    """The blows no weapon skill reaches: bare hands, the grapple, the
    Squeeze."""

    def test_a_strike_with_the_sword_dropped_first(self):
        self.assertEqual(
            gained(
                lambda modifier: acts(
                    armed_duel(carrying(BROADSWORD, modifier), inside=True), "t"
                )
            ),
            0,
        )

    def test_a_strike_back_with_a_sword_in_hand(self):
        def strikes_back(modifier: int) -> list[dict]:
            state = held_pair(carrying(BROADSWORD, modifier), BROADSWORD)
            runner, events = runner_on(state, [[10], [4]])
            runner.grapple_strike_back(state.by_id(1))
            return events

        self.assertEqual(gained(strikes_back), 0)

    def test_the_squeeze(self):
        def squeezes(modifier: int) -> list[dict]:
            state = held_pair(BROADSWORD, carrying(BROADSWORD, modifier))
            runner, events = runner_on(state, [[10], [4]])
            runner.grapple_squeeze(state.by_id(2))
            return events

        self.assertEqual(gained(squeezes), 0)

    def test_the_grapple_attempt(self):
        def grapples(modifier: int) -> list[dict]:
            state = duel_state()
            attacker = state.by_id(1)
            attacker.weapon = carrying(DAGGER, modifier)
            attacker.chosen_target = 2
            # A slower enemy may be closed on (#823).
            state.by_id(2).movement_modifier = -1
            runner, events = runner_on(state, [[10]])
            runner.attempt_grapple(attacker)
            return events

        self.assertEqual(gained(grapples), 0)

    def test_the_numbers_ignoring_the_attackers_skill(self):
        state = duel_state()
        attacker, defender = state.by_id(1), state.by_id(2)
        plain = combat_math.attack_numbers(
            attacker, defender, ignore_attacker_skill=True
        )
        bare = attacker.weapon
        attacker.weapon = carrying(bare, MODIFIER)
        self.assertEqual(
            combat_math.attack_numbers(
                attacker, defender, ignore_attacker_skill=True
            ).bonus,
            plain.bonus,
        )
        self.assertEqual(
            combat_math.attack_numbers(attacker, defender).bonus,
            combat_math.attack_numbers(replace(attacker, weapon=bare), defender).bonus
            + MODIFIER,
        )


class TheMenuForecastsItTest(TestCase):
    """The AI's forecast is built from the same numbers, so the menu a player
    reads gives the bonus the dice are rolled with."""

    def forecast_bonus(self, weapon: WeaponState, letter: str, inside: bool) -> int:
        state = armed_duel(weapon, inside=inside)
        decision = policy.choose_option(state, state.by_id(1))
        (candidate,) = (c for c in decision.candidates if c.letter == letter)
        assert candidate.forecast is not None
        assert candidate.forecast.bonus is not None
        return candidate.forecast.bonus

    def test_each_blow_forecast_takes_it_where_the_dice_do(self):
        for weapon, letter, inside, taken in (
            (BROADSWORD, "j", False, MODIFIER),
            (BROADSWORD, "j", True, MODIFIER),
            (BROADSWORD, "t", True, 0),
            (DAGGER, "t", True, MODIFIER),
        ):
            with self.subTest(weapon=weapon.name, letter=letter, inside=inside):
                self.assertEqual(
                    self.forecast_bonus(carrying(weapon, MODIFIER), letter, inside)
                    - self.forecast_bonus(weapon, letter, inside),
                    taken,
                )


class SavedApartTest(TestCase):
    """A battle saved with the modifier loads in v0.9.32 to v0.9.38, without
    it, and one saved before it loads here with none."""

    def battle(self) -> BattleState:
        state = duel_state()
        first = state.by_id(1)
        first.weapon = carrying(BROADSWORD, MODIFIER)
        first.spare_weapons = [carrying(DAGGER, -1)]
        state.ground_weapons = [GroundWeapon(2, 2, carrying(SMALL_BOW, 2))]
        return state

    def test_it_leaves_the_figure_and_comes_back(self):
        state = self.battle()
        saved = json.loads(json.dumps(state.to_dict()))
        known = set(FIELDS_OF_V0_9_38["WeaponState"])
        first = saved["combatants"][0]
        for weapon in (first["weapon"], *first["spare_weapons"]):
            self.assertLessEqual(set(weapon), known)
        self.assertLessEqual(set(saved["ground_weapons"][0]["weapon"]), known)
        self.assertEqual(
            saved[LATER_ADDITIONS_KEY],
            {
                LATER_FIGURE_ADDITIONS_KEY: {
                    "1": {
                        "weapon": {"to_hit_modifier": MODIFIER},
                        "spare_weapons": {"0": {"to_hit_modifier": -1}},
                    }
                },
                LATER_GROUND_WEAPON_ADDITIONS_KEY: {
                    "0": {"weapon": {"to_hit_modifier": 2}}
                },
            },
        )
        self.assertNotIn(FIGURE_ADDITIONS_KEY, saved)
        self.assertNotIn(GROUND_WEAPON_ADDITIONS_KEY, saved)
        self.assertEqual(refused_in_v0_9_38(saved), [])
        self.assertEqual(BattleState.from_dict(saved), state)

    def test_a_battle_saved_without_it_loads_with_none(self):
        """What a rolled-back release saves, and what one saved before the
        field holds: no additions."""
        saved = self.battle().to_dict()
        del saved[LATER_ADDITIONS_KEY]
        loaded = BattleState.from_dict(saved)
        first = loaded.by_id(1)
        self.assertEqual(first.weapon, BROADSWORD)
        self.assertEqual(first.spare_weapons[0].to_hit_modifier, 0)
        self.assertEqual(loaded.ground_weapons[0].weapon.to_hit_modifier, 0)

    def test_a_weapon_without_one_adds_nothing(self):
        saved = duel_state().to_dict()
        self.assertNotIn(LATER_ADDITIONS_KEY, saved)
        self.assertNotIn(FIGURE_ADDITIONS_KEY, saved)
