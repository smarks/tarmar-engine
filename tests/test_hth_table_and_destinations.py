"""The hand-to-hand menu (tarmar-engine #19) and placed destinations (#20).

Spencer's rulings of 2026-10-09 (tarmar-studio #867, #819, #866): once a
figure is in hand-to-hand the HTH table is its menu, and a turn choice may
carry the hex the rules let the figure pick. Each test quotes the page it
holds the engine to; the pages are the vendored ones under
``tarmar_engine/spec/``.
"""

import json
import math
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

import tarmar_engine
from tarmar_engine import (
    actions,
    combat_math,
    engine,
    hexes,
    movement,
    policy,
    weapons,
)
from tarmar_engine.dice import with_added_modifier
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.state import BattleState, GroundWeapon, WeaponState

from .test_battle_rules_pass import (
    DAGGER,
    SMALL_BOW,
    THROWN_ROCK,
    letters,
    runner_for,
)
from .test_engine import SeededStubRoller, duel_state, events_of_type
from .test_state import make_combatant

COMBAT = Path(tarmar_engine.__file__).resolve().parent / "spec" / "combat"
HTH_PAGE = (COMBAT / "action-options" / "hand-to-hand-and-grappling.md").read_text()
OPTIONS_PAGE = (COMBAT / "action-options.md").read_text()
SITUATIONS_PAGE = (
    COMBAT / "action-options" / "special-combat-situations.md"
).read_text()


def choosing(letter, target_id=None, destination=None, spell_key=""):
    """A choose_option that always picks one option, with a hex (a player)."""

    def choose(_state, _actor):
        chosen = Candidate(
            letter,
            actions.option_name(letter),
            1.0,
            "test",
            target_id,
            spell_key,
            destination=destination,
        )
        return Decision(chosen=chosen, candidates=[chosen])

    return choose


def in_hand_to_hand(state, first_id=1, second_id=2):
    state.by_id(first_id).hth_with.append(second_id)
    state.by_id(second_id).hth_with.append(first_id)
    return state


