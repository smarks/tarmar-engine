"""A healing spell wakes an unconscious figure (tarmar-studio #372).

Spencer, 2026-12-15, asked whether Heal should wake an unconscious friend:
"Yes, wakes them". These tests hold it to what keeps the figure down, to the
turn it wakes in, and to what its fall had ended.
"""

from unittest import TestCase

from tarmar_engine import policy
from tarmar_engine.dice import sum_ways
from tarmar_engine.engagement import TarmarEngagement
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    ContestState,
    FriendSpell,
    RunawayState,
    WeaponState,
)

from .test_cast_pieces import runner_on
from .test_counterspell import COUNTER_PROFILE, choose_counter
from .test_engine import events_of_type, rolls_of
from .test_friend_spells import (
    CASTER,
    ENEMY,
    FOUR,
    FRIEND,
    PLAIN,
    STRONG,
    cast,
    choose,
    offered,
    party,
)
from .test_magic import MAGIC_PROFILE, status_payloads
from .test_runaway import RUNAWAY_PROFILE, anchor, feed


def downed(**friend_fields) -> BattleState:
    """The party with the friend unconscious, 2 Fatigue short of 0."""
    state = party()
    friend = state.by_id(FRIEND)
    fields = {"conscious": False, "prone": True, "fatigue": -2} | friend_fields
    for name, value in fields.items():
        setattr(friend, name, value)
    return state


def heal(state: BattleState, faces, profile=MAGIC_PROFILE) -> CombatantState:
    """Cast Heal on the friend; the friend after it."""
    cast(state, FRIEND, faces, profile=profile)
    return state.by_id(FRIEND)


class WhatWakesTest(TestCase):
    """House reading ``healing_wakes_when_nothing_else_keeps_it_down``."""

    def test_it_wakes_where_it_fell(self):
        state = downed(facing=4)
        events = cast(state, FRIEND, [PLAIN, FOUR])
        friend = state.by_id(FRIEND)
        self.assertTrue(friend.active)
        self.assertTrue(friend.prone)
        self.assertEqual((friend.position, friend.facing), ((0, 1), 4))
        healed, woke = events[-2:]
        self.assertEqual(
            healed["message"], "Fighter 1 heals 4 fatigue for Fighter 3 (2/40)"
        )
        self.assertEqual(
            (woke["event_type"], woke["actor"], woke["message"], woke["payload"]),
            (
                "status",
                "Fighter 3",
                "Fighter 3 wakes, lying where they fell, and can act from "
                "the next turn",
                {"woken": True, "healer": CASTER},
            ),
        )

    def test_its_fatigue_must_pass_nothing(self):
        for roll, wakes in (([2], False), ([3], True)):
            with self.subTest(roll=roll):
                friend = heal(downed(), [PLAIN, roll])
                self.assertEqual(friend.fatigue, roll[0] - 2)
                self.assertEqual(friend.conscious, wakes)

    def test_one_who_is_up_is_not_woken(self):
        events = cast(party(), FRIEND, [PLAIN, FOUR])
        self.assertEqual(status_payloads(events, "woken"), [])

    def test_body_keeps_it_down_until_a_strong_roll_gives_it_some(self):
        for body, faces, wakes in (
            (0, PLAIN, False),
            (0, STRONG, True),
            (-1, STRONG, False),
        ):
            with self.subTest(body=body, faces=faces):
                friend = heal(downed(body=body), [faces, FOUR])
                self.assertGreater(friend.fatigue, 0)
                self.assertEqual(friend.conscious, wakes)

    def test_the_second_heal_wakes_one_the_first_left_down_for_its_body(self):
        state = downed(body=0)
        self.assertFalse(heal(state, [PLAIN, FOUR]).conscious)
        self.assertTrue(heal(state, [STRONG, FOUR]).conscious)

    def test_one_a_game_master_put_down_is_not_woken(self):
        friend = heal(downed(fatigue=20), [PLAIN, FOUR])
        self.assertEqual((friend.fatigue, friend.conscious), (24, False))

    def test_the_dead_are_not(self):
        state = downed(alive=False)
        self.assertNotIn(FRIEND, offered(state))
        self.assertEqual(status_payloads(cast(state, FRIEND, []), "woken"), [])
        self.assertFalse(state.by_id(FRIEND).active)


