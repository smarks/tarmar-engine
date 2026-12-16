"""Heal and Shield on the caster or a friend beside them (tarmar-studio #372).

Spencer, 2026-12-15: Heal works on the caster or a friend beside the caster,
1d6 Fatigue as it always restored, and 1 Body too on a strong casting roll.
Shield works on the same figures, adds 1 to the Target Number as it did, and
takes 1 off the DEX a spell is aimed at that figure on.
The magic rules here are the tests' invented ones (``test_magic``): a natural 6
is a strong roll with +5 to its effect, 7 one with +2, and 8 a tier that gives
no bonus.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import combat_math, engine, hexes, policy
from tarmar_engine.profile import TARMAR, TarmarProfile
from tarmar_engine.retreat import TarmarForcedRetreat
from tarmar_engine.spells import SPELLS, get_spell
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    ContestState,
    FriendSpell,
    RunawayState,
)

from .test_cast_pieces import runner_on
from .test_counterspell import (
    CASTER_LOW,
    COUNTER_PROFILE,
    DEFENDER_HIGH,
    choose_counter,
)
from .test_craft import choose_craft, craft
from .test_craft_completion import complete, healing
from .test_engine import events_of_type, roll_purposes, rolls_of
from .test_magic import MAGIC_PROFILE, status_payloads
from .test_runaway import (
    FAILING_RUNAWAY_PROFILE,
    RUNAWAY_PROFILE,
    RUNAWAY_TOTAL_FACES,
    SURGE_PROFILE,
    anchor,
    anchor_payload,
)
from .test_state import make_combatant
from .test_true_magic import KNOT_SKILL

#: A casting roll that succeeds and is no tier's.
PLAIN = [3, 3, 3]
#: One whose tier gives an effect bonus of 5.
STRONG = [2, 2, 2]
#: One whose tier gives no bonus.
TIDY = [3, 3, 2]
FOUR = [4]

CASTER, ENEMY, FRIEND, FAR_FRIEND = 1, 2, 3, 4


def party(*others: CombatantState, **caster_fields) -> BattleState:
    """A caster (WIS 12, 10 mana, Heal and Fire Missile) at the centre, a
    friend beside it, another three hexes off, and an enemy to the east."""
    fields = {
        "q": 0,
        "r": 0,
        "team": "red",
        "intelligence": 12,
        "wisdom": 12,
        "spells": ["heal", "fire_missile"],
        "mana": 10,
        "max_mana": 10,
    }
    fields.update(caster_fields)
    return BattleState(
        arena_radius=8,
        combatants=[
            make_combatant(CASTER, **fields),
            make_combatant(ENEMY, q=5, r=0, facing=3, team="blue"),
            make_combatant(FRIEND, q=0, r=1, team="red", fatigue=20, body=20),
            make_combatant(FAR_FRIEND, q=0, r=-3, team="red", fatigue=20),
            *others,
        ],
    )


def choose(
    state: BattleState, target: int | None, spell: str = "heal", letter: str = "h"
) -> CombatantState:
    """Mark the caster's choice: the spell on the figure named."""
    caster = state.by_id(CASTER)
    caster.chosen_letter = letter
    caster.chosen_spell = spell
    caster.chosen_target = target
    return caster


def cast(
    state: BattleState,
    target: int | None,
    faces,
    *,
    spell: str = "heal",
    profile=MAGIC_PROFILE,
) -> list[dict]:
    """Cast the spell on the figure named, on scripted dice; the events."""
    turn_runner, events = runner_on(state, faces, profile)
    turn_runner.cast_spell(choose(state, target, spell))
    return events


def offered(state: BattleState, spell: str = "heal", **keywords) -> dict:
    """The caster's plain casts of the spell, by the figure each names."""
    decision = policy.choose_option(
        state, state.by_id(CASTER), keywords.pop("magic", None), **keywords
    )
    casts = [
        candidate
        for candidate in decision.candidates
        if candidate.spell_key == spell
        and not candidate.push_mana
        and not candidate.borrow
    ]
    by_target = {candidate.target_id: candidate for candidate in casts}
    assert len(by_target) == len(casts), casts
    return by_target


class HealMenuTest(TestCase):
    """The menu lists one cast for each figure Heal may be put on."""

    def test_the_caster_and_each_friend_beside_them(self):
        for every_target in (False, True):
            with self.subTest(every_target=every_target):
                casts = offered(party(), every_target=every_target)
                self.assertEqual(list(casts), [CASTER, FRIEND])

    def test_a_caster_alone_is_named_by_their_own_id(self):
        state = party()
        state.combatants = state.combatants[:2]
        self.assertEqual(list(offered(state)), [CASTER])

    def test_who_is_a_friend(self):
        beside = {"q": -1, "r": 0}
        for figure, offered_to in (
            (make_combatant(5, team="red", conscious=False, **beside), True),
            (make_combatant(5, team="red", alive=False, **beside), False),
            (make_combatant(5, team="blue", **beside), False),
            (make_combatant(5, team="", **beside), False),
        ):
            with self.subTest(team=figure.team, alive=figure.alive):
                self.assertEqual(5 in offered(party(figure)), offered_to)

    def test_a_caster_of_no_team_has_no_friends(self):
        state = party(make_combatant(5, q=-1, r=0), team="")
        self.assertEqual(list(offered(state)), [CASTER])

    def test_beside_is_measured_between_bodies(self):
        large = make_combatant(5, q=-2, r=0, team="red", size_hexes=3)
        state = party(large)
        self.assertEqual(
            5 in offered(state),
            hexes.figure_distance(large.footprint, ((0, 0),)) == 1,
        )
        large.q = -1
        self.assertIn(5, offered(state))

    def test_every_copy_of_the_cast_names_the_same_figures(self):
        state = party()
        magic = COUNTER_PROFILE.magic
        decision = policy.choose_option(state, state.by_id(CASTER), magic)
        pushed = {
            candidate.target_id
            for candidate in decision.candidates
            if candidate.spell_key == "heal" and candidate.push_mana
        }
        self.assertEqual(pushed, {CASTER, FRIEND})

    def test_another_spell_for_the_caster_alone_names_no_one(self):
        state = party(spells=["blur"])
        self.assertEqual(list(offered(state, "blur")), [None])
        caster = state.by_id(CASTER)
        self.assertEqual(
            policy.spell_recipients(state, caster, get_spell("blur")), [caster]
        )