class HthTableIsTheMenuTest(TestCase):
    """#19 — action-options.md's Hand-to-Hand Combat table is the whole menu
    once a figure is in hand-to-hand."""

    def test_the_page_lists_t_u_v_and_the_cast(self):
        for row in (
            "| t      | HTH ATTACK  | Bare hands or dagger. Both get +4 to hit |",
            "| u      | DRAW DAGGER | Roll 3d6 ≤ DEX to ready dagger           |",
            "| v      | DISENGAGE   | Roll 4d6 ≤ DEX → stand, move to adjacent |",
            "|        | CAST SPELL  | If hands free or no-gesture spell        |",
        ):
            self.assertIn(row, OPTIONS_PAGE)

    def test_legal_actions_returns_the_table(self):
        self.assertEqual(
            actions.legal_actions(
                engaged=True,
                prone=False,
                has_missile=False,
                has_spells=True,
                has_melee_target=True,
                in_hth=True,
                can_draw_dagger=True,
            ),
            ["t", "u", "v", "r"],
        )
        self.assertEqual(
            actions.legal_actions(
                engaged=True,
                prone=True,
                has_missile=False,
                has_spells=False,
                has_melee_target=True,
                in_hth=True,
            ),
            ["t", "v"],
        )

    def test_an_armed_figure_strikes_with_bare_hands_not_its_sword(self):
        state = in_hand_to_hand(duel_state())
        self.assertEqual(letters(state, 1), ["t", "v"])
        decision = policy.choose_option(state, state.by_id(1))
        # The strike is the only blow on the menu, and it is bare-handed. (The
        # AI no longer takes it here: its sword is worth breaking away for,
        # tarmar-engine #64.)
        self.assertIn("bare hands", scores_rationale(decision, "t"))
        self.assertNotIn("Broadsword", scores_rationale(decision, "t"))

    def test_a_dagger_in_hand_is_the_strike(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(1).weapon = DAGGER
        decision = policy.choose_option(state, state.by_id(1))
        self.assertIn("the Dagger", decision.chosen.rationale)

    def test_a_carried_dagger_may_be_drawn(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.spare_weapons = [DAGGER]
        self.assertEqual(letters(state, 1), ["t", "u", "v"])
        figure.chosen_letter = "u"
        events = []
        runner_for(state, [[3, 3, 3]], events).execute_action(figure)
        self.assertTrue(figure.weapon.hth_usable)
        self.assertIn(
            "draws the Dagger", events_of_type(events, "action")[0]["message"]
        )

    def test_the_struck_figure_strikes_back_at_plus_four_bare_handed(self):
        """'Once you're sharing a hex, **both combatants get +4**'."""
        self.assertIn("**both combatants get +4**", HTH_PAGE)
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        first.weapon = WeaponState(damage="1d6-2")
        first.prone = False
        second.chosen_letter, second.chosen_target = "o", 1  # it closes in too
        first.chosen_target = 2
        runner_for(state, [[2]]).hth_strike(first)
        self.assertEqual(second.hth_with, [1])
        self.assertEqual(letters(state, 2), ["t", "v"])  # its broadsword is out
        second.chosen_target = 1
        events = []
        runner_for(state, [[10], [3]], events).hth_strike(second)
        plain = combat_math.attack_numbers(
            second,
            first,
            ranged=False,
            weapon_class="Striking",
            ignore_attacker_skill=True,
        )
        self.assertEqual(
            events_of_type(events, "roll")[0]["payload"]["modifier"],
            plain.bonus + 4,
        )

    def test_casting_needs_free_hands_or_a_no_gesture_spell(self):
        state = in_hand_to_hand(duel_state())
        caster = state.by_id(1)
        caster.intelligence = caster.wisdom = 14
        caster.mana = caster.max_mana = 10
        caster.spells = ["shield", "blur"]
        caster.spell_mastery = {"blur": 2}

        def casts(chosen):
            decision = policy.choose_option(state, caster)
            # The cast is offered, not chosen: a buff's 1.088 loses to the
            # strike in close, 1.100 once its expected damage counts a
            # natural 20's extra roll as the engine rolls it (tarmar-engine
            # #56; on v0.9.19 the strike forecast 1.000 and Blur, then
            # Shield, won). With the broadsword in hand both lose to breaking
            # away to use it (tarmar-engine #64).
            self.assertEqual(decision.chosen.letter, chosen)
            return [c.spell_key for c in decision.candidates if c.letter == "r"]

        self.assertEqual(casts("v"), ["blur"])  # the broadsword fills a hand
        caster.weapon = WeaponState(damage="1d6-2")
        self.assertEqual(casts("t"), ["shield", "blur"])  # hands free

    def test_no_weapon_attack_at_a_third_enemy_beside_it(self):
        """The open question on #19: a figure in hand-to-hand with one enemy
        is offered no j at a third. Coordinator's ruling under the standing
        rule (the page as written governs: the HTH table is the menu);
        Spencer may overrule."""
        state = in_hand_to_hand(duel_state())
        state.combatants.append(make_combatant(3, q=0, r=1, facing=5))
        self.assertTrue(combat_math.figures_adjacent(state.by_id(1), state.by_id(3)))
        self.assertNotIn("j", letters(state, 1))

    def test_down_in_hand_to_hand_the_table_still_rules(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(1).prone = True
        self.assertEqual(letters(state, 1), ["t", "v"])

    def test_a_cast_that_bypasses_the_menu_is_refused_when_cast(self):
        """'CAST SPELL — If hands free or no-gesture spell', held by the
        engine as well as the menu: a supplied choice cannot get round it."""
        state = in_hand_to_hand(duel_state())
        caster = state.by_id(1)
        caster.intelligence = caster.wisdom = 14
        caster.mana = caster.max_mana = 10
        caster.spells = ["fire_missile"]
        caster.chosen_letter, caster.chosen_spell, caster.chosen_target = (
            "r",
            "fire_missile",
            2,
        )
        events = []
        runner_for(state, events=events).execute_action(caster)
        self.assertEqual(caster.mana, 10)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertIn(
            "cannot cast Fire Missile", events_of_type(events, "info")[0]["message"]
        )
        caster.spell_mastery = {"fire_missile": 2}
        events = []
        runner_for(state, [[3, 3, 3]], events).execute_action(caster)
        self.assertEqual(
            events_of_type(events, "roll")[0]["payload"]["purpose"], "casting"
        )

    def test_a_beast_keeps_its_own_menu(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(2).is_beast = True
        self.assertIn("j", letters(state, 2))

    def test_a_pair_that_has_parted_is_out(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(2).position = (3, 0)
        self.assertFalse(movement.in_hand_to_hand(state, state.by_id(1)))

    def test_a_caster_in_hand_to_hand_takes_no_walk_slow_step(self):
        state = in_hand_to_hand(duel_state())
        caster = state.by_id(1)
        caster.chosen_letter, caster.yielded = "r", True
        runner_for(state).phase_final_movement([caster])
        self.assertEqual(caster.position, (0, 0))


class HthDisengageTest(TestCase):
    """#19 — special-combat-situations.md, "From HTH (option v)"."""

    def test_the_page_says_so(self):
        for line in (
            "- Roll 4d6 ≤ DEX",
            "- Success: stand up and move to adjacent empty hex",
            "- Failure: remain in HTH",
        ):
            self.assertIn(line, SITUATIONS_PAGE)

    def test_success_stands_steps_and_leaves_hand_to_hand(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.prone = True
        figure.chosen_letter = "v"
        events = []
        runner_for(state, [[2, 2, 2, 2]], events).execute_action(figure)
        self.assertFalse(figure.prone)
        self.assertEqual(figure.position, (-1, 0))  # straight back
        self.assertEqual(figure.hth_with, [])
        self.assertEqual(state.by_id(2).hth_with, [])
        self.assertEqual(
            events_of_type(events, "movement")[0]["message"],
            "Fighter 1 disengages from hand-to-hand with Fighter 2 and steps to "
            "the west",
        )

    def test_the_forecast_rolls_against_the_penalised_dex(self):
        # The break-away forecast reads the penalties the engine's escape roll
        # takes (tarmar-engine #43): the -2 injury band and the -2 owed
        # off-balance.
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.fatigue = 5  # max_fatigue 40: within the 1-5 band, -2.
        figure.off_balance = True
        decision = policy.choose_option(state, figure)
        break_away = next(
            candidate for candidate in decision.candidates if candidate.letter == "v"
        )
        self.assertIn(f"4d6 ≤ DEX {figure.dexterity - 4} ", break_away.rationale)

    def test_failure_stays_in(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.chosen_letter = "v"
        runner_for(state, [[6, 6, 6, 6]]).execute_action(figure)
        self.assertEqual(figure.position, (0, 0))
        self.assertEqual(figure.hth_with, [2])

    def test_the_chosen_hex_is_where_it_goes(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.chosen_letter, figure.chosen_destination = "v", (0, 1)
        runner_for(state, [[2, 2, 2, 2]]).execute_action(figure)
        self.assertEqual(figure.position, (0, 1))

    def test_the_ai_leaves_the_step_to_the_engine_and_scores_the_roll(self):
        state = in_hand_to_hand(duel_state())
        decision = policy.choose_option(state, state.by_id(1))
        disengage = next(c for c in decision.candidates if c.letter == "v")
        self.assertIsNone(disengage.destination)
        self.assertIn("Break away to the west: ", disengage.rationale)
        self.assertEqual(disengage.score, break_away_forecast(state).score)

    def test_a_struggle_free_with_nowhere_to_step_leaves_hand_to_hand(self):
        """Struggle Free is "the same roll as a plain HTH Disengage", so it
        ends hand-to-hand as v does, stepped clear or not."""
        self.assertIn("the same roll as a plain HTH [Disengage]", HTH_PAGE)
        state = BattleState(
            arena_radius=1,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=1, r=0, facing=3),
                *(
                    make_combatant(3 + index, q=q, r=r, facing=0, team="held")
                    for index, (q, r) in enumerate(
                        [(1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]
                    )
                ),
            ],
        )
        held, grappler = state.by_id(1), state.by_id(2)
        held.team = "held"
        held.grappled_by, grappler.grappling = 2, 1
        in_hand_to_hand(state)
        held.chosen_letter = "v"
        events = []
        runner_for(state, [[2, 2, 2, 2]], events).execute_action(held)
        self.assertEqual(held.position, (0, 0))
        self.assertIsNone(held.grappled_by)
        self.assertEqual((held.hth_with, grappler.hth_with), ([], []))
        self.assertIn(
            "nowhere to step to", events_of_type(events, "status")[0]["message"]
        )

    def test_four_d6_at_most_is_exact(self):
        self.assertEqual(policy.four_d6_at_most(4), 1 / 1296)
        self.assertEqual(policy.four_d6_at_most(24), 1.0)
        self.assertEqual(policy.four_d6_at_most(14), 721 / 1296)


def fighter_and_archer(fighter_dexterity=11, fighter_weapon=None, archer_stops=2):
    """tarmar-engine #38's pair, in hand-to-hand: an armoured broadsword
    fighter and a lightly armoured archer, who traded bare-handed blows for
    dozens of turns in tarmar-studio's seeded simulations."""
    fighter = make_combatant(
        1,
        name="Fighter",
        q=0,
        r=0,
        facing=0,
        armour_tier="Medium",
        stops=3,
        dexterity=fighter_dexterity,
    )
    if fighter_weapon is not None:
        fighter.weapon = fighter_weapon
    archer = make_combatant(
        2,
        name="Archer",
        q=1,
        r=0,
        facing=3,
        weapon=SMALL_BOW,
        armour_tier="Light",
        stops=archer_stops,
    )
    return in_hand_to_hand(BattleState(arena_radius=8, combatants=[fighter, archer]))


def scores(decision):
    return {candidate.letter: candidate.score for candidate in decision.candidates}


def scores_rationale(decision, letter):
    return next(c.rationale for c in decision.candidates if c.letter == letter)


def break_away_forecast(state, figure_id=1):
    """The forecast the figure's v is scored and explained by."""
    figure = state.by_id(figure_id)
    partners = movement.left_behind(state, figure, "v")
    return policy._forecast_break_away(
        state, figure, partners, None, step=movement.step_away(state, figure, "v")
    )


#: The #38 board's seeded fights (tarmar-engine #64): how many seeds, and the
#: most turns each runs.
SEEDED_FIGHTS = 100
SEEDED_FIGHT_TURNS = 60
#: The most turns a fight is given where it must be played to its end.
LONG_FIGHT_TURNS = 300

LIGHT_CROSSBOW = WeaponState(
    item_id="light_crossbow",
    name="Light Crossbow",
    weapon_class="Missile — Crossbows",
    damage="2d6",
    is_missile=True,
    reload_turns=3,
)
GREATSWORD = WeaponState(
    item_id="greatsword",
    name="Greatsword",
    weapon_class="Heavy Striking",
    damage="3d6",
)
PLATE = {"armour_tier": "Heavy", "stops": 5}


def holding_to(letter):
    """A choose_option whose Fighter (id 1) takes ``letter`` whenever it is in
    hand-to-hand, every other choice the AI's own."""

    def choose(state, actor):
        decision = policy.choose_option(state, actor)
        if actor.combatant_id == 1 and actor.hth_with:
            held = next(c for c in decision.candidates if c.letter == letter)
            return Decision(chosen=held, candidates=decision.candidates)
        return decision

    return choose


def mean_turns_to_fell_the_archer(archer_fatigue, letter):
    """Over :data:`SEEDED_FIGHTS` whole fights on the #38 board at DEX 10,
    the Fighter holding to ``letter`` in hand-to-hand: the mean turns until
    the archer falls, over the fights it falls in, and how many those are.

    A fight runs to :data:`LONG_FIGHT_TURNS`, and one the Fighter loses is
    left out of the mean: since a freed archer looses rather than run back
    (tarmar-engine #88) a fight may pass :data:`SEEDED_FIGHT_TURNS`, and an
    archer now and then takes up a dropped Broadsword and wins."""
    turns_taken = []
    for seed in range(SEEDED_FIGHTS):
        state = fighter_and_archer(fighter_dexterity=10)
        fighter, archer = state.by_id(1), state.by_id(2)
        archer.fatigue = archer_fatigue
        roller = SeededStubRoller(seed)
        turns = 0
        while fighter.active and archer.active and turns < LONG_FIGHT_TURNS:
            turns += 1
            engine.run_turn(state, roller, lambda _event: None, holding_to(letter))
        if fighter.active and not archer.active:
            turns_taken.append(turns)
    return sum(turns_taken) / len(turns_taken), len(turns_taken)


def armed_strike_runs(build, seeds, turn_limit=SEEDED_FIGHT_TURNS):
    """Whole seeded fights of the pair ``build`` makes, the AI on both sides:
    the longest run of turns either figure strikes bare-handed in
    hand-to-hand with a weapon in hand that is no dagger, the symptom
    tarmar-engine #64 names; and the most turns a fight took."""
    longest_run = most_turns = 0
    for seed in range(seeds):
        state = build()
        first, second = state.by_id(1), state.by_id(2)
        roller = SeededStubRoller(seed)
        runs = {1: 0, 2: 0}

        def choose(board, actor):
            nonlocal longest_run
            decision = policy.choose_option(board, actor)
            weapon = actor.weapon
            armed = bool(weapon.item_id) and not weapon.hth_usable
            if decision.chosen.letter == "t" and actor.hth_with and armed:
                runs[actor.combatant_id] += 1
                longest_run = max(longest_run, runs[actor.combatant_id])
            else:
                runs[actor.combatant_id] = 0
            return decision

        turns = 0
        while first.active and second.active and turns < turn_limit:
            turns += 1
            engine.run_turn(state, roller, lambda _event: None, choose)
        most_turns = max(most_turns, turns)
    return longest_run, most_turns


def held_pair(figure=None, partner=None):
    """Two figures in hand-to-hand, built from :func:`make_combatant`'s
    broadsword fighter with the fields given for each."""
    first = make_combatant(1, name="Figure", q=0, r=0, facing=0, **(figure or {}))
    second = make_combatant(2, name="Partner", q=1, r=0, facing=3, **(partner or {}))
    return in_hand_to_hand(BattleState(arena_radius=8, combatants=[first, second]))


class HthBreakAwayTest(TestCase):
    """#38, #64 — v is scored by what breaking away buys over the rest of
    the fight: what each side's own menu would play once the figure is
    free, read as a rate of damage and the share of its damage in close the
    figure still deals."""

    def test_the_armoured_swordsman_breaks_away_from_the_archer(self):
        # DEX 10 and 11 struck bare-handed while the break-away was valued
        # over two turns (tarmar-engine #64); only DEX 12 broke away.
        for dexterity in (10, 11, 12):
            with self.subTest(dexterity=dexterity):
                state = fighter_and_archer(fighter_dexterity=dexterity)
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, "v")
                self.assertGreater(decision.chosen.score, scores(decision)["t"])
                forecast = break_away_forecast(state)
                self.assertEqual(decision.chosen.score, forecast.score)
                self.assertEqual(forecast.first_play.option, "CHARGE ATTACK")
                self.assertEqual(forecast.later_play.option, "ATTACK")

    def test_the_working_is_printed(self):
        # DEX 10: P(4d6 ≤ 10) = 206/1296, printed 0.159. The archer's 40
        # Fatigue fall to the Broadsword's 2.255 a turn (2d6 and STR 12's +1,
        # tarmar-rules#4) after the 6.289 turns rolling (6.289 + 40 / 2.255 =
        # 24.027), where the bare-handed strike's 0.466, which takes no STR
        # bonus, takes 85.837. The archer's Small Bow gains the same +1
        # (1d6), and its own menu now looses ONE LAST SHOT (0.445) where it
        # defended. Free, that menu looses at once, where it ran back at the
        # swordsman until MOVE was priced for a missile weapon
        # (tarmar-engine #88). Each blow is worth more than it was forecast
        # (1.905, 0.316, 0.136 and 0.288) since a hit is counted with the
        # natural 20's whole share of it, one hit in 20 x P(hit), and with
        # the severe critical that 20 confirms into (tarmar-engine #65).
        state = fighter_and_archer(fighter_dexterity=10)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(
            decision.chosen.rationale,
            "Break away to the west: 4d6 ≤ DEX 10 — P(escape) 0.159, free in "
            "an expected 1 + (1 - 0.159) / 0.159 = 6.289 turns, struck 0.270 a "
            "turn in close until then. Once free, Fighter's own menu plays "
            "CHARGE ATTACK (2.255), then ATTACK (2.255 a turn); Archer plays "
            "MISSILE ATTACK (0.445), then ONE LAST SHOT (0.445, then 0.000 a "
            "turn). So "
            "Archer (40 Fatigue) falls in 24.027 turns and Fighter (40 Fatigue) "
            "never falls: 40 damage over 24.027 turns = 1.665 a turn. Striking "
            "in close deals 40 in 85.837 turns, no more, so the rate stands: "
            "1.665",
        )

    def test_the_swordsman_with_its_sword_never_strikes_bare_handed(self):
        """Over many seeded fights the swordsman at DEX 10 and 11 rolls to
        break away every turn it is held and never strikes bare-handed
        (tarmar-engine #64 measured 1275 and 1259 strikes over 100 seeds
        before, and 13.7 and 13.6 turns in hand-to-hand, up to 60).

        Its turns in hand-to-hand are then the dice's: by its own rolls
        alone a geometric count with mean 1 / p and standard deviation
        sqrt(1 - p) / p, so the mean of n fights lies within three standard
        errors of 1 / p but for one run in a few hundred. A forced retreat
        (Phase 6) also parts the pair, which only shortens the count."""
        for dexterity in (10, 11):
            with self.subTest(dexterity=dexterity):
                strikes = 0
                held_turns = []
                for seed in range(SEEDED_FIGHTS):
                    state = fighter_and_archer(fighter_dexterity=dexterity)
                    fighter = state.by_id(1)
                    roller = SeededStubRoller(seed)
                    events: list[dict] = []
                    turns = 0
                    while fighter.hth_with and turns < SEEDED_FIGHT_TURNS:
                        turns += 1
                        engine.run_turn(
                            state, roller, events.append, policy.choose_option
                        )
                    held_turns.append(turns)
                    strikes += sum(
                        1
                        for event in events_of_type(events, "decision")
                        if event["actor"] == "Fighter"
                        and event["payload"]["chosen"]["letter"] == "t"
                    )
                self.assertEqual(strikes, 0)
                chance = policy.four_d6_at_most(dexterity)
                spread = (1 - chance) ** 0.5 / chance / SEEDED_FIGHTS**0.5
                mean_turns = sum(held_turns) / len(held_turns)
                self.assertLessEqual(mean_turns, 1 / chance + 3 * spread)

    def test_a_partner_close_to_falling_is_struck_not_escaped(self):
        """The weaker the partner, the sooner striking in close fells it, and
        the less the turns rolling to get free are worth. The forecast draws
        the line between an archer with 3 Fatigue and one with 4 (at 4,
        8.584 turns striking against 8.063 breaking away), and the AI
        strikes the one and breaks away from the other. The line stood
        between 2 and 3 while the swordsman's fists were forecast at 0.316 a
        turn; with the natural 20 counted for its whole share of the hits
        they are worth 0.466, which the fights always measured, and the
        Broadsword gains less by it (tarmar-engine #65).

        Whole fights on both courses bear out the near side: over 100 seeds
        a DEX 10 swordsman holding to t fells an archer with 2 Fatigue in
        7.58 turns and holding to v in 12.04, and one with 3 in 9.85 and
        13.29. Past the line they do not tell the courses apart: with 4, 5
        and 8 Fatigue, 12.47, 14.16 and 17.89 turns holding to t against
        13.11, 14.25 and 18.34 holding to v, the swordsman felling the
        archer in 98 fights in 100 or more on each. The forecast has
        breaking away much the faster there (9.837 turns at 8 Fatigue),
        because it has the freed swordsman land a blow every turn on an
        archer that in the fights steps back as it looses. So from 4 up the
        AI's break away rests on a forecast the fights do not bear out, and
        they are held to its costing under a turn."""
        struck, struck_fights = mean_turns_to_fell_the_archer(3, "t")
        escaped, escaped_fights = mean_turns_to_fell_the_archer(3, "v")
        self.assertLess(struck, escaped)
        self.assertGreaterEqual(min(struck_fights, escaped_fights), 98)
        # Past the line, at the first Fatigue it leaves at and well beyond it.
        for fatigue in (4, 8):
            with self.subTest(fights_at_fatigue=fatigue):
                struck, struck_fights = mean_turns_to_fell_the_archer(fatigue, "t")
                escaped, escaped_fights = mean_turns_to_fell_the_archer(fatigue, "v")
                self.assertLess(abs(escaped - struck), 1.0)
                self.assertGreaterEqual(min(struck_fights, escaped_fights), 98)
        for fatigue, chosen in ((3, "t"), (4, "v"), (8, "v")):
            with self.subTest(fatigue=fatigue):
                state = fighter_and_archer(fighter_dexterity=10)
                state.by_id(2).fatigue = fatigue
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, chosen)

    def test_the_archer_strikes_while_the_swordsman_rolls_free(self):
        """Breaking away frees the Broadsword, and the swordsman closes
        again at once, so the forecast credits the archer two shots, the one
        it looses the turn it is free and its one last shot, and next to
        nothing after: 0.89 against the 23.176 its strikes would deal in
        the 86 turns the fight in close would last.

        It rolled all the same, on the bound alone, while its bow's 0.288 a
        turn was forecast at over twice its strike's 0.136 (tarmar-engine
        #88). With the natural 20 counted for its whole share of the hits
        (tarmar-engine #65) its fists through chainmail are worth 0.270 a
        turn and the bow 0.445, under twice as much: no weapon worth rolling
        for, and it strikes. The swordsman rolls whatever the archer does,
        and strikes no blow while it rolls, so the forecast has the pair
        part in two turns. Whole fights do not tell the archer's two
        courses apart: over 200 seeds it wins 11 as the AI plays it, 13 held
        to its strike and 8 held to rolling.

        With a sword slung it closes to change to it, as it did, and rolls:
        on the forecast now, which credits it the sword it takes up."""
        state = fighter_and_archer()
        archer = state.by_id(2)
        self.assertEqual(policy.choose_option(state, state.by_id(1)).chosen.letter, "v")
        decision = policy.choose_option(state, archer)
        self.assertEqual(decision.chosen.letter, "t")
        forecast = break_away_forecast(state, 2)
        self.assertEqual(
            (forecast.first_play.option, forecast.later_play.option),
            ("MISSILE ATTACK", "ONE LAST SHOT"),
        )
        self.assertEqual(forecast.shots_kept_up, forecast.first_play.rate)
        self.assertEqual(forecast.later_play.rate, 0.0)
        self.assertEqual(forecast.partner_later_plays[0].option, "ATTACK")
        self.assertTrue(forecast.partner_rolls)
        self.assertEqual(forecast.blows_taken_rolling, 0.0)
        self.assertEqual(forecast.turns_to_get_free, 2.02)
        self.assertGreater(forecast.fight_turns_in_close, policy.BREAK_AWAY_STALL_TURNS)
        self.assertLess(
            forecast.shots_kept_up,
            policy.BREAK_AWAY_BETTER_WEAPON_FACTOR * forecast.strike_in_close,
        )
        self.assertFalse(forecast.better_weapon_to_free)
        self.assertFalse(forecast.stalls_in_close)
        self.assertIn("0.89 / 85.837 = 0.010", scores_rationale(decision, "v"))
        self.assertEqual(forecast.score, forecast.forecast_score)
        archer.spare_weapons = [make_combatant().weapon]
        slung = break_away_forecast(state, 2)
        self.assertEqual(
            (slung.first_play.option, slung.later_play.option),
            ("MOVE", "CHANGE WEAPON"),
        )
        self.assertEqual(slung.later_play.rate, 1.955)
        self.assertTrue(slung.stalls_in_close)
        self.assertGreater(slung.forecast_score, slung.stall_score)
        self.assertEqual(policy.choose_option(state, archer).chosen.letter, "v")

    def test_an_archer_is_credited_the_shots_it_looses_stepping_back(self):
        """tarmar-engine #64 review: an archer held by a faster knife fighter
        was priced at a bow's shot every turn, and then at one shot for each
        stretch of rolling, far less than its strike, so it stayed. Whole
        fights said otherwise (tarmar-engine #89): over 200 seeds the STR 12
        archer won 97 as the AI played it, striking, and 143 held to
        breaking away.

        Free, its own menu looses and steps back, each turn, and the knife
        fighter takes it back into hand-to-hand only on a turn it moves
        before the archer: 10 initiative rolls in 36, so 3.6 free turns to a
        stretch where one was counted. The dagger also deals it five times
        what its fists return, so in close it falls first, with under two
        thirds of the knife fighter's Fatigue dealt; getting free it stands
        twice as long and deals more. The forecast counts both now, and the
        archer breaks away: its rate once free is no less than its strike's,
        and scaled up by how much further it gets.

        The archer at STR 11, +0 on the shared ladder (tarmar-rules#4),
        rolls 1d6-1 with its Small Bow and keeps up less than its fists do,
        0.346 a turn against 0.499. It gets further all the same, so its
        strike's rate is the one scaled up, and it leaves too. Over 200
        seeds the STR 12 archer now wins 142 fights (91 held to its strike,
        141 held to breaking away) and the STR 11 archer 95 (80 and 100)."""
        knife_fighter = {
            "weapon": DAGGER,
            "armour_tier": "Light",
            "stops": 2,
            "fatigue": 12,
            "movement_modifier": 1,
        }
        for strength, kept_up, share, score in (
            (12, 0.499, 1.541, 0.769),
            (11, 0.346, 1.367, 0.682),
        ):
            with self.subTest(strength=strength):
                state = held_pair(
                    {"weapon": SMALL_BOW, "dexterity": 13, "strength": strength},
                    knife_fighter,
                )
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, "v")
                forecast = break_away_forecast(state)
                self.assertEqual(forecast.first_play.option, "MISSILE ATTACK")
                self.assertTrue(forecast.first_play.kites)
                self.assertEqual(
                    (forecast.later_play.option, forecast.later_play.rate),
                    ("ONE LAST SHOT", 0.0),
                )
                self.assertTrue(forecast.resumes)
                # The knife fighter moves first on 10 of the 36 pairs of
                # initiative dice, and catches the archer one turn in 3.6.
                self.assertEqual(forecast.partner_moves_first_chance, 0.278)
                self.assertEqual(forecast.free_turns_before_resuming, 3.597)
                self.assertEqual(
                    forecast.play_before_resuming,
                    policy.round_score(
                        policy.product_of(2.597, forecast.first_play.rate)
                        + forecast.later_play.damage
                    ),
                )
                self.assertEqual(forecast.steady_dealt, kept_up)
                self.assertEqual(forecast.strike_in_close, 0.499)
                # In close it falls first, in 15.601 turns; free, in 30.771.
                self.assertEqual(forecast.fight_turns_in_close, 15.601)
                self.assertEqual(forecast.damage_dealt_in_close, 7.785)
                self.assertEqual(forecast.turns_until_felled, 30.771)
                self.assertTrue(forecast.gets_further)
                self.assertEqual(forecast.share, share)
                self.assertEqual(forecast.scored_rate, 0.499)
                self.assertEqual(scores(decision), {"t": 0.499, "v": score})

    def test_a_crossbow_gets_its_shots_until_its_partner_moves_first(self):
        """A loaded crossbow is worth loosing the turn its holder is free,
        and its holder steps back as it looses. A faster bare-handed partner
        takes it back into hand-to-hand only on a turn it moves before the
        crossbowman, 0.722 of them: 1.385 free turns for each stretch of
        rolling, where the forecast once gave it one. That is still less a
        turn than its strike, so the holder strikes instead."""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        state = held_pair({"weapon": LIGHT_CROSSBOW, "dexterity": 10}, brawler)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.first_play.option, "MISSILE ATTACK")
        self.assertTrue(forecast.first_play.kites)
        self.assertTrue(forecast.resumes)
        self.assertEqual(
            forecast.partner_moves_first_chance,
            policy._moves_before_chance(state.by_id(2), state.by_id(1)),
        )
        self.assertEqual(
            forecast.free_turns_before_resuming,
            policy.round_score(1 / forecast.partner_moves_first_chance),
        )
        self.assertEqual(
            forecast.steady_dealt,
            policy.round_score(forecast.play_before_resuming / forecast.cycle_turns),
        )
        self.assertLess(forecast.steady_dealt, forecast.strike_in_close)

    def test_a_crossbow_fired_in_the_last_turns_is_loaded_by_the_time_it_is_free(
        self,
    ):
        """The crossbow in hand is reloaded each turn while its holder rolls,
        so the forecast does not read a shot just fired as no shot at all."""
        brawler = {"weapon": WeaponState(), **PLATE, "movement_modifier": 1}
        state = held_pair({"weapon": LIGHT_CROSSBOW, "dexterity": 13}, brawler)
        loaded = break_away_forecast(state)
        archer = state.by_id(1)
        archer.weapon = replace(archer.weapon, reload_turns_left=3)
        archer.last_shot_spent = True
        self.assertEqual(break_away_forecast(state), loaded)
        self.assertEqual(loaded.first_play.option, "MISSILE ATTACK")
        self.assertEqual(policy.choose_option(state, archer).chosen.letter, "v")

    def test_a_partner_who_may_close_again_is_taken_to(self):
        """tarmar-engine #64 review: an unarmoured DEX 10 swordsman held by a
        bare-handed partner. A faster partner has an entry condition ("has a
        lower movement modifier than you") and may strike in close again the
        swordsman is free and it moves before it, so breaking away buys
        1.583 free turns of swings for every stretch of rolling, a little
        less a turn than its strike, and the swordsman strikes. A partner no
        faster has none, stays out, and is broken away from."""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "fatigue": 12,
        }
        for modifier, resumes, chosen in ((1, True, "t"), (0, False, "v")):
            with self.subTest(movement_modifier=modifier):
                state = held_pair(
                    {"dexterity": 10}, {**brawler, "movement_modifier": modifier}
                )
                decision = policy.choose_option(state, state.by_id(1))
                forecast = break_away_forecast(state)
                self.assertEqual(forecast.resumes, resumes)
                self.assertEqual(decision.chosen.letter, chosen)
        self.assertEqual(forecast.partner_resuming_blows, ())
        resuming = break_away_forecast(
            held_pair({"dexterity": 10}, {**brawler, "movement_modifier": 1})
        )
        # Its blow as hand-to-hand resumes is its strike in close.
        self.assertEqual(
            resuming.partner_resuming_blows, resuming.partner_blows_in_close
        )
        self.assertIn(
            # The Broadsword's 2d6 with STR 12's +1 (tarmar-rules#4).
            "Once free, Figure's own menu plays CHARGE ATTACK (2.255), then "
            "CHARGE ATTACK, until Partner takes it back into hand-to-hand, "
            "which moves before it 0.583 of the time: 1.583 free turns, 3.570 "
            "dealt and 1.271 taken in them, in every 1.583 + 6.289 = 7.872, so "
            "0.454 dealt and 1.177 taken a turn",
            resuming.rationale("Break away"),
        )

    def test_a_fight_in_close_that_would_drag_on_is_left(self):
        """A DEX 10 swordsman in plate held by a faster bare-handed partner
        whose fists scarcely touch plate. The partner may take it back into
        hand-to-hand, and does on a turn it moves before the swordsman, so
        the forecast gives the sword 1.722 free turns for each stretch of
        rolling: 0.485 a turn, a little more than its strike in close. That
        strike takes 86 turns to fell the partner, and an armed figure
        punching for dozens of turns is the defect tarmar-engine #64 names
        (held to it, the swordsman won 290 fights of 300 and took 91 turns
        over each). Past BREAK_AWAY_STALL_TURNS it breaks away, just above
        its strike, and in whole seeded fights no armed figure strikes
        bare-handed for as many turns running as the bound.

        (The forecast once gave the sword one swing a stretch, 0.261 a
        turn, under a strike forecast at 0.316 and a fight in close of 127
        turns: tarmar-engine #65 and #89 moved all three.)"""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        state = held_pair({**PLATE, "dexterity": 10}, brawler)
        decision = policy.choose_option(state, state.by_id(1))
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.partner_later_plays[0].option, "DEFEND")
        self.assertTrue(forecast.resumes)
        self.assertFalse(forecast.first_play.kites)
        self.assertEqual(
            forecast.free_turns_before_resuming,
            policy.round_score(1 + forecast.partner_moves_first_chance),
        )
        self.assertLess(forecast.forecast_score, forecast.stall_score)
        self.assertGreater(
            forecast.fight_turns_in_close, 2 * policy.BREAK_AWAY_STALL_TURNS
        )
        self.assertTrue(forecast.stalls_in_close)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertEqual(
            decision.chosen.score,
            policy.round_score(forecast.strike_in_close + policy.BREAK_AWAY_STALL_EDGE),
        )
        # The swing's rate is the Broadsword's 2d6 with STR 12's +1
        # (tarmar-rules#4); the bare-handed strike takes no bonus.
        self.assertIn(
            "so the rate stands: 0.485. But the fight in close would last "
            "85.837 turns, past 40, and Figure has a weapon worth twice its "
            "strike or more a turn, so breaking away is put just above its "
            "strike: 0.466 + 0.050 = 0.516",
            decision.chosen.rationale,
        )
        longest_run, most_turns = armed_strike_runs(
            lambda: held_pair({**PLATE, "dexterity": 10}, brawler), 30, 150
        )
        self.assertLess(longest_run, policy.BREAK_AWAY_STALL_TURNS)
        self.assertLess(most_turns, 150)

    def test_the_bound_is_the_turns_the_fight_in_close_would_last(self):
        """The same swordsman strikes for 0.466 a turn: a partner with 18
        Fatigue falls in 39 turns, inside the bound, and the forecast's own
        figure stands, so it strikes; one with 19 takes 41, past it, and the
        swordsman breaks away. (12 and 13 Fatigue at the 0.316 a turn its
        fists were forecast before tarmar-engine #65.)"""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        self.assertEqual(policy.BREAK_AWAY_STALL_TURNS, 40)
        for fatigue, stalls, chosen in ((18, False, "t"), (19, True, "v")):
            with self.subTest(partner_fatigue=fatigue):
                state = held_pair(
                    {**PLATE, "dexterity": 10}, {**brawler, "fatigue": fatigue}
                )
                forecast = break_away_forecast(state)
                self.assertEqual(
                    forecast.fight_turns_in_close > policy.BREAK_AWAY_STALL_TURNS,
                    stalls,
                )
                self.assertEqual(forecast.stalls_in_close, stalls)
                self.assertEqual(
                    forecast.score,
                    forecast.stall_score if stalls else forecast.forecast_score,
                )
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, chosen)
                self.assertEqual("past 40" in scores_rationale(decision, "v"), stalls)

    def test_the_bound_never_lowers_a_forecast_that_already_pays(self):
        # The #38 swordsman: the fight in close would drag, and breaking
        # away scores what the forecast makes it, far above the strike.
        state = fighter_and_archer(fighter_dexterity=10)
        forecast = break_away_forecast(state)
        self.assertTrue(forecast.stalls_in_close)
        self.assertGreater(forecast.forecast_score, forecast.stall_score)
        self.assertEqual(forecast.score, forecast.forecast_score)
        self.assertNotIn("past 40", forecast.rationale("Break away"))

    def test_only_a_weapon_it_would_take_up_is_worth_rolling_for(self):
        """Two bare-handed figures in plate would punch for hundreds of
        turns, but a figure with nothing to rearm fights no better free and
        does not roll away for nothing. A sword lying in reach of an empty
        hand, or slung behind it, is worth getting free for. A dagger in
        hand is not, striking better in close than out of it; nor is a sword
        slung or in reach behind a dagger, which the hand would keep."""
        sword = make_combatant().weapon
        bare = {**PLATE, "weapon": WeaponState()}
        knife = {**PLATE, "weapon": DAGGER}

        def chosen_by(state):
            forecast = break_away_forecast(state)
            # Fists through plate take 417 turns; the dagger's 1d6-1 with
            # its finesse +1 (tarmar-rules#4) takes 258. (2353 and 976 while
            # a natural 20, the only blow of theirs that gets through, had
            # one share in twenty of their hits: tarmar-engine #65.)
            self.assertGreater(
                forecast.fight_turns_in_close, 5 * policy.BREAK_AWAY_STALL_TURNS
            )
            self.assertTrue(forecast.lives_to_get_free)
            self.assertEqual(forecast.stalls_in_close, forecast.better_weapon_to_free)
            return (
                forecast.better_weapon_to_free,
                policy.choose_option(state, state.by_id(1)).chosen.letter,
            )

        def with_a_sword_at_its_feet(figure, q=0):
            state = held_pair(figure, bare)
            state.ground_weapons.append(GroundWeapon(q=q, r=0, weapon=sword))
            return state

        self.assertEqual(chosen_by(held_pair(bare, bare)), (False, "t"))
        self.assertEqual(chosen_by(with_a_sword_at_its_feet(bare)), (True, "v"))
        self.assertEqual(chosen_by(with_a_sword_at_its_feet(bare, q=-3)), (False, "t"))
        slung = held_pair({**bare, "spare_weapons": [sword]}, bare)
        self.assertEqual(chosen_by(slung), (True, "v"))
        self.assertEqual(chosen_by(held_pair(knife, bare)), (False, "t"))
        self.assertEqual(chosen_by(with_a_sword_at_its_feet(knife)), (False, "t"))
        knife_and_slung_sword = held_pair({**knife, "spare_weapons": [sword]}, bare)
        self.assertEqual(chosen_by(knife_and_slung_sword), (False, "t"))
        # Nor is any blade usable in close, however heavy: slung behind an
        # empty hand it can be drawn where the figure stands (DRAW DAGGER),
        # and the AI draws it (tarmar-engine #86).
        heavy_knife = replace(DAGGER, name="Heavy Knife", damage="3d6")
        slung_knife = held_pair({**bare, "spare_weapons": [heavy_knife]}, bare)
        self.assertEqual(chosen_by(slung_knife), (False, "u"))

    def test_a_dagger_in_hand_with_a_sword_slung_does_not_dance(self):
        """tarmar-engine #64 review: the AI never readies a slung weapon
        while its hand holds a dagger, so a figure sent rolling for the
        sword behind it got free, walked back in with the dagger and rolled
        again, some 20 partings a fight. The slung sword counts for nothing
        while the dagger is in hand, and whole seeded fights part about
        once."""
        bare = {**PLATE, "weapon": WeaponState()}

        def build():
            return held_pair(
                {
                    **PLATE,
                    "weapon": DAGGER,
                    "spare_weapons": [make_combatant().weapon],
                    "movement_modifier": 1,
                },
                bare,
            )

        forecast = break_away_forecast(build())
        self.assertFalse(forecast.better_weapon_to_free)
        self.assertFalse(forecast.stalls_in_close)
        fights = 20
        partings = 0
        for seed in range(fights):
            state = build()
            first, second = state.by_id(1), state.by_id(2)
            roller = SeededStubRoller(seed)
            in_close = True
            turns = 0
            while first.active and second.active and turns < 150:
                turns += 1
                engine.run_turn(
                    state, roller, lambda _event: None, policy.choose_option
                )
                still_in_close = movement.in_hand_to_hand(state, first)
                partings += in_close and not still_in_close
                in_close = still_in_close
        self.assertLess(partings / fights, 2)

    def test_a_weapon_is_worth_rolling_for_at_twice_the_strike(self):
        """The #38 swordsman strikes for 0.466 in close. A weapon whose blow
        at the archer forecasts 0.837 a turn, short of twice that, is not one the
        bound sends it rolling for; one that forecasts 0.940 is. (Both
        forecasts pay on their own account here: this is the bound's test of
        the weapon, not the choice.) The clubs are one lower than the blows
        they roll: the swordsman's STR 12 adds +1 (tarmar-rules#4), so they
        roll 1d8-1 and 2d4-1."""
        self.assertEqual(policy.BREAK_AWAY_BETTER_WEAPON_FACTOR, 2.0)
        for damage, blow, better in (("1d8-2", 0.837, False), ("2d4-2", 0.94, True)):
            with self.subTest(damage=damage):
                club = WeaponState(
                    item_id="club", name="Club", weapon_class="Striking", damage=damage
                )
                state = fighter_and_archer(fighter_dexterity=10, fighter_weapon=club)
                fighter, archer = state.by_id(1), state.by_id(2)
                self.assertEqual(
                    policy._attack_forecast(
                        fighter, archer, ranged=False, next_turn=True
                    )[0].score,
                    blow,
                )
                forecast = break_away_forecast(state)
                self.assertEqual(forecast.strike_in_close, 0.466)
                self.assertEqual(forecast.better_weapon_to_free, better)
                self.assertEqual(forecast.stalls_in_close, better)
                # The blow weighed is next turn's, as the strike is: the
                # off-balance this turn's roll spends is owed by neither.
                fighter.off_balance = True
                self.assertEqual(
                    break_away_forecast(state).better_weapon_to_free, better
                )

    def test_a_weapon_that_cannot_hurt_is_not_worth_rolling_for(self):
        # Armour no blade gets through: the sword forecasts nothing, as the
        # strike does, and twice nothing is no reason to roll.
        armour = {"armour_tier": "Heavy", "stops": 60}
        state = held_pair({**armour, "dexterity": 10}, armour)
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.strike_in_close, 0.0)
        self.assertEqual(forecast.fight_turns_in_close, math.inf)
        self.assertFalse(forecast.better_weapon_to_free)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(scores(decision), {"t": 0.0, "v": 0.0})
        self.assertEqual(decision.chosen.letter, "t")

    def test_a_crossbow_and_a_bow_held_in_close_break_away_to_shoot(self):
        """tarmar-engine #64 review: in plate, held by an archer in plate, a
        crossbowman punched for 34 turns a fight where it used to break away
        and shoot in 20, because the bound left every missile weapon out.
        Even at one shot in three turns a crossbow forecasts many times its
        holder's strike through plate, so it is a weapon worth getting free
        for; a bow's shot, 0.122 a turn against the strike's 0.089, is not.
        The fight in close is forecast at 392 turns (over a thousand while a
        natural 20 had one share in twenty of a blow's hits, tarmar-engine
        #65).

        Both break away all the same, and on the forecast's own figure, not
        the bound. Free, each one's menu looses every turn, where it took
        DODGE for a flat 0.300 against an arrow the plate turns and the
        forecast credited it nothing (tarmar-engine #89): the crossbow fells
        the archer first, and the bow, falling first either way, deals more
        of the archer's Fatigue loosing than striking.

        The break away holds for this state, bow in hand, and not as a
        standing course. Over 200 seeds the bow's holder wins 71 as the AI
        plays it, 64 held to its strike and 5 held to breaking away: these
        fights run past 300 turns, both bows break on the way, and a figure
        held to rolling goes on rolling bare-handed with nothing to get free
        for, dealing nothing while it is struck. The AI rolls while the bow
        is worth it and strikes after, which the fights do not tell from
        striking throughout."""
        archer = {**PLATE, "weapon": SMALL_BOW}
        for weapon, better in ((LIGHT_CROSSBOW, True), (SMALL_BOW, False)):
            with self.subTest(weapon=weapon.name):
                state = held_pair({**PLATE, "weapon": weapon, "dexterity": 10}, archer)
                forecast = break_away_forecast(state)
                self.assertGreater(
                    forecast.fight_turns_in_close, 5 * policy.BREAK_AWAY_STALL_TURNS
                )
                self.assertEqual(forecast.first_play.option, "MISSILE ATTACK")
                self.assertEqual(forecast.later_play.rate, forecast.shots_kept_up)
                self.assertEqual(
                    forecast.partner_first_plays[0].option, "MISSILE ATTACK"
                )
                self.assertGreater(forecast.forecast_score, forecast.strike_in_close)
                self.assertTrue(forecast.gets_further)
                self.assertEqual(forecast.score, forecast.forecast_score)
                self.assertEqual(forecast.better_weapon_to_free, better)
                self.assertEqual(forecast.stalls_in_close, better)
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, "v")

    def test_a_crossbow_is_weighed_at_the_rate_it_keeps_up(self):
        """A crossbowman in plate held by a faster knife fighter in light
        armour. One shot forecasts 1.955, four of its 0.466 strikes, but it
        looses every third turn: 0.652 a turn, short of twice the strike,
        and the forecast has the knife fighter back on it within a turn or
        two of each escape, 0.287 a turn kept up. So the bound leaves it to
        its forecast, and it strikes. (Sent rolling for the one shot, it won
        133 fights of 300 where it had won 184, and took 99 turns over them
        for 79: measured for tarmar-engine #64, the shot then forecast at
        1.605 and the strike at 0.316.)"""
        knife_fighter = {
            "weapon": DAGGER,
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        state = held_pair(
            {**PLATE, "weapon": LIGHT_CROSSBOW, "dexterity": 10}, knife_fighter
        )
        crossbowman, partner = state.by_id(1), state.by_id(2)
        shot = policy._attack_forecast(
            crossbowman, partner, ranged=True, next_turn=True
        )[0].score
        forecast = break_away_forecast(state)
        self.assertEqual((shot, forecast.strike_in_close), (1.955, 0.466))
        self.assertEqual(
            policy._missile_damage(LIGHT_CROSSBOW, crossbowman.dexterity, shot),
            (1.955, 0.652),
        )
        self.assertEqual(forecast.shots_kept_up, forecast.steady_dealt)
        self.assertLess(
            forecast.shots_kept_up,
            policy.BREAK_AWAY_BETTER_WEAPON_FACTOR * forecast.strike_in_close,
        )
        self.assertGreater(forecast.fight_turns_in_close, policy.BREAK_AWAY_STALL_TURNS)
        self.assertFalse(forecast.better_weapon_to_free)
        self.assertFalse(forecast.stalls_in_close)
        decision = policy.choose_option(state, crossbowman)
        self.assertEqual(decision.chosen.letter, "t")

    def test_a_figure_that_would_fall_before_it_is_free_is_not_sent_rolling(self):
        """DEX 5 gets free on five rolls in 1,296: the archer's fists fell
        the swordsman long before, so however long the fight in close would
        last, it strikes. At DEX 6 it lives to get free, and rolls. (The
        line was between DEX 4 and 5 while the archer's fists forecast half
        what they deal, tarmar-engine #65.)"""
        for dexterity, lives, chosen in ((5, False, "t"), (6, True, "v")):
            with self.subTest(dexterity=dexterity):
                state = fighter_and_archer(fighter_dexterity=dexterity)
                forecast = break_away_forecast(state)
                self.assertGreater(
                    forecast.fight_turns_in_close, policy.BREAK_AWAY_STALL_TURNS
                )
                self.assertEqual(forecast.lives_to_get_free, lives)
                self.assertEqual(forecast.stalls_in_close, lives)
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, chosen)

    def test_two_hurt_swordsmen_in_plate_do_not_punch_it_out(self):
        """tarmar-engine #64 review: two swordsmen in plate with 12 Fatigue
        each. Fists do next to nothing through plate, and free, each one's
        own menu stepped away rather than swing, so the forecast made
        breaking away worth nothing and both stayed: 101 turns a fight,
        every fight with a run of a dozen bare-handed strikes. The fight in
        close would last hundreds of turns, so both roll, and no seeded
        fight has an armed figure strike bare-handed twelve turns running.

        Free, each one's menu now charges and then swings (tarmar-engine
        #88). The quicker of the two fells the other first, and its break
        away is worth those swings. The slower trades worse blows free than
        in close, so its forecast stays under its strike and it rolls on the
        bound, as both did."""

        def build():
            return held_pair(
                {**PLATE, "dexterity": 10, "fatigue": 12},
                {**PLATE, "fatigue": 12},
            )

        state = build()
        for figure in state.combatants:
            forecast = break_away_forecast(state, figure.combatant_id)
            self.assertEqual(forecast.first_play.option, "CHARGE ATTACK")
            self.assertEqual(forecast.later_play.option, "ATTACK")
            self.assertGreater(forecast.later_play.rate, 0.0)
            self.assertTrue(forecast.stalls_in_close)
            decision = policy.choose_option(state, figure)
            self.assertEqual(decision.chosen.letter, "v")
        slower, quicker = (
            break_away_forecast(state, figure_id) for figure_id in (1, 2)
        )
        self.assertTrue(quicker.fells_partner_first)
        self.assertEqual(quicker.score, quicker.forecast_score)
        self.assertGreater(quicker.forecast_score, quicker.stall_score)
        self.assertTrue(slower.held_to_the_fight_in_close)
        self.assertLess(slower.forecast_score, slower.strike_in_close)
        self.assertEqual(slower.score, slower.stall_score)
        longest_run, most_turns = armed_strike_runs(build, 30)
        self.assertLess(longest_run, 12)
        self.assertLess(most_turns, SEEDED_FIGHT_TURNS)

    def test_a_swing_through_plate_counts_once_its_own_menu_makes_it(self):
        """tarmar-engine #64 review: a hurt swordsman in plate held by a
        knife fighter in plate. Its swing forecasts so little that, free,
        its own menu moved and then stepped away instead, so the forecast
        made breaking away worth nothing and it left on the bound alone.

        Its menu now charges from the hex it steps to, hurt or not
        (tarmar-engine #88). The knife fighter's menu offers the strike in
        close again, so the forecast is its swings until the knife fighter
        moves before it, 1.417 free turns for each stretch of rolling, and
        that is more than fists that do next to nothing through plate: it
        breaks away on the forecast's own figure."""
        for fatigue in (12, 40):
            with self.subTest(fatigue=fatigue):
                state = held_pair(
                    {**PLATE, "dexterity": 13, "fatigue": fatigue},
                    {
                        **PLATE,
                        "weapon": DAGGER,
                        "fatigue": fatigue,
                        "movement_modifier": 1,
                    },
                )
                decision = policy.choose_option(state, state.by_id(1))
                forecast = break_away_forecast(state)
                self.assertEqual(forecast.first_play.option, "CHARGE ATTACK")
                self.assertGreater(forecast.first_play.damage, 0.0)
                self.assertTrue(forecast.resumes)
                caught = forecast.partner_moves_first_chance
                self.assertEqual(
                    forecast.free_turns_before_resuming,
                    policy.round_score(1 + caught),
                )
                self.assertEqual(
                    forecast.play_before_resuming,
                    policy.round_score(
                        forecast.first_play.damage
                        + policy.product_of(caught, forecast.later_play.damage)
                    ),
                )
                self.assertTrue(forecast.fells_partner_first)
                self.assertGreater(forecast.forecast_score, forecast.strike_in_close)
                self.assertEqual(forecast.score, forecast.forecast_score)
                self.assertTrue(forecast.stalls_in_close)
                self.assertEqual(decision.chosen.letter, "v")

    def test_shots_that_end_no_fight_still_count_for_what_they_deal(self):
        """A crossbow in plate held by an archer in plate. Free, its menu
        looses once, and beside the archer again takes its one last shot;
        after that the forecast has neither figure fall. The two shots count
        over the turns they take, for the share they are of what its fists
        would deal in the 135 turns the fight in close lasts: a seventh, and
        less a turn than those fists. But that fight is past the bound and a
        crossbow is worth getting free for, so it breaks away, just above
        its strike. (Its fists forecast a sixth of what they deal, and the
        two shots more than them, before tarmar-engine #65.)"""
        state = held_pair(
            {**PLATE, "weapon": LIGHT_CROSSBOW, "dexterity": 13, "fatigue": 12},
            {**PLATE, "weapon": SMALL_BOW, "fatigue": 12},
        )
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "v")
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.first_play.option, "MISSILE ATTACK")
        self.assertEqual(
            (forecast.later_play.option, forecast.later_play.rate),
            ("ONE LAST SHOT", 0.0),
        )
        self.assertEqual(forecast.turns_to_fell_partner, math.inf)
        self.assertEqual(forecast.turns_until_felled, math.inf)
        self.assertEqual(
            forecast.damage_dealt,
            policy.round_score(forecast.first_play.damage + forecast.later_play.damage),
        )
        # Rolling, then the two turns of its shots.
        self.assertEqual(
            forecast.fight_turns,
            policy.round_score(forecast.turns_to_get_free + 2),
        )
        self.assertLess(forecast.share, 0.2)
        self.assertLess(forecast.forecast_score, forecast.strike_in_close)
        self.assertTrue(forecast.stalls_in_close)
        self.assertEqual(forecast.score, forecast.stall_score)
        self.assertIn(
            "then ONE LAST SHOT (0.862, then 0.000 a turn)",
            decision.chosen.rationale,
        )
        # A last shot spent in this engagement is its to take again once it
        # has broken away: a figure that starts a turn disengaged has one.
        state.by_id(1).last_shot_spent = True
        self.assertEqual(break_away_forecast(state), forecast)

    def test_evenly_matched_swordsmen_both_break_away(self):
        """Two broadswords in close: neither gains on the other by parting,
        and the fight their swords make is several times shorter than the
        one their bare hands do, so each rolls to get free."""
        for dexterity in (10, 11, 12):
            with self.subTest(dexterity=dexterity):
                state = in_hand_to_hand(duel_state())
                for figure in state.combatants:
                    figure.dexterity = dexterity
                    figure.armour_tier, figure.stops = "Medium", 3
                for figure in state.combatants:
                    decision = policy.choose_option(state, figure)
                    self.assertEqual(decision.chosen.letter, "v")

    def test_a_fight_won_in_close_is_not_left_for_one_narrowly_won_free(self):
        """tarmar-engine #64 review: a swordsman in plate with 12 Fatigue
        left against an unarmoured one with 40. In close the partner's bare
        hands scarcely touch it; free, its sword fells the partner in 14
        turns but the partner's sword fells it in 16, a fight forecast won
        and lost about as often as not (175 of 300 held to v, 200 held to
        t). It trades worse blows free and does not win with room, so it
        stays. With all 40 Fatigue it wins with room, and breaks away.

        (The pair was pinned at 8 Fatigue, where the forecast had the
        partner's sword fell the swordsman in 23 turns. With the natural
        20's whole share, tarmar-engine #65, that sword forecasts 0.864 a
        turn and at 8 Fatigue the swordsman falls first free; the narrow
        win is at 12.)"""
        for fatigue, chosen, with_room in ((12, "t", False), (40, "v", True)):
            with self.subTest(fatigue=fatigue):
                state = held_pair({**PLATE, "fatigue": fatigue})
                decision = policy.choose_option(state, state.by_id(1))
                forecast = break_away_forecast(state)
                # Its strike fells the partner inside the bound.
                self.assertFalse(forecast.stalls_in_close)
                self.assertTrue(forecast.fells_partner_first)
                self.assertTrue(forecast.trades_worse_free)
                self.assertEqual(forecast.wins_with_room, with_room)
                self.assertEqual(forecast.held_to_the_fight_in_close, not with_room)
                self.assertEqual(decision.chosen.letter, chosen)
        self.assertEqual(policy.BREAK_AWAY_WIN_MARGIN, 2.0)

    def test_a_fight_won_in_close_is_not_left_for_one_lost_free(self):
        """The same swordsman with 5 Fatigue falls first once free. What it
        would deal by then is more a turn than its strike, and it still
        stays: only the damage of the first half of those turns counts,
        against the turns the fight in close lasts. (The partner has 30
        Fatigue here: the strike fells it in 33 turns, inside the bound.)"""
        state = held_pair({**PLATE, "fatigue": 5}, {"fatigue": 30})
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        forecast = break_away_forecast(state)
        self.assertFalse(forecast.fells_partner_first)
        self.assertGreater(forecast.rate, forecast.strike_in_close)
        self.assertTrue(forecast.held_to_the_fight_in_close)
        self.assertFalse(forecast.stalls_in_close)
        self.assertEqual(
            forecast.score,
            policy.round_score(forecast.counted_damage / forecast.fight_turns_in_close),
        )
        self.assertIn("trades worse blows", scores_rationale(decision, "v"))
        # The margin is said in words, not as the sum 1 / 2.
        self.assertIn(
            f"does not fell {forecast.partner} within half the turns it stands. "
            "So only the ",
            scores_rationale(decision, "v"),
        )

    def test_the_win_margin_is_named_in_words(self):
        """The share of the turns a figure stands that it must fell its
        partner in, as the rationale says it: all, half, a third, a quarter,
        and a percentage to three figures for a margin with no word."""
        whole = "the turns it stands"
        for divisor, said in (
            (1.0, "all the turns it stands"),
            (2.0, "half the turns it stands"),
            (3.0, "a third of the turns it stands"),
            (4.0, "a quarter of the turns it stands"),
            (2.5, "40% of the turns it stands"),
            (6.0, "16.7% of the turns it stands"),
            (8.0, "12.5% of the turns it stands"),
        ):
            with self.subTest(divisor=divisor):
                self.assertEqual(policy._share_text(divisor, whole), said)

    def test_a_win_margin_of_no_share_is_refused_by_name(self):
        for divisor in (0.0, -2.0):
            with self.subTest(divisor=divisor):
                with self.assertRaisesRegex(ValueError, "BREAK_AWAY_WIN_MARGIN"):
                    policy._share_text(divisor, "the turns it stands")

    def test_the_better_weapon_factor_is_named_in_words(self):
        """How many times its strike in close a weapon must be worth, as the
        stall rationale says it: twice, three times, and the number for a
        factor with no word."""
        for factor, said in (
            (1.0, "as much as its strike"),
            (2.0, "twice its strike"),
            (3.0, "three times its strike"),
            (2.5, "2.5 times its strike"),
        ):
            with self.subTest(factor=factor):
                self.assertEqual(policy._multiple_text(factor, "its strike"), said)

    def test_a_partners_plays_name_the_partner(self):
        """Once free, a partner's plays are its own, said as "Archer plays",
        not with a possessive that names nothing."""
        state = fighter_and_archer(fighter_dexterity=10)
        rationale = scores_rationale(policy.choose_option(state, state.by_id(1)), "v")
        self.assertIn("; Archer plays MISSILE ATTACK (", rationale)
        self.assertNotIn("'s plays", rationale)

    def test_a_doomed_figure_no_worse_off_free_is_scaled_by_its_share(self):
        """Evenly armed, a fresh figure with half its partner's Fatigue falls
        first either way, and trades the same blows free as in close.
        Breaking away from a partner that strikes it deals its damage
        sooner, but less of it, for the turns spent rolling: the rate, times
        the share of its damage in close.

        This partner would rather be out too, so both roll: the pair part in
        1.789 turns where the figure alone took 2.976, it is struck no blow
        meanwhile, and it deals all it would have in close."""
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        for combatant in state.combatants:
            combatant.armour_tier, combatant.stops = "Medium", 3
        figure.max_fatigue = figure.fatigue = 20
        self.assertEqual(policy.action_roll_penalties(figure), (0, 0))
        struck = policy._forecast_break_away(
            state,
            figure,
            movement.left_behind(state, figure, "v"),
            None,
            step=movement.step_away(state, figure, "v"),
            partners_roll=False,
        )
        self.assertFalse(struck.partner_rolls)
        self.assertFalse(struck.fells_partner_first)
        self.assertFalse(struck.trades_worse_free)
        self.assertLess(struck.share, 1)
        self.assertEqual(
            struck.forecast_score, policy.product_of(struck.rate, struck.share)
        )
        self.assertIn(
            f"{policy.score_text(struck.rate)} x "
            f"{policy.score_text(struck.share)} = "
            f"{policy.score_text(struck.forecast_score)}",
            struck.rationale("Break away"),
        )
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, "v")
        forecast = break_away_forecast(state)
        self.assertTrue(forecast.partner_rolls)
        self.assertLess(forecast.turns_to_get_free, struck.turns_to_get_free)
        self.assertEqual(forecast.blows_taken_rolling, 0.0)
        self.assertFalse(forecast.fells_partner_first)
        self.assertEqual(forecast.share, 1)
        self.assertEqual(forecast.score, forecast.rate)
        self.assertIn(
            "Fighter 2 rolls to break away too, P(escape) 0.336, and strikes no "
            "blow while it does, so the pair part in an expected 1.789 turns",
            scores_rationale(decision, "v"),
        )

    def test_a_dagger_is_no_better_free_than_in_close(self):
        state = fighter_and_archer(fighter_weapon=DAGGER)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        self.assertLess(scores(decision)["v"], scores(decision)["t"])

    def test_a_weapon_no_better_than_bare_hands_never_breaks_away(self):
        """A weapon whose one landed hit is the bare hands' forecasts less
        than the strike in close, which has the hand-to-hand +4, and the
        turns spent rolling only lower its rate: it never pays for getting
        free, at any DEX."""
        for dexterity in range(3, 19):
            with self.subTest(dexterity=dexterity):
                state = fighter_and_archer(fighter_dexterity=dexterity)
                fighter = state.by_id(1)
                strike = policy._hth_strike_forecast(
                    state, fighter, state.by_id(2), next_turn=True
                )[0]
                club = WeaponState(
                    item_id="club",
                    name="Club",
                    weapon_class="Striking",
                    damage=strike.damage_expression,
                )
                # The club's damage less the STR bonus it gains in this hand
                # (tarmar-rules#4), so one landed hit is the bare hands'.
                fighter.weapon = replace(
                    club,
                    damage=with_added_modifier(
                        club.damage, -combat_math.blow_damage_bonus(fighter, club)
                    ),
                )
                decision = policy.choose_option(state, fighter)
                self.assertEqual(decision.chosen.letter, "t")
                self.assertLess(scores(decision)["v"], scores(decision)["t"])

    def test_a_bare_handed_figure_gains_nothing_by_breaking_away(self):
        state = fighter_and_archer(fighter_weapon=WeaponState())
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        # Free, it has nothing to fight with.
        self.assertEqual(scores(decision)["v"], 0.0)
        self.assertIn("Fighter deals nothing", scores_rationale(decision, "v"))

    def test_a_figure_cut_down_on_the_way_out_stays_and_strikes(self):
        """A DEX 10 swordsman is 6.289 turns getting free, struck 4.514 a
        turn by a strong partner in close meanwhile: 28.389 in all. With 28
        Fatigue it falls before it is free, so the roll is worth nothing and
        it strikes while it can; with 29 it lives to swing. (4.339 a turn
        and a line between 27 and 28 before tarmar-engine #65.)"""
        for fatigue, falls_first in ((28, True), (29, False)):
            with self.subTest(fatigue=fatigue):
                state = fighter_and_archer(fighter_dexterity=10)
                fighter, brawler = state.by_id(1), state.by_id(2)
                fighter.fatigue = fatigue
                fighter.armour_tier, fighter.stops = "None", 0
                brawler.strength = 30
                self.assertEqual(policy.action_roll_penalties(fighter), (0, 0))
                forecast = break_away_forecast(state)
                self.assertEqual(
                    forecast.turns_until_felled <= forecast.turns_to_get_free,
                    falls_first,
                )
                self.assertEqual(forecast.score == 0.0, falls_first)
        decision = policy.choose_option(state, fighter)
        self.assertGreater(scores(decision)["v"], 0.0)
        fighter.fatigue = 28
        decision = policy.choose_option(state, fighter)
        self.assertEqual(decision.chosen.letter, "t")
        self.assertIn("Fighter (28 Fatigue) falls in", scores_rationale(decision, "v"))
        self.assertIn("before it is free = 0.000", scores_rationale(decision, "v"))

    def test_a_figure_that_can_never_get_free_scores_nothing(self):
        # 4d6 never rolls 3 or less.
        state = fighter_and_archer(fighter_dexterity=3)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        self.assertIn(
            "P(escape) 0.000, so never free = 0.000", scores_rationale(decision, "v")
        )

    def test_an_owed_off_balance_comes_off_this_turns_roll_alone(self):
        """The break-away spends the off-balance: this turn's roll is at DEX
        less 2, every later one at DEX, and the turns to get free count
        both."""
        state = fighter_and_archer(fighter_dexterity=12)
        fighter = state.by_id(1)
        fighter.off_balance = True
        forecast = break_away_forecast(state)
        self.assertEqual(
            (forecast.escape_dexterity, forecast.later_escape_dexterity), (10, 12)
        )
        self.assertEqual(forecast.escape_chance, 0.159)  # 206 / 1296
        self.assertEqual(forecast.later_escape_chance, 0.336)  # 435 / 1296
        self.assertEqual(
            forecast.turns_to_get_free, policy.round_score(1 + (1 - 0.159) / 0.336)
        )
        self.assertEqual(
            forecast.turns_to_get_free_again, policy.round_score(1 / 0.336)
        )
        self.assertIn(
            "4d6 ≤ DEX 10 — P(escape) 0.159, 0.336 on later turns at DEX 12, "
            "the off-balance spent, free in an expected 1 + (1 - 0.159) / "
            "0.336 = 3.503 turns",
            forecast.rationale("Break away"),
        )

    def test_a_partners_blows_in_close_are_next_turns(self):
        """The blows a figure takes while it rolls are those of turns still
        to come: an off-balance partner's strike this turn owes the -2, the
        ones the forecast counts do not."""
        state = fighter_and_archer(fighter_dexterity=10)
        fighter, archer = state.by_id(1), state.by_id(2)
        archer.off_balance = True
        this_turn = policy._hth_strike_forecast(state, archer, fighter)[0].score
        next_turn = policy._hth_strike_forecast(state, archer, fighter, next_turn=True)[
            0
        ].score
        self.assertLess(this_turn, next_turn)
        self.assertEqual(
            break_away_forecast(state).partner_blows_in_close, (next_turn,)
        )

    def test_a_fight_neither_can_end_in_close_is_broken_away_from(self):
        """Armour no bare hand gets through: in close neither ever falls, so
        a weapon its holder's menu would swing is worth getting free for."""
        state = fighter_and_archer(fighter_dexterity=10, archer_stops=20)
        fighter = state.by_id(1)
        fighter.stops = 20
        fighter.weapon = WeaponState(
            item_id="maul", name="Maul", weapon_class="Striking", damage="3d6+12"
        )
        decision = policy.choose_option(state, fighter)
        self.assertEqual(scores(decision)["t"], 0.0)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertIn(
            "Striking in close deals nothing, however long it lasts, no more, "
            "so the rate stands",
            decision.chosen.rationale,
        )

    def test_the_losing_side_of_a_stalemate_leaves_it_if_it_would_swing(self):
        """Two mauls in armour no bare hand gets through. The weaker figure
        falls first once free, but in close it deals nothing for ever, so it
        breaks away as the stronger does: an end to the fight is preferred
        to none. (Accepted in review of tarmar-engine #64.) So does one whose
        maul its own menu swings once, on the charge, and then guards
        behind (tarmar-engine #88; before it, its menu moved and never
        swung): on the bound alone. A figure with no weapon at all deals
        nothing either way, and stays."""
        armour = {"armour_tier": "Heavy", "stops": 20}

        def maul(bonus):
            return WeaponState(
                item_id="maul",
                name="Maul",
                weapon_class="Striking",
                damage=f"3d6+{bonus}",
            )

        state = held_pair(
            {**armour, "weapon": maul(16), "dexterity": 10},
            {**armour, "weapon": maul(22)},
        )
        weaker = break_away_forecast(state, 1)
        self.assertEqual(weaker.strike_in_close, 0.0)
        self.assertEqual(weaker.blows_taken_in_close, 0.0)
        self.assertFalse(weaker.fells_partner_first)
        for figure in state.combatants:
            decision = policy.choose_option(state, figure)
            self.assertEqual(decision.chosen.letter, "v")
        # Its maul gets through the armour only on a natural 20: its menu
        # charges, and beside the stronger maul defends. (3d6+6 did as much
        # before a natural 20 was counted for its whole share of the hits,
        # tarmar-engine #65; now its menu swings that maul every turn.)
        state.by_id(1).weapon = maul(2)
        decision = policy.choose_option(state, state.by_id(1))
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.first_play.option, "CHARGE ATTACK")
        self.assertEqual(forecast.later_play.option, "DEFEND")
        self.assertEqual(forecast.damage_dealt, forecast.first_play.damage)
        self.assertLess(forecast.forecast_score, policy.BREAK_AWAY_STALL_EDGE)
        self.assertEqual(forecast.fight_turns_in_close, math.inf)
        self.assertEqual(
            scores(decision), {"t": 0.0, "v": policy.BREAK_AWAY_STALL_EDGE}
        )
        self.assertIn(
            "But the fight in close would never end, past 40",
            scores_rationale(decision, "v"),
        )
        state.by_id(1).weapon = WeaponState()
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(scores(decision), {"t": 0.0, "v": 0.0})
        self.assertEqual(decision.chosen.letter, "t")

    def test_every_partner_is_counted_in_the_figures_fall(self):
        """Two partners in close: the figure takes both partners' blows while
        it rolls, and both freed weapons after."""
        state = fighter_and_archer(fighter_dexterity=10)
        fighter = state.by_id(1)
        state.by_id(2).team = "theirs"
        second = make_combatant(
            3,
            name="Second",
            q=0,
            r=1,
            facing=4,
            armour_tier="Light",
            stops=2,
            team="theirs",
        )
        alone = break_away_forecast(state)
        state.combatants.append(second)
        fighter.hth_with.append(3)
        second.hth_with.append(1)
        forecast = break_away_forecast(state)
        self.assertEqual(forecast.partners, ("Archer", "Second"))
        self.assertEqual(forecast.partner_blows_in_close, (0.27, 0.27))
        self.assertEqual(forecast.blows_taken_in_close, 0.54)
        # The archer's Small Bow adds STR 12's +1 (tarmar-rules#4), and its
        # one last shot now beats defending.
        self.assertEqual(
            [play.option for play in forecast.partner_later_plays],
            ["ONE LAST SHOT", "ATTACK"],
        )
        # Alone the archer never fells it; the second partner's sword would.
        self.assertEqual(alone.turns_until_felled, math.inf)
        self.assertLess(forecast.turns_until_felled, math.inf)
        self.assertTrue(forecast.fells_partner_first)
        with_two = forecast.score
        # A third partner's Greatsword turns the fight: the figure falls first.
        third = make_combatant(
            4,
            name="Third",
            q=-1,
            r=1,
            facing=5,
            armour_tier="Light",
            stops=2,
            weapon=GREATSWORD,
            team="theirs",
        )
        state.combatants.append(third)
        fighter.hth_with.append(4)
        third.hth_with.append(1)
        forecast = break_away_forecast(state)
        self.assertFalse(forecast.fells_partner_first)
        self.assertLess(forecast.score, with_two)

    def test_the_forecast_leaves_the_board_as_it_found_it(self):
        state = fighter_and_archer(fighter_dexterity=10)
        state.by_id(1).off_balance = True
        state.by_id(2).chosen_letter = "t"
        before = state.to_dict()
        policy.choose_option(state, state.by_id(1))
        self.assertEqual(state.to_dict(), before)