class WhyItStaysDownTest(TestCase):
    """A heal that leaves a figure unconscious says why in the log."""

    def why(self, state: BattleState, faces) -> tuple[str, list[str]]:
        """The friend's "stays unconscious" line after a Heal on it, the one
        event after the healing, and the causes the event carries."""
        healed, line = cast(state, FRIEND, faces)[-2:]
        self.assertIn("healed", healed["payload"])
        self.assertEqual((line["event_type"], line["actor"]), ("status", "Fighter 3"))
        self.assertEqual(line["payload"].pop("healer"), CASTER)
        (causes,) = line["payload"].values()
        self.assertEqual(list(line["payload"]), ["kept_down_by"])
        self.assertFalse(state.by_id(FRIEND).conscious)
        return line["message"], causes

    def test_each_cause_in_words(self):
        fatigue, body = (
            f"their {pool} is still 0 or below" for pool in ("Fatigue", "Body")
        )
        mana = "a Runaway has emptied their mana"
        emptied = {"emptied_by_runaway": True, "mana": 0}
        for fields, causes, words in (
            ({"fatigue": -4}, ["fatigue"], fatigue),
            ({"body": 0}, ["body"], body),
            ({"fatigue": 20} | emptied, ["mana"], mana),
            (
                {"fatigue": -9, "body": -3} | emptied,
                ["fatigue", "body", "mana"],
                f"{fatigue} and {body} and {mana}",
            ),
            (
                {"fatigue": 20, "mana": 0},
                ["game_master"],
                "their Fatigue and Body are above 0, so waking them is up to the Game "
                "Master",
            ),
        ):
            with self.subTest(fields=fields):
                self.assertEqual(
                    self.why(downed(**fields), [PLAIN, FOUR]),
                    (f"Fighter 3 stays unconscious: {words}", causes),
                )

    def test_a_strong_heal_that_leaves_body_at_nothing_says_so(self):
        self.assertEqual(self.why(downed(body=-1), [STRONG, FOUR])[1], ["body"])

    def test_one_who_wakes_or_was_up_has_no_such_line(self):
        for state in (downed(), party()):
            events = cast(state, FRIEND, [PLAIN, FOUR])
            self.assertEqual(status_payloads(events, "kept_down_by"), [])


