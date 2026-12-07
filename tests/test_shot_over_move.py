"""A figure with a missile weapon in hand shoots from where it stands
(tarmar-engine #88).

An archer eight hexes from a swordsman in plate ran to stand beside it and
then guarded until it fell. Its shot through plate forecast 0.014 a turn,
and MOVE's flat score, 1.000 beyond a jog and 0.500 within one, outranked
it. That score stands for the blow a move sets up, and a bow, a sling or a
crossbow strikes from where its holder stands: a move at the enemy ends
beside it, where the weapon is good for one last shot. A crossbow being
loaded ran the same way, though the engine loads the weapon in hand at the
start of each turn whatever its holder does.

So MOVE scores nothing for such a figure, shot loaded or not, unless
closing sets something up: a shot where the one from here forecasts
nothing, or a change to a hand weapon it carries whose swing forecasts more
than the shots it keeps up. A MOVE scored at nothing then comes after the
rest of the menu that scores the same, where the first option on the menu,
which MOVE is, won every tie; and it does so in each of the three places
the AI chooses, the menu and the two where a cast it chose is taken back.
The tests hold MOVE to each of those, leave it on the menu, and play the
archer's fight on seeded dice.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import actions, combat_math, engine, movement, policy, weapons
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    ContestState,
    WeaponState,
)

from .test_battle_rules_pass import DAGGER, SMALL_BOW
from .test_channel import channel_caster, channel_magic_rules
from .test_counterspell import counter_state, decide
from .test_engine import SeededStubRoller
from .test_forecast_penalties import option
from .test_hth_table_and_destinations import LIGHT_CROSSBOW, PLATE
from .test_magic import example_magic_rules
from .test_policy import PROOF
from .test_state import make_combatant
from .test_swing_through_plate import apart, chosen_letter

MOVE = "a"
CHARGE = "b"
DODGE = "c"
MISSILE_ATTACK = "f"
CHANGE_WEAPON = "m"
LEATHER = {"armour_tier": "Light", "stops": 2}
#: The words a MOVE carries when a shot from where the figure stands does
#: its work, and when the weapon is still being loaded.
SHOT_WORDS = (
    "a MISSILE ATTACK shoots Partner from here, and closing sets up no better "
    "blow, so moving gains nothing over it"
)
LOADING_WORDS = "shoots Partner from here once it is loaded, in 2 turns"
#: The archer's boards: weapon, armour, hexes from the swordsman in plate.
MISSILE_WEAPONS = (SMALL_BOW, LIGHT_CROSSBOW)
ARCHER_ARMOURS = ({}, LEATHER)
DISTANCES = (4, 8, 12)
#: A swordsman in Plate Armor as tarmar-studio seats one at STR 12 and DEX
#: 12: DEX less the armour's 5, no Run, and, Overloaded, a Walk of 1 that
#: its Jog falls back to. The tests' own figure in plate runs 12 hexes and
#: is on the archer before it has a turn free.
SEATED_PLATE = {
    **PLATE,
    "dexterity": 7,
    "move_walk": 1,
    "move_jog": 1,
    "move_run": 0,
}
#: The reason the engine's event gives a run's Fatigue.
RUNNING = movement.GAIT_FATIGUE["run"].reason
#: The seeds each board's fight is played on, and the turns it may take.
FIGHT_SEEDS = range(5)
FIGHT_TURN_LIMIT = 150


def archer_boards():
    """Every board of an archer free of a swordsman in plate, with its
    label."""
    for weapon in MISSILE_WEAPONS:
        for armour in ARCHER_ARMOURS:
            for distance in DISTANCES:
                worn = "leather" if armour else "no armour"
                label = f"{weapon.name}, {worn}, {distance} hexes"
                yield label, {"weapon": weapon, **armour}, distance


class TheShotDoesTheMovesWorkTest(TestCase):
    """MOVE scores nothing for a figure whose missile weapon strikes from
    where it stands."""

    def test_an_archer_free_and_in_range_shoots(self):
        for label, archer, distance in archer_boards():
            with self.subTest(board=label):
                state = apart(distance, archer, PLATE)
                move = option(state, MOVE)
                self.assertEqual(move.score, 0.0)
                self.assertIn(SHOT_WORDS, move.rationale)
                self.assertGreater(option(state, MISSILE_ATTACK).score, 0.0)
                self.assertEqual(chosen_letter(state), MISSILE_ATTACK)

    def test_a_crossbow_being_loaded_waits_where_it_stands(self):
        """Two turns from loaded, eight hexes from the swordsman: the move
        scores nothing, and the crossbowman stands and dodges, which costs
        it no Fatigue and takes it nowhere, where it ran seven hexes."""
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        state = apart(8, {"weapon": loading}, PLATE)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertIn(LOADING_WORDS, move.rationale)
        self.assertEqual(chosen_letter(state), DODGE)
        figure = state.by_id(1)
        stood_at, fatigue = figure.position, figure.fatigue
        engine.run_turn(
            state, SeededStubRoller(0), lambda _event: None, policy.choose_option
        )
        self.assertEqual(figure.position, stood_at)
        self.assertEqual(figure.fatigue, fatigue)
        self.assertEqual(figure.weapon.reload_turns_left, 1)

    def test_the_move_stays_on_the_menu_for_a_player(self):
        state = apart(8, {"weapon": SMALL_BOW}, PLATE)
        yielded = option(state, actions.yield_key(MOVE))
        self.assertEqual(yielded.score, option(state, MOVE).score)
        self.assertIn(SHOT_WORDS, yielded.rationale)
        self.assertEqual(yielded.target_id, 2)


class AMoveScoredAtNothingLosesTheTieTest(TestCase):
    """MOVE is first on the menu, and the first of equal scores is chosen:
    a MOVE scored at nothing comes after the rest."""

    def test_the_loading_crossbow_ties_at_nothing_and_does_not_run(self):
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        state = apart(8, {"weapon": loading}, PLATE)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.chosen.letter, DODGE)

    def test_the_ai_choosing_again_after_a_withheld_cast_does_not_run(self):
        """The AI chooses again when the cast it chose is past its Channel,
        by the rule it chose with. A crossbowman waiting on its loading
        whose one spell is withheld is left every option at 0.000, and
        stands; the second choice took the first on the menu, the MOVE."""
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        state = channel_caster({}, spells=["fire_missile"], weapon=loading)
        caster = state.by_id(1)
        unbounded = policy.choose_option(state, caster, magic=example_magic_rules())
        self.assertEqual(unbounded.chosen.spell_key, "fire_missile")
        decision = policy.choose_option(state, caster, magic=channel_magic_rules())
        self.assertEqual(len(decision.withheld), 1)
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.chosen.letter, DODGE)

    def test_the_ai_choosing_again_after_a_countered_cast_does_not_run(self):
        """The same for the third place the AI chooses: its cast stands
        countered, it does not press it again, and of the rest, every one at
        0.000, the crossbowman waiting on its loading takes the DODGE."""
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        state = counter_state()
        caster = state.by_id(1)
        caster.weapon = loading
        caster.spells = ["fire_missile"]
        self.assertEqual(decide(state, 1).chosen.spell_key, "fire_missile")
        caster.contest = ContestState("fire_missile", 2, [2], 1)
        for combatant in state.combatants:
            combatant.reset_for_turn()
        decision = decide(state, 1)
        self.assertTrue(any(candidate.escalate for candidate in decision.candidates))
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.chosen.letter, DODGE)

    def test_a_charge_that_forecasts_nothing_is_still_made(self):
        """The same tie for the price #88 first set: a swordsman whose
        charge reaches an enemy no blow of its gets through. The charge
        jogs and strikes for no Fatigue, where the MOVE it tied with ran
        for one and struck nothing."""
        state = apart(3, {}, PROOF)
        self.assertEqual(option(state, MOVE).score, 0.0)
        self.assertEqual(option(state, CHARGE).score, 0.0)
        self.assertEqual(chosen_letter(state), CHARGE)

    def test_a_move_that_scores_nothing_for_its_own_reason_loses_it_too(self):
        """A crossbow being loaded, already beside an unarmed enemy, which
        engages nobody: every option scores nothing, the MOVE because the
        figure is there already. This test held that tie to the menu's
        order, so the MOVE was chosen and the figure was logged as moving
        and then stood. A MOVE that scores nothing now comes after its
        equals whatever its reason (tarmar-engine #115), and the figure
        dodges where it stands, which is what it did."""
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        state = apart(1, {"weapon": loading}, {"weapon": WeaponState()})
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertIn("already adjacent", decision.candidates[0].rationale)
        self.assertEqual(decision.chosen.letter, DODGE)
        self.assertIsNone(decision.chosen.target_id)


class TheMoveKeepsItsScoreTest(TestCase):
    """Where closing sets something up, MOVE is the flat score it was."""

    def test_a_shot_that_forecasts_nothing_from_here(self):
        """The engine bounds a shot by no range, only by its range penalty,
        so its one "out of range" is a shot that forecasts nothing: the
        archer has nothing to stand for, and closes."""
        state = apart(8, {"weapon": SMALL_BOW}, PROOF)
        self.assertEqual(option(state, MISSILE_ATTACK).score, 0.0)
        self.assertEqual(option(state, MOVE).score, policy.MOVE_BASE_SCORE)
        self.assertEqual(chosen_letter(state), MOVE)

    def test_a_better_hand_weapon_at_the_belt(self):
        """A Broadsword's swing through plate forecasts more than the bow's
        shots: the archer closes, and beside the swordsman changes to it."""
        sword = make_combatant().weapon
        archer = {"weapon": SMALL_BOW, "spare_weapons": [sword]}
        state = apart(8, archer, PLATE)
        self.assertEqual(option(state, MOVE).score, policy.MOVE_BASE_SCORE)
        self.assertEqual(chosen_letter(state), MOVE)
        beside = apart(1, archer, PLATE)
        self.assertEqual(chosen_letter(beside), CHANGE_WEAPON)

    def test_a_hand_weapon_worth_less_than_the_shots_is_no_reason_to_close(self):
        """A dagger scarcely touches plate, less than the bow does: the
        archer with one at its belt shoots."""
        state = apart(4, {"weapon": SMALL_BOW, "spare_weapons": [DAGGER]}, PLATE)
        self.assertEqual(option(state, MOVE).score, 0.0)
        self.assertEqual(chosen_letter(state), MISSILE_ATTACK)

    def test_a_weapon_thrown_by_hand_is_no_missile_weapon(self):
        """A dagger in hand may be thrown, and is priced as the hand weapon
        it is: its MOVE yields to its charge, as any hand weapon's does, and
        beyond the charge's reach keeps its flat score."""
        state = apart(12, {"weapon": DAGGER}, PLATE)
        self.assertFalse(weapons.is_fired_missile(DAGGER))
        self.assertEqual(option(state, MOVE).score, policy.MOVE_BASE_SCORE)


class TheArchersFightTest(TestCase):
    """The archer free of a swordsman in plate, seated as a game seats one,
    the policy on both sides."""

    def play(self, archer: dict, distance: int, seed: int) -> tuple[list[str], int]:
        """One seeded fight: every option the archer chose with its missile
        weapon in hand and the swordsman more than a hex off, and the
        Fatigue it spent running with that weapon in hand."""
        state = apart(distance, archer, SEATED_PLATE)
        figure, swordsman = state.by_id(1), state.by_id(2)
        choices_at_a_distance: list[str] = []
        fatigue_run_armed = 0

        def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
            decision = policy.choose_option(board, actor)
            if (
                actor is figure
                and actor.weapon.is_missile
                and combat_math.figure_distance(actor, swordsman) > 1
            ):
                choices_at_a_distance.append(
                    actions.base_option(decision.chosen.letter)
                )
            return decision

        def sink(event: dict) -> None:
            nonlocal fatigue_run_armed
            payload = event.get("payload") or {}
            if (
                event.get("actor") == figure.name
                and payload.get("reason") == RUNNING
                and figure.weapon.is_missile
            ):
                fatigue_run_armed += payload["cost"]

        roller = SeededStubRoller(seed)
        for _turn in range(FIGHT_TURN_LIMIT):
            if not (figure.active and swordsman.active):
                break
            engine.run_turn(state, roller, sink, choose)
        return choices_at_a_distance, fatigue_run_armed

    def test_with_its_weapon_in_hand_the_archer_never_runs(self):
        """Before the price an unarmoured archer eight hexes off opened with
        MOVE and ran at the swordsman. Over these boards and seeds it now
        spends no Fatigue running with its missile weapon in hand, and with
        the swordsman more than a hex off it never chooses MOVE: a bow
        looses every turn, and a crossbow looses or waits on its loading."""
        for label, archer, distance in archer_boards():
            waits = archer["weapon"].reload_turns > 1
            allowed = {MISSILE_ATTACK, DODGE} if waits else {MISSILE_ATTACK}
            for seed in FIGHT_SEEDS:
                with self.subTest(board=label, seed=seed):
                    choices, fatigue_run_armed = self.play(archer, distance, seed)
                    self.assertEqual(fatigue_run_armed, 0)
                    self.assertEqual(choices[0], MISSILE_ATTACK)
                    self.assertGreaterEqual(len(choices), distance - 1)
                    self.assertLessEqual(set(choices), allowed)