class DrawDaggerInHandToHandTest(TestCase):
    """tarmar-engine #86 — action-options.md's Hand-to-Hand Combat table: "u |
    DRAW DAGGER | Roll 3d6 ≤ DEX to ready dagger". A figure held in close with
    a dagger carried and none in hand may draw it, and the AI weighs the draw
    by the fight in close it opens, as it weighs breaking away. A dagger
    only: nothing else is drawn or picked up in hand-to-hand."""

    BARE = {"weapon": WeaponState()}

    def test_the_page_names_the_draw(self):
        self.assertIn(
            "| u      | DRAW DAGGER | Roll 3d6 ≤ DEX to ready dagger           |",
            OPTIONS_PAGE,
        )

    def test_one_reading_of_the_dagger_to_draw(self):
        sword = make_combatant().weapon
        cases = (
            (
                "empty hand, dagger carried",
                {**self.BARE, "spare_weapons": [DAGGER]},
                True,
            ),
            ("sword in hand, dagger carried", {"spare_weapons": [DAGGER]}, True),
            (
                "dagger in hand, dagger carried",
                {"weapon": DAGGER, "spare_weapons": [DAGGER]},
                False,
            ),
            (
                "empty hand, sword carried",
                {**self.BARE, "spare_weapons": [sword]},
                False,
            ),
            ("empty hand, nothing carried", self.BARE, False),
            (
                "a beast",
                {**self.BARE, "is_beast": True, "spare_weapons": [DAGGER]},
                False,
            ),
        )
        for label, figure, draws in cases:
            with self.subTest(label):
                state = held_pair(figure, self.BARE)
                held = state.by_id(1)
                self.assertEqual(weapons.dagger_to_draw(held) is not None, draws)
                if not held.is_beast:
                    # The hand-to-hand menu offers it exactly then.
                    self.assertEqual("u" in letters(state, 1), draws)
                    # A held figure's never does: it cannot "ready a new
                    # weapon" (tarmar-engine #102).
                    held.hth_with, state.by_id(2).hth_with = [], []
                    held.grappled_by, state.by_id(2).grappling = 2, 1
                    self.assertNotIn("u", letters(state, 1))

    def test_the_engine_refuses_what_the_menu_does_not_offer(self):
        state = held_pair({"weapon": DAGGER, "spare_weapons": [DAGGER]}, self.BARE)
        held = state.by_id(1)
        events = []
        runner_for(state, [], events).draw_dagger(held)
        self.assertIn(
            "has no dagger to draw", events_of_type(events, "info")[0]["message"]
        )
        self.assertEqual(held.spare_weapons, [DAGGER])

    def test_the_engine_draw_roll_takes_the_band_and_the_off_balance_penalty(self):
        # The roll reads the one penalty every action roll reads
        # (tarmar-engine #43): the -2 injury band and the -2 owed off-balance.
        state = held_pair({"spare_weapons": [DAGGER]}, self.BARE)
        figure = state.by_id(1)
        figure.fatigue = 5  # max_fatigue 40: within the 1-5 band, -2.
        figure.off_balance = True
        figure.chosen_letter = "u"
        events = []
        runner_for(state, [[2, 2, 2]], events).execute_action(figure)
        draw = events_of_type(events, "roll")[0]
        self.assertEqual(draw["payload"]["purpose"], "draw dagger")
        self.assertEqual(draw["payload"]["target_number"], figure.dexterity - 4)
        self.assertEqual(figure.weapon.item_id, "dagger")
        # The broadsword the drawing hand let go falls to the figure's hex.
        (dropped,) = state.ground_weapons
        self.assertEqual(dropped.weapon.item_id, "broadsword")
        self.assertEqual(dropped.position, figure.position)

    def test_a_failed_draw_leaves_the_hand_and_the_dagger(self):
        state = held_pair({"spare_weapons": [DAGGER]}, self.BARE)
        held = state.by_id(1)
        sword = held.weapon
        events = []
        runner_for(state, [[6, 6, 6]], events).draw_dagger(held)
        self.assertEqual(held.weapon, sword)
        self.assertEqual(held.spare_weapons, [DAGGER])
        self.assertEqual(state.ground_weapons, [])
        self.assertIn("fails to draw", events_of_type(events, "info")[0]["message"])

    def test_an_empty_hand_draws_its_dagger_and_shows_the_working(self):
        # Two bare-handed figures in close; one carries a dagger. P(3d6 ≤ 12)
        # = 160/216; drawn in 1 + 0.259 / 0.741 = 1.350 turns, then 2.747 a
        # turn (the dagger's 1d6-1 with its finesse +1, tarmar-rules#4)
        # against 1.271 bare-handed: the partner falls in 1.350 + 40 / 2.747
        # = 15.911 turns, against 31.471 striking bare-handed. (2.572 and
        # 1.100 a turn before a natural 20 was counted for its whole share
        # of the hits, tarmar-engine #65.)
        state = held_pair({**self.BARE, "spare_weapons": [DAGGER]}, self.BARE)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "u")
        self.assertEqual(scores(decision), {"t": 1.271, "u": 2.514, "v": 0.0})
        self.assertEqual(
            decision.chosen.rationale,
            "Draw the Dagger: 3d6 ≤ DEX 12 — P(draw) 0.741, drawn in an expected "
            "1 + (1 - 0.741) / 0.741 = 1.350 turns, struck 1.271 a turn in close "
            "until then. Then the Dagger strikes Partner for 2.747 a turn, where "
            "bare hands strike for 1.271. So Partner (40 Fatigue) falls in 15.911 "
            "turns and Figure (40 Fatigue) falls in 31.471 turns: 40 damage over "
            "15.911 turns = 2.514 a turn. Striking bare-handed deals 40 in 31.471 "
            "turns, no more, so the rate stands: 2.514",
        )

    def test_the_draw_forecast_takes_an_owed_off_balance_this_turn_alone(self):
        # Off-balance comes off this turn's roll alone, as the engine rolls it.
        state = held_pair(
            {**self.BARE, "spare_weapons": [DAGGER], "off_balance": True}, self.BARE
        )
        rationale = scores_rationale(policy.choose_option(state, state.by_id(1)), "u")
        self.assertIn(
            "3d6 ≤ DEX 10 — P(draw) 0.500, 0.741 on later turns at DEX 12, the "
            "off-balance spent",
            rationale,
        )

    def test_a_dagger_no_better_than_fists_stays_sheathed(self):
        blunt = replace(DAGGER, name="Blunt Knife", damage="1d6-5")
        state = held_pair({**self.BARE, "spare_weapons": [blunt]}, self.BARE)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        self.assertLess(scores(decision)["u"], scores(decision)["t"])

    def test_the_archer_draws_rather_than_punch(self):
        """The #38 board's archer, held by the swordsman, its bow useless in
        close: with a dagger carried it draws it."""
        state = fighter_and_archer(fighter_dexterity=10)
        archer = state.by_id(2)
        archer.spare_weapons = [replace(DAGGER)]
        decision = policy.choose_option(state, archer)
        self.assertEqual(decision.chosen.letter, "u")
        self.assertGreater(decision.chosen.score, scores(decision)["t"])

    def test_no_bare_handed_strike_with_a_dagger_carried_over_whole_fights(self):
        """Over :data:`SEEDED_FIGHTS` whole fights on the #38 board, the AI on
        both sides and the archer carrying a dagger, no figure strikes
        bare-handed in close with a dagger it could draw (373 at DEX 10
        before tarmar-engine #86, every one the archer's)."""
        strikes = draws = 0
        for seed in range(SEEDED_FIGHTS):
            state = fighter_and_archer(fighter_dexterity=10)
            state.by_id(2).spare_weapons = [replace(DAGGER)]
            first, second = state.by_id(1), state.by_id(2)
            roller = SeededStubRoller(seed)

            def choose(board, actor):
                nonlocal strikes, draws
                decision = policy.choose_option(board, actor)
                letter = decision.chosen.letter
                drawable = weapons.dagger_to_draw(actor) is not None
                strikes += actor.hth_with != [] and letter == "t" and drawable
                draws += letter == "u"
                return decision

            turns = 0
            while first.active and second.active and turns < SEEDED_FIGHT_TURNS:
                turns += 1
                engine.run_turn(state, roller, lambda _event: None, choose)
        self.assertEqual(strikes, 0)
        self.assertGreater(draws, 0)