class EmptiedByARunawayTest(TestCase):
    """A Runaway that took the last of a figure's mana keeps it down."""

    def emptied(self, **friend_fields) -> BattleState:
        """The friend's Runaway has fed, and felled it."""
        state = party()
        friend = state.by_id(FRIEND)
        for name, value in ({"mana": 1, "max_mana": 10} | friend_fields).items():
            setattr(friend, name, value)
        friend.runaway = RunawayState("shield", 1)
        feed(state)
        self.assertFalse(friend.conscious)
        self.assertEqual(friend.mana, 0)
        return state

    def test_whatever_its_fatigue(self):
        for fatigue in (20, 1):
            with self.subTest(fatigue=fatigue):
                friend = heal(self.emptied(fatigue=fatigue), [PLAIN, FOUR])
                self.assertGreater(friend.fatigue, 0)
                self.assertFalse(friend.conscious)

    def test_still_when_the_runaway_is_anchored(self):
        state = self.emptied()
        state.by_id(CASTER).mana = 10
        anchor(state, CASTER, [[1, 1]], RUNAWAY_PROFILE, FRIEND)
        self.assertIsNone(state.by_id(FRIEND).runaway)
        state.by_id(FRIEND).fatigue = -2
        self.assertFalse(heal(state, [PLAIN, FOUR]).conscious)

    def test_until_it_has_mana_again(self):
        state = self.emptied()
        state.by_id(FRIEND).mana = 1  # a Game Master's gift
        friend = heal(state, [PLAIN, FOUR])
        self.assertTrue(friend.conscious)
        self.assertFalse(friend.emptied_by_runaway)

    def test_until_it_starts_a_turn_on_its_feet(self):
        """A Game Master stands it up by setting ``conscious`` alone. Put down
        again later with its mana spent on casts, it is the Game Master's to
        wake, and the old Runaway is not the reason given."""
        state = self.emptied()
        friend = state.by_id(FRIEND)
        friend.reset_for_turn()
        self.assertTrue(friend.emptied_by_runaway)
        friend.conscious, friend.runaway = True, None
        friend.reset_for_turn()
        self.assertFalse(friend.emptied_by_runaway)
        friend.conscious = False
        events = cast(state, FRIEND, [PLAIN, FOUR])
        self.assertFalse(friend.conscious)
        self.assertEqual(
            [p["kept_down_by"] for p in status_payloads(events, "kept_down_by")],
            [["game_master"]],
        )

    def test_one_a_game_master_has_put_back_on_its_feet_is_not_woken_again(self):
        state = self.emptied()
        friend = state.by_id(FRIEND)
        friend.conscious, friend.prone, friend.mana = True, False, 5
        events = cast(state, FRIEND, [PLAIN, FOUR])
        self.assertEqual(status_payloads(events, "woken"), [])
        self.assertFalse(friend.prone)

    def test_one_already_down_whose_mana_it_empties(self):
        state = self.emptied(conscious=False, fatigue=-1)
        self.assertFalse(heal(state, [PLAIN, [6]]).conscious)

    def test_one_felled_by_a_blow_with_no_mana_left_wakes(self):
        """Mana a caster spent keeps nobody down, and neither does what a
        Runaway did before an earlier fall."""
        state = self.emptied()
        friend = state.by_id(FRIEND)
        friend.runaway = None
        friend.conscious = True  # a Game Master's word
        friend.fatigue = -2
        runner_on(state)[0].check_unconsciousness(friend, [])
        self.assertEqual(friend.mana, 0)
        self.assertTrue(heal(state, [PLAIN, FOUR]).conscious)


