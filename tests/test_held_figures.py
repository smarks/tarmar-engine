"""What a figure held in a grapple loses, and what the hold's end leaves.

hand-to-hand-and-grappling.md, "Being Grappled": a held figure cannot "gain
any benefit from a shield, or Dodge/Defend". Each test holds the engine's
roll and the menu's forecast of it to the same number, and to the number the
same figure gives when nobody holds it.
"""

from unittest import TestCase
from unittest.mock import patch

from tarmar_engine import combat_math, engine, hexes, retreat
from tarmar_engine.spells import DODGE_DEX_CHECK_PENALTY
from tarmar_engine.state import (
    FIGURE_ADDITIONS_KEY,
    BattleState,
    CombatantState,
    WeaponState,
)

from .test_engine import ScriptedRoller, duel_state, events_of_type, roll_purposes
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


#: A held figure's armour in these tests: 5 stops, 2 of them a Large Shield's.
ARMOUR_AND_SHIELD, SHIELD = 5, 2
ARMOUR = ARMOUR_AND_SHIELD - SHIELD
#: A weapon that cracks Heavy armour: half the stops, rounded down.
MAUL = WeaponState(
    item_id="maul",
    name="Maul",
    weapon_class="Heavy Striking",
    damage="2d6",
    str_req=12,
)