class OneReadingOfWhatAHandMayTakeUpTest(TestCase):
    """tarmar-engine #86's sweep: the menu and the engine read one answer to
    what CHANGE WEAPON (m) and PICK UP WEAPON (q) may take up."""

    def test_ready_weapon_chooses_among_the_carried_weapons(self):
        # An empty entry among the spares is no weapon, on the menu and in
        # the engine alike: both read weapons.carried_weapons.
        sword = make_combatant().weapon
        figure = make_combatant(
            1, q=-5, r=0, weapon=WeaponState(), spare_weapons=[WeaponState(), sword]
        )
        state = BattleState(
            arena_radius=8, combatants=[figure, make_combatant(2, q=5, r=0)]
        )
        self.assertEqual(weapons.carried_weapons(figure), [sword])
        offered = next(
            candidate
            for candidate in policy.choose_option(state, figure).candidates
            if candidate.letter == "e"
        )
        self.assertIn(f"the {sword.name}", offered.rationale)
        events = []
        runner_for(state, [], events).ready_weapon(figure)
        self.assertEqual(figure.weapon, sword)
        self.assertEqual(figure.spare_weapons, [WeaponState()])

    def test_change_weapon_chooses_among_the_carried_hand_weapons(self):
        sword = make_combatant().weapon
        figure = make_combatant(
            weapon=WeaponState(), spare_weapons=[SMALL_BOW, sword, WeaponState()]
        )
        self.assertEqual(weapons.carried_hand_weapons(figure), [sword])
        self.assertFalse(weapons.throw_leaves_no_hand_weapon(figure))

    def test_pick_up_reaches_the_hex_and_its_neighbours(self):
        state = duel_state()
        figure = state.by_id(1)
        near = GroundWeapon(q=-1, r=0, weapon=DAGGER)
        far = GroundWeapon(q=-2, r=0, weapon=SMALL_BOW)
        state.ground_weapons = [near, far]
        self.assertEqual(weapons.ground_weapons_in_reach(state, figure), [near])
        self.assertEqual(policy.weapons_in_reach(state, figure), [DAGGER])
        self.assertEqual(runner_for(state).weapons_in_reach(figure), [near])