class TheTurnItWakesTest(TestCase):
    """House reading ``woken_figure_acts_next_turn``."""

    def actions_phase(self, state: BattleState, faces) -> list[dict]:
        turn_runner, events = runner_on(state, faces, MAGIC_PROFILE)
        turn_runner.phase_actions()
        return events

    def test_it_takes_no_action_though_its_place_comes_after(self):
        """Felled in this very phase before its turn came, and healed before
        it too: an enemy strikes, the caster heals, and the friend, last in
        the order, does not defend."""
        state = party()
        enemy, caster, friend = (state.by_id(n) for n in (ENEMY, CASTER, FRIEND))
        enemy.position = (1, 1)
        enemy.dexterity, caster.dexterity, friend.dexterity = 18, 14, 8
        friend.fatigue = 2
        enemy.chosen_letter, enemy.chosen_target = "j", FRIEND
        choose(state, FRIEND)
        friend.chosen_letter = "k"
        state.by_id(4).chosen_letter = "a"
        events = self.actions_phase(state, [[19], [2, 1], PLAIN, [6]])
        self.assertEqual(
            [event["message"] for event in events if event["event_type"] == "status"][
                -2:
            ],
            [
                f"Fighter 1 heals 6 fatigue for Fighter 3 ({friend.fatigue}/40)",
                "Fighter 3 wakes, lying where they fell, and can act from "
                "the next turn",
            ],
        )
        self.assertTrue(friend.active)
        self.assertFalse(friend.may_act)
        self.assertFalse(friend.defending)

    def test_it_is_in_the_next_turns_order_and_may_stand(self):
        state = downed()
        heal(state, [PLAIN, FOUR])
        for figure in state.combatants:
            figure.reset_for_turn()
        friend = state.by_id(FRIEND)
        self.assertTrue(friend.may_act)
        turn_runner, _events = runner_on(state, [[3], [3], [3], [3]])
        self.assertIn(friend, turn_runner.phase_initiative())
        self.assertEqual(policy.choose_option(state, friend).chosen.letter, "g")

    def test_a_counter_it_chose_or_declared_meets_no_cast(self):
        for declared in (False, True):
            with self.subTest(declared=declared):
                state = downed(spells=["shield"], mana=10, max_mana=10, intelligence=12)
                state.by_id(ENEMY).spells = ["blur"]
                state.by_id(ENEMY).mana = 10
                state.by_id(ENEMY).intelligence = 14
                choose_counter(state, 2, defender_id=FRIEND, caster_id=ENEMY)
                turn_runner, events = runner_on(
                    state, [PLAIN, FOUR, PLAIN], COUNTER_PROFILE
                )
                if declared:
                    turn_runner.declare_counter(state.by_id(FRIEND))
                turn_runner.cast_spell(choose(state, FRIEND))
                self.assertTrue(state.by_id(FRIEND).active)
                enemy = state.by_id(ENEMY)
                enemy.chosen_letter, enemy.chosen_spell = "h", "blur"
                turn_runner.cast_spell(enemy)
                self.assertEqual(enemy.active_spells, ["blur"])
                self.assertEqual(rolls_of(events, "counter"), [])
                # One it had only chosen is not declared, nor paid for.
                self.assertEqual(state.by_id(FRIEND).mana, 8 if declared else 10)

    def test_it_forces_no_retreat(self):
        for woken in (False, True):
            with self.subTest(woken=woken):
                state = party()
                friend, enemy = state.by_id(FRIEND), state.by_id(ENEMY)
                enemy.position = (1, 1)
                friend.dealt_physical_hit_this_turn = True
                friend.chosen_target = ENEMY
                if woken:
                    friend.conscious, friend.fatigue = False, -2
                    heal(state, [PLAIN, FOUR])
                runner_on(state)[0].phase_forced_retreat()
                self.assertEqual(enemy.position == (1, 1), woken)

    def test_a_turn_saved_part_way_through_remembers_it(self):
        state = downed()
        heal(state, [PLAIN, FOUR])
        loaded = BattleState.from_dict(state.to_dict()).by_id(FRIEND)
        self.assertTrue(loaded.active)
        self.assertFalse(loaded.may_act)

    def test_struck_again_it_falls_again_for_the_new_blow(self):
        state = downed(fatal_chain=[1, 2])
        heal(state, [PLAIN, FOUR])
        friend = state.by_id(FRIEND)
        self.assertEqual(friend.fatal_chain, [])
        turn_runner, events = runner_on(state, [[6, 6, 6]])
        friend.fatigue = -28
        turn_runner.check_unconsciousness(friend, [7, 8])
        self.assertFalse(friend.active)
        self.assertEqual(friend.fatal_chain, [7, 8])
        turn_runner.survival_saves()
        (death,) = events_of_type(events, "death")
        self.assertEqual(death["payload"]["fatal_chain"][:2], [7, 8])

    def test_and_may_be_woken_again(self):
        state = downed()
        heal(state, [PLAIN, FOUR])
        friend = state.by_id(FRIEND)
        friend.fatigue = 0
        runner_on(state)[0].check_unconsciousness(friend, [])
        self.assertFalse(friend.active)
        self.assertTrue(heal(state, [PLAIN, FOUR]).active)

    def test_a_save_is_due_only_from_one_still_deep_below_nothing(self):
        for fatigue, saves in ((-24, 1), (-23, 0), (-2, 0)):
            with self.subTest(fatigue=fatigue):
                state = downed(fatigue=fatigue)
                heal(state, [PLAIN, FOUR])
                turn_runner, events = runner_on(state, [[1, 1, 1]] * saves)
                turn_runner.survival_saves()
                self.assertEqual(len(rolls_of(events, "survival")), saves)