class HeldFiguresShieldTest(TestCase):
    """tarmar-studio #372, D10: a held figure's shield stops nothing, and its
    armour stops what it did. The engine's damage and the forecast's stops
    are read off the same blow."""

    def board(self, *, held: bool, beside: bool = False, **attacker) -> BattleState:
        state = target_beside_a_captor(held=held, **attacker)
        if beside:
            state.by_id(ATTACKER).position = (2, 0)
        target = state.by_id(TARGET)
        target.stops, target.shield_stops = ARMOUR_AND_SHIELD, SHIELD
        target.armour_tier = "Heavy"
        return state

    def stopped(
        self, state: BattleState, letter: str, faces: list[list[int]], **choice
    ) -> int:
        """What the target's armour stops of the attacker's action, after
        checking the menu forecast the same stops for it."""
        candidate = option(state, letter, **choice)
        self.assertEqual(candidate.target_id, TARGET)
        assert candidate.forecast is not None
        actor = state.by_id(ATTACKER)
        actor.chosen_letter, actor.chosen_target = letter, TARGET
        actor.chosen_spell = candidate.spell_key
        events: list[dict] = []
        engine.TurnRunner(state, ScriptedRoller(faces), events.append).execute_action(
            actor
        )
        (damage,) = events_of_type(events, "damage")
        stopped = damage["payload"]["stopped"]
        self.assertEqual(candidate.forecast.armour_stops, stopped)
        return stopped

    def test_a_sword_stroke_meets_the_armour_alone(self):
        for held, stops in ((False, ARMOUR_AND_SHIELD), (True, ARMOUR)):
            with self.subTest(held=held):
                state = self.board(held=held, beside=True)
                self.assertEqual(self.stopped(state, "j", [[19], [6, 6]]), stops)

    def test_so_does_an_arrow(self):
        for held, stops in ((False, ARMOUR_AND_SHIELD), (True, ARMOUR)):
            with self.subTest(held=held):
                state = self.board(held=held, weapon=bow(), dexterity=20)
                state.by_id(TARGET).position = (0, 0)
                state.by_id(CAPTOR).position = (1, 0)
                self.assertEqual(self.stopped(state, "f", [[19], [6]]), stops)

    def test_so_does_a_spell(self):
        for held, stops in ((False, ARMOUR_AND_SHIELD), (True, ARMOUR)):
            with self.subTest(held=held):
                state = self.board(held=held)
                faces = [[1, 1, 1], [1, 1, 1], [6]]
                stopped = self.stopped(state, "h", faces, spell_key="fire_missile")
                self.assertEqual(stopped, stops)

    def test_so_does_a_strike_in_close(self):
        bare = WeaponState(damage="1d6+3")
        for held, stops in ((False, ARMOUR_AND_SHIELD), (True, ARMOUR)):
            with self.subTest(held=held):
                state = self.board(held=held, beside=True, weapon=bare, strength=30)
                state.by_id(TARGET).movement_modifier = -1
                self.assertEqual(self.stopped(state, "t", [[19], [6]]), stops)

    def test_a_cracking_weapon_halves_the_armour_that_is_left(self):
        for held, stops in (
            (False, ARMOUR_AND_SHIELD // 2),
            (True, ARMOUR // 2),
        ):
            with self.subTest(held=held):
                state = self.board(held=held, beside=True, weapon=MAUL)
                self.assertEqual(self.stopped(state, "j", [[19], [6, 6]]), stops)

    def test_a_squeeze_meets_the_armour_alone(self):
        state = self.board(held=True)
        captor = state.by_id(CAPTOR)
        captor.strength = 30  # 1d6+3 bare-handed, past any of the stops
        events: list[dict] = []
        engine.TurnRunner(
            state, ScriptedRoller([[19], [6]]), events.append
        ).grapple_squeeze(captor)
        (damage,) = events_of_type(events, "damage")
        self.assertEqual(damage["payload"]["stopped"], ARMOUR)

    def test_the_captor_keeps_its_own_shield(self):
        state = self.board(held=True)
        captor, held = state.by_id(CAPTOR), state.by_id(TARGET)
        captor.stops, captor.shield_stops = ARMOUR_AND_SHIELD, SHIELD
        held.strength = 30
        events: list[dict] = []
        engine.TurnRunner(
            state, ScriptedRoller([[19], [6]]), events.append
        ).grapple_strike_back(held)
        (damage,) = events_of_type(events, "damage")
        self.assertEqual(damage["payload"]["target"], CAPTOR)
        self.assertEqual(damage["payload"]["stopped"], ARMOUR_AND_SHIELD)

    def test_the_expected_damage_of_a_swing_reads_the_same_stops(self):
        state = self.board(held=False, beside=True)
        attacker, target = state.by_id(ATTACKER), state.by_id(TARGET)
        target.stops = ARMOUR
        target.shield_stops = 0
        unshielded = combat_math.expected_attack_damage(attacker, target, 0.5)
        target.stops, target.shield_stops = ARMOUR_AND_SHIELD, SHIELD
        shielded = combat_math.expected_attack_damage(attacker, target, 0.5)
        self.assertLess(shielded, unshielded)
        hold(state)
        self.assertEqual(
            combat_math.expected_attack_damage(attacker, target, 0.5), unshielded
        )

    def test_a_battle_saved_before_the_field_plays_as_it_did(self):
        state = self.board(held=True)
        saved = state.to_dict()
        # Beside the figures, where v0.9.32 passes over it, not on one.
        self.assertEqual(
            saved[FIGURE_ADDITIONS_KEY], {str(TARGET): {"shield_stops": SHIELD}}
        )
        for figure in saved["combatants"]:
            self.assertNotIn("shield_stops", figure)
        self.assertEqual(
            BattleState.from_dict(saved).by_id(TARGET).shield_stops, SHIELD
        )
        del saved[FIGURE_ADDITIONS_KEY]
        old = BattleState.from_dict(saved)
        self.assertEqual(
            combat_math.stops_counted(old.by_id(TARGET)), ARMOUR_AND_SHIELD
        )

    def test_a_share_that_is_no_part_of_the_stops_is_refused(self):
        for share in (-1, ARMOUR_AND_SHIELD + 1):
            with self.subTest(share=share), self.assertRaises(ValueError) as refused:
                make_combatant(stops=ARMOUR_AND_SHIELD, shield_stops=share)
            self.assertIn("shield_stops", str(refused.exception))
        all_shield = make_combatant(stops=SHIELD, shield_stops=SHIELD)
        self.assertEqual(combat_math.stops_counted(all_shield), SHIELD)


class RetreatAfterAHoldTest(TestCase):
    """tarmar-studio #372, D13: no forced retreat by or against a figure whose
    hold ended this turn, whichever way it ended. Fighter 1 holds Fighter 2;
    Fighter 3 stands beside them both."""

    def setUp(self):
        self.state = duel_state()
        self.captor, self.captive = self.state.by_id(1), self.state.by_id(2)
        self.captor.grappling, self.captive.grappled_by = 2, 1
        self.bystander = make_combatant(3, q=1, r=-1, facing=3)
        self.state.combatants.append(self.bystander)
        self.events: list[dict] = []

    def runner(self, *faces: list[int]) -> engine.TurnRunner:
        return engine.TurnRunner(
            self.state, ScriptedRoller(list(faces)), self.events.append
        )

    def struggle_free(self) -> None:
        """With nowhere to step to, so the two are still side by side."""
        with patch.object(engine.TurnRunner, "_step_destination", return_value=None):
            self.runner([1, 1, 1, 1]).grapple_struggle_free(self.captive)

    def release(self) -> None:
        self.captor.chosen_letter = "release"
        self.runner().execute_action(self.captor)

    def fell(self, figure: CombatantState) -> None:
        figure.fatigue = 0
        self.runner().check_unconsciousness(figure, [])

    def owe_a_push(self, pusher: CombatantState, victim: CombatantState) -> None:
        pusher.dealt_physical_hit_this_turn = True
        pusher.took_physical_hit_this_turn = False
        pusher.chosen_target = victim.combatant_id

    def retreats(self) -> list[str]:
        """The forced-retreat phase's lines, the phase heading aside."""
        self.events.clear()
        self.runner().phase_forced_retreat()
        return [e["message"] for e in self.events if e["event_type"] != "phase"]

    def assert_barred(
        self, pusher: CombatantState, victim: CombatantState, *who: CombatantState
    ) -> None:
        """The push owed is not made, the log says why, and the same push is
        made once the turn has turned."""
        start = victim.position
        self.owe_a_push(pusher, victim)
        (line,) = self.retreats()
        was = "both of them were" if len(who) == 2 else f"{who[0].name} was"
        self.assertEqual(
            line,
            f"{pusher.name} cannot force {victim.name} back a hex: "
            f"{was} in a grapple that ended this turn",
        )
        (barred,) = events_of_type(self.events, "info")
        self.assertEqual(
            barred["payload"],
            {
                "retreat_barred_by_a_hold": [figure.combatant_id for figure in who],
                "victim": victim.combatant_id,
            },
        )
        self.assertEqual(victim.position, start)
        for figure in self.state.combatants:
            figure.reset_for_turn()
        self.owe_a_push(pusher, victim)
        (line,) = self.retreats()
        self.assertIn(f"{pusher.name} forces {victim.name} back a hex", line)

    def test_after_struggling_free_neither_pushes_the_other(self):
        for pusher, victim in ((1, 2), (2, 1)):
            with self.subTest(pusher=pusher):
                self.setUp()
                self.struggle_free()
                first, second = self.state.by_id(pusher), self.state.by_id(victim)
                self.assert_barred(first, second, first, second)

    def test_after_a_release(self):
        self.release()
        self.assert_barred(self.captive, self.captor, self.captive, self.captor)

    def test_after_the_captor_is_felled(self):
        """The captor down beside them is no more to be pushed than they are
        to push."""
        self.fell(self.captor)
        self.assert_barred(self.captive, self.captor, self.captive, self.captor)

    def test_after_the_captive_is_felled(self):
        self.fell(self.captive)
        self.assert_barred(self.captor, self.captive, self.captor, self.captive)

    def test_someone_elses_push_against_either_waits_too(self):
        for victim in (1, 2):
            with self.subTest(victim=victim):
                self.setUp()
                self.bystander.position = (0, 1)  # beside both
                self.release()
                fresh = self.state.by_id(victim)
                self.assert_barred(self.bystander, fresh, fresh)

    def test_either_pushing_someone_else_waits_too(self):
        for pusher in (1, 2):
            with self.subTest(pusher=pusher):
                self.setUp()
                self.bystander.position = (0, 1)
                self.release()
                fresh = self.state.by_id(pusher)
                self.assert_barred(fresh, self.bystander, fresh)

    def test_a_victim_with_no_way_back_rolls_no_save(self):
        self.release()
        self.owe_a_push(self.captor, self.captive)
        with patch.object(
            retreat.TarmarForcedRetreat, "retreat_hexes", return_value=[]
        ):
            self.retreats()
        self.assertEqual(roll_purposes(self.events), [])
        self.assertFalse(self.captive.prone)

    def test_the_log_is_silent_where_no_retreat_was_owed(self):
        def no_hit() -> None:
            self.captor.dealt_physical_hit_this_turn = False

        def hit_back() -> None:
            self.captor.took_physical_hit_this_turn = True

        def out_of_reach() -> None:
            self.captive.position = (3, 0)

        def held_again() -> None:
            self.captor.grappling, self.captive.grappled_by = 2, 1

        for spoil in (no_hit, hit_back, out_of_reach, held_again):
            with self.subTest(spoil=spoil.__name__):
                self.setUp()
                self.release()
                self.owe_a_push(self.captor, self.captive)
                spoil()
                self.assertEqual(self.retreats(), [])

    def test_a_push_between_two_others_goes_ahead(self):
        self.release()
        other = make_combatant(4, q=2, r=-1, facing=3)
        self.state.combatants.append(other)
        self.owe_a_push(self.bystander, other)
        (line,) = self.retreats()
        self.assertIn("forces Fighter 4 back a hex", line)

    def test_a_turn_saved_part_way_through_remembers_the_hold(self):
        self.assertNotIn(FIGURE_ADDITIONS_KEY, self.state.to_dict())
        self.release()
        saved = self.state.to_dict()
        for figure in saved["combatants"]:
            self.assertNotIn("hold_ended_this_turn", figure)
        loaded = BattleState.from_dict(saved)
        self.assertEqual(
            [figure.hold_ended_this_turn for figure in loaded.combatants],
            [True, True, False],
        )

    def test_rules_with_no_such_wait_push_as_before(self):
        self.captor.hold_ended_this_turn = True
        self.assertEqual(
            retreat.ForcedRetreatRules().fresh_from_a_hold(self.captor, self.captive),
            [],
        )
