"""STR adds to weapon damage on the shared ladder (tarmar-rules#4, v0.9.28).

attack-rolls.md: an armed blow adds the wielder's STR ladder value to its
damage; a Piercing weapon (dagger, rapier) the larger of the STR and DEX
values, DEX being combat DEX; a crossbow nothing. Bare hands keep their own
STR table and a beast's natural attacks take nothing. A critical's extra
dice do not repeat it. :func:`tarmar_engine.combat_math.blow_damage_bonus`
decides it, and the engine's damage roll and every forecast read it through
:func:`~tarmar_engine.combat_math.blow_damage_expression`, so the two
cannot disagree; these tests hold each path to it.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import combat_math, policy
from tarmar_engine.dice import with_added_modifier
from tarmar_engine.state import BattleState, WeaponState

from .test_battle_rules_pass import DAGGER, runner_for
from .test_engine import duel_state, make_beast_combatant, rolls_of
from .test_hth_table_and_destinations import LIGHT_CROSSBOW, held_pair
from .test_state import make_combatant

#: make_combatant's broadsword, a Striking weapon.
BROADSWORD = make_combatant().weapon
RAPIER = WeaponState(
    item_id="rapier", name="Rapier", weapon_class="Piercing", damage="1d6+1"
)
LONGBOW = WeaponState(
    item_id="longbow",
    name="Longbow",
    weapon_class="Missile — Bows",
    damage="1d6+2",
    is_missile=True,
)


def damage_specifications(events: list[dict]) -> list[str]:
    """The dice each damage roll in an event stream rolled, in order."""
    return [roll["payload"]["specification"] for roll in rolls_of(events, "damage")]


class AddedModifierTest(TestCase):
    def test_the_bonus_folds_into_the_one_modifier(self):
        self.assertEqual(with_added_modifier("2d6", 1), "2d6+1")
        self.assertEqual(with_added_modifier("1d6-1", -1), "1d6-2")
        self.assertEqual(with_added_modifier("2d6-2", 2), "2d6")
        self.assertEqual(with_added_modifier("3d6+1", 4), "3d6+5")

    def test_no_bonus_keeps_the_spelling_given(self):
        self.assertEqual(with_added_modifier("2D6", 0), "2D6")

    def test_an_expression_that_does_not_parse_is_refused(self):
        with self.assertRaises(ValueError):
            with_added_modifier("by STR", 1)


class BlowDamageBonusTest(TestCase):
    def bonus(self, weapon: WeaponState, **figure) -> int:
        wielder = make_combatant(1, weapon=weapon, **figure)
        return combat_math.blow_damage_bonus(wielder, weapon)

    def test_a_striking_weapon_takes_the_strength_ladder(self):
        for strength, expected in ((6, -1), (8, 0), (12, 1), (18, 4)):
            with self.subTest(strength=strength):
                self.assertEqual(
                    self.bonus(BROADSWORD, strength=strength, dexterity=18), expected
                )

    def test_a_bow_takes_strength(self):
        self.assertEqual(self.bonus(LONGBOW, strength=14, dexterity=18), 2)

    def test_a_crossbow_takes_nothing(self):
        for strength, dexterity in ((18, 18), (3, 3)):
            with self.subTest(strength=strength, dexterity=dexterity):
                self.assertEqual(
                    self.bonus(LIGHT_CROSSBOW, strength=strength, dexterity=dexterity),
                    0,
                )

    def test_a_piercing_weapon_takes_the_larger_of_strength_and_dexterity(self):
        for weapon in (DAGGER, RAPIER):
            for strength, dexterity, expected in ((8, 18, 4), (18, 8, 4), (6, 6, -1)):
                with self.subTest(
                    weapon=weapon.name, strength=strength, dexterity=dexterity
                ):
                    self.assertEqual(
                        self.bonus(weapon, strength=strength, dexterity=dexterity),
                        expected,
                    )

    def test_the_dexterity_read_is_combat_dex(self):
        # CombatantState.dexterity is combat DEX, the armour penalty folded
        # in; a quick figure in plate is read at the DEX it fights at.
        self.assertEqual(self.bonus(DAGGER, strength=8, dexterity=13), 1)

    def test_bare_hands_take_nothing(self):
        self.assertEqual(self.bonus(WeaponState(), strength=18, dexterity=18), 0)

    def test_a_beasts_natural_attack_takes_nothing(self):
        # tarmar-studio snapshots a beast's attack with no item id, as bare
        # hands are; one that carried an id would still take nothing.
        for item_id in ("", "bite"):
            with self.subTest(item_id=item_id):
                beast = make_beast_combatant(1, strength=30, dexterity=18)
                beast.weapon = replace(beast.weapon, item_id=item_id)
                self.assertEqual(combat_math.blow_damage_bonus(beast, beast.weapon), 0)

    def test_the_expression_carries_it(self):
        wielder = make_combatant(1, strength=18)
        self.assertEqual(
            combat_math.blow_damage_expression(wielder, BROADSWORD), "2d6+4"
        )
        weak = make_combatant(1, strength=6, dexterity=6)
        self.assertEqual(combat_math.blow_damage_expression(weak, DAGGER), "1d6-2")

    def test_it_is_read_from_the_wielder_not_the_weapon(self):
        # One weapon, two hands: the bonus belongs to whoever strikes.
        strong = make_combatant(1, strength=18, weapon=BROADSWORD)
        weak = make_combatant(2, strength=6, weapon=BROADSWORD)
        self.assertEqual(strong.weapon.damage, weak.weapon.damage)
        self.assertEqual(
            combat_math.blow_damage_expression(strong, strong.weapon), "2d6+4"
        )
        self.assertEqual(combat_math.blow_damage_expression(weak, weak.weapon), "2d6-1")


class ResolvedDamageTest(TestCase):
    """The engine rolls the blow's expression once per hit."""

    def swing(self, faces, **attacker):
        state = duel_state()
        figure = state.by_id(1)
        for field, value in attacker.items():
            setattr(figure, field, value)
        events: list[dict] = []
        runner_for(state, faces, events).resolve_attack(
            figure, state.by_id(2), ranged=False
        )
        return state, events

    def test_a_strong_swing_adds_its_bonus(self):
        state, events = self.swing([[18], [4, 4]], strength=18)
        self.assertEqual(damage_specifications(events), ["2d6+4"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 12)

    def test_a_weak_swing_loses_its_penalty(self):
        state, events = self.swing([[18], [4, 4]], strength=6, weapon_skill_level=6)
        self.assertEqual(damage_specifications(events), ["2d6-1"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 7)

    def test_a_critical_counts_it_once(self):
        # Nat 20, confirm misses: two damage rolls, the +4 with the first.
        state, events = self.swing([[20], [3], [4, 4], [2, 3]], strength=18)
        self.assertEqual(damage_specifications(events), ["2d6+4", "2d6"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - (8 + 4 + 5))

    def test_a_severe_critical_counts_it_once(self):
        state, events = self.swing([[20], [19], [4, 4], [2, 3], [6, 1]], strength=18)
        self.assertEqual(damage_specifications(events), ["2d6+4", "2d6", "2d6"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - (8 + 4 + 5 + 7))

    def test_a_crossbow_bolt_takes_nothing(self):
        state = BattleState(
            combatants=[
                make_combatant(1, q=0, r=0, strength=18, weapon=LIGHT_CROSSBOW),
                make_combatant(2, q=4, r=0),
            ]
        )
        shooter = state.by_id(1)
        shooter.chosen_target = 2
        events: list[dict] = []
        runner_for(state, [[18], [3, 3]], events).missile_attack(shooter)
        self.assertEqual(damage_specifications(events), ["2d6"])

    def test_a_thrown_dagger_takes_the_finesse_bonus(self):
        state = BattleState(
            combatants=[
                make_combatant(
                    1, q=0, r=0, strength=8, dexterity=16, weapon=replace(DAGGER)
                ),
                make_combatant(2, q=3, r=0),
            ]
        )
        thrower = state.by_id(1)
        thrower.chosen_target = 2
        events: list[dict] = []
        runner_for(state, [[19], [4]], events).missile_attack(thrower)
        # DEX 16's +3 beats STR 8's 0: 1d6-1 becomes 1d6+2.
        self.assertEqual(damage_specifications(events), ["1d6+2"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 6)

    def test_a_dagger_in_hand_to_hand_takes_the_finesse_bonus(self):
        state = held_pair({"weapon": DAGGER, "strength": 8, "dexterity": 16})
        figure = state.by_id(1)
        figure.chosen_target = 2
        events: list[dict] = []
        runner_for(state, [[18], [4]], events).hth_strike(figure)
        self.assertEqual(damage_specifications(events), ["1d6+2"])

    def test_a_drawn_dagger_struck_back_takes_the_finesse_bonus(self):
        state = held_pair({"weapon": DAGGER, "strength": 8, "dexterity": 16})
        figure, captor = state.by_id(1), state.by_id(2)
        figure.grappled_by = 2
        captor.grappling = 1
        events: list[dict] = []
        runner_for(state, [[18], [4]], events).grapple_strike_back(figure)
        self.assertEqual(damage_specifications(events), ["1d6+2"])

    def test_bare_hands_keep_their_own_table(self):
        # STR 18 strikes bare-handed for the table's 1d6+1, no ladder on top;
        # a sword in hand changes nothing about a bare-handed strike.
        state = held_pair({"weapon": WeaponState(), "strength": 18})
        figure = state.by_id(1)
        figure.chosen_target = 2
        events: list[dict] = []
        runner_for(state, [[18], [4]], events).hth_strike(figure)
        self.assertEqual(damage_specifications(events), ["1d6+1"])

        state = held_pair({"strength": 18})
        figure, held = state.by_id(1), state.by_id(2)
        figure.grappling = 2
        held.grappled_by = 1
        events = []
        runner_for(state, [[18], [4]], events).grapple_squeeze(figure)
        self.assertEqual(damage_specifications(events), ["1d6+1"])

    def test_a_beasts_bite_takes_nothing(self):
        state = duel_state()
        beast = make_beast_combatant(1, strength=30, dexterity=18, q=0, r=0, facing=0)
        beast.weapon = replace(beast.weapon, item_id="bite")
        state.combatants[0] = beast
        events: list[dict] = []
        runner_for(state, [[18], [4]], events).resolve_attack(
            beast, state.by_id(2), ranged=False
        )
        self.assertEqual(damage_specifications(events), ["1d6+1"])


class ForecastMatchesResolutionTest(TestCase):
    """What the AI forecast a blow to roll is what the engine rolls."""

    def assert_forecast_is_rolled(self, state, letter, faces, act):
        figure = state.by_id(1)
        candidate = next(
            candidate
            for candidate in policy.choose_option(state, figure).candidates
            if candidate.letter == letter
        )
        assert candidate.forecast is not None
        events: list[dict] = []
        act(runner_for(state, faces, events), figure)
        self.assertEqual(
            damage_specifications(events)[0], candidate.forecast.damage_expression
        )
        return candidate.forecast.damage_expression

    def test_a_swing(self):
        state = duel_state()
        state.by_id(1).strength = 16
        state.by_id(1).chosen_target = 2
        rolled = self.assert_forecast_is_rolled(
            state,
            "j",
            [[18], [4, 4]],
            lambda runner, figure: runner.resolve_attack(
                figure, state.by_id(2), ranged=False
            ),
        )
        self.assertEqual(rolled, "2d6+3")

    def test_a_shot(self):
        state = BattleState(
            combatants=[
                make_combatant(1, q=0, r=0, strength=14, weapon=LONGBOW),
                make_combatant(2, q=6, r=0),
            ]
        )
        state.by_id(1).chosen_target = 2
        rolled = self.assert_forecast_is_rolled(
            state,
            "f",
            [[19], [4]],
            lambda runner, figure: runner.missile_attack(figure),
        )
        self.assertEqual(rolled, "1d6+4")

    def test_a_dagger_strike_in_close(self):
        state = held_pair({"weapon": DAGGER, "strength": 8, "dexterity": 16})
        state.by_id(1).chosen_target = 2
        rolled = self.assert_forecast_is_rolled(
            state, "t", [[18], [4]], lambda runner, figure: runner.hth_strike(figure)
        )
        self.assertEqual(rolled, "1d6+2")

    def test_a_bare_handed_strike_in_close(self):
        state = held_pair({"weapon": WeaponState(), "strength": 18})
        state.by_id(1).chosen_target = 2
        rolled = self.assert_forecast_is_rolled(
            state, "t", [[18], [4]], lambda runner, figure: runner.hth_strike(figure)
        )
        self.assertEqual(rolled, "1d6+1")


class BestWeaponTest(TestCase):
    def test_a_quick_weak_figure_ranks_the_dagger_by_its_own_hand(self):
        # The Small Sword's 1d6+1 against the dagger's 1d6-1: STR 6 (-1) and
        # DEX 18 (+4) make them 1d6 and 1d6+3 in this hand.
        small_sword = WeaponState(
            item_id="small_sword",
            name="Small Sword",
            weapon_class="Thrusting",
            damage="1d6+1",
        )
        quick = make_combatant(1, strength=6, dexterity=18, weapon=WeaponState())
        self.assertIs(policy.best_weapon(quick, [small_sword, DAGGER]), DAGGER)
        strong = make_combatant(1, strength=18, dexterity=6, weapon=WeaponState())
        self.assertIs(policy.best_weapon(strong, [DAGGER, small_sword]), small_sword)
