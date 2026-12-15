"""Heal on the caster or a friend beside them (tarmar-studio #372).

Spencer, 2026-12-15: Heal works on the caster or a friend beside the caster,
1d6 Fatigue as it always restored, and 1 Body too on a strong casting roll.
The magic rules here are the tests' invented ones (``test_magic``): a natural 6
is a strong roll with +5 to its effect, 7 one with +2, and 8 a tier that gives
no bonus.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import combat_math, engine, hexes, policy
from tarmar_engine.profile import TARMAR
from tarmar_engine.retreat import TarmarForcedRetreat
from tarmar_engine.spells import get_spell
from tarmar_engine.state import BattleState, CombatantState, ContestState

from .test_cast_pieces import runner_on
from .test_counterspell import (
    CASTER_LOW,
    COUNTER_PROFILE,
    DEFENDER_HIGH,
    choose_counter,
)
from .test_craft_completion import complete, healing
from .test_engine import roll_purposes
from .test_magic import MAGIC_PROFILE, status_payloads
from .test_state import make_combatant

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
    def test_only_heal_may_go_on_a_friend(self):
        heal = get_spell("heal")
        self.assertTrue(heal.friend_beside)
        self.assertEqual(heal.body_when_strong, 1)

    def test_a_generic_counter_goes_on_no_one(self):
        for field, value in (("friend_beside", True), ("body_when_strong", 1)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                replace(get_spell("counter_1"), **{field: value})