class WhatItsFallEndedTest(TestCase):
    def felled(self, figure: CombatantState, state: BattleState) -> None:
        figure.fatigue = -2
        runner_on(state)[0].check_unconsciousness(figure, [])
        self.assertFalse(figure.active)

    def test_neither_a_hold_nor_being_held_comes_back(self):
        for captor, captive in ((FRIEND, ENEMY), (ENEMY, FRIEND)):
            with self.subTest(captor=captor):
                state = party()
                state.by_id(ENEMY).position = (1, 1)
                state.by_id(captor).grappling = captive
                state.by_id(captive).grappled_by = captor
                friend = state.by_id(FRIEND)
                self.felled(friend, state)
                heal(state, [PLAIN, FOUR])
                self.assertTrue(friend.active)
                for figure in (friend, state.by_id(ENEMY)):
                    self.assertIsNone(figure.grappling)
                    self.assertIsNone(figure.grappled_by)

    def test_nor_hand_to_hand_though_the_other_has_walked_off(self):
        """The fall leaves both records to the next turn's start. Had they
        lasted past the waking, they would name two figures apart."""
        for enemy_at in ((1, 1), (4, 1)):
            with self.subTest(enemy_at=enemy_at):
                state = party()
                friend, enemy = state.by_id(FRIEND), state.by_id(ENEMY)
                friend.hth_with, enemy.hth_with = [ENEMY], [FRIEND]
                enemy.position = (1, 1)
                self.felled(friend, state)
                enemy.position = enemy_at
                heal(state, [PLAIN, FOUR])
                self.assertTrue(friend.active)
                self.assertEqual((friend.hth_with, enemy.hth_with), ([], []))
                self.assertEqual(state.hand_to_hand_record_faults(), [])

    def contested(self) -> BattleState:
        """The friend's Fire Missile at the enemy stands countered."""
        state = party()
        friend = state.by_id(FRIEND)
        friend.spells, friend.mana, friend.max_mana = ["fire_missile"], 10, 10
        friend.weapon = WeaponState()
        friend.contest = ContestState("fire_missile", ENEMY, [ENEMY], 2)
        return state

    def test_nor_the_contest_over_a_countered_spell(self):
        state = self.contested()
        friend = state.by_id(FRIEND)
        friend.fatigue = -2
        turn_runner, events = runner_on(state, profile=COUNTER_PROFILE)
        turn_runner.check_unconsciousness(friend, [])
        self.assertIsNone(friend.contest)
        (ended,) = (e for e in events if "contest_ended" in e["payload"])
        self.assertEqual(
            ended["message"],
            "Fighter 3 has fallen unconscious: the contest over Fire Missile ends "
            "after 2 counter(s)",
        )
        self.assertEqual(ended["payload"]["reason"], "unconscious")
        heal(state, [PLAIN, FOUR])
        friend.woke_this_turn = friend.prone = False
        chosen = policy.choose_option(state, friend, COUNTER_PROFILE.magic).chosen
        self.assertEqual((chosen.spell_key, chosen.escalate), ("fire_missile", False))

    def test_nor_one_left_on_a_figure_the_engine_did_not_fell(self):
        """A Game Master's word, or a battle saved by v0.9.32."""
        state = self.contested()
        friend = state.by_id(FRIEND)
        friend.conscious, friend.fatigue = False, -2
        events = cast(state, FRIEND, [PLAIN, FOUR])
        self.assertIsNone(friend.contest)
        self.assertEqual(
            [p["reason"] for p in status_payloads(events, "contest_ended")],
            ["unconscious"],
        )

    def test_nor_its_dodge_nor_its_defend(self):
        state = party()
        friend = state.by_id(FRIEND)
        friend.dodging = friend.defending = True
        self.felled(friend, state)
        heal(state, [PLAIN, FOUR])
        self.assertFalse(friend.dodging or friend.defending)

    def test_nor_the_shield_it_kept_up_on_another(self):
        state = party()
        friend, caster = state.by_id(FRIEND), state.by_id(CASTER)
        friend.mana = 10
        caster.friend_spells = [FriendSpell("shield", FRIEND)]
        self.felled(friend, state)
        heal(state, [PLAIN, FOUR])
        self.assertEqual(caster.friend_spells, [])

    def test_its_own_spell_ends_at_phase_two_unless_it_has_woken(self):
        """casting-spells.md: "An unconscious caster cannot renew, so their
        spells end in the next Phase 2." """
        for woken in (False, True):
            with self.subTest(woken=woken):
                state = party()
                friend = state.by_id(FRIEND)
                friend.mana, friend.active_spells = 10, ["shield"]
                self.felled(friend, state)
                if woken:
                    heal(state, [PLAIN, FOUR])
                runner_on(state)[0].phase_renew_spells()
                self.assertEqual(friend.active_spells, ["shield"] if woken else [])

    def test_beside_an_enemy_it_engages_no_one_until_it_stands(self):
        state = downed(facing=0)
        friend, enemy = state.by_id(FRIEND), state.by_id(ENEMY)
        enemy.position, enemy.facing = (1, 1), 3
        heal(state, [PLAIN, FOUR])
        self.assertIn(friend, state.enemies_of(enemy))
        engagement = TarmarEngagement()
        self.assertFalse(engagement.is_engaged(state, enemy))
        self.assertTrue(engagement.is_engaged(state, friend))
        friend.prone = False
        self.assertTrue(engagement.is_engaged(state, enemy))

    def test_it_counts_at_once_for_who_is_still_in_the_fight(self):
        """The caster falls after waking the friend, who is then the last of
        their side that is up."""
        state = downed()
        state.combatants = [f for f in state.combatants if f.combatant_id != 4]
        heal(state, [PLAIN, FOUR])
        self.felled(state.by_id(CASTER), state)
        self.assertEqual(
            {figure.team for figure in state.active_combatants()}, {"red", "blue"}
        )


