"""Weapon Parry on a DEFEND (Spencer's ruling of 2026-12-15, tarmar-studio
#372, D14): +1 to the Target Number a level on top of Defend's +4, to +3,
with a melee weapon in hand. The Target Number the engine's dice face, the
one the enemy's menu forecasts, the log's line and the menu's DEFEND are
all held to the same bonus, which leaves the AI's score for DEFEND alone."""

from unittest import TestCase

from tarmar_engine import combat_math, engine, hexes, policy
from tarmar_engine.state import (
    FIGURE_ADDITIONS_KEY,
    BattleState,
    CombatantState,
    WeaponState,
)

from .test_battle_rules_pass import DAGGER
from .test_engine import ScriptedRoller, duel_state, events_of_type, rolls_of
from .test_forecast_penalties import option
from .test_policy import bow

DEFEND = hexes.DEFEND_DODGE_TN_BONUS
BARE_HANDS = WeaponState()


def defending_duel(level: int = 2, **defender) -> BattleState:
    """A duel whose second fighter has Weapon Parry at ``level``."""
    state = duel_state()
    figure = state.by_id(2)
    figure.weapon_parry_level = level
    for name, value in defender.items():
        setattr(figure, name, value)
    return state


def defend(state: BattleState, actor_id: int = 2, letter: str = "k") -> list[dict]:
    """The figure takes its DEFEND, or another option, as its action."""
    actor = state.by_id(actor_id)
    actor.chosen_letter = letter
    events: list[dict] = []
    engine.TurnRunner(state, ScriptedRoller(), events.append).execute_action(actor)
    return events


def added_to_target_number(state: BattleState, **how) -> int:
    """What the second fighter's stance adds to the Target Number of the
    first's attack."""
    attacker, defender = state.by_id(1), state.by_id(2)
    stance = defender.defending, defender.dodging
    defender.defending = defender.dodging = False
    plain = combat_math.attack_numbers(attacker, defender, **how).target_number
    defender.defending, defender.dodging = stance
    return combat_math.attack_numbers(attacker, defender, **how).target_number - plain


class WeaponParryBonusTest(TestCase):
    def test_a_level_adds_one_to_a_most_of_three(self):
        for level, parry in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 3), (9, 3)):
            with self.subTest(level=level):
                state = defending_duel(level, defending=True)
                self.assertEqual(added_to_target_number(state), DEFEND + parry)

    def test_the_weapon_in_hand_decides(self):
        spear = WeaponState(item_id="spear", name="Spear", is_thrown=True)
        boomerang = WeaponState(
            item_id="boomerang", name="Boomerang", is_missile=True, is_thrown=True
        )
        for weapon, parry in (
            (DAGGER, 2),
            (spear, 2),
            (BARE_HANDS, 0),
            (bow(), 0),
            (boomerang, 0),
        ):
            with self.subTest(weapon=weapon.name):
                state = defending_duel(defending=True, weapon=weapon)
                self.assertEqual(added_to_target_number(state), DEFEND + parry)

    def test_a_weapon_lost_after_defending_parries_nothing(self):
        state = defending_duel()
        defend(state)
        self.assertEqual(added_to_target_number(state), DEFEND + 2)
        state.by_id(2).weapon = BARE_HANDS
        self.assertEqual(added_to_target_number(state), DEFEND)

    def test_a_beast_has_no_weapon_to_parry_with(self):
        state = defending_duel(defending=True, is_beast=True)
        self.assertEqual(added_to_target_number(state), DEFEND)

    def test_a_held_figure_parries_nothing(self):
        state = defending_duel(defending=True, grappled_by=1)
        self.assertEqual(added_to_target_number(state), 0)
        self.assertEqual(combat_math.weapon_parry_bonus(state.by_id(2)), 0)

    def test_a_dodge_gets_none_and_neither_does_a_missile(self):
        dodging = defending_duel(dodging=True)
        dodging.by_id(1).weapon = bow()
        self.assertEqual(added_to_target_number(dodging, ranged=True), DEFEND)
        self.assertEqual(added_to_target_number(dodging), 0)
        defending = defending_duel(defending=True)
        self.assertEqual(added_to_target_number(defending, ranged=True), 0)

    def test_a_figure_not_defending_gets_none(self):
        self.assertEqual(added_to_target_number(defending_duel()), 0)

    def test_a_grapple_attempt_meets_it_too(self):
        rolled = {}
        for level in (0, 2):
            state = defending_duel(level, defending=True, movement_modifier=-1)
            attacker = state.by_id(1)
            attacker.chosen_target = 2
            events: list[dict] = []
            engine.TurnRunner(
                state, ScriptedRoller([[2]]), events.append
            ).attempt_grapple(attacker)
            (attempt,) = rolls_of(events, "grapple attempt")
            rolled[level] = attempt["payload"]["target_number"]
        self.assertEqual(rolled[2] - rolled[0], 2)

    def test_the_enemys_forecast_is_the_number_its_dice_face(self):
        for level in (0, 2):
            with self.subTest(level=level):
                state = defending_duel(level)
                defend(state)
                swing = option(state, "j")
                assert swing.forecast is not None
                attacker = state.by_id(1)
                attacker.chosen_letter, attacker.chosen_target = "j", 2
                events: list[dict] = []
                engine.TurnRunner(
                    state, ScriptedRoller([[2]]), events.append
                ).execute_action(attacker)
                (attack,) = rolls_of(events, "attack")
                faced = attack["payload"]["target_number"]
                self.assertEqual(swing.forecast.target_number, faced)
                unguarded = option(defending_duel(level), "j").forecast
                assert unguarded is not None
                self.assertEqual(faced - unguarded.target_number, DEFEND + level)