class HealPriceTest(TestCase):
    """The computer weighs a friend as it weighs itself."""

    def test_the_same_wound_is_worth_the_same(self):
        state = party(fatigue=20)
        casts = offered(state)
        self.assertGreater(casts[CASTER].score, 0)
        self.assertEqual(casts[CASTER].score, casts[FRIEND].score)
        self.assertIn("restored to Fighter 3", casts[FRIEND].rationale)
        self.assertNotIn("restored to", casts[CASTER].rationale)

    def test_the_one_who_needs_it_is_healed(self):
        state = party(wisdom=18, spells=["heal"])
        # Too far off for a charge to be worth more than a Heal.
        state.arena_radius = 20
        state.by_id(ENEMY).position = (18, 0)
        chosen = policy.choose_option(state, state.by_id(CASTER)).chosen
        self.assertEqual((chosen.spell_key, chosen.target_id), ("heal", FRIEND))
        state.by_id(FRIEND).fatigue, state.by_id(CASTER).fatigue = 40, 20
        chosen = policy.choose_option(state, state.by_id(CASTER)).chosen
        self.assertEqual((chosen.spell_key, chosen.target_id), ("heal", CASTER))

    def test_one_who_is_down_is_left_to_a_player(self):
        state = party()
        state.by_id(FRIEND).conscious = False
        state.by_id(FRIEND).fatigue = -5
        cast_on_them = offered(state)[FRIEND]
        self.assertEqual(cast_on_them.score, 0.0)
        self.assertIn("wakes no one", cast_on_them.rationale)


class HealAFriendTest(TestCase):
    def test_the_friend_named_is_healed(self):
        state = party(fatigue=20)
        events = cast(state, FRIEND, [PLAIN, FOUR])
        self.assertEqual(roll_purposes(events), ["casting", "healing"])
        self.assertEqual(
            [state.by_id(figure).fatigue for figure in (CASTER, FRIEND)], [20, 24]
        )
        (healed,) = status_payloads(events, "healed")
        self.assertEqual(healed, {"healed": 4, "fatigue": 24, "target": FRIEND})
        self.assertEqual(
            events[-1]["message"], "Fighter 1 heals 4 fatigue for Fighter 3 (24/40)"
        )
        self.assertEqual(state.by_id(CASTER).mana, 9)

    def test_a_cast_that_names_no_one_is_the_casters_own(self):
        logs = []
        for target in (None, CASTER):
            state = party(fatigue=20)
            logs.append(cast(state, target, [PLAIN, FOUR]))
            self.assertEqual(state.by_id(CASTER).fatigue, 24)
        self.assertEqual(*logs)
        self.assertNotIn("target", logs[0][-1]["payload"])

    def test_a_friend_who_is_down_is_healed_and_stays_down(self):
        state = party()
        state.by_id(FRIEND).conscious = False
        state.by_id(FRIEND).fatigue = -2
        cast(state, FRIEND, [PLAIN, FOUR])
        self.assertEqual(state.by_id(FRIEND).fatigue, 2)
        self.assertFalse(state.by_id(FRIEND).conscious)

    def test_a_figure_it_may_not_go_on_is_refused_before_anything_is_spent(self):
        beside = {"q": -1, "r": 0, "fatigue": 20}
        for named, figure, reason in (
            (FAR_FRIEND, None, policy.RECIPIENT_NOT_BESIDE),
            (5, make_combatant(5, team="blue", **beside), policy.RECIPIENT_NO_FRIEND),
            (
                5,
                make_combatant(5, team="red", alive=False, **beside),
                policy.RECIPIENT_DEAD,
            ),
        ):
            with self.subTest(reason=reason):
                state = party(*([figure] if figure else []), fatigue=20)
                before = state.to_dict()["combatants"]
                events = cast(state, named, [])
                (refused,) = events
                self.assertEqual(
                    refused["message"],
                    f"Fighter 1 cannot cast Heal on Fighter {named}: {reason}",
                )
                self.assertEqual(
                    refused["payload"],
                    {"spell": "heal", "target_refused": named, "reason": reason},
                )
                for figure_before, figure_after in zip(
                    before, state.to_dict()["combatants"], strict=True
                ):
                    for pool in ("fatigue", "body", "mana"):
                        self.assertEqual(figure_before[pool], figure_after[pool])

    def test_a_friend_who_has_walked_off_since_is_refused(self):
        state = party()
        self.assertIn(FRIEND, offered(state))
        state.by_id(FRIEND).position = (0, 2)
        events = cast(state, FRIEND, [])
        self.assertEqual(len(status_payloads(events, "healed")), 0)
        self.assertIn(policy.RECIPIENT_NOT_BESIDE, events[0]["message"])


