"""What a figure held in a grapple loses, against weapons and spells alike.

hand-to-hand-and-grappling.md, "Being Grappled": a held figure cannot "gain
any benefit from a shield, or Dodge/Defend". Each test holds the engine's
roll and the menu's forecast of it to the same number, and to the number the
same figure gives when nobody holds it.
"""

from unittest import TestCase

from tarmar_engine import combat_math, engine, hexes
from tarmar_engine.spells import DODGE_DEX_CHECK_PENALTY
from tarmar_engine.state import BattleState

from .test_engine import ScriptedRoller, events_of_type
from .test_forecast_penalties import engine_rolls, option
from .test_magic import wizard_state
from .test_policy import bow
from .test_state import make_combatant

#: Who is who on :func:`target_beside_a_captor`'s board.
ATTACKER, TARGET, CAPTOR = 1, 2, 3


def target_beside_a_captor(*, held: bool, **attacker) -> BattleState:
    """A caster six hexes from a target with an enemy of both behind it,
    who holds the target when ``held``."""
    state = wizard_state(**attacker)
    state.combatants.append(make_combatant(CAPTOR, q=4, r=0, facing=3))
    if held:
        hold(state)
    return state


def hold(state: BattleState) -> None:
    """Put the target in the captor's grapple, on both records."""
    state.by_id(CAPTOR).grappling = TARGET
    state.by_id(TARGET).grappled_by = CAPTOR


class HeldFiguresDodgeTest(TestCase):
    """tarmar-engine #127: a held figure's Dodge is worth nothing against an
    aimed spell, as against a missile."""

    def aim(self, *, held: bool, dodging: bool) -> tuple[int, str]:
        """The aim roll's target the engine sets, and the forecast's
        rationale for the same cast."""
        state = target_beside_a_captor(held=held)
        state.by_id(TARGET).dodging = dodging
        cast = option(state, "h", spell_key="fire_missile")
        self.assertEqual(cast.target_id, TARGET)
        # 1, 1, 1 casts; 6, 6, 6 then misses the aim.
        rolls = engine_rolls(state, cast, [[1, 1, 1], [6, 6, 6]])
        aim = rolls["spell aim"]["target_number"]
        self.assertIn(f"{aim})", cast.rationale)
        return aim, cast.rationale

    def test_a_held_figures_dodge_takes_nothing_off_the_aim(self):
        standing, _rationale = self.aim(held=False, dodging=False)
        held, rationale = self.aim(held=True, dodging=True)
        self.assertEqual(held, standing)
        self.assertNotIn("dodge", rationale)

    def test_a_free_figures_dodge_still_does(self):
        standing, _rationale = self.aim(held=False, dodging=False)
        free, rationale = self.aim(held=False, dodging=True)
        self.assertEqual(free, standing - DODGE_DEX_CHECK_PENALTY)
        self.assertIn("for the target's dodge", rationale)

    def test_the_captors_own_dodge_still_counts(self):
        """Only the figure held loses it: the one holding is not held."""
        state = target_beside_a_captor(held=True)
        captor = state.by_id(CAPTOR)
        captor.dodging = True
        self.assertTrue(combat_math.dodge_counts(captor))

    def test_a_missile_and_a_spell_read_the_same_dodge(self):
        for held, dodge in ((False, hexes.DEFEND_DODGE_TN_BONUS), (True, 0)):
            with self.subTest(held=held):
                state = target_beside_a_captor(held=held, weapon=bow())
                archer, target = state.by_id(ATTACKER), state.by_id(TARGET)
                plain = combat_math.attack_numbers(archer, target, ranged=True)
                target.dodging = True
                dodged = combat_math.attack_numbers(archer, target, ranged=True)
                self.assertEqual(dodged.target_number - plain.target_number, dodge)
                self.assertIs(combat_math.dodge_counts(target), dodge != 0)

    def test_taken_hold_of_after_dodging_in_the_same_turn(self):
        """The way it happens in play: the figure dodges, an enemy takes hold
        of it, and the spell comes after."""
        state = target_beside_a_captor(held=False)
        caster, target, captor = (
            state.by_id(number) for number in (ATTACKER, TARGET, CAPTOR)
        )
        target.movement_modifier = -1  # the slower figure may be closed with
        target.chosen_letter = "c"
        captor.chosen_letter, captor.chosen_target = "o", TARGET
        caster.chosen_letter, caster.chosen_target = "h", TARGET
        caster.chosen_spell = "fire_missile"
        events: list[dict] = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[19], [1, 1, 1], [6, 6, 6]]), events.append
        )
        for figure in (target, captor, caster):
            runner.execute_action(figure)
        self.assertTrue(target.dodging)
        self.assertEqual(target.grappled_by, CAPTOR)
        (aim,) = (
            event["payload"]
            for event in events_of_type(events, "roll")
            if event["payload"]["purpose"] == "spell aim"
        )
        self.assertEqual(aim["target_number"], caster.dexterity)