class WakingPriceTest(TestCase):
    """House reading ``ai_weighs_a_friend_as_itself``."""

    def test_it_is_worth_more_than_the_same_heal_on_one_who_is_up(self):
        conscious = offered(party())[FRIEND].score
        for fatigue in (0, -2, -5):
            with self.subTest(fatigue=fatigue):
                waking = offered(downed(fatigue=fatigue))[FRIEND].score
                self.assertGreater(waking, conscious)
        self.assertEqual(offered(downed(fatigue=-6))[FRIEND].score, conscious)

    def test_the_chance_is_the_engines(self):
        """Every face of the die, played."""
        for fatigue, body in ((0, 20), (-2, 20), (-5, 20), (-9, 20)):
            with self.subTest(fatigue=fatigue):
                woken = sum(
                    ways
                    for face, ways in sum_ways(1, 6).items()
                    if heal(
                        downed(fatigue=fatigue, body=body), [PLAIN, [face]]
                    ).conscious
                )
                rationale = offered(downed(fatigue=fatigue, body=body))[
                    FRIEND
                ].rationale
                self.assertIn(f"P(wakes) {woken / 6:.3f} x 3.000", rationale)

    def test_the_printed_numbers_make_the_printed_score(self):
        candidate = offered(downed())[FRIEND]
        cast_chance = round(policy.three_d6_at_most(12), 3)
        self.assertAlmostEqual(
            candidate.score,
            round(cast_chance * (round(3.5 * 0.45, 3) + round(0.667 * 3, 3)), 3),
        )
        self.assertTrue(
            candidate.rationale.endswith(
                "x 0.450 per point, plus P(wakes) 0.667 x 3.000 = "
                f"{candidate.score:.3f}"
            ),
            candidate.rationale,
        )

    def test_one_whom_something_else_keeps_down_is_left_to_a_player(self):
        for fields in (
            {"body": 0},
            {"fatigue": 20},
            {"emptied_by_runaway": True, "mana": 0},
        ):
            with self.subTest(fields=fields):
                candidate = offered(downed(**fields))[FRIEND]
                self.assertEqual(candidate.score, 0.0)
                self.assertIn("more than lost Fatigue", candidate.rationale)

    def test_the_computer_wakes_the_one_who_is_down(self):
        state = downed()
        state.arena_radius = 20
        state.by_id(ENEMY).position = (18, 0)
        caster = state.by_id(CASTER)
        caster.wisdom, caster.fatigue = 18, 20
        chosen = policy.choose_option(state, caster).chosen
        self.assertEqual((chosen.spell_key, chosen.target_id), ("heal", FRIEND))