class WeaponParryInTheLogTest(TestCase):
    def test_the_defend_line_shows_both_parts(self):
        (line,) = events_of_type(defend(defending_duel(2)), "status")
        self.assertEqual(
            line["message"],
            "Fighter 2 defends (+6 TN vs melee this turn: +4 Defend, +2 Weapon Parry)",
        )
        self.assertEqual(line["payload"], {"defending": True, "weapon_parry": 2})

    def test_without_the_skill_the_line_is_the_old_one(self):
        (line,) = events_of_type(defend(defending_duel(0)), "status")
        self.assertEqual(
            line["message"], "Fighter 2 defends (+4 TN vs melee this turn)"
        )
        self.assertEqual(line["payload"], {"defending": True})

    def test_an_engaged_thrower_who_defends_instead_parries(self):
        """MISSILE ATTACK chosen and the figure engaged before it could throw:
        it defends, with the dagger it still holds."""
        words = "Fighter 2 is engaged before loosing and defends instead"
        for level, shown in (
            (0, ""),
            (2, " (+6 TN vs melee this turn: +4 Defend, +2 Weapon Parry)"),
        ):
            with self.subTest(level=level):
                state = defending_duel(level, weapon=DAGGER, chosen_target=1)
                (line,) = events_of_type(defend(state, letter="f"), "status")
                self.assertEqual(line["message"], words + shown)
                self.assertTrue(state.by_id(2).defending)

    def test_an_engaged_archer_who_defends_instead_does_not(self):
        state = defending_duel(weapon=bow(), chosen_target=1, last_shot_spent=True)
        (line,) = events_of_type(defend(state, letter="f"), "status")
        self.assertEqual(
            line["message"],
            "Fighter 2 is engaged before loosing and defends instead",
        )
        self.assertEqual(line["payload"], {"defending": True})


class WeaponParryOnTheMenuTest(TestCase):
    def guard(self, level: int, **defender) -> policy.Candidate:
        return option(defending_duel(level, **defender), "k", actor_id=2)

    def test_the_bonus_is_shown_and_the_score_stays(self):
        plain = self.guard(0)
        self.assertGreater(plain.score, 0)
        self.assertIn("+4 TN vs melee; 0.300 base x ", plain.rationale)
        for level, shown in ((1, 1), (2, 2), (3, 3), (4, 3)):
            with self.subTest(level=level):
                guard = self.guard(level)
                self.assertEqual(guard.score, plain.score)
                self.assertEqual(
                    guard.rationale,
                    plain.rationale.replace(
                        "+4 TN vs melee",
                        f"+{DEFEND + shown} TN vs melee "
                        f"(+4 Defend, +{shown} Weapon Parry)",
                    ),
                )

    def test_without_a_weapon_to_parry_with_nothing_changes(self):
        for weapon in (BARE_HANDS, bow()):
            with self.subTest(weapon=weapon.name):
                with_skill = self.guard(3, weapon=weapon)
                without = self.guard(0, weapon=weapon)
                self.assertEqual(with_skill, without)

    def test_the_ai_rates_a_blow_at_a_parrying_figure_lower(self):
        scores = []
        for level in (0, 2):
            state = defending_duel(level)
            defend(state)
            scores.append(option(state, "j").score)
        self.assertLess(scores[1], scores[0])


class WeaponParryInASnapshotTest(TestCase):
    def test_it_is_kept_only_when_set(self):
        saved = defending_duel(2).to_dict()
        # Beside the figures, where v0.9.32 passes over it, not on one.
        self.assertEqual(saved[FIGURE_ADDITIONS_KEY], {"2": {"weapon_parry_level": 2}})
        for figure in saved["combatants"]:
            self.assertNotIn("weapon_parry_level", figure)
        loaded: CombatantState = BattleState.from_dict(saved).by_id(2)
        self.assertEqual(loaded.weapon_parry_level, 2)