class MenuPlayTest(TestCase):
    """#64 — what a figure's own menu plays at a foe on a board out of
    hand-to-hand, as the break-away forecast reads it."""

    def facing(self, weapon, distance=3, **archer):
        """An archer holding ``weapon`` and a swordsman ``distance`` hexes
        off, neither in hand-to-hand."""
        shooter = make_combatant(
            1, name="Archer", q=0, r=0, facing=0, weapon=weapon, **archer
        )
        foe = make_combatant(2, name="Foe", q=distance, r=0, facing=3)
        board = BattleState(arena_radius=12, combatants=[shooter, foe])
        return board, shooter, foe

    def test_an_attack_is_its_menu_score_every_turn(self):
        board = duel_state()
        figure, foe = board.by_id(1), board.by_id(2)
        play = policy._menu_play(board, figure, [foe], None)
        swing = policy._attack_forecast(figure, foe, ranged=False)[0].score
        self.assertEqual(
            (play.option, play.damage, play.rate), ("ATTACK", swing, swing)
        )
        self.assertFalse(play.closes)

    def test_a_move_deals_nothing_and_closes(self):
        board, shooter, foe = self.facing(SMALL_BOW)
        play = policy._menu_play(board, foe, [shooter], None)
        self.assertEqual(play.option, "CHARGE ATTACK")
        self.assertTrue(play.closes)
        foe.q = 10  # out of the charge's reach
        play = policy._menu_play(board, foe, [shooter], None)
        self.assertEqual((play.option, play.damage, play.rate), ("MOVE", 0.0, 0.0))
        self.assertTrue(play.closes)

    def test_a_crossbow_is_priced_at_its_rate(self):
        """A crossbow that shoots every third turn deals a third of its
        shot's forecast a turn (weapons.reload_cycle), not all of it."""
        board, shooter, foe = self.facing(LIGHT_CROSSBOW)
        shot = policy._attack_forecast(shooter, foe, ranged=True)[0].score
        play = policy._menu_play(board, shooter, [foe], None)
        self.assertEqual(play.option, "MISSILE ATTACK")
        self.assertEqual(play.damage, shot)
        self.assertEqual(play.rate, policy.round_score(shot / 3))

    def test_a_bow_quick_enough_for_two_shots_looses_both(self):
        """weapons.md "2 shots/turn if adjDEX N+": both count, the turn it is
        played and every turn after."""
        bow = WeaponState(
            item_id="long_bow",
            name="Long Bow",
            weapon_class="Missile — Bows",
            damage="2d6",
            is_missile=True,
            double_shot_dex=12,
        )
        board, shooter, foe = self.facing(bow, dexterity=12)
        shot = policy._attack_forecast(shooter, foe, ranged=True)[0].score
        play = policy._menu_play(board, shooter, [foe], None)
        both = policy.round_score(2 * shot)
        self.assertEqual((play.damage, play.rate), (both, both))
        shooter.dexterity = 11
        shot = policy._attack_forecast(shooter, foe, ranged=True)[0].score
        play = policy._menu_play(board, shooter, [foe], None)
        self.assertEqual((play.damage, play.rate), (shot, shot))

    def test_a_thrown_missile_keeps_up_no_rate(self):
        board, shooter, foe = self.facing(replace(THROWN_ROCK, damage="2d6"))
        play = policy._menu_play(board, shooter, [foe], None)
        self.assertEqual(play.option, "MISSILE ATTACK")
        self.assertGreater(play.damage, 0.0)
        self.assertEqual(play.rate, 0.0)

    def test_one_last_shot_is_taken_once(self):
        board, shooter, foe = self.facing(
            WeaponState(
                item_id="long_bow",
                name="Long Bow",
                weapon_class="Missile — Bows",
                damage="2d6",
                is_missile=True,
            ),
            distance=1,
        )
        play = policy._menu_play(board, shooter, [foe], None)
        self.assertEqual(play.option, "ONE LAST SHOT")
        self.assertGreater(play.damage, 0.0)
        self.assertEqual(play.rate, 0.0)

    def test_a_play_aimed_at_someone_else_deals_the_foe_nothing(self):
        board = duel_state()
        figure, beside = board.by_id(1), board.by_id(2)
        far = make_combatant(3, name="Far", q=4, r=0, facing=3)
        board.combatants.append(far)
        self.assertGreater(policy._menu_play(board, figure, [beside], None).damage, 0)
        play = policy._menu_play(board, figure, [far], None)
        self.assertEqual((play.option, play.damage, play.rate), ("ATTACK", 0.0, 0.0))

    def test_a_strike_in_close_on_offer_is_read_whether_chosen_or_not(self):
        """A bare-handed figure beside a slower armed one may strike in
        close: the menu offers it, and here chooses it."""
        board = duel_state()
        brawler, foe = board.by_id(1), board.by_id(2)
        brawler.weapon = WeaponState()
        self.assertIsNone(policy._menu_play(board, brawler, [foe], None).strike_offered)
        brawler.movement_modifier = 1
        play = policy._menu_play(board, brawler, [foe], None)
        strike = policy._hth_strike_forecast(board, brawler, foe)[0].score
        self.assertEqual(play.strike_offered, strike)
        self.assertTrue(play.strikes_in_close)
        # Against plate its menu defends instead, and the offer still stands.
        foe.armour_tier, foe.stops = "Heavy", 20
        play = policy._menu_play(board, brawler, [foe], None)
        self.assertFalse(play.strikes_in_close)
        self.assertEqual(play.strike_offered, 0.0)

    def test_a_beast_in_close_bites_as_it_does_free(self):
        """A beast keeps its own menu in hand-to-hand, so the blow it deals a
        figure in close with it is its attack, not a bare-handed strike."""
        state = fighter_and_archer(fighter_dexterity=10)
        fighter, beast = state.by_id(1), state.by_id(2)
        beast.is_beast = True
        beast.weapon = WeaponState(
            item_id="", name="Bite", weapon_class="Striking", damage="2d6"
        )
        bite = policy._attack_forecast(beast, fighter, ranged=False)[0].score
        self.assertEqual(policy._blow_in_close(state, beast, fighter).score, bite)