class HealBodyTest(TestCase):
    """1 Body too, when the casting roll's tier gives an effect bonus."""

    def test_a_strong_roll_restores_a_body(self):
        state = party()
        events = cast(state, FRIEND, [STRONG, FOUR])
        friend = state.by_id(FRIEND)
        self.assertEqual((friend.fatigue, friend.body), (29, 21))
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1 heals 9 fatigue for Fighter 3 (29/40) and 1 body (21/27)",
        )
        self.assertEqual(
            events[-1]["payload"],
            {
                "healed": 9,
                "fatigue": 29,
                "body_healed": 1,
                "body": 21,
                "target": FRIEND,
            },
        )

    def test_the_caster_gets_it_too(self):
        state = party(body=10, fatigue=20)
        cast(state, None, [STRONG, FOUR])
        self.assertEqual(state.by_id(CASTER).body, 11)

    def test_no_other_roll_does(self):
        for faces, profile in ((PLAIN, MAGIC_PROFILE), (TIDY, MAGIC_PROFILE)):
            with self.subTest(faces=faces):
                state = party()
                events = cast(state, FRIEND, [faces, FOUR], profile=profile)
                self.assertEqual(state.by_id(FRIEND).body, 20)
                self.assertNotIn("body_healed", events[-1]["payload"])

    def test_nor_does_any_with_no_magic_rules(self):
        state = party()
        events = cast(state, FRIEND, [STRONG, FOUR], profile=TARMAR)
        self.assertEqual(state.by_id(FRIEND).body, 20)
        self.assertEqual(
            events[-1]["payload"], {"healed": 4, "fatigue": 24, "target": FRIEND}
        )

    def test_mana_pushed_into_it_is_no_strong_roll(self):
        state = party()
        state.by_id(CASTER).chosen_push_mana = 1
        cast(state, FRIEND, [PLAIN, [2, 2], FOUR])
        self.assertGreater(state.by_id(FRIEND).fatigue, 24)
        self.assertEqual(state.by_id(FRIEND).body, 20)

    def test_neither_pool_goes_above_its_full_value(self):
        state = party()
        friend = state.by_id(FRIEND)
        friend.fatigue, friend.body = 38, 27
        events = cast(state, FRIEND, [STRONG, FOUR])
        self.assertEqual((friend.fatigue, friend.body), (40, 27))
        self.assertEqual(
            events[-1]["payload"], {"healed": 2, "fatigue": 40, "target": FRIEND}
        )

    def test_a_pool_already_past_its_full_value_is_not_cut_down_to_it(self):
        state = party()
        friend = state.by_id(FRIEND)
        friend.fatigue, friend.body = 44, 29
        events = cast(state, FRIEND, [STRONG, FOUR])
        self.assertEqual((friend.fatigue, friend.body), (44, 29))
        self.assertEqual(events[-1]["payload"]["healed"], 0)

    def test_a_working_that_heals_restores_what_it_did(self):
        state = healing(3, body=20)
        complete(state, [STRONG, [6]])
        self.assertEqual(state.by_id(3).body, 20)
        self.assertGreater(state.by_id(3).fatigue, 10)


class HealAndTheTurnTest(TestCase):
    """Whom the cast names, read by the rest of the turn."""

    def test_the_caster_does_not_turn_to_their_friend(self):
        for target in (CASTER, FRIEND):
            with self.subTest(target=target):
                state = party(facing=2)
                turn_runner, _events = runner_on(state)
                turn_runner._face_chosen_target(choose(state, target))
                self.assertEqual(state.by_id(CASTER).facing, 2)
        # The same figure named by another option is turned to.
        state = party(facing=2)
        turn_runner, _events = runner_on(state)
        turn_runner._face_chosen_target(choose(state, ENEMY, "fire_missile"))
        self.assertEqual(state.by_id(CASTER).facing, 0)

    def stepped_back(self, target, spell="heal", **caster_fields) -> CombatantState:
        """The caster after its step back from an enemy two hexes east."""
        state = party(**caster_fields)
        state.by_id(ENEMY).position = (2, 0)
        caster = choose(state, target, spell)
        caster.yielded = True
        runner_on(state)[0].phase_final_movement([caster])
        return caster

    def test_the_step_back_stays_beside_the_friend(self):
        self.assertEqual(self.stepped_back(ENEMY, "fire_missile").position, (-1, 0))
        caster = self.stepped_back(FRIEND)
        self.assertNotEqual(caster.position, (0, 0))
        self.assertEqual(hexes.distance(caster.position, (0, 1)), 1)
        # A Heal on the caster itself holds it to nobody.
        self.assertEqual(self.stepped_back(CASTER).position, (-1, 0))

    def test_with_nowhere_beside_them_to_step_it_stands(self):
        state = party(make_combatant(5, q=-1, r=1, team="red"))
        state.by_id(ENEMY).position = (2, 0)
        caster = choose(state, FRIEND)
        caster.yielded = True
        runner_on(state)[0].phase_final_movement([caster])
        self.assertEqual(caster.position, (0, 0))

    def test_a_friend_already_out_of_reach_holds_no_one(self):
        self.assertEqual(self.stepped_back(FAR_FRIEND).position, (-1, 0))

    def test_no_turn_swings_a_large_body_away_from_them(self):
        swung = held = 0
        for size_hexes in (3, 7):
            for facing in range(6):
                for enemy_at in hexes.arena_hexes(3):
                    for friend_at in hexes.arena_hexes(3):
                        state = party(size_hexes=size_hexes, facing=facing)
                        state.combatants = state.combatants[:3]
                        caster, enemy, friend = state.combatants
                        enemy.position, friend.position = enemy_at, friend_at
                        bodies = [figure.footprint for figure in state.combatants]
                        if len(set().union(*bodies)) != sum(map(len, bodies)):
                            continue
                        if not combat_math.figures_adjacent(caster, friend):
                            continue
                        choose(state, FRIEND).yielded = True
                        runner_on(state)[0].kite_step(caster)
                        self.assertTrue(combat_math.figures_adjacent(caster, friend))
                        swung += caster.facing != facing
                        held += caster.facing == facing
        self.assertGreater(swung, 0)
        self.assertGreater(held, 0)

    def test_a_friend_is_never_pushed_back(self):
        """A caster who struck a blow out of turn pushes whoever its action
        named, which a Heal's friend is."""
        state = party()
        rules = TarmarForcedRetreat()
        self.assertIsNone(rules.victim_of(state, choose(state, FRIEND)))
        state.by_id(ENEMY).position = (1, 0)
        caster = choose(state, ENEMY, "fire_missile")
        self.assertIs(rules.victim_of(state, caster), state.by_id(ENEMY))


class HealContestTest(TestCase):
    """A countered Heal is pressed by casting it on the same figure."""

    def countered(self, target: int | None) -> BattleState:
        state = party()
        state.by_id(ENEMY).spells = ["fire_missile"]
        state.by_id(ENEMY).mana = state.by_id(ENEMY).max_mana = 10
        choose(state, target)
        choose_counter(state, 3)
        turn_runner, _events = runner_on(
            state, [CASTER_LOW, DEFENDER_HIGH], COUNTER_PROFILE
        )
        turn_runner.declare_counter(state.by_id(ENEMY))
        turn_runner.cast_spell(state.by_id(CASTER))
        contest = state.by_id(CASTER).contest
        assert contest is not None
        self.assertEqual((contest.spell_key, contest.target_id), ("heal", target))
        return state

    def test_the_same_figure_presses_it_and_another_does_not(self):
        for countered, again, presses in (
            (FRIEND, FRIEND, True),
            (FRIEND, CASTER, False),
            (CASTER, FRIEND, False),
            (None, CASTER, True),
            (CASTER, None, True),
        ):
            with self.subTest(countered=countered, again=again):
                state = self.countered(countered)
                caster = choose(state, again)
                self.assertEqual(engine.TurnRunner._escalates(caster), presses)

    def test_the_menu_marks_the_cast_that_does(self):
        for countered, marked in ((FRIEND, FRIEND), (None, CASTER), (CASTER, CASTER)):
            with self.subTest(countered=countered):
                state = self.countered(countered)
                casts = offered(state, magic=COUNTER_PROFILE.magic)
                self.assertEqual(
                    [target for target, cast in casts.items() if cast.escalate],
                    [marked],
                )

    def test_a_contest_over_another_spell_marks_no_heal(self):
        state = party()
        state.by_id(CASTER).contest = ContestState("fire_missile", ENEMY, [ENEMY], 1)
        casts = offered(state, magic=COUNTER_PROFILE.magic)
        self.assertFalse(any(cast.escalate for cast in casts.values()))