class CandidateDestinationTest(TestCase):
    """#20 — a turn choice carries a hex: action-options.md's Move column
    ("Shift/still", "Jog or less") and special-combat-situations.md's
    "Shift 1 hex or stand still during movement"."""

    def test_the_pages_say_so(self):
        self.assertIn("- Shift 1 hex or stand still during movement", SITUATIONS_PAGE)
        self.assertIn(
            "| d      | DROP           | Jog or less  | Go prone or kneeling",
            OPTIONS_PAGE,
        )
        self.assertIn(
            "| n      | DISENGAGE      | Shift/still | Move 1 hex any direction",
            OPTIONS_PAGE,
        )

    def test_the_payload_carries_a_hex_only_when_one_is_named(self):
        plain = Candidate("j", "ATTACK", 1.0, "r", 2)
        self.assertNotIn("destination", plain.to_payload())
        placed = Candidate("j", "ATTACK", 1.0, "r", 2, destination=(0, 1))
        self.assertEqual(placed.to_payload()["destination"], [0, 1])

    def test_an_engaged_option_shifts_one_hex(self):
        state = duel_state()
        legal = movement.legal_destinations(state, state.by_id(1), "j")
        # The two clear neighbours still in the enemy's front hexes.
        self.assertEqual(legal, {(0, 1), (1, -1)})
        events = []
        runner_for(state, events=events).phase_initial_movement(
            [state.by_id(1)], choosing("j", 2, (0, 1))
        )
        self.assertEqual(state.by_id(1).position, (0, 1))
        self.assertEqual(
            events_of_type(events, "movement")[0]["message"],
            "Fighter 1 shifts one hex to the south-east",
        )

    def test_a_shift_may_not_leave_the_engagement(self):
        """Coordinator's ruling under the standing rule (Spencer may
        overrule): leaving an engagement is DISENGAGE's (n), so a DEFEND
        shift out of the enemy's reach is refused."""
        state = duel_state()
        figure = state.by_id(1)
        self.assertNotIn((-1, 0), movement.legal_destinations(state, figure, "k"))
        events = []
        runner_for(state, events=events).phase_initial_movement(
            [figure], choosing("k", destination=(-1, 0))
        )
        self.assertEqual(figure.position, (0, 0))
        self.assertIn(
            "out of an engagement", events_of_type(events, "info")[0]["message"]
        )
        self.assertTrue(combat_math.is_engaged(state, figure))

    def test_a_hex_survives_a_snapshot_round_trip(self):
        state = duel_state()
        figure = state.by_id(1)
        figure.chosen_letter, figure.chosen_destination = "j", (0, 1)
        restored = BattleState.from_dict(json.loads(json.dumps(state.to_dict())))
        again = restored.by_id(1)
        destination = again.chosen_destination
        self.assertEqual(destination, (0, 1))
        self.assertIsInstance(destination, tuple)  # JSON gave a list
        assert destination is not None
        self.assertIsNone(movement.refusal(restored, again, "j", destination))

    def test_a_hex_the_option_may_not_take_is_refused_in_the_log(self):
        state = duel_state()
        events = []
        runner_for(state, events=events).phase_initial_movement(
            [state.by_id(1)], choosing("j", 2, (-2, 0))
        )
        self.assertEqual(state.by_id(1).position, (0, 0))
        self.assertIsNone(state.by_id(1).chosen_destination)
        refusal = events_of_type(events, "info")[0]
        # Named by its bearing, as the board shows it, not by coordinates (#97).
        self.assertEqual(
            refusal["message"],
            "Fighter 1 cannot move 2 hexes west: that hex is not next to Fighter 1",
        )
        self.assertEqual(refusal["payload"]["from"], [0, 0])
        self.assertEqual(refusal["payload"]["destination_refused"], [-2, 0])
        self.assertEqual(
            refusal["payload"]["bearing"],
            {
                "distance": 2,
                "direction": "west",
                "direction_hexes": 2,
                "aside": None,
                "aside_hexes": 0,
                "compass": None,
            },
        )
        # The reason as a code and the facts it uses, for a game to word.
        self.assertEqual(
            refusal["payload"]["refusal"],
            {
                "code": movement.NOT_NEXT_TO,
                "key": "j",
                "placement": "shift",
                "gait": None,
                "allowance": None,
                "instead_key": None,
            },
        )

    def test_a_hex_out_of_reach_is_refused_by_both_legs_of_its_bearing(self):
        """A hex off the six lines is named by the two legs that reach it, so
        the line names that hex and no other (#97)."""
        state = BattleState(
            arena_radius=10,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, move_jog=3),
                make_combatant(2, q=9, r=0, facing=3),
            ],
        )
        events = []
        runner_for(state, events=events).phase_initial_movement(
            [state.by_id(1)], choosing("d", destination=(3, -4))
        )
        refusal = events_of_type(events, "info")[0]
        self.assertEqual(
            refusal["message"],
            "Fighter 1 cannot move 4 hexes (3 north-east, 1 north-west): that hex "
            "is not within Fighter 1's 3-hex jog along a clear path",
        )
        self.assertEqual(
            refusal["payload"]["bearing"],
            {
                "distance": 4,
                "direction": "north-east",
                "direction_hexes": 3,
                "aside": "north-west",
                "aside_hexes": 1,
                "compass": None,
            },
        )
        self.assertEqual(
            refusal["payload"]["refusal"],
            {
                "code": movement.OUT_OF_REACH,
                "key": "d",
                "placement": "gait",
                "gait": "jog",
                "allowance": 3,
                "instead_key": None,
            },
        )

    def test_a_charge_takes_no_hex(self):
        state = duel_state()
        self.assertEqual(movement.legal_destinations(state, state.by_id(1), "b"), set())
        self.assertIn(
            "takes no placed move",
            movement.refusal(state, state.by_id(1), "b", (0, 1)) or "",
        )

    def test_every_option_without_a_placed_move_is_refused_by_code(self):
        """Every mover whose move is not placed (the CHARGE now, and any
        option a later change leaves out of PLACED_GAITS) is refused with
        its code and key, under the engine's fallback words (#97, #123)."""
        state = duel_state()
        figure = state.by_id(1)
        unplaced = sorted(set(movement.MOVEMENT_GAITS) - set(movement.PLACED_GAITS))
        self.assertIn("b", unplaced)
        for key in unplaced:
            with self.subTest(key=key):
                refused = movement.move_refusal(state, figure, key, (0, 1))
                assert refused is not None
                self.assertEqual(
                    refused.text, f"{actions.option_name(key)} takes no placed move"
                )
                self.assertEqual(
                    refused.payload(),
                    {
                        "code": movement.NO_PLACED_MOVE,
                        "key": key,
                        "placement": "",
                        "gait": None,
                        "allowance": None,
                        "instead_key": None,
                    },
                )

    def test_each_refusal_carries_its_code_and_the_facts_it_names(self):
        state = duel_state()
        figure, enemy = state.by_id(1), state.by_id(2)
        cases = (
            ("j", (-2, 0), movement.NOT_NEXT_TO, {}),
            ("j", enemy.position, movement.NOT_CLEAR, {}),
            ("k", (-1, 0), movement.LEAVES_ENGAGEMENT, {"instead_key": "n"}),
            ("n", (-2, 0), movement.NOT_NEXT_TO, {}),
        )
        for key, destination, code, facts in cases:
            with self.subTest(key=key, code=code):
                refused = movement.move_refusal(state, figure, key, destination)
                assert refused is not None
                self.assertEqual(refused.code, code)
                self.assertEqual(
                    refused.text, movement.refusal(state, figure, key, destination)
                )
                self.assertEqual(
                    refused.payload(),
                    {
                        "code": code,
                        "key": key,
                        "placement": movement.placement(state, figure, key),
                        "gait": None,
                        "allowance": None,
                        "instead_key": None,
                        **facts,
                    },
                )
        self.assertEqual(
            len(set(movement.MOVE_REFUSAL_CODES)), len(movement.MOVE_REFUSAL_CODES)
        )
        self.assertEqual(
            set(movement.MOVE_REFUSAL_CODES),
            {
                movement.NO_PLACED_MOVE,
                movement.NOT_NEXT_TO,
                movement.NOT_CLEAR,
                movement.LEAVES_ENGAGEMENT,
                movement.OUT_OF_REACH,
            },
        )
        self.assertIsNone(movement.move_refusal(state, figure, "j", (0, 1)))

    def test_drop_jogs_to_its_hex_then_goes_prone(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=7, r=0, facing=3),
            ],
        )
        figure = state.by_id(1)
        self.assertIsNone(movement.refusal(state, figure, "d", (-4, 0)))
        self.assertIsNotNone(movement.refusal(state, figure, "d", (-8, 0)))  # past 7
        runner = runner_for(state)
        runner.phase_initial_movement([figure], choosing("d", destination=(-4, 0)))
        self.assertEqual(figure.position, (-4, 0))
        runner.execute_action(figure)
        self.assertTrue(figure.prone)

    def test_a_barred_jog_drops_within_the_walk(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, move_jog=0, move_walk=3),
                make_combatant(2, q=7, r=0, facing=3),
            ],
        )
        figure = state.by_id(1)
        self.assertIsNone(movement.refusal(state, figure, "d", (-3, 0)))
        self.assertIsNotNone(movement.refusal(state, figure, "d", (-4, 0)))

    def test_disengage_steps_to_its_hex(self):
        state = duel_state()
        figure = state.by_id(1)
        decision = policy.choose_option(state, figure)
        disengage = next(c for c in decision.candidates if c.letter == "n")
        self.assertIsNone(disengage.destination)  # the engine steps when it acts
        self.assertIn("Step away to the west ", disengage.rationale)  # straight back
        figure.chosen_letter, figure.chosen_destination = "n", (0, -1)
        runner_for(state).execute_action(figure)
        self.assertEqual(figure.position, (0, -1))

    def test_a_hex_filled_since_it_was_chosen_falls_back_to_the_step(self):
        state = duel_state()
        figure = state.by_id(1)
        figure.chosen_letter, figure.chosen_destination = "n", (0, -1)
        state.combatants.append(make_combatant(3, q=0, r=-1, facing=0))
        events = []
        runner_for(state, events=events).execute_action(figure)
        self.assertEqual(figure.position, (-1, 0))
        self.assertIn("is not clear", events_of_type(events, "info")[0]["message"])

    def test_a_yielded_move_runs_to_its_hex_in_final_movement(self):
        state = BattleState(
            arena_radius=10,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=9, r=0, facing=3),
            ],
        )
        figure = state.by_id(1)
        runner = runner_for(state)
        runner.phase_initial_movement([figure], choosing("a_yield", 2, (0, -5)))
        self.assertEqual(figure.position, (0, 0))
        events = []
        runner_for(state, events=events).phase_final_movement([figure])
        self.assertEqual(figure.position, (0, -5))
        moved = events_of_type(events, "movement")[0]
        self.assertEqual(
            moved["message"],
            "Fighter 1 runs 5 hexes, ending 5 hexes north-west of its start",
        )
        payload = moved["payload"]
        self.assertEqual((payload["gait"], payload["hexes"]), ("run", 5))
        self.assertEqual(payload["destination"], [0, -5])
        self.assertEqual(payload["net_hexes"], 5)
        self.assertEqual(
            payload["bearing"],
            {
                "distance": 5,
                "direction": "north-west",
                "direction_hexes": 5,
                "aside": None,
                "aside_hexes": 0,
                "compass": None,
            },
        )

    def test_a_path_stops_where_the_mover_is_engaged(self):
        state = BattleState(
            arena_radius=10,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=4, r=0, facing=3),
            ],
        )
        figure, enemy = state.by_id(1), state.by_id(2)
        self.assertIn((3, 0), movement.legal_destinations(state, figure, "a"))
        # Behind the enemy is reached around its front, never through it.
        path = movement.path_to(state, figure, "a", (5, 0))
        self.assertIsNotNone(path)
        for cell in (path or [])[:-1]:
            self.assertNotIn(cell, enemy.front_hexes)

    def test_a_grappled_figure_names_its_escape_hex(self):
        state = duel_state()
        held = state.by_id(1)
        held.grappled_by, state.by_id(2).grappling = 2, 1
        decision = policy.choose_option(state, held)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertIsNone(decision.chosen.destination)
        self.assertIn("escape to the west (", decision.chosen.rationale)
        self.assertEqual(movement.placement(state, held, "j"), "")