class FriendSpellDataTest(TestCase):
    def test_only_heal_and_shield_may_go_on_a_friend(self):
        self.assertEqual(
            {key for key, spell in SPELLS.items() if spell.friend_beside},
            {"heal", "shield"},
        )
        self.assertEqual(get_spell("heal").body_when_strong, 1)
        self.assertEqual(
            {key for key, spell in SPELLS.items() if spell.aim_penalty}, {"shield"}
        )

    def test_a_generic_counter_goes_on_no_one(self):
        for field, value in (
            ("friend_beside", True),
            ("body_when_strong", 1),
            ("aim_penalty", 1),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                replace(get_spell("counter_1"), **{field: value})


def mages(**caster_fields) -> BattleState:
    """The party with a caster who knows Shield, and each other figure able to
    aim a spell."""
    fields = {"spells": ["shield", "blur"], "mana": 10}
    fields.update(caster_fields)
    state = party(**fields)
    for figure in state.combatants[1:]:
        figure.spells = ["fire_missile", "shield"]
        figure.mana = figure.max_mana = 10
        figure.intelligence = figure.wisdom = 12
    return state


def shielded(*kept_by: int, on: int = FRIEND, **caster_fields) -> BattleState:
    """The mages with a Shield on one figure, kept up by each caster named."""
    state = mages(**caster_fields)
    for caster_id in kept_by:
        engine.TurnRunner._put_spell(state.by_id(caster_id), "shield", state.by_id(on))
    return state


def renew(state: BattleState, profile=TARMAR) -> list[dict]:
    """Phase 2; its events but the phase's own."""
    turn_runner, events = runner_on(state, profile=profile)
    turn_runner.phase_renew_spells()
    return events[1:]


def keepers(state: BattleState, figure_id: int = FRIEND) -> list[int]:
    """Who keeps a Shield up on the figure, by id."""
    return [
        caster.combatant_id
        for caster in state.combatants
        if ("shield", state.by_id(figure_id)) in state.spells_kept_by(caster)
    ]


class ShieldMenuTest(TestCase):
    def test_the_caster_and_each_friend_beside_them(self):
        casts = offered(mages(), "shield")
        self.assertEqual(list(casts), [CASTER, FRIEND])
        self.assertGreater(casts[CASTER].score, 0)
        self.assertEqual(casts[CASTER].score, casts[FRIEND].score)
        self.assertIn("defensive buff on Fighter 3", casts[FRIEND].rationale)

    def test_one_the_caster_keeps_up_already_is_not_offered_again(self):
        self.assertEqual(list(offered(shielded(CASTER), "shield")), [CASTER])
        self.assertEqual(list(offered(shielded(CASTER, on=CASTER), "shield")), [FRIEND])
        both = shielded(CASTER, active_spells=["shield"])
        self.assertEqual(list(offered(both, "shield")), [])

    def test_a_counter_may_meet_one_still_open_on_a_friend(self):
        magic = COUNTER_PROFILE.magic
        assert magic is not None
        for state, open_to_one in (
            (shielded(CASTER, on=CASTER, spells=["shield"]), True),
            (shielded(CASTER, active_spells=["shield"], spells=["shield"]), False),
        ):
            castings = policy._castings_open(state, state.by_id(CASTER), magic, False)
            self.assertEqual(
                [casting.spell_key for casting in castings],
                ["shield"] if open_to_one else [],
            )

    def test_the_computer_puts_up_no_second_one_and_shields_no_one_down(self):
        already = offered(shielded(FAR_FRIEND), "shield")
        self.assertGreater(already[CASTER].score, 0)
        self.assertEqual(already[FRIEND].score, 0)
        self.assertIn("is under Shield already", already[FRIEND].rationale)
        own = offered(shielded(FRIEND, on=CASTER), "shield")
        self.assertEqual(own[CASTER].score, 0)
        state = mages()
        state.by_id(FRIEND).conscious = False
        down = offered(state, "shield")[FRIEND]
        self.assertEqual(down.score, 0)
        self.assertIn("unconscious", down.rationale)


class ShieldAFriendTest(TestCase):
    def test_it_goes_up_on_the_friend_named(self):
        state = mages()
        events = cast(state, FRIEND, [PLAIN], spell="shield")
        self.assertEqual(
            state.by_id(FRIEND).friend_spells, [FriendSpell("shield", CASTER)]
        )
        self.assertEqual(state.by_id(FRIEND).active_spells, [])
        self.assertEqual(state.by_id(CASTER).active_spells, [])
        self.assertEqual(events[-1]["message"], "Shield shimmers around Fighter 3")
        self.assertEqual(events[-1]["actor"], "Fighter 1")
        self.assertEqual(
            events[-1]["payload"], {"spell": "shield", "active": True, "target": FRIEND}
        )

    def test_a_cast_that_names_no_one_is_the_casters_own(self):
        logs = []
        for target in (None, CASTER):
            state = mages()
            logs.append(cast(state, target, [PLAIN], spell="shield"))
            self.assertEqual(state.by_id(CASTER).active_spells, ["shield"])
        self.assertEqual(*logs)
        self.assertEqual(
            logs[0][-1]["payload"],
            {"spell": "shield", "active": True},
        )

    def test_an_enemy_or_one_too_far_is_refused_and_nothing_is_spent(self):
        for named in (ENEMY, FAR_FRIEND):
            with self.subTest(named=named):
                state = mages()
                events = cast(state, named, [], spell="shield")
                self.assertEqual(events[0]["payload"]["target_refused"], named)
                self.assertEqual(state.by_id(CASTER).mana, 10)
                self.assertEqual(state.by_id(named).friend_spells, [])

    def test_a_failed_roll_puts_up_nothing(self):
        state = mages()
        cast(state, FRIEND, [[6, 5, 5]], spell="shield")
        self.assertEqual(state.by_id(FRIEND).friend_spells, [])

    def test_the_same_one_twice_is_one(self):
        for target in (CASTER, FRIEND):
            state = mages()
            cast(state, target, [PLAIN], spell="shield")
            cast(state, target, [PLAIN], spell="shield")
            (kept,) = state.spells_kept_by(state.by_id(CASTER))
            self.assertEqual(kept, ("shield", state.by_id(target)))


class ShieldProtectsTest(TestCase):
    """Every number against the figure finds a friend's Shield as its own."""

    def both_ways(self) -> list[BattleState]:
        """The friend under its own Shield, and under the caster's."""
        return [shielded(FRIEND), shielded(CASTER)]

    def test_each_target_number(self):
        for state in self.both_ways():
            bare = mages()
            for ranged in (False, True):
                numbers = [
                    combat_math.attack_numbers(
                        board.by_id(ENEMY), board.by_id(FRIEND), ranged=ranged
                    ).target_number
                    for board in (bare, state)
                ]
                self.assertEqual(numbers[1], numbers[0] + 1)

    def test_the_aim_roll_and_the_forecast(self):
        for state in self.both_ways():
            enemy = state.by_id(ENEMY)
            for target, dex in ((FRIEND, enemy.dexterity - 1), (CASTER, 12)):
                turn_runner, events = runner_on(state, [[2, 2, 2]])
                turn_runner._aim_misses_by(enemy, state.by_id(target), None)
                self.assertEqual(events[0]["payload"]["target_number"], dex)
                self.assertEqual(
                    policy._aim_roll(enemy, state.by_id(target), []).target, dex
                )
            note = policy._aim_roll(enemy, state.by_id(FRIEND), []).text
            self.assertIn("1 for the target's Shield", note)

    def test_a_roll_that_would_just_have_hit_misses(self):
        for state, damaged in ((mages(), True), (shielded(CASTER), False)):
            enemy = state.by_id(ENEMY)
            enemy.chosen_letter = "h"
            enemy.chosen_spell = "fire_missile"
            enemy.chosen_target = FRIEND
            faces = [PLAIN, [4, 4, 4], *([[5]] if damaged else [])]
            turn_runner, events = runner_on(state, faces)
            turn_runner.cast_spell(enemy)
            self.assertEqual(bool(events_of_type(events, "damage")), damaged)

    def test_a_spell_aimed_at_their_hex(self):
        for down in (False, True):
            state = shielded(CASTER)
            state.by_id(FRIEND).conscious = not down
            enemy = state.by_id(ENEMY)
            enemy.chosen_letter = "h"
            enemy.chosen_spell = "fire_missile"
            enemy.chosen_target_hex = state.by_id(FRIEND).position
            turn_runner, events = runner_on(state, [PLAIN, [4, 4, 4]])
            turn_runner.cast_spell(enemy)
            self.assertEqual(
                [
                    aim["payload"]["target_number"]
                    for aim in rolls_of(events, "spell aim")
                ],
                [11],
            )

    def test_an_empty_hex_is_aimed_at_as_before(self):
        self.assertEqual(combat_math.spell_aim_penalty(None), 0)

    def test_it_counts_once_however_many_keep_it_up(self):
        for state in (
            shielded(CASTER, FRIEND),
            shielded(CASTER, FRIEND, FAR_FRIEND),
        ):
            friend = state.by_id(FRIEND)
            self.assertEqual(combat_math.spell_tn_bonus(friend), 1)
            self.assertEqual(combat_math.spell_aim_penalty(friend), 1)

    def test_it_takes_nothing_off_what_a_burst_or_an_unaimed_spell_does(self):
        bare, state = mages(), shielded(CASTER)
        for key in ("fire_ball", "wound"):
            worth = [
                combat_math.stops_against_spell(get_spell(key), board.by_id(FRIEND))
                for board in (bare, state)
            ]
            self.assertEqual(*worth)
        self.assertFalse(get_spell("wound").targeted)

    def test_it_stays_on_a_friend_who_walks_away(self):
        state = shielded(CASTER)
        state.by_id(FRIEND).position = (0, 6)
        renew(state)
        self.assertEqual(keepers(state), [CASTER])
        self.assertEqual(combat_math.spell_tn_bonus(state.by_id(FRIEND)), 1)


class HeldFriendTest(TestCase):
    """A friend in an enemy's hold: what it loses there (hand-to-hand-and-
    grappling.md, "Being Grappled"; tarmar-studio #372, D10) is its dodge and
    the shield it carries, and neither spell is either."""

    def held(self, state: BattleState) -> BattleState:
        """The caster's friend held by a second enemy beside them both."""
        captor = make_combatant(5, q=-1, r=1, facing=0, team="blue", grappling=FRIEND)
        state.combatants.append(captor)
        state.by_id(FRIEND).grappled_by = 5
        return state

    def test_both_are_offered_on_it(self):
        self.assertIn(FRIEND, offered(self.held(party())))
        self.assertIn(FRIEND, offered(self.held(mages()), "shield"))

    def test_it_is_healed_where_it_is_held(self):
        state = self.held(party())
        cast(state, FRIEND, [PLAIN, FOUR])
        friend = state.by_id(FRIEND)
        self.assertEqual(friend.fatigue, 24)
        self.assertEqual((friend.grappled_by, state.by_id(5).grappling), (5, FRIEND))

    def test_a_shield_goes_up_on_it_and_stays(self):
        state = self.held(mages())
        cast(state, FRIEND, [PLAIN], spell="shield")
        self.assertEqual(keepers(state), [CASTER])
        renew(state)
        self.assertEqual(keepers(state), [CASTER])

    def test_a_third_partys_blow_and_spell_still_meet_it(self):
        bare, state = self.held(mages()), self.held(shielded(CASTER))
        for ranged in (False, True):
            with self.subTest(ranged=ranged):
                numbers = [
                    combat_math.attack_numbers(
                        board.by_id(ENEMY), board.by_id(FRIEND), ranged=ranged
                    ).target_number
                    for board in (bare, state)
                ]
                self.assertEqual(numbers[1], numbers[0] + 1)
        enemy = state.by_id(ENEMY)
        turn_runner, events = runner_on(state, [[2, 2, 2]])
        turn_runner._aim_misses_by(enemy, state.by_id(FRIEND), None)
        self.assertEqual(events[0]["payload"]["target_number"], enemy.dexterity - 1)

    def test_the_squeeze_does_not(self):
        numbers = []
        for state in (self.held(mages()), self.held(shielded(CASTER))):
            turn_runner, events = runner_on(state, [[2]])
            turn_runner.grapple_squeeze(state.by_id(5))
            numbers.append(events_of_type(events, "roll")[0]["payload"])
        self.assertEqual(numbers[0]["target_number"], numbers[1]["target_number"])


class ShieldRenewedTest(TestCase):
    """The caster pays, and it ends when they stop or either is lost."""

    def test_the_caster_pays_for_each(self):
        state = shielded(CASTER, active_spells=["shield"])
        events = renew(state)
        self.assertEqual(state.by_id(CASTER).mana, 8)
        self.assertEqual(state.by_id(FRIEND).mana, 10)
        self.assertEqual(
            [event["message"] for event in events],
            [
                "Fighter 1 renews Shield (1 mana, 9 left)",
                "Fighter 1 renews Shield on Fighter 3 (1 mana, 8 left)",
            ],
        )
        self.assertEqual(
            [event["payload"] for event in events],
            [
                {"spell": "shield", "mana_left": 9},
                {"spell": "shield", "target": FRIEND, "mana_left": 8},
            ],
        )

    def test_it_ends_when_they_cannot_pay(self):
        state = shielded(CASTER, active_spells=["shield"], mana=1)
        events = renew(state)
        self.assertEqual(state.by_id(CASTER).active_spells, ["shield"])
        self.assertEqual(keepers(state), [])
        self.assertEqual(
            (events[-1]["message"], events[-1]["payload"]),
            (
                "Fighter 1 cannot pay for Shield on Fighter 3; it ends",
                {"spell": "shield", "target": FRIEND, "ended": True},
            ),
        )

    def test_a_grappled_caster_keeps_it_only_by_mastery(self):
        for mastery, kept in ((1, []), (2, [CASTER])):
            with self.subTest(mastery=mastery):
                state = shielded(CASTER, spell_mastery={"shield": mastery})
                state.by_id(CASTER).grappled_by = ENEMY
                state.by_id(ENEMY).grappling = CASTER
                events = renew(state)
                self.assertEqual(keepers(state), kept)
                self.assertEqual(state.by_id(CASTER).mana, 9 if kept else 10)
                if not kept:
                    self.assertIn(
                        "cannot sustain Shield on Fighter 3", events[0]["message"]
                    )

    def test_the_friends_own_grapple_does_not_end_it(self):
        state = shielded(CASTER)
        state.by_id(FRIEND).grappled_by = ENEMY
        state.by_id(ENEMY).grappling = FRIEND
        renew(state)
        self.assertEqual(keepers(state), [CASTER])

    def test_it_ends_as_either_is_lost(self):
        for lose, reason in (
            ("caster falls", "Fighter 1 can keep it up no longer"),
            ("caster dies", "Fighter 1 can keep it up no longer"),
            ("friend dies", "Fighter 3 is dead"),
        ):
            with self.subTest(lose=lose):
                state = shielded(CASTER)
                state.by_id(CASTER).anchored_turns_running = {"shield": 2}
                turn_runner, events = runner_on(state)
                who = state.by_id(FRIEND if lose == "friend dies" else CASTER)
                if lose == "caster falls":
                    turn_runner._fall_unconscious(who, [])
                else:
                    turn_runner._die(who)
                self.assertEqual(state.by_id(FRIEND).friend_spells, [])
                self.assertEqual(state.by_id(CASTER).anchored_turns_running, {})
                self.assertEqual(
                    events[-1]["message"], f"Shield on Fighter 3 ends: {reason}"
                )
                self.assertEqual(
                    events[-1]["payload"],
                    {"spell": "shield", "target": FRIEND, "ended": True},
                )

    def test_it_stays_on_a_friend_who_falls(self):
        state = shielded(CASTER)
        runner_on(state)[0]._fall_unconscious(state.by_id(FRIEND), [])
        self.assertEqual(keepers(state), [CASTER])

    def test_others_are_left_up(self):
        state = shielded(CASTER, FAR_FRIEND)
        runner_on(state)[0]._die(state.by_id(CASTER))
        self.assertEqual(
            state.by_id(FRIEND).friend_spells, [FriendSpell("shield", FAR_FRIEND)]
        )

    def test_one_struck_down_or_removed_between_turns(self):
        """As a Game Master's edit does it, with no event of the engine's."""
        for lost in ("caster down", "caster dead", "caster removed", "friend dead"):
            with self.subTest(lost=lost):
                state = shielded(CASTER)
                if lost == "caster down":
                    state.by_id(CASTER).conscious = False
                elif lost == "caster dead":
                    state.by_id(CASTER).alive = False
                elif lost == "caster removed":
                    state.combatants.remove(state.by_id(CASTER))
                else:
                    state.by_id(FRIEND).alive = False
                (ended,) = renew(state)
                self.assertTrue(ended["payload"]["ended"])
                self.assertEqual(state.by_id(FRIEND).friend_spells, [])

    def test_one_whose_two_are_no_longer_on_one_side(self):
        """Whichever of them a Game Master moves, and to whatever side, it
        ends as the next phase 2 begins and is not paid for."""
        for mover, side in (
            (FRIEND, "blue"),
            (FRIEND, ""),
            (CASTER, "blue"),
            (CASTER, ""),
        ):
            with self.subTest(mover=mover, side=side):
                state = shielded(CASTER, FAR_FRIEND)
                state.by_id(mover).team = side
                events = renew(state)
                self.assertEqual(
                    keepers(state), [FAR_FRIEND] if mover == CASTER else []
                )
                self.assertEqual(state.by_id(CASTER).mana, 10)
                self.assertEqual(
                    (events[0]["message"], events[0]["payload"]),
                    (
                        "Shield on Fighter 3 ends: Fighter 3 and Fighter 1 are no "
                        "longer friends",
                        {"spell": "shield", "target": FRIEND, "ended": True},
                    ),
                )

    def test_one_whose_two_change_side_together_stays(self):
        state = shielded(CASTER)
        for mover in (CASTER, FRIEND):
            state.by_id(mover).team = "green"
        renew(state)
        self.assertEqual(keepers(state), [CASTER])

    def test_a_craft_lets_it_go(self):
        state = shielded(CASTER)
        state.by_id(CASTER).skill_levels = {KNOT_SKILL: 5}
        choose_craft(state, "scorch", 1)
        events = craft(state)
        self.assertEqual(keepers(state), [])
        self.assertEqual(
            events[0]["message"],
            "Fighter 1 turns to their craft and lets Shield on Fighter 3 go; it ends",
        )
        self.assertEqual(
            events[0]["payload"],
            {"spell": "shield", "target": FRIEND, "ended": True, "crafting": True},
        )

    def test_the_growth_stays_while_the_spell_is_up_on_anyone(self):
        state = shielded(CASTER, active_spells=["shield"])
        caster = state.by_id(CASTER)
        caster.anchored_turns_running = {"shield": 2}
        turn_runner, _events = runner_on(state)
        turn_runner._end_active_spell(caster, "shield", caster)
        self.assertEqual(caster.anchored_turns_running, {"shield": 2})
        turn_runner._end_active_spell(caster, "shield", state.by_id(FRIEND))
        self.assertEqual(caster.anchored_turns_running, {})


class ShieldRunawayTest(TestCase):
    """A Shield that runs away remembers the friend it was cast on."""

    def running(self, *kept_by: int, target_id: int | None = FRIEND) -> BattleState:
        """The caster's Shield running for two turns, kept up by each named."""
        state = shielded(*kept_by)
        state.by_id(CASTER).runaway = RunawayState("shield", 1, 2, None, target_id)
        return state

    def test_a_failed_cast_that_runs_away(self):
        for target, remembered in ((FRIEND, FRIEND), (CASTER, None), (None, None)):
            with self.subTest(target=target):
                state = mages(wisdom=18)
                cast(
                    state,
                    target,
                    [RUNAWAY_TOTAL_FACES],
                    spell="shield",
                    profile=FAILING_RUNAWAY_PROFILE,
                )
                self.assertEqual(
                    state.by_id(CASTER).runaway,
                    RunawayState("shield", 1, target_id=remembered),
                )

    def test_a_debt_that_runs_away(self):
        state = mages(mana=0, wisdom=18)
        state.by_id(CASTER).chosen_borrow = True
        cast(state, FRIEND, [PLAIN, [8, 8]], spell="shield", profile=SURGE_PROFILE)
        self.assertEqual(
            state.by_id(CASTER).runaway, RunawayState("shield", 1, target_id=FRIEND)
        )
        self.assertEqual(keepers(state), [CASTER])

    def test_a_countered_casts_debt_that_runs_away(self):
        magic, surge = COUNTER_PROFILE.magic, SURGE_PROFILE.magic
        assert magic is not None and surge is not None
        profile = TarmarProfile(
            magic=replace(magic, borrowing=surge.borrowing, runaway=surge.runaway)
        )
        state = mages(mana=0)
        choose(state, FRIEND, "shield").chosen_borrow = True
        choose_counter(state, 3)
        turn_runner, _events = runner_on(
            state, [CASTER_LOW, DEFENDER_HIGH, [8, 8]], profile
        )
        turn_runner.declare_counter(state.by_id(ENEMY))
        turn_runner.cast_spell(state.by_id(CASTER))
        self.assertEqual(keepers(state), [])
        self.assertEqual(
            state.by_id(CASTER).runaway, RunawayState("shield", 1, target_id=FRIEND)
        )

    def test_any_other_spell_remembers_no_one(self):
        state = mages(wisdom=18, intelligence=18, spells=["heal", "fire_missile"])
        for spell, target in (("heal", FRIEND), ("fire_missile", ENEMY)):
            state.by_id(CASTER).runaway = None
            cast(
                state,
                target,
                [RUNAWAY_TOTAL_FACES],
                spell=spell,
                profile=FAILING_RUNAWAY_PROFILE,
            )
            self.assertEqual(state.by_id(CASTER).runaway, RunawayState(spell, 1))

    def anchored(self, state: BattleState, anchorer: int) -> dict:
        """Anchor the caster's Runaway on a roll that holds; the payload."""
        events = anchor(state, anchorer, [[1, 1]], RUNAWAY_PROFILE, CASTER)
        payload = anchor_payload(events)
        self.assertTrue(payload["held"])
        return payload | {"message": events[-1]["message"]}

    def test_the_caster_anchors_it(self):
        for kept_by in ((CASTER,), ()):
            with self.subTest(kept_by=kept_by):
                state = self.running(*kept_by)
                payload = self.anchored(state, CASTER)
                self.assertEqual(keepers(state), [CASTER])
                self.assertEqual(keepers(state, CASTER), [])
                self.assertEqual(payload["friend"], FRIEND)
                # The roll's own number keeps its key: 2d8 under WIS 12.
                self.assertEqual(payload["target"], 12)
                self.assertTrue(
                    payload["message"].endswith(
                        "it is Fighter 1's to renew or let lapse on Fighter 3"
                    )
                )
                self.assertEqual(
                    state.by_id(CASTER).anchored_turns_running, {"shield": 2}
                )

    def test_a_helper_takes_it_over_on_the_same_friend(self):
        state = self.running(CASTER)
        self.anchored(state, FAR_FRIEND)
        self.assertEqual(keepers(state), [FAR_FRIEND])
        self.assertEqual(state.by_id(FAR_FRIEND).active_spells, [])
        mana = state.by_id(FAR_FRIEND).mana
        renew(state)
        self.assertEqual(state.by_id(FAR_FRIEND).mana, mana - 1)
        self.assertEqual(state.by_id(CASTER).mana, 10)

    def test_the_friend_takes_it_over_as_its_own(self):
        state = self.running(CASTER)
        self.anchored(state, FRIEND)
        self.assertEqual(state.by_id(FRIEND).active_spells, ["shield"])
        self.assertEqual(state.by_id(FRIEND).friend_spells, [])

    def test_the_casters_other_shields_are_left_up(self):
        state = self.running(CASTER)
        state.by_id(CASTER).active_spells = ["shield"]
        self.anchored(state, FAR_FRIEND)
        self.assertEqual(keepers(state, CASTER), [CASTER])
        own = self.running(CASTER, target_id=None)
        own.by_id(CASTER).active_spells = ["shield"]
        self.anchored(own, FAR_FRIEND)
        self.assertEqual(keepers(own), [CASTER])
        self.assertEqual(keepers(own, CASTER), [])
        self.assertEqual(own.by_id(FAR_FRIEND).active_spells, ["shield"])

    def test_with_the_friend_dead_or_gone_it_stops(self):
        for gone in (False, True):
            with self.subTest(gone=gone):
                state = self.running()
                friend = state.by_id(FRIEND)
                if gone:
                    state.combatants.remove(friend)
                else:
                    friend.alive = False
                payload = self.anchored(state, CASTER)
                self.assertTrue(payload["message"].endswith("it stops"))
                self.assertEqual(friend.friend_spells, [])
                self.assertEqual(state.by_id(CASTER).active_spells, [])
                self.assertEqual(state.by_id(CASTER).anchored_turns_running, {})
                self.assertIsNone(state.by_id(CASTER).runaway)

    def test_a_helper_caught_by_it_remembers_the_friend(self):
        for helper, remembered in ((FAR_FRIEND, FRIEND), (FRIEND, None)):
            with self.subTest(helper=helper):
                state = self.running()
                anchor(state, helper, [[8, 8]], RUNAWAY_PROFILE, CASTER)
                self.assertEqual(
                    state.by_id(helper).runaway,
                    RunawayState("shield", 1, 0, CASTER, remembered),
                )