class StepAwayNamesACompassPointTest(TestCase):
    """tarmar-engine #92 — a step away is named by the compass point the
    board shows, not by axial coordinates the board never prints."""

    #: Each direction index with the word the pointy-top board, north at the
    #: top, reads for it.
    COMPASS = (
        (0, "east"),
        (1, "north-east"),
        (2, "north-west"),
        (3, "west"),
        (4, "south-west"),
        (5, "south-east"),
    )

    def test_each_neighbour_is_named_by_its_compass_point(self):
        for direction, word in self.COMPASS:
            with self.subTest(word):
                neighbour = hexes.add((2, -1), direction)
                self.assertEqual(hexes.direction_name((2, -1), neighbour), word)
                self.assertEqual(hexes.step_text((2, -1), neighbour), f"to the {word}")

    def test_only_a_neighbour_has_a_compass_point(self):
        """A hex two away, or the same hex, lies at no one point; neither is
        rounded to the nearest."""
        for target, lies in (
            ((4, -1), "2 hexes east"),
            ((2, -3), "2 hexes north-west"),
            ((2, -1), "0 hexes"),
        ):
            # Named by its bearing and its coordinates (tarmar-engine #97).
            refusal = (
                rf"^\({target[0]}, {target[1]}\) lies {lies} from \(2, -1\), "
                "not next to it$"
            )
            with self.subTest(target=target):
                with self.assertRaisesRegex(ValueError, refusal):
                    hexes.direction_name((2, -1), target)
                with self.assertRaisesRegex(ValueError, refusal):
                    hexes.step_text((2, -1), target)

    def test_a_disengage_names_the_way_it_steps_in_each_direction(self):
        for direction, word in self.COMPASS:
            with self.subTest(word):
                threat_at = hexes.add((0, 0), (direction + 3) % 6)
                state = BattleState(
                    arena_radius=6,
                    combatants=[
                        make_combatant(1, q=0, r=0, facing=(direction + 3) % 6),
                        make_combatant(
                            2, q=threat_at[0], r=threat_at[1], facing=direction
                        ),
                    ],
                )
                decision = policy.choose_option(state, state.by_id(1))
                rationale = scores_rationale(decision, "n")
                self.assertTrue(
                    rationale.startswith(f"Step away to the {word} instead of "),
                    rationale,
                )
                self.assertNotIn("(", rationale.split(" instead of ")[0])


class EngagedCastStandsStillTest(TestCase):
    """#34 — action-options.md: "| r | CAST SPELL | Shift/still | Attempt any
    spell |", and movement.md: figures "stop immediately when engaged". Only
    the disengaged f and h move at "Walk (slow)"."""

    def test_the_page_says_so(self):
        self.assertIn(
            "| r      | CAST SPELL     | Shift/still | Attempt any spell", OPTIONS_PAGE
        )
        self.assertIn(
            "| h      | CAST SPELL     | Walk (slow)  | Attempt any spell", OPTIONS_PAGE
        )

    def test_an_engaged_cast_takes_no_walk_slow_step(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.chosen_letter, caster.yielded = "r", True
        events = []
        runner_for(state, events=events).phase_final_movement([caster])
        self.assertEqual(caster.position, (0, 0))
        self.assertEqual(events_of_type(events, "movement"), [])

    def test_a_disengaged_cast_still_steps_back(self):
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=2, r=0, facing=3),
            ],
        )
        caster = state.by_id(1)
        caster.chosen_letter, caster.yielded = "h", True
        runner_for(state).phase_final_movement([caster])
        self.assertEqual(hexes.distance(caster.position, (2, 0)), 3)

    def test_an_engaged_cast_may_shift_to_a_chosen_hex(self):
        state = duel_state()
        caster = state.by_id(1)
        runner_for(state).phase_initial_movement(
            [caster], choosing("r", 2, (0, 1), spell_key="shield")
        )
        self.assertEqual(caster.position, (0, 1))


class ChargeReachTest(TestCase):
    """#17 — movement.md: CHARGE ATTACK moves at "Jog or less"; a figure
    barred from jogging charges at its walk, and the policy prices the
    reach the engine moves."""

    def test_a_barred_jog_charges_within_the_walk(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, move_jog=0, move_walk=4),
                make_combatant(2, q=5, r=0, facing=3),
            ],
        )
        figure = state.by_id(1)
        self.assertEqual(movement.gait_allowance(figure, "jog"), 4)
        decision = policy.choose_option(state, figure)
        charge = next(c for c in decision.candidates if c.letter == "b")
        self.assertGreater(charge.score, 0)
        self.assertNotIn("beyond", charge.rationale)
        figure.chosen_letter, figure.chosen_target = "b", 2
        runner_for(state).move_towards_target(figure)
        self.assertTrue(combat_math.figures_adjacent(figure, state.by_id(2)))


class HthAgreementByGameMasterTest(TestCase):
    """tarmar-studio #867 — hand-to-hand-and-grappling.md, "Entering
    Hand-to-Hand": "... or they simply agree". Spencer, 2026-10-09: "a Game
    Master marks a battle, or a pair, as 'HTH by agreement'; players alone
    still need the engine's entry condition"."""

    def test_the_page_says_so(self):
        self.assertIn("or they\nsimply agree", HTH_PAGE)

    def test_a_listed_pair_agrees_both_ways_and_no_one_else(self):
        state = duel_state()
        # Beside the first and facing it: no entry condition between them.
        state.combatants.append(make_combatant(3, q=0, r=1, facing=2))
        first, second, third = state.by_id(1), state.by_id(2), state.by_id(3)
        self.assertIsNone(combat_math.hth_entry_reason(state, first, second))
        first.hth_agreed_with = [2]  # one list filled: the pair still agrees
        for actor, target in ((first, second), (second, first)):
            self.assertEqual(
                combat_math.hth_entry_reason(state, actor, target),
                combat_math.GAME_MASTER_AGREEMENT,
            )
        self.assertEqual(
            combat_math.GAME_MASTER_AGREEMENT, "a Game Master rules they agree"
        )
        # The third figure, beside the first, is listed by no one.
        self.assertTrue(combat_math.figures_adjacent(first, third))
        self.assertIsNone(combat_math.hth_entry_reason(state, first, third))
        self.assertIsNone(combat_math.hth_entry_reason(state, third, first))

    def test_it_is_checked_after_the_agreements_read_off_the_board(self):
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        first.weapon = second.weapon = WeaponState(damage="1d6-2")
        first.hth_agreed_with = [2]
        self.assertEqual(
            combat_math.hth_entry_reason(state, first, second), "both bare-handed"
        )

    def test_the_menu_and_the_engine_take_it(self):
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        self.assertNotIn("o", letters(state, 1))
        first.hth_agreed_with, second.hth_agreed_with = [2], [1]
        self.assertIn("o", letters(state, 1))
        first.weapon = WeaponState(damage="1d6-2")
        first.chosen_target = 2
        events = []
        runner_for(state, [[10], [3]], events).hth_strike(first)
        self.assertEqual(first.hth_with, [2])
        self.assertIn(
            "closes and strikes", events_of_type(events, "action")[0]["message"]
        )

    def test_a_snapshot_writes_it_only_when_it_names_someone(self):
        state = duel_state()
        plain = state.to_dict()
        self.assertNotIn("hth_agreed_with", plain["combatants"][0])
        self.assertEqual(BattleState.from_dict(plain).by_id(1).hth_agreed_with, [])
        state.by_id(1).hth_agreed_with = [2]
        restored = BattleState.from_dict(json.loads(json.dumps(state.to_dict())))
        self.assertEqual(restored.by_id(1).hth_agreed_with, [2])
        self.assertNotIn("hth_agreed_with", state.to_dict()["combatants"][1])

    def test_a_battle_with_none_replays_unchanged(self):
        """Every turn played from a JSON snapshot, which drops the empty
        list: the recorded v0.9.4 duels replay event for event, with
        tarmar-rules#4's STR damage term held at 0 as they predate it."""
        from tarmar_engine import engine

        from .replay_scenarios import (
            SCENARIOS,
            comparable,
            fixture_path,
            without_strength_damage,
        )
        from .test_engine import SeededStubRoller
        from .test_replay import _comparable

        for seed in (1, 2, 4):
            with self.subTest(seed=seed):
                state = SCENARIOS["duel"]()
                roller = SeededStubRoller(seed)
                events: list[dict] = []
                recorded = json.loads(fixture_path("duel", seed).read_text())
                with without_strength_damage():
                    while len(events) < len(recorded):
                        state = BattleState.from_dict(
                            json.loads(json.dumps(state.to_dict()))
                        )
                        engine.run_turn(
                            state, roller, events.append, policy.choose_option
                        )
                replayed = [comparable(event) for event in events][: len(recorded)]
                self.assertEqual(
                    [_comparable(event) for event in replayed],
                    [_comparable(event) for event in recorded],
                )


def pressed_from_two_sides() -> BattleState:
    """Fighter 1 with enemies 3 and 4 beside it, enemy 2 far off, and its
    teammate 5 beside it too."""
    return BattleState(
        arena_radius=8,
        combatants=[
            make_combatant(1, q=0, r=0, facing=0, team="near"),
            make_combatant(2, q=5, r=0, facing=3, team="far"),
            make_combatant(3, q=0, r=1, facing=4, team="far"),
            make_combatant(4, q=1, r=0, facing=3, team="far"),
            make_combatant(5, q=-1, r=1, facing=0, team="near"),
        ],
    )


class StepAwayFromTest(TestCase):
    """#62 — one public answer to whom a step away (n or v) steps from, read
    by the engine, the AI's forecast and a consuming game alike."""

    def test_a_disengage_leaves_every_enemy_beside_it_and_steps_from_the_first(
        self,
    ):
        state = pressed_from_two_sides()
        figure = state.by_id(1)
        left = movement.left_behind(state, figure, "n")
        self.assertEqual([enemy.combatant_id for enemy in left], [3, 4])
        threat = movement.step_away_from(state, figure, "n")
        assert threat is not None
        self.assertEqual(threat.combatant_id, 3)
        expected = movement.step_away_hex(state, figure, threat)
        assert expected is not None
        decision = policy.choose_option(state, figure)
        disengage = next(
            candidate for candidate in decision.candidates if candidate.letter == "n"
        )
        way = hexes.direction_name(figure.position, expected)
        self.assertIn(f"Step away to the {way} ", disengage.rationale)
        figure.chosen_letter = "n"
        events = []
        runner_for(state, [], events).execute_action(figure)
        self.assertEqual(figure.position, expected)
        self.assertEqual(figure.disengaged_from, [3, 4])
        self.assertIn(
            f"disengages one hex from {threat.name}",
            events_of_type(events, "movement")[0]["message"],
        )

    def test_a_break_away_steps_from_the_first_partner_in_hand_to_hand(self):
        state = pressed_from_two_sides()
        figure = state.by_id(1)
        in_hand_to_hand(state, 1, 4)
        in_hand_to_hand(state, 1, 3)
        in_hand_to_hand(state, 1, 2)  # not beside it: no partner to leave
        left = movement.left_behind(state, figure, "v")
        self.assertEqual([partner.combatant_id for partner in left], [4, 3])
        threat = movement.step_away_from(state, figure, "v")
        assert threat is not None
        self.assertEqual(threat.combatant_id, 4)
        expected = movement.step_away_hex(state, figure, threat)
        assert expected is not None
        decision = policy.choose_option(state, figure)
        break_away = next(
            candidate for candidate in decision.candidates if candidate.letter == "v"
        )
        way = hexes.direction_name(figure.position, expected)
        self.assertIn(f"Break away to the {way}: ", break_away.rationale)
        figure.chosen_letter = "v"
        events = []
        runner_for(state, [[2, 2, 2, 2]], events).execute_action(figure)
        self.assertEqual(figure.position, expected)
        self.assertEqual(
            events_of_type(events, "movement")[0]["payload"]["hth_ended"], [4, 3]
        )

    def test_a_partner_out_of_the_fight_is_not_stepped_from(self):
        state = pressed_from_two_sides()
        figure = state.by_id(1)
        in_hand_to_hand(state, 1, 4)
        in_hand_to_hand(state, 1, 3)
        state.by_id(4).alive = False
        threat = movement.step_away_from(state, figure, "v")
        assert threat is not None
        self.assertEqual(threat.combatant_id, 3)

    def test_a_held_figure_struggles_free_of_its_captor(self):
        state = pressed_from_two_sides()
        figure = state.by_id(1)
        in_hand_to_hand(state, 1, 3)
        in_hand_to_hand(state, 1, 4)
        figure.grappled_by, state.by_id(4).grappling = 4, 1
        self.assertEqual(
            [
                captor.combatant_id
                for captor in movement.left_behind(state, figure, "v")
            ],
            [4],
        )
        threat = movement.step_away_from(state, figure, "v")
        assert threat is not None
        self.assertEqual(threat.combatant_id, 4)

    def test_nobody_to_step_away_from(self):
        state = pressed_from_two_sides()
        figure = state.by_id(2)  # nobody beside it, in hand-to-hand with no one
        for letter in sorted(movement.STEP_OPTIONS):
            self.assertEqual(movement.left_behind(state, figure, letter), [])
            self.assertIsNone(movement.step_away_from(state, figure, letter))

    def test_only_the_step_options_have_an_answer(self):
        state = pressed_from_two_sides()
        with self.assertRaises(ValueError):
            movement.step_away_from(state, state.by_id(1), "j")


def hemmed_in(*open_directions: int) -> BattleState:
    """Fighter 1 face to face with enemy 2, teammates on every other hex
    beside it but those in ``open_directions``."""
    combatants = [
        make_combatant(1, q=0, r=0, facing=0, team="near"),
        make_combatant(2, q=1, r=0, facing=3, team="far"),
    ]
    for direction in range(1, 6):  # direction 0 is the enemy
        if direction in open_directions:
            continue
        q, r = hexes.add((0, 0), direction)
        combatants.append(
            make_combatant(10 + direction, q=q, r=r, facing=0, team="near")
        )
    return BattleState(arena_radius=6, combatants=combatants)


class NoStepNoDisengageTest(TestCase):
    """#85 — n DISENGAGE, "Move 1 hex any direction instead of attack", is
    offered only while a hex beside the figure is clear
    (movement.legal_destinations, the hexes the engine lets a step be placed
    at); with none it gave up the attack and logged "has nowhere to
    disengage to". The AI takes it only when the engine's own step, with no
    hex named (movement.step_away), has a hex to go to."""

    #: Fighter 1's back (west) and either flank, away from enemy 2 at east.
    BACK_AND_FLANKS = (3, 2, 4)

    def letters(self, state: BattleState) -> list[str]:
        decision = policy.choose_option(state, state.by_id(1))
        return [candidate.letter for candidate in decision.candidates]

    def test_a_figure_hemmed_in_is_not_offered_disengage(self):
        state = hemmed_in()
        figure = state.by_id(1)
        self.assertTrue(combat_math.is_engaged(state, figure))
        letters = self.letters(state)
        self.assertNotIn("n", letters)
        self.assertIn("j", letters)
        self.assertIn("k", letters)
        self.assertIsNone(movement.step_away(state, figure, "n"))

    def test_a_hurt_figure_hemmed_in_does_not_score_a_disengage(self):
        """The #90 review's case: the row scored 0.4 for a hurt figure."""
        state = hemmed_in()
        figure = state.by_id(1)
        figure.fatigue = 1
        self.assertLess(policy._hurt_fraction(figure), policy.HURT_THRESHOLD)
        self.assertNotIn("n", self.letters(state))

    def test_each_hex_back_or_to_a_flank_puts_the_row_back(self):
        for direction in self.BACK_AND_FLANKS:
            with self.subTest(direction=direction):
                state = hemmed_in(direction)
                figure = state.by_id(1)
                step = hexes.add(figure.position, direction)
                self.assertIn("n", self.letters(state))
                self.assertEqual(movement.step_away(state, figure, "n"), step)
                figure.chosen_letter = "n"
                runner_for(state).execute_action(figure)
                self.assertEqual(figure.position, step)

    def test_a_hex_beside_the_enemy_is_the_players_to_pick(self):
        """The two hexes left clear here are beside enemy 2 as well. The
        rules let a DISENGAGE step to any of them, so the row is offered;
        the engine's own step never goes there, so the AI does not take it,
        hurt or not, and a player who picks one of them steps there."""
        state = hemmed_in(1, 5)
        figure, enemy = state.by_id(1), state.by_id(2)
        figure.fatigue = 1  # hurt: the issue's 0.4 case
        free = movement.legal_destinations(state, figure, "n")
        self.assertEqual(free, {(1, -1), (0, 1)})
        for cell in free:
            self.assertTrue(hexes.is_adjacent(cell, enemy.position))
        decision = policy.choose_option(state, figure)
        disengage = next(c for c in decision.candidates if c.letter == "n")
        self.assertEqual(disengage.score, policy.PLAYER_ONLY_SCORE)
        self.assertIn("a player picks one of the 2 clear hexes", disengage.rationale)
        self.assertNotEqual(decision.chosen.letter, "n")
        self.assertIsNone(movement.step_away(state, figure, "n"))
        figure.chosen_letter, figure.chosen_destination = "n", (0, 1)
        runner_for(state).execute_action(figure)
        self.assertEqual(figure.position, (0, 1))

    def test_a_defend_worth_nothing_still_comes_before_a_players_step(self):
        """When DEFEND also scores 0, the tie keeps the AI off the player's
        DISENGAGE: k comes before n on the menu, and the pick keeps the first
        of equal scores. Here the figure is bare-handed, so it has no ATTACK,
        and enemy 2 holds a bow, so its menu has no blow to defend against:
        DEFEND is worth exactly 0."""
        state = hemmed_in(1, 5)
        figure, enemy = state.by_id(1), state.by_id(2)
        figure.weapon = replace(figure.weapon, item_id="", name="bare hands")
        enemy.weapon = replace(SMALL_BOW)
        decision = policy.choose_option(state, figure)
        scores = {
            candidate.letter: candidate.score for candidate in decision.candidates
        }
        self.assertEqual(scores, {"k": 0.0, "n": policy.PLAYER_ONLY_SCORE})
        self.assertEqual(policy.PLAYER_ONLY_SCORE, 0.0)
        self.assertIn(
            "(0.000 expected incoming damage", scores_rationale(decision, "k")
        )
        self.assertEqual(decision.chosen.letter, "k")

    def test_the_menu_flag_drops_only_the_disengage(self):
        situation = {
            "engaged": True,
            "prone": False,
            "has_missile": False,
            "has_spells": False,
            "has_melee_target": True,
        }
        offered = actions.legal_actions(**situation)
        self.assertIn("n", offered)
        self.assertEqual(
            actions.legal_actions(**situation, can_disengage=False),
            [letter for letter in offered if letter != "n"],
        )
