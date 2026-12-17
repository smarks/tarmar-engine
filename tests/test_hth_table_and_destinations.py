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
    retreat,
    weapons,
)
from tarmar_engine.dice import with_added_modifier
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.state import BattleState, GroundWeapon, WeaponState

from .test_battle_rules_pass import (
    BROADSWORD,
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

    def test_the_page_lists_t_u_v_x_and_the_cast(self):
        for row in (
            "| t      | HTH ATTACK  | Bare hands or dagger. Both get +4 to hit |",
            "| u      | DRAW DAGGER | Roll 3d6 ≤ DEX to ready dagger           |",
            "| v      | DISENGAGE   | Roll 4d6 ≤ DEX → stand, move to adjacent |",
            "| x      | SHEATHE WEAPON | Sling weapon in hand; hands free "
            "(takes turn) |",
            "|        | CAST SPELL  | Hands free (a weapon in hand drops, free) or "
            "no-gesture spell |",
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
        self.assertEqual(
            actions.legal_actions(
                engaged=True,
                prone=False,
                has_missile=False,
                has_spells=False,
                has_melee_target=True,
                in_hth=True,
                swings_in_close=True,
            ),
            ["t", "v", "j"],
        )

    def test_an_armed_figure_drops_its_sword_to_strike_or_swings_it(self):
        """Spencer's rulings on #116 (2026-12-08): to punch, a figure drops
        its sword first (free); otherwise it swings the sword at range zero,
        -4 to hit. Both are on its menu, and SHEATHE WEAPON (x) last."""
        state = in_hand_to_hand(duel_state())
        self.assertEqual(letters(state, 1), ["t", "v", "j", "x"])
        decision = policy.choose_option(state, state.by_id(1))
        strike = scores_rationale(decision, "t")
        self.assertIn("bare hands", strike)
        self.assertIn("the Broadsword dropped first", strike)
        self.assertIn("range zero (-4 to hit)", scores_rationale(decision, "j"))

    def test_a_dagger_in_hand_is_the_strike(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(1).weapon = DAGGER
        decision = policy.choose_option(state, state.by_id(1))
        self.assertIn("the Dagger", decision.chosen.rationale)

    def test_a_carried_dagger_may_be_drawn(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.spare_weapons = [DAGGER]
        self.assertEqual(letters(state, 1), ["t", "u", "v", "j", "x"])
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
        # Its broadsword is no HTH weapon: it strikes bare-handed once it has
        # dropped it, or swings it at range zero (#116).
        self.assertEqual(letters(state, 2), ["t", "v", "j", "x"])
        second.chosen_target = 1
        events = []
        runner_for(state, [[10], [3]], events).hth_strike(second)
        dropped = events_of_type(events, "status")[0]
        self.assertTrue(dropped["payload"][engine.DROPPED_TO_CLOSE])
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

    def test_casting_in_close_drops_a_weapon_for_a_spell_needing_hands(self):
        """'Hands free (a weapon in hand drops, free) or no-gesture spell':
        Spencer's ruling of
        2026-12-08 (tarmar-engine #116) has a weapon in hand dropped, free,
        for a cast that needs the caster's hands, so every cast is offered
        and the ones that need hands say so."""
        state = in_hand_to_hand(duel_state())
        caster = state.by_id(1)
        caster.intelligence = caster.wisdom = 14
        caster.mana = caster.max_mana = 10
        caster.spells = ["shield", "blur"]
        caster.spell_mastery = {"blur": 2}

        def casts():
            decision = policy.choose_option(state, caster)
            return {
                candidate.spell_key: candidate.rationale.startswith(
                    "The Broadsword dropped first, free: "
                )
                for candidate in decision.candidates
                if candidate.letter == "r"
            }

        self.assertEqual(casts(), {"shield": True, "blur": False})
        caster.weapon = WeaponState(damage="1d6-2")
        self.assertEqual(casts(), {"shield": False, "blur": False})  # hands free

    def test_no_weapon_attack_at_a_third_enemy_beside_it(self):
        """The open question on #19: a figure in hand-to-hand with one enemy
        is offered no j at a third. Coordinator's ruling under the standing
        rule (the page as written governs: the HTH table is the menu);
        Spencer may overrule. The swing at range zero that #116 adds is aimed
        at its partner alone."""
        state = in_hand_to_hand(duel_state())
        state.combatants.append(make_combatant(3, q=0, r=1, facing=5))
        self.assertTrue(combat_math.figures_adjacent(state.by_id(1), state.by_id(3)))
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(
            {c.target_id for c in decision.candidates if c.letter == "j"}, {2}
        )
        state.by_id(1).weapon = DAGGER
        self.assertNotIn("j", letters(state, 1))

    def test_down_in_hand_to_hand_the_table_still_rules(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(1).prone = True
        self.assertEqual(letters(state, 1), ["t", "v", "j", "x"])

    def test_a_cast_in_close_drops_the_weapon_first(self):
        """'CAST SPELL — Hands free (a weapon in hand drops, free) or no-gesture
        spell', held by the
        engine as well as the menu: a weapon in hand is dropped, free, and
        the spell cast (Spencer's ruling of 2026-12-08, tarmar-engine #116);
        a no-gesture spell drops nothing."""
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
        runner_for(state, [[3, 3, 3]], events).execute_action(caster)
        self.assertTrue(events[0]["payload"][engine.DROPPED_TO_CAST])
        self.assertEqual(caster.weapon.item_id, "")
        self.assertEqual(
            events_of_type(events, "roll")[0]["payload"]["purpose"], "casting"
        )
        caster.weapon = replace(BROADSWORD)
        caster.mana = 10
        caster.spell_mastery = {"fire_missile": 2}
        events = []
        runner_for(state, [[3, 3, 3]], events).execute_action(caster)
        self.assertEqual(events[0]["payload"]["purpose"], "casting")
        self.assertEqual(caster.weapon.name, "Broadsword")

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
    hand-to-hand with its Broadsword in hand, every other choice the AI's
    own. Once the sword is lost the Fighter plays as the AI does: a held
    course is a course with the weapon it is a choice about, and a Fighter
    held to rolling free with nothing to free for, or to punching once it
    may draw or charge in with a dagger, would measure the hold, not the
    course (tarmar-engine #116)."""

    def choose(state, actor):
        decision = policy.choose_option(state, actor)
        if (
            actor.combatant_id == 1
            and actor.hth_with
            and weapons.holds_weapon_unusable_in_close(actor)
        ):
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


def swing_runs_in_close(build, seeds, turn_limit=SEEDED_FIGHT_TURNS):
    """Whole seeded fights of the pair ``build`` makes, the AI on both sides:
    the longest run of turns either figure swings a weapon in hand-to-hand,
    the blow it made carrying :data:`.engine.RANGE_ZERO_TO_HIT_KEY` (a
    weapon that is no dagger swung at range zero, −4); and the most turns a
    fight took.

    Spencer's ruling 12 of 2026-12-08 on tarmar-engine #116 accepts long
    runs of such swings, so the callers pin today's longest rather than
    none: a run that grows past it is the AI swinging on where it once
    struck or broke away. Before the ruling this counted bare-handed
    strikes made with a weapon in hand (tarmar-engine #64's symptom), which
    hand-to-hand's free hands (rulings 1 and 2) made impossible, so it
    passed by construction."""
    longest_run = most_turns = 0
    for seed in range(seeds):
        state = build()
        first, second = state.by_id(1), state.by_id(2)
        roller = SeededStubRoller(seed)
        runs = {first.name: 0, second.name: 0}
        turns = 0
        while first.active and second.active and turns < turn_limit:
            turns += 1
            events = []
            engine.run_turn(state, roller, events.append, policy.choose_option)
            swung = {
                event["actor"]
                for event in events_of_type(events, "action")
                if engine.RANGE_ZERO_TO_HIT_KEY in (event.get("payload") or {})
            }
            for name in runs:
                runs[name] = runs[name] + 1 if name in swung else 0
                longest_run = max(longest_run, runs[name])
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
        # 24.027), where its blow in close, the Broadsword swung at range zero
        # at -4 to hit (0.985, Spencer's rulings on tarmar-engine #116), takes
        # 40.609; the bare-handed strike's 0.466 took 85.837. The archer's
        # Small Bow gains the same +1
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
            "in close deals 40 in 40.609 turns, no more, so the rate stands: "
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
        """The weaker the partner, the sooner the blow in close fells it, and
        the less the turns rolling to get free are worth. The swordsman's
        blow in close is its Broadsword swung at range zero, -4 to hit
        (0.985 a turn; Spencer's rulings of 2026-12-08, tarmar-engine #116),
        and against an archer with 3, 4 or 8 Fatigue the AI swings it rather
        than break away (at 8, 8.122 turns swinging against a break-away
        scored 0.813 to the swing's 0.985).

        Whole fights bear it out at all three: over 100 seeds a DEX 10
        swordsman holding to its swing (j) fells the archer in 7.77, 8.15
        and 10.07 turns, and holding to breaking away (v) in 9.48, 9.75 and
        12.44. It fells it in 97 fights or more on each course. Dropping the
        sword to punch (t) takes 11.24, 12.82 and 15.15, and fells it in 85,
        82 and 68.
        (All are shorter since a push parts the two, tarmar-studio #385: the
        sword swung free of close combat has no -4.)

        The swordsman is held to its course only while its Broadsword is in
        hand (:func:`holding_to`): once it has lost it, a fumble's drop or
        the archer's taking it up, it plays as the AI does."""
        for fatigue in (3, 4, 8):
            with self.subTest(fights_at_fatigue=fatigue):
                struck, struck_fights = mean_turns_to_fell_the_archer(fatigue, "j")
                escaped, escaped_fights = mean_turns_to_fell_the_archer(fatigue, "v")
                self.assertLess(struck, escaped)
                self.assertGreaterEqual(min(struck_fights, escaped_fights), 97)
            with self.subTest(fatigue=fatigue):
                state = fighter_and_archer(fighter_dexterity=10)
                state.by_id(2).fatigue = fatigue
                decision = policy.choose_option(state, state.by_id(1))
                self.assertEqual(decision.chosen.letter, "j")

    def test_the_archer_strikes_while_the_swordsman_rolls_free(self):
        """Breaking away frees the Broadsword, and the swordsman closes
        again at once, so the forecast credits the archer two shots, the one
        it looses the turn it is free and its one last shot, and next to
        nothing after: 0.89 against the 10.964 its strikes would deal in
        the 40.609 turns the fight in close would last, the swordsman
        swinging its Broadsword at range zero there (tarmar-engine #116).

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
        self.assertIn("0.89 / 40.609 = 0.022", scores_rationale(decision, "v"))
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
        nearly twice as long and deals more. The forecast counts both now, and the
        archer breaks away: its rate once free is no less than its strike's,
        and scaled up by how much further it gets.

        The archer at STR 11, +0 on the shared ladder (tarmar-rules#4),
        rolls 1d6-1 with its Small Bow and keeps up less than its fists do,
        0.346 a turn against 0.499. It gets further all the same, so its
        strike's rate is the one scaled up, and it leaves too. Over 200
        seeds the STR 12 archer won 142 fights (91 held to its strike, 141
        held to breaking away) and the STR 11 archer 95 (80 and 100),
        measured before the knife fighter could charge back into
        hand-to-hand (tarmar-engine #116)."""
        knife_fighter = {
            "weapon": DAGGER,
            "armour_tier": "Light",
            "stops": 2,
            "fatigue": 12,
            "movement_modifier": 1,
        }
        for strength, kept_up, share, score in (
            (12, 0.499, 1.541, 0.769),
            (11, 0.346, 1.246, 0.622),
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
                # In close it falls first, in 15.601 turns; free, in 28.052:
                # the knife fighter's closing blow is its CHARGE ATTACK into
                # hand-to-hand (tarmar-engine #116).
                self.assertEqual(forecast.fight_turns_in_close, 15.601)
                self.assertEqual(forecast.damage_dealt_in_close, 7.785)
                self.assertEqual(forecast.turns_until_felled, 28.052)
                self.assertTrue(forecast.gets_further)
                self.assertEqual(forecast.share, share)
                self.assertEqual(forecast.scored_rate, 0.499)
                self.assertEqual(scores(decision), {"t": 0.499, "v": score, "x": 0.0})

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
        lower movement modifier than you"): it charges back into
        hand-to-hand the turn the swordsman is free, and DEX 12 to its 10 it
        acts first, so the swing the swordsman chose is made at range zero,
        -4 to hit (Spencer's rulings of 2026-12-08, tarmar-engine #116).
        Breaking away buys one free turn and that swing for every stretch of
        rolling, and the swordsman swings at range zero in close instead.
        (Before #116 the partner closed only on a turn it moved first, and
        the forecast gave the sword 1.583 free turns of swings, 0.454 a
        turn.) A partner no faster has none and steps back inside the sword
        instead, past a free attack (tarmar-studio #369), so the swordsman
        still swings where it is. One with a sword of its own has neither,
        stays out, and is broken away from."""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "fatigue": 12,
        }
        swordsman = {**brawler, "weapon": replace(BROADSWORD)}
        for partner, modifier, resumes, steps_in, chosen in (
            (brawler, 1, True, False, "j"),
            (brawler, 0, True, True, "j"),
            (swordsman, 0, False, False, "v"),
        ):
            with self.subTest(weapon=partner["weapon"], movement_modifier=modifier):
                state = held_pair(
                    {"dexterity": 10}, {**partner, "movement_modifier": modifier}
                )
                decision = policy.choose_option(state, state.by_id(1))
                forecast = break_away_forecast(state)
                self.assertEqual(forecast.resumes, resumes)
                self.assertEqual(forecast.partner_entry is not None, steps_in)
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
            # The Broadsword's 2d6 with STR 12's +1 (tarmar-rules#4), swung at
            # range zero: 0.985 a turn.
            "Once free, Figure's own menu plays CHARGE ATTACK (2.255), then "
            "CHARGE ATTACK, until Partner takes them back into hand-to-hand, "
            "which moves before them 0.583 of the time, and Partner acts before "
            "them, so a swing they have chosen as the pair close again is made at "
            "range zero, -4 to hit: 1.000 free turns, 0.985 dealt and 1.271 "
            "taken in them, in every 1.000 + 6.289 = 7.289, so 0.135 dealt and "
            "1.271 taken a turn",
            resuming.rationale("Break away"),
        )

    def test_a_swordsman_in_plate_swings_in_close_rather_than_roll(self):
        """A DEX 10 swordsman in plate held by a faster bare-handed partner
        whose fists scarcely touch plate. The partner charges back into
        hand-to-hand the turn the swordsman is free (tarmar-engine #116), and
        DEX 12 to its 10 acts first, so a swing chosen that turn is made at
        range zero. Its Broadsword swung at range zero, -4 to hit, deals
        0.985 a turn in close (Spencer's rulings of 2026-12-08), more than
        breaking away buys (0.652) and twice its fists (0.466), and it swings.

        The bound that once sent it rolling (BREAK_AWAY_STALL_TURNS) guards
        against a weapon left idle while its holder punches (tarmar-engine
        #64); a figure swinging its weapon in close is using it, and the
        forecast alone weighs getting free. Over 100 seeds of whole fights
        to 150 turns, the AI on both sides, the swordsman wins 88 and loses
        12, every fight ends inside 150 turns (mean 51.9), and it rolls 0.8
        turns a fight; at v0.9.30, punching beside its sword, it won 75,
        lost 25, one fight ran to 150 (mean 51.5), and it rolled 5.5 turns a
        fight and punched with its sword in hand for up to 36 turns running.

        Over 30 seeds the longest run of swings in close is 73 turns
        (measured for v4 on 2026-12-08), a run Spencer's ruling 12 accepts.
        It is pinned at no more than 80: a fight dragged on by the AI
        swinging where it once broke away or struck would pass it, and a
        swing that never ended would run to the 150-turn bound. It must also
        be above 0, so a metric that stopped seeing swings fails too.
        """
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        state = held_pair({**PLATE, "dexterity": 10}, brawler)
        decision = policy.choose_option(state, state.by_id(1))
        forecast = break_away_forecast(state)
        self.assertTrue(forecast.swings_in_close)
        self.assertEqual(forecast.strike_in_close, 0.985)
        self.assertEqual(forecast.partner_later_plays[0].option, "DEFEND")
        self.assertTrue(forecast.resumes)
        self.assertTrue(forecast.partner_strikes_first)
        self.assertEqual(forecast.free_turns_before_resuming, 1.0)
        self.assertEqual(forecast.play_before_resuming, 0.985)
        self.assertGreater(forecast.fight_turns_in_close, policy.BREAK_AWAY_STALL_TURNS)
        self.assertFalse(forecast.stalls_in_close)
        self.assertEqual(forecast.score, forecast.forecast_score)
        self.assertLess(forecast.score, forecast.strike_in_close)
        self.assertEqual(decision.chosen.letter, "j")
        self.assertEqual(decision.chosen.score, 0.985)
        longest_run, most_turns = swing_runs_in_close(
            lambda: held_pair({**PLATE, "dexterity": 10}, brawler), 30, 150
        )
        self.assertGreater(longest_run, 0)
        self.assertLessEqual(longest_run, 80)
        self.assertLess(most_turns, 150)

    def test_a_fight_in_close_that_would_drag_on_is_left(self):
        """The same pair, the swordsman's Broadsword slung and its hands
        empty: it has no swing in close, and its fists take 86 turns to
        fell the partner. A partner that charges back in the turn it is free
        leaves the forecast nothing for each stretch of rolling (it readies
        the sword the turn it is free). Past BREAK_AWAY_STALL_TURNS, with a
        weapon worth twice its strike to get free for, it breaks away all
        the same, just above its strike: a figure punching for dozens of
        turns with a sword to hand is the defect tarmar-engine #64 names."""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        slung = {"weapon": WeaponState(), "spare_weapons": [make_combatant().weapon]}
        state = held_pair({**PLATE, "dexterity": 10, **slung}, brawler)
        decision = policy.choose_option(state, state.by_id(1))
        forecast = break_away_forecast(state)
        self.assertFalse(forecast.swings_in_close)
        self.assertTrue(forecast.resumes)
        self.assertEqual(forecast.first_play.option, "READY WEAPON")
        self.assertEqual(forecast.free_turns_before_resuming, 1.0)
        self.assertEqual(forecast.play_before_resuming, 0.0)
        self.assertLess(forecast.forecast_score, forecast.stall_score)
        self.assertGreater(
            forecast.fight_turns_in_close, 2 * policy.BREAK_AWAY_STALL_TURNS
        )
        self.assertTrue(forecast.better_weapon_to_free)
        self.assertTrue(forecast.stalls_in_close)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertEqual(
            decision.chosen.score,
            policy.round_score(forecast.strike_in_close + policy.BREAK_AWAY_STALL_EDGE),
        )
        # The bare-handed strike takes no STR bonus (tarmar-rules#4).
        self.assertIn(
            "Figure deals nothing = 0.000. But the fight in close would last "
            "85.837 turns, past 40, and Figure has a weapon worth twice their "
            "strike or more a turn, so breaking away is put just above their "
            "strike: 0.466 + 0.050 = 0.516",
            decision.chosen.rationale,
        )

    def test_the_bound_is_the_turns_the_fight_in_close_would_last(self):
        """The same bare-handed figure, its sword slung, strikes for 0.466 a
        turn: a partner with 18 Fatigue falls in 39 turns, inside the bound,
        so it strikes; one with 19 takes 41, past it, and it breaks away.
        (12 and 13 Fatigue at the 0.316 a turn its fists were forecast
        before tarmar-engine #65; a swordsman with its sword in hand, which
        it swings in close since #116, is no longer held by the bound.)"""
        brawler = {
            "weapon": WeaponState(),
            "armour_tier": "Light",
            "stops": 2,
            "movement_modifier": 1,
        }
        slung = {"weapon": WeaponState(), "spare_weapons": [make_combatant().weapon]}
        self.assertEqual(policy.BREAK_AWAY_STALL_TURNS, 40)
        for fatigue, stalls, chosen in ((18, False, "t"), (19, True, "v")):
            with self.subTest(partner_fatigue=fatigue):
                state = held_pair(
                    {**PLATE, "dexterity": 10, **slung},
                    {**brawler, "fatigue": fatigue},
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
        # The #38 fighter with its Broadsword slung and its hands empty: the
        # fight in close would drag, and breaking away scores what the
        # forecast makes it, far above the strike.
        state = fighter_and_archer(fighter_dexterity=10, fighter_weapon=WeaponState())
        state.by_id(1).spare_weapons = [make_combatant().weapon]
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
        while the dagger is in hand, and a figure breaks away about 1.6
        times a whole seeded fight. A push parts the pair too (tarmar-studio
        #385) and is not counted: nobody rolled to get free."""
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
            turns = 0
            while first.active and second.active and turns < 150:
                turns += 1
                events: list[dict] = []
                engine.run_turn(state, roller, events.append, policy.choose_option)
                partings += sum(
                    "disengages from hand-to-hand" in event["message"]
                    for event in events
                )
        self.assertLess(partings / fights, 2)

    def test_a_weapon_is_worth_rolling_for_at_twice_the_strike(self):
        """The #38 fighter, its hands empty, strikes for 0.466 in close. A
        club slung whose blow at the archer forecasts 0.837 a turn once free,
        short of twice that, is not one the bound sends it rolling for; one
        that forecasts 0.940 is. (Both forecasts pay on their own account
        here: this is the bound's test of the weapon, not the choice.) The
        clubs are one lower than the blows they roll: the fighter's STR 12
        adds +1 (tarmar-rules#4), so they roll 1d8-1 and 2d4-1. The clubs are
        slung, not in hand: a club in hand swings at range zero in close
        (tarmar-engine #116), and a figure swinging its weapon is not held
        by the bound at all."""
        self.assertEqual(policy.BREAK_AWAY_BETTER_WEAPON_FACTOR, 2.0)
        for damage, blow, better in (("1d8-2", 0.837, False), ("2d4-2", 0.94, True)):
            with self.subTest(damage=damage):
                club = WeaponState(
                    item_id="club", name="Club", weapon_class="Striking", damage=damage
                )
                state = fighter_and_archer(
                    fighter_dexterity=10, fighter_weapon=WeaponState()
                )
                fighter, archer = state.by_id(1), state.by_id(2)
                fighter.spare_weapons = [club]
                self.assertEqual(
                    policy._attack_forecast(
                        replace(fighter, weapon=club, hth_with=[]),
                        archer,
                        ranged=False,
                        next_turn=True,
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
        self.assertEqual(scores(decision), {"t": 0.0, "v": 0.0, "j": 0.0, "x": 0.0})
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
        the fighter long before, so however long the fight in close would
        last, it strikes. At DEX 6 it lives to get free, and rolls. (The
        line was between DEX 4 and 5 while the archer's fists forecast half
        what they deal, tarmar-engine #65.) The fighter's Broadsword is
        slung and its hands empty: with the sword in hand it swings at range
        zero in close (tarmar-engine #116) and the bound does not apply."""
        for dexterity, lives, chosen in ((5, False, "t"), (6, True, "v")):
            with self.subTest(dexterity=dexterity):
                state = fighter_and_archer(
                    fighter_dexterity=dexterity, fighter_weapon=WeaponState()
                )
                state.by_id(1).spare_weapons = [make_combatant().weapon]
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
        every fight with a run of a dozen bare-handed strikes.

        Free, each one's menu now charges and then swings (tarmar-engine
        #88). In close each swings its Broadsword at range zero, -4 to hit
        (Spencer's rulings of 2026-12-08, tarmar-engine #116): 0.517 a turn
        through plate against fists' 0.082, and the fight in close lasts 23
        turns, inside the bound. The quicker of the two fells the other
        first free, and breaks away on that forecast; the slower trades
        worse blows free than in close and swings. Every seeded fight ends.
        Over 30 seeds the longest run of swings in close is 14 turns
        (measured for v4 on 2026-12-08; Spencer's ruling 12 accepts such
        runs), pinned at no more than 18: 23 turns is the forecast's fight in
        close, so a pair that stopped breaking away and swung it out would
        pass the pin."""

        def build():
            return held_pair(
                {**PLATE, "dexterity": 10, "fatigue": 12},
                {**PLATE, "fatigue": 12},
            )

        state = build()
        for figure, chosen in zip(state.combatants, ("j", "v"), strict=True):
            forecast = break_away_forecast(state, figure.combatant_id)
            self.assertEqual(forecast.first_play.option, "CHARGE ATTACK")
            self.assertEqual(forecast.later_play.option, "ATTACK")
            self.assertGreater(forecast.later_play.rate, 0.0)
            self.assertTrue(forecast.swings_in_close)
            self.assertEqual(forecast.strike_in_close, 0.517)
            self.assertLess(
                forecast.fight_turns_in_close, policy.BREAK_AWAY_STALL_TURNS
            )
            self.assertFalse(forecast.stalls_in_close)
            decision = policy.choose_option(state, figure)
            self.assertEqual(decision.chosen.letter, chosen)
        slower, quicker = (
            break_away_forecast(state, figure_id) for figure_id in (1, 2)
        )
        self.assertTrue(quicker.fells_partner_first)
        self.assertEqual(quicker.score, quicker.forecast_score)
        self.assertGreater(quicker.forecast_score, quicker.strike_in_close)
        self.assertTrue(slower.held_to_the_fight_in_close)
        self.assertLess(slower.forecast_score, slower.strike_in_close)
        self.assertEqual(slower.score, slower.forecast_score)
        # Every fight ends; the longest over these seeds, 68 turns, is two
        # swordsmen in plate trading swings out of close.
        longest_run, most_turns = swing_runs_in_close(build, 30, LONG_FIGHT_TURNS)
        self.assertGreater(longest_run, 0)
        self.assertLessEqual(longest_run, 18)
        self.assertLess(most_turns, LONG_FIGHT_TURNS)

    def test_a_swing_through_plate_counts_once_its_own_menu_makes_it(self):
        """tarmar-engine #64 review: a hurt swordsman in plate held by a
        knife fighter in plate. Its swing forecasts so little that, free,
        its own menu moved and then stepped away instead, so the forecast
        made breaking away worth nothing and it left on the bound alone.

        Its menu now charges from the hex it steps to, hurt or not
        (tarmar-engine #88). The knife fighter charges back into
        hand-to-hand the turn the swordsman is free (tarmar-engine #116), so
        the forecast is one free turn for each stretch of rolling (1.417
        before #116, when it closed only on a turn it moved first); DEX 13
        to the knife fighter's 12, the swordsman swings first, and its swing
        is made. That is more than fists that do next to nothing through
        plate, and once it broke away on the forecast's own figure. Since
        #116 its Broadsword swings in close too, at range zero, -4 to hit
        (0.517 a turn through plate), more than breaking away buys, and it
        swings there."""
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
                self.assertTrue(forecast.partner_first_plays[0].strikes_in_close)
                self.assertFalse(forecast.partner_strikes_first)
                caught = forecast.partner_moves_first_chance
                self.assertEqual(forecast.free_turns_before_resuming, 1.0)
                self.assertEqual(
                    forecast.play_before_resuming,
                    policy.round_score(
                        policy.product_of(
                            policy.round_score(1 - caught), forecast.first_play.damage
                        )
                        + policy.product_of(caught, forecast.later_play.damage)
                    ),
                )
                self.assertTrue(forecast.fells_partner_first)
                self.assertTrue(forecast.swings_in_close)
                self.assertGreater(forecast.forecast_score, scores(decision)["t"])
                self.assertLess(forecast.forecast_score, forecast.strike_in_close)
                self.assertEqual(forecast.score, forecast.forecast_score)
                self.assertFalse(forecast.stalls_in_close)
                self.assertEqual(decision.chosen.letter, "j")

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
        left against an unarmoured figure with 40 and a sword slung. In
        close the partner's bare hands scarcely touch it, and its own
        Broadsword swung at range zero (Spencer's rulings of 2026-12-08,
        tarmar-engine #116) fells the partner in 25 turns; free, the partner
        readies its sword, and the fight is won narrowly. It trades worse
        blows free and does not win with room, so it stays and swings. With
        all 40 Fatigue it wins with room, and breaks away.

        (The partner held its sword in hand until #116; now a sword in hand
        swings at range zero in close too, which is no longer the fight in
        close this test is about, so it is slung. The pair was pinned at 8
        Fatigue before tarmar-engine #65 counted the natural 20's whole
        share.)"""
        slung = {"weapon": WeaponState(), "spare_weapons": [make_combatant().weapon]}
        for fatigue, chosen, with_room in ((12, "j", False), (40, "v", True)):
            with self.subTest(fatigue=fatigue):
                state = held_pair({**PLATE, "fatigue": fatigue}, slung)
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
        would deal by then is more a turn than its swing in close, and it
        still stays: only the damage of the first half of those turns
        counts, against the turns the fight in close lasts. (The partner has
        30 Fatigue and its sword slung here: the swing at range zero fells
        it in 25 turns, inside the bound.)"""
        slung = {"weapon": WeaponState(), "spare_weapons": [make_combatant().weapon]}
        state = held_pair({**PLATE, "fatigue": 5}, {"fatigue": 30, **slung})
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "j")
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
            f"does not fell {forecast.partner} within half the turns "
            f"{forecast.figure} stands. "
            f"So only the {policy._amount_text(forecast.counted_damage)} "
            f"{forecast.figure} deals in the first ",
            scores_rationale(decision, "v"),
        )

    def test_the_win_margin_is_named_in_words(self):
        """The share of the turns a figure stands that it must fell its
        partner in, as the rationale says it: all, half, a third, a quarter,
        and a percentage to three figures for a margin with no word."""
        whole = "the turns Figure stands"
        for divisor, said in (
            (1.0, "all the turns Figure stands"),
            (2.0, "half the turns Figure stands"),
            (3.0, "a third of the turns Figure stands"),
            (4.0, "a quarter of the turns Figure stands"),
            (2.5, "40% of the turns Figure stands"),
            (6.0, "16.7% of the turns Figure stands"),
            (8.0, "12.5% of the turns Figure stands"),
        ):
            with self.subTest(divisor=divisor):
                self.assertEqual(policy._share_text(divisor, whole), said)

    def test_a_win_margin_of_no_share_is_refused_by_name(self):
        for divisor in (0.0, -2.0):
            with self.subTest(divisor=divisor):
                with self.assertRaisesRegex(ValueError, "BREAK_AWAY_WIN_MARGIN"):
                    policy._share_text(divisor, "the turns Figure stands")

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
            "blow while they do, so the pair part in an expected 1.789 turns",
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
        it swings at range zero while it can (tarmar-engine #116); with 29
        it lives to swing free. (4.339 a turn and a line between 27 and 28
        before tarmar-engine #65.)"""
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
        self.assertEqual(decision.chosen.letter, "j")
        self.assertIn("Fighter (28 Fatigue) falls in", scores_rationale(decision, "v"))
        self.assertIn("before they are free = 0.000", scores_rationale(decision, "v"))

    def test_a_figure_that_can_never_get_free_scores_nothing(self):
        # 4d6 never rolls 3 or less.
        state = fighter_and_archer(fighter_dexterity=3)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "j")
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
        a weapon its holder's menu would take up and swing is worth getting
        free for. The maul is slung: in hand it would swing at range zero in
        close (tarmar-engine #116), and the fight in close would end."""
        state = fighter_and_archer(fighter_dexterity=10, archer_stops=20)
        fighter = state.by_id(1)
        fighter.stops = 20
        fighter.weapon = WeaponState()
        fighter.spare_weapons = [
            WeaponState(
                item_id="maul", name="Maul", weapon_class="Striking", damage="3d6+12"
            )
        ]
        decision = policy.choose_option(state, fighter)
        self.assertEqual(scores(decision)["t"], 0.0)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertIn(
            "Striking in close deals nothing, however long it lasts, no more, "
            "so the rate stands",
            decision.chosen.rationale,
        )

    def test_the_losing_side_of_a_stalemate_leaves_it_if_it_would_swing(self):
        """Two figures in armour no bare hand gets through, each with a maul
        slung. The weaker falls first once free, but in close it deals
        nothing for ever, so it breaks away as the stronger does: an end to
        the fight is preferred to none. (Accepted in review of
        tarmar-engine #64.) A figure with no weapon at all deals nothing
        either way, and stays.

        Until tarmar-engine #116 the mauls were in hand. A maul in hand now
        swings at range zero in close, -4 to hit (Spencer's rulings of
        2026-12-08), and gets through: that is no stalemate."""
        armour = {"armour_tier": "Heavy", "stops": 20}

        def maul(bonus):
            return WeaponState(
                item_id="maul",
                name="Maul",
                weapon_class="Striking",
                damage=f"3d6+{bonus}",
            )

        state = held_pair(
            {**armour, "weapon": WeaponState(), "spare_weapons": [maul(16)]},
            {**armour, "weapon": WeaponState(), "spare_weapons": [maul(22)]},
        )
        state.by_id(1).dexterity = 10
        weaker = break_away_forecast(state, 1)
        self.assertEqual(weaker.strike_in_close, 0.0)
        self.assertEqual(weaker.blows_taken_in_close, 0.0)
        self.assertFalse(weaker.fells_partner_first)
        self.assertEqual(weaker.fight_turns_in_close, math.inf)
        for figure in state.combatants:
            decision = policy.choose_option(state, figure)
            self.assertEqual(decision.chosen.letter, "v")
            self.assertIn(
                "But the fight in close would never end, past 40",
                scores_rationale(decision, "v"),
            )
        state.by_id(1).spare_weapons = []
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(scores(decision), {"t": 0.0, "v": 0.0})
        self.assertEqual(decision.chosen.letter, "t")
        in_hand = held_pair(
            {**armour, "weapon": maul(16), "dexterity": 10},
            {**armour, "weapon": maul(22)},
        )
        swinging = break_away_forecast(in_hand, 1)
        self.assertTrue(swinging.swings_in_close)
        self.assertGreater(swinging.strike_in_close, 0.0)
        self.assertLess(swinging.fight_turns_in_close, math.inf)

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
        # The archer's fists, and the second partner's Broadsword swung at
        # range zero, -4 to hit (tarmar-engine #116).
        self.assertEqual(forecast.partner_blows_in_close, (0.27, 0.885))
        self.assertEqual(forecast.blows_taken_in_close, 1.155)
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
                movement.LEAVES_TARGET,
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
            "Fighter 1 runs 5 hexes, ending 5 hexes north-west of their start",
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


#: A CHARGE ATTACK ending in an HTH strike (tarmar-engine #116).
CHARGE_HTH = actions.CHARGE_HTH_OPTION


def charge_board(figure_at, figure_facing, weapon=DAGGER, **figure_fields):
    """A figure (id 1) holding ``weapon`` and a swordsman (id 2) at the
    middle of an open board, facing east, away from any figure west of it."""
    figure = make_combatant(
        1,
        name="Figure",
        q=figure_at[0],
        r=figure_at[1],
        facing=figure_facing,
        weapon=replace(weapon),
        **figure_fields,
    )
    swordsman = make_combatant(2, name="Swordsman", q=0, r=0, facing=0)
    return BattleState(arena_radius=12, combatants=[figure, swordsman])


def figure_takes(letter, target_id=2):
    """The Figure takes ``letter`` at ``target_id``, as a player may; the
    Swordsman stands where it is, facing as it faced: it dodges, or engaged
    by then, defends."""

    def choose(state, actor):
        if actor.combatant_id == 1:
            return choosing(letter, target_id)(state, actor)
        decision = policy.choose_option(state, actor)
        decision.chosen = next(
            candidate
            for candidate in decision.candidates
            if candidate.letter in ("c", "k")
        )
        return decision

    return choose


def figure_plays_the_ai(state, actor):
    """The AI's choice for the Figure; the Swordsman stands where it is."""
    if actor.combatant_id == 1:
        return policy.choose_option(state, actor)
    return figure_takes("c")(state, actor)


class ChargeIntoHandToHandTest(TestCase):
    """tarmar-engine #116 — action-options.md's row b, CHARGE ATTACK, is "Jog
    or less" ending in a "Melee attack, or CHARGE ATTACK (HTH): strike with
    bare hands or dagger". Spencer's ruling of
    2026-12-08: the HTH is a strike with bare hands or a dagger, under the
    entry conditions an HTH ATTACK (t) needs, not a grapple. It is its own
    option under b, CHARGE ATTACK (HTH)."""

    def test_the_page_gives_the_charge_either_ending(self):
        self.assertIn(
            "| b      | CHARGE ATTACK  | Jog or less  | Melee attack, or CHARGE "
            "ATTACK (HTH): strike with bare hands or dagger |",
            OPTIONS_PAGE,
        )
        self.assertEqual(actions.option_name(CHARGE_HTH), "CHARGE ATTACK (HTH)")
        self.assertEqual(actions.CHARGE_OPTIONS, frozenset({"b", CHARGE_HTH}))

    def test_it_jogs_at_its_target_and_takes_no_hex(self):
        state = charge_board((-3, 0), 0)
        figure = state.by_id(1)
        self.assertEqual(movement.option_gait(CHARGE_HTH), "jog")
        self.assertEqual(movement.option_gait(actions.yield_key(CHARGE_HTH)), "jog")
        self.assertNotIn(CHARGE_HTH, movement.PLACED_GAITS)
        self.assertEqual(movement.placement(state, figure, CHARGE_HTH), "")
        self.assertEqual(movement.legal_destinations(state, figure, CHARGE_HTH), set())

    def test_offered_where_an_entry_condition_holds_from_the_hex_it_ends_in(self):
        """Behind the swordsman the jog comes up in its rear, and the charge
        is offered for that reason; in front of it no condition holds where
        the jog ends, and it is not. Neither figure is beside the other, so
        the condition is the arrival hex's, not the start's."""
        behind = charge_board((-3, 0), 0)
        in_front = charge_board((3, 0), 3)
        for state in (behind, in_front):
            self.assertIsNone(
                combat_math.hth_entry_reason(state, state.by_id(1), state.by_id(2))
            )
        charge = next(
            candidate
            for candidate in policy.choose_option(behind, behind.by_id(1)).candidates
            if candidate.letter == CHARGE_HTH
        )
        self.assertEqual(charge.target_id, 2)
        self.assertIn(
            "Charge Swordsman: in close (from their rear) with the Dagger",
            charge.rationale,
        )
        self.assertNotIn(CHARGE_HTH, letters(in_front, 1))
        self.assertIn("b", letters(in_front, 1))

    def test_priced_as_the_strike_from_where_the_jog_ends(self):
        """The price is the HTH ATTACK's from the arrival hex: the copy of
        the figure standing where the engine's jog ends, struck from there."""
        state = charge_board((-3, 0), 0)
        figure, swordsman = state.by_id(1), state.by_id(2)
        approach = movement.default_approach(state, figure, CHARGE_HTH, swordsman)
        (q, r), facing = approach.route[-1]
        arrived = replace(figure, q=q, r=r, facing=facing)
        expected, _rationale = policy._hth_strike_forecast(state, arrived, swordsman)
        charge = next(
            candidate
            for candidate in policy.choose_option(state, figure).candidates
            if candidate.letter == CHARGE_HTH
        )
        self.assertEqual(charge.forecast, expected)
        self.assertEqual(charge.score, expected.score)
        self.assertEqual(figure.position, (-3, 0))

    def test_a_charge_into_close_is_offered_to_any_hands_but_a_beasts(self):
        """Spencer's rulings on #116: a figure holding a weapon that is no
        dagger drops it (free) and fights in close, so it is offered the
        charge too. A beast closes as a beast does."""
        sword = make_combatant().weapon
        for label, fields, offered in (
            ("dagger", {"weapon": DAGGER}, True),
            ("bare hands", {"weapon": WeaponState()}, True),
            ("broadsword", {"weapon": sword}, True),
            ("beast", {"weapon": WeaponState(), "is_beast": True}, False),
        ):
            with self.subTest(figure=label):
                state = charge_board((-3, 0), 0, **fields)
                self.assertEqual(CHARGE_HTH in letters(state, 1), offered)

    def test_the_ai_keeps_its_sword_rather_than_drop_it_to_charge(self):
        """The charge drops a sword the AI would rather swing: offered, and
        scored nothing for an AI figure (the tactic on #116)."""
        state = charge_board((-3, 0), 0, weapon=make_combatant().weapon)
        decision = policy.choose_option(state, state.by_id(1))
        charge = next(c for c in decision.candidates if c.letter == CHARGE_HTH)
        self.assertEqual(charge.score, policy.PLAYER_ONLY_SCORE)
        self.assertIn(policy.AI_KEEPS_ITS_WEAPON_NOTE, charge.rationale)
        self.assertNotEqual(decision.chosen.letter, CHARGE_HTH)

    def test_a_charge_taken_with_a_sword_drops_it_and_strikes(self):
        state = charge_board((-3, 0), 0, weapon=make_combatant().weapon)
        figure = state.by_id(1)
        events = []
        engine.run_turn(
            state, SeededStubRoller(0), events.append, figure_takes(CHARGE_HTH)
        )
        dropped = [
            event
            for event in events_of_type(events, "status")
            if event["payload"].get(engine.DROPPED_TO_CLOSE)
        ]
        self.assertEqual(len(dropped), 1)
        self.assertEqual(dropped[0]["payload"]["weapon"], "Broadsword")
        self.assertEqual(figure.weapon.item_id, "")
        self.assertIn(2, figure.hth_with)

    def test_out_of_reach_or_engaged_there_is_no_charge_into_close(self):
        far = charge_board((-10, 0), 0)
        self.assertNotIn(CHARGE_HTH, letters(far, 1))
        engaged = charge_board((-1, 0), 0)
        engaged.combatants.append(make_combatant(3, name="Guard", q=-2, r=0, facing=0))
        self.assertTrue(combat_math.is_engaged(engaged, engaged.by_id(1)))
        self.assertNotIn(CHARGE_HTH, letters(engaged, 1))

    def test_a_whole_turn_jogs_in_and_strikes_in_close(self):
        """The AI's dagger fighter charges into the swordsman's rear: it
        jogs in Initial Movement, and in the Actions phase closes and strikes
        at the HTH +4 with the dagger, and the pair are in hand-to-hand."""
        state = charge_board((-3, 0), 0)
        figure = state.by_id(1)
        self.assertEqual(policy.choose_option(state, figure).chosen.letter, CHARGE_HTH)
        events = []
        engine.run_turn(state, SeededStubRoller(0), events.append, figure_plays_the_ai)
        self.assertTrue(combat_math.figures_adjacent(figure, state.by_id(2)))
        self.assertIn(2, figure.hth_with)
        moved = [
            event
            for event in events_of_type(events, "movement")
            if event["actor"] == "Figure"
        ]
        self.assertEqual([event["phase"] for event in moved], [3])
        self.assertTrue(
            any(
                "Figure closes and strikes Swordsman" in event["message"]
                for event in events
            )
        )

    def test_a_yielded_charge_jogs_in_final_movement_and_strikes(self):
        state = charge_board((-3, 0), 0)
        figure = state.by_id(1)
        events = []
        engine.run_turn(
            state,
            SeededStubRoller(0),
            events.append,
            figure_takes(actions.yield_key(CHARGE_HTH)),
        )
        moved = [
            event
            for event in events_of_type(events, "movement")
            if event["actor"] == "Figure"
        ]
        self.assertEqual([event["phase"] for event in moved], [4])
        self.assertIn(2, figure.hth_with)

    def test_a_charge_that_ends_short_says_so(self):
        """Ten hexes off, a jog of seven ends three short: the charge falls
        short, logged with a payload naming the target, and nobody enters
        hand-to-hand."""
        state = charge_board((-10, 0), 0)
        events = []
        engine.run_turn(
            state, SeededStubRoller(0), events.append, figure_takes(CHARGE_HTH)
        )
        short = [
            event for event in events if event["payload"].get(engine.CHARGE_FELL_SHORT)
        ]
        self.assertEqual(len(short), 1)
        self.assertEqual(short[0]["event_type"], "info")
        self.assertEqual(
            short[0]["payload"], {engine.CHARGE_FELL_SHORT: True, "target": 2}
        )
        self.assertEqual(short[0]["message"], "Figure's charge fell short of Swordsman")
        self.assertEqual(state.by_id(1).hth_with, [])

    def test_with_no_entry_condition_where_it_ends_it_finds_no_way_in(self):
        """A charge at the swordsman's face, as a player may choose it or as
        a board that changed after the choice may leave it: it comes up
        beside it, no condition holds, and the strike is refused as an HTH
        ATTACK's is."""
        state = charge_board((3, 0), 3)
        events = []
        engine.run_turn(
            state, SeededStubRoller(0), events.append, figure_takes(CHARGE_HTH)
        )
        figure = state.by_id(1)
        self.assertTrue(combat_math.figures_adjacent(figure, state.by_id(2)))
        refused = [event for event in events if event["payload"].get("hth_refused")]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["payload"], {"hth_refused": True, "target": 2})
        self.assertEqual(
            refused[0]["message"], "Figure finds no way in close to Swordsman"
        )
        self.assertEqual(figure.hth_with, [])

    def test_an_enemy_charging_into_close_closes_in_too(self):
        """An enemy that chose a CHARGE ATTACK into hand-to-hand at the
        figure, yielded or not, agrees to hand-to-hand with it, as one that
        chose an HTH ATTACK does."""
        for letter in (CHARGE_HTH, actions.yield_key(CHARGE_HTH)):
            with self.subTest(letter=letter):
                state = duel_state()
                first, second = state.by_id(1), state.by_id(2)
                self.assertIsNone(combat_math.hth_entry_reason(state, first, second))
                second.chosen_letter = letter
                second.chosen_target = first.combatant_id
                self.assertEqual(
                    combat_math.hth_entry_reason(state, first, second),
                    "they close in too",
                )


def stale_choice_in_close(letter, weapon, target_id=2, **figure_fields):
    """Fighter 1, in hand-to-hand with Fighter 2, holding ``weapon`` and
    acting on ``letter`` at ``target_id``, chosen in Initial Movement before
    the pair closed: the state and the events its action logs."""
    state = in_hand_to_hand(duel_state())
    figure = state.by_id(1)
    figure.weapon = replace(weapon)
    for field_name, value in figure_fields.items():
        setattr(figure, field_name, value)
    figure.chosen_letter, figure.chosen_target = letter, target_id
    events = []
    runner_for(state, [], events).execute_action(figure)
    return state, events


class StaleChoiceInHandToHandTest(TestCase):
    """Spencer's rulings of 2026-12-08 on tarmar-engine #116 for a choice made
    before an enemy came into hand-to-hand with the figure (not a grapple,
    which #102 and #122 refuse on their own terms)."""

    def test_a_shot_chosen_before_the_pair_closed_is_refused(self):
        """Ruling 8: a MISSILE ATTACK or ONE LAST SHOT is refused and the
        turn is lost, with a bow, a crossbow or a weapon thrown, in one line
        whose payload names the close-range shot's refusal."""
        self.assertEqual(actions.SHOT_OPTIONS, {"f", "l"})
        for letter in sorted(actions.SHOT_OPTIONS):
            for weapon in (SMALL_BOW, LIGHT_CROSSBOW, THROWN_ROCK):
                with self.subTest(letter=letter, weapon=weapon.name):
                    state, events = stale_choice_in_close(letter, weapon)
                    (refusal,) = events
                    self.assertEqual(refusal["event_type"], "info")
                    self.assertEqual(
                        refusal["message"],
                        "Fighter 1 is in hand-to-hand and cannot take the shot chosen",
                    )
                    self.assertEqual(
                        refusal["payload"],
                        {
                            "letter": letter,
                            "stale_choice_refused": (
                                actions.REFUSED_SHOT_IN_HAND_TO_HAND
                            ),
                        },
                    )
                    self.assertEqual(state.by_id(1).weapon.name, weapon.name)
                    self.assertEqual(
                        state.by_id(2).fatigue, duel_state().by_id(2).fatigue
                    )

    def test_engaged_but_out_of_close_the_shot_is_one_last_shot_as_before(self):
        state = duel_state()
        figure = state.by_id(1)
        figure.weapon = replace(SMALL_BOW)
        figure.chosen_letter, figure.chosen_target = "f", 2
        events = []
        runner_for(state, [[10]], events).execute_action(figure)
        self.assertFalse(
            any(
                (event.get("payload") or {}).get("stale_choice_refused")
                for event in events
            )
        )
        self.assertIn("takes One Last Shot", events[0]["message"])

    def test_a_shooter_held_in_a_grapple_is_refused_as_held(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.weapon = replace(SMALL_BOW)
        figure.grappled_by, state.by_id(2).grappling = 2, 1
        figure.chosen_letter, figure.chosen_target = "f", 2
        events = []
        runner_for(state, [], events).execute_action(figure)
        (refusal,) = events
        self.assertEqual(
            refusal["payload"]["stale_choice_refused"], actions.REFUSED_WHILE_HELD
        )

    def test_a_whole_turn_an_enemy_striking_in_first_refuses_the_archers_shot(
        self,
    ):
        """The dagger fighter beside the archer's rear, quicker, strikes into
        hand-to-hand; the archer's ONE LAST SHOT at it, chosen as the turn
        began, is refused."""
        state = charge_board((-1, 0), 0, dexterity=14)
        archer = state.by_id(2)
        archer.weapon = replace(SMALL_BOW)
        archer.dexterity = 10

        def choose(board, actor):
            if actor.combatant_id == 1:
                return choosing("t", 2)(board, actor)
            return choosing("l", 1)(board, actor)

        events = []
        # Nobody is pushed: a push at the turn's end would part the two again.
        engine.run_turn(
            state,
            SeededStubRoller(0),
            events.append,
            choose,
            choose_retreat=lambda *_board: policy.RetreatChoice(
                destination=None, advance=False, push=False
            ),
        )
        self.assertIn(1, archer.hth_with)
        refusals = [
            event
            for event in events
            if (event.get("payload") or {}).get("stale_choice_refused")
        ]
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals[0]["actor"], "Swordsman")
        self.assertEqual(
            refusals[0]["payload"]["stale_choice_refused"],
            actions.REFUSED_SHOT_IN_HAND_TO_HAND,
        )

    def test_a_weapon_readied_changed_or_picked_up_is_still_taken_up(self):
        """Ruling 9: a READY WEAPON, CHANGE WEAPON or PICK UP WEAPON chosen
        before the pair closed is not refused. The figure takes the weapon up
        and, on later turns, may swing it at range zero (j) or drop it, free,
        to strike (t). A refusal here would be a change of Spencer's ruling,
        not a fix."""
        builds = {
            "e": {"spare_weapons": [replace(BROADSWORD)]},
            "m": {"spare_weapons": [replace(BROADSWORD)]},
            "q": {},
        }
        for letter, fields in builds.items():
            with self.subTest(letter=letter):
                state = in_hand_to_hand(duel_state())
                figure = state.by_id(1)
                figure.weapon = replace(DAGGER)
                for field_name, value in fields.items():
                    setattr(figure, field_name, value)
                if letter == "q":
                    state.ground_weapons.append(
                        GroundWeapon(*figure.position, replace(BROADSWORD))
                    )
                figure.chosen_letter, figure.chosen_target = letter, None
                events = []
                runner_for(state, [], events).execute_action(figure)
                self.assertFalse(
                    any(
                        (event.get("payload") or {}).get("stale_choice_refused")
                        for event in events
                    )
                )
                (taken,) = events_of_type(events, "action")
                self.assertEqual(taken["payload"]["letter"], letter)
                self.assertEqual(figure.weapon.name, "Broadsword")
                self.assertTrue(movement.in_hand_to_hand(state, figure))
                offered = {
                    (candidate.letter, candidate.target_id)
                    for candidate in policy.choose_option(state, figure).candidates
                }
                self.assertIn(("j", 2), offered)
                self.assertIn(("t", 2), offered)
                figure.chosen_letter, figure.chosen_target = "j", 2
                swing = []
                runner_for(state, [[10], [3, 3]], swing).execute_action(figure)
                (attack,) = events_of_type(swing, "action")
                self.assertEqual(
                    attack["payload"][engine.RANGE_ZERO_TO_HIT_KEY],
                    hexes.RANGE_ZERO_TO_HIT,
                )


class MeleeAttackInCloseAtAnyTargetTest(TestCase):
    """Spencer's rulings of 2026-12-08 on tarmar-engine #116: any melee
    attack made by a figure in hand-to-hand is at range zero, −4, with a
    weapon that is no dagger, and a dagger strike at the HTH +4 with a
    dagger, whoever it is aimed at."""

    def attack(self, letter, weapon, target_id, close):
        state = duel_state()
        if close:
            in_hand_to_hand(state)
        state.combatants.append(make_combatant(3, q=0, r=1, facing=5))
        figure = state.by_id(1)
        figure.weapon = replace(weapon)
        figure.chosen_letter, figure.chosen_target = letter, target_id
        events = []
        runner_for(state, [[10], [3, 3]], events).execute_action(figure)
        (attack,) = events_of_type(events, "action")
        return attack["payload"]

    def test_a_stale_attack_at_a_figure_beside_that_is_no_partner(self):
        self.assertTrue(
            combat_math.figures_adjacent(
                duel_state().by_id(1), make_combatant(3, q=0, r=1, facing=5)
            )
        )
        for letter in ("j", "b"):
            for target_id in (2, 3):
                with self.subTest(letter=letter, target=target_id):
                    close = self.attack(letter, BROADSWORD, target_id, close=True)
                    apart = self.attack(letter, BROADSWORD, target_id, close=False)
                    self.assertEqual(
                        close[engine.RANGE_ZERO_TO_HIT_KEY], hexes.RANGE_ZERO_TO_HIT
                    )
                    self.assertEqual(
                        close["to_hit_bonus"],
                        apart["to_hit_bonus"] + hexes.RANGE_ZERO_TO_HIT,
                    )
                    close = self.attack(letter, DAGGER, target_id, close=True)
                    apart = self.attack(letter, DAGGER, target_id, close=False)
                    self.assertNotIn(engine.RANGE_ZERO_TO_HIT_KEY, close)
                    self.assertEqual(
                        close["to_hit_bonus"],
                        apart["to_hit_bonus"] + hexes.HTH_TO_HIT_BONUS,
                    )

    def strike_at_a_disengager(self, weapon, close):
        """Figure 1 (DEX 11) chose ATTACK at figure 2 (DEX 14), beside it,
        which steps away with DISENGAGE; with ``close`` figure 1 is in
        hand-to-hand with figure 3, beside it, the whole time."""
        state = duel_state()
        state.combatants.append(make_combatant(3, q=0, r=1, facing=5))
        if close:
            in_hand_to_hand(state, 1, 3)
        striker, leaver, partner = (state.by_id(figure) for figure in (1, 2, 3))
        striker.weapon = replace(weapon)
        striker.dexterity, leaver.dexterity, partner.dexterity = 11, 14, 8
        leaver.chosen_letter = "n"
        striker.chosen_letter, striker.chosen_target = "j", 2
        partner.chosen_letter = "k"
        events = []
        runner_for(state, [[10], [3, 3]], events).phase_actions()
        (strike,) = [
            event
            for event in events_of_type(events, "action")
            if event["actor"] == striker.name
        ]
        self.assertEqual(combat_math.figure_distance(striker, leaver), 2)
        return strike

    def test_a_strike_at_a_disengaging_figure_is_an_ordinary_melee_attack(self):
        """Ruling 16 on tarmar-engine #116: the figure struck as it steps away
        is no longer beside the striker, so a striker in hand-to-hand with
        another figure makes the strike as one out of it: no range zero with
        a sword, no HTH +4 with a dagger, and the line gives the distance."""
        for weapon in (BROADSWORD, DAGGER):
            with self.subTest(weapon=weapon.name):
                close = self.strike_at_a_disengager(weapon, close=True)
                apart = self.strike_at_a_disengager(weapon, close=False)
                self.assertNotIn(engine.RANGE_ZERO_TO_HIT_KEY, close["payload"])
                self.assertEqual(
                    close["payload"]["to_hit_bonus"], apart["payload"]["to_hit_bonus"]
                )
                self.assertIn(f"with {weapon.name} at 2 hexes (d20", close["message"])
                self.assertNotIn(combat_math.RANGE_ZERO_WORDS, close["message"])

    def test_a_forecast_counts_no_blow_in_close_at_a_figure_out_of_reach(self):
        """The same rule where a forecast reads the attacker's own record:
        in hand-to-hand, its blow at a figure two hexes off is not made at
        range zero, and at one beside it is."""
        state = in_hand_to_hand(duel_state())
        striker = state.by_id(1)
        beside = make_combatant(3, q=0, r=1, facing=5)
        away = make_combatant(4, q=2, r=0, facing=3)
        self.assertTrue(combat_math.attack_numbers(striker, beside).at_range_zero)
        self.assertFalse(combat_math.attack_numbers(striker, away).at_range_zero)
        self.assertFalse(
            combat_math.blow_lands_in_close(striker, away, attacker_in_close=True)
        )

    def test_the_break_away_forecast_prices_a_swing_made_in_close_alike(self):
        """The AI's forecast of a swing a figure chose before the pair closed
        again (``policy._made_in_close``) takes the engine's numbers: −4 with
        a weapon that is no dagger, +4 with a dagger, nothing bare-handed."""
        for weapon, shift in (
            (BROADSWORD, hexes.RANGE_ZERO_TO_HIT),
            (DAGGER, hexes.HTH_TO_HIT_BONUS),
            (WeaponState(damage="1d6-3"), 0),
        ):
            with self.subTest(weapon=weapon.name):
                state = duel_state()
                figure = state.by_id(1)
                figure.weapon = replace(weapon)
                apart = policy._attack_forecast(figure, state.by_id(2), ranged=False)[0]
                made = policy._made_in_close(apart, figure)
                assert apart.bonus is not None
                self.assertEqual(made.bonus, apart.bonus + shift)
                self.assertEqual(made.target_number, apart.target_number)


class SheatheWeaponTest(TestCase):
    """SHEATHE WEAPON, Spencer's ruling of 2026-12-08 on tarmar-engine #116:
    w on the Engaged Figures table ("Shift/still"), x on the Hand-to-Hand
    Combat table, "Sling weapon in hand; hands free (takes turn)"."""

    def test_the_pages_list_w_and_x(self):
        for row in (
            "| w      | SHEATHE WEAPON | Shift/still | Sling weapon in hand; "
            "hands free (takes turn) |",
            "| x      | SHEATHE WEAPON | Sling weapon in hand; hands free "
            "(takes turn) |",
        ):
            self.assertIn(row, OPTIONS_PAGE)
        self.assertEqual(actions.ENGAGED_OPTIONS["w"], "SHEATHE WEAPON")
        self.assertEqual(actions.HTH_OPTIONS["x"], "SHEATHE WEAPON")
        self.assertEqual(list(actions.ENGAGED_OPTIONS)[-2:], ["w", "y"])
        self.assertEqual(list(actions.HTH_OPTIONS)[-1], "x")
        self.assertLessEqual(actions.SHEATHE_OPTIONS, actions.IMPLEMENTED)

    def test_offered_engaged_and_in_close_with_a_weapon_in_hand_only(self):
        state = duel_state()
        self.assertEqual(letters(state, 1)[-1], "w")
        self.assertNotIn("x", letters(state, 1))
        in_hand_to_hand(state)
        self.assertEqual(letters(state, 1)[-1], "x")
        self.assertNotIn("w", letters(state, 1))
        state.by_id(1).weapon = WeaponState(damage="1d6-3")
        self.assertNotIn("x", letters(state, 1))
        apart = duel_state()
        apart.by_id(2).position = (5, 0)
        self.assertFalse(actions.SHEATHE_OPTIONS & set(letters(apart, 1)))

    def test_a_held_or_holding_figure_is_not_offered_it(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
        for figure_id in (1, 2):
            with self.subTest(figure=figure_id):
                self.assertFalse(
                    actions.SHEATHE_OPTIONS & set(letters(state, figure_id))
                )

    def test_the_ai_never_chooses_it_and_says_why(self):
        for close in (False, True):
            with self.subTest(close=close):
                state = duel_state()
                if close:
                    in_hand_to_hand(state)
                decision = policy.choose_option(state, state.by_id(1))
                (sheathe,) = [
                    candidate
                    for candidate in decision.candidates
                    if candidate.letter in actions.SHEATHE_OPTIONS
                ]
                self.assertEqual(sheathe.score, policy.PLAYER_ONLY_SCORE)
                self.assertIn(policy.AI_DOES_NOT_SHEATHE_NOTE, sheathe.rationale)
                self.assertNotIn(decision.chosen.letter, actions.SHEATHE_OPTIONS)

    def test_w_is_a_shift(self):
        state = duel_state()
        self.assertEqual(movement.placement(state, state.by_id(1), "w"), "shift")
        in_hand_to_hand(state)
        self.assertEqual(movement.placement(state, state.by_id(1), "x"), "")

    def sheathe(self, letter, *, close):
        state = duel_state()
        if close:
            in_hand_to_hand(state)
        figure = state.by_id(1)
        sword = figure.weapon
        skill = figure.weapon_skill_level
        figure.chosen_letter = letter
        events = []
        runner_for(state, [], events).execute_action(figure)
        return state, figure, sword, skill, events

    def test_the_weapon_is_slung_and_the_hands_free(self):
        """w engaged, x in close, and a w chosen engaged when an enemy has
        since come into hand-to-hand with the figure: each slings it."""
        for letter, close in (("w", False), ("x", True), ("w", True)):
            with self.subTest(letter=letter, close=close):
                state, figure, sword, skill, events = self.sheathe(letter, close=close)
                (line,) = events_of_type(events, "action")
                self.assertEqual(
                    line["payload"],
                    {"letter": letter, "weapon": sword.name, engine.SHEATHED: True},
                )
                self.assertEqual(
                    line["message"], f"Fighter 1 sheathes the {sword.name}"
                )
                self.assertEqual(figure.weapon.item_id, "")
                self.assertEqual(figure.spare_weapons[-1], sword)
                self.assertEqual(figure.weapon_skills[sword.item_id], skill)
                self.assertEqual(state.ground_weapons, [])
                self.assertIs(
                    policy._rearm_choices(state, figure)["m"], figure.spare_weapons[-1]
                )

    def test_a_held_figure_choice_is_refused(self):
        state = in_hand_to_hand(duel_state())
        figure = state.by_id(1)
        figure.grappled_by, state.by_id(2).grappling = 2, 1
        sword = figure.weapon
        figure.chosen_letter = "w"
        events = []
        runner_for(state, [], events).execute_action(figure)
        self.assertEqual(
            events[0]["payload"]["stale_choice_refused"], actions.REFUSED_WHILE_HELD
        )
        self.assertIs(figure.weapon, sword)


class StaleDisengageAndTheRecordsTest(TestCase):
    """Spencer's ruling 17 of 2026-12-09 on tarmar-engine #116: a DISENGAGE
    (n) chosen while engaged, before an enemy came into hand-to-hand with
    the figure, is made as the HTH DISENGAGE (v), 4d6 ≤ DEX; and both
    figures' hand-to-hand records agree with where they stand, whatever
    moved them."""

    def stale_disengage(self, faces):
        """Figure 2 (DEX 14) chose n engaged; figure 1 (DEX 11) has since
        come into hand-to-hand with it and chose ATTACK at it."""
        state = in_hand_to_hand(duel_state())
        striker, leaver = state.by_id(1), state.by_id(2)
        striker.dexterity, leaver.dexterity = 11, 14
        leaver.chosen_letter = "n"
        striker.chosen_letter, striker.chosen_target = "j", 2
        events = []
        runner_for(state, faces, events).phase_actions()
        return state, striker, leaver, events

    def test_on_a_success_it_breaks_away_and_both_records_part(self):
        start = (1, 0)
        state, striker, leaver, events = self.stale_disengage([[3, 3, 3, 3]])
        said = events_of_type(events, "info")[0]
        self.assertEqual(
            said["payload"], {"letter": "n", engine.STALE_CHOICE_BECAME: "v"}
        )
        self.assertEqual(
            said["message"],
            "Fighter 2 is in hand-to-hand and must break away to step clear",
        )
        (roll,) = [
            event
            for event in events_of_type(events, "roll")
            if event["actor"] == leaver.name
        ]
        self.assertEqual(roll["payload"]["specification"], "4d6")
        (moved,) = events_of_type(events, "movement")
        self.assertEqual(moved["payload"][engine.HTH_ENDED], [1])
        self.assertNotEqual(leaver.position, start)
        self.assertEqual((leaver.hth_with, striker.hth_with), ([], []))
        # v gives the slower figure no strike as it goes, as n would.
        self.assertEqual(leaver.disengaged_from, [])
        self.assertFalse(
            [
                event
                for event in events
                if (event.get("payload") or {}).get("disengage_strike")
            ]
        )
        self.assertEqual(state.hand_to_hand_record_faults(), [])
        # Its ATTACK finds the leaver gone, and a j is no charge: it does not
        # "fall short".
        (missed,) = [
            event
            for event in events_of_type(events, "info")
            if event["actor"] == striker.name
        ]
        self.assertEqual(
            missed["message"], "Fighter 1 could not reach Fighter 2 to attack"
        )
        self.assertEqual(
            missed["payload"], {engine.ATTACK_OUT_OF_REACH: True, "target": 2}
        )
        self.assertEqual(events_of_type(events, "action"), [])

    def test_on_a_failure_it_stays_in_close_and_both_records_keep_it(self):
        state, striker, leaver, events = self.stale_disengage(
            [[6, 6, 6, 6], [10], [3, 3]]
        )
        self.assertIn(
            "fails to disengage and remains in hand-to-hand",
            [event["message"] for event in events_of_type(events, "info")][1],
        )
        self.assertEqual(leaver.position, (1, 0))
        self.assertEqual((leaver.hth_with, striker.hth_with), ([1], [2]))
        self.assertEqual(events_of_type(events, "movement"), [])
        (swing,) = events_of_type(events, "action")
        self.assertIn(engine.RANGE_ZERO_TO_HIT_KEY, swing["payload"])
        self.assertEqual(state.hand_to_hand_record_faults(), [])

    def test_a_push_that_leaves_a_partner_behind_parts_both_records(self):
        def no_advance(_state, _pusher, _victim, destinations, _may_follow):
            """Straight back, two hexes from the pusher, which stays."""
            self.assertIn((2, 0), destinations)
            return policy.RetreatChoice(destination=(2, 0), advance=False)

        state = in_hand_to_hand(duel_state())
        pusher, victim = state.by_id(1), state.by_id(2)
        events = []
        runner_for(state, [], events, choose_retreat=no_advance).push_back(
            pusher, victim
        )
        parted = events_of_type(events, "status")[-1]
        self.assertEqual(parted["payload"], {engine.HTH_ENDED: [1]})
        self.assertEqual(
            parted["message"], "Fighter 2 is no longer in hand-to-hand with Fighter 1"
        )
        self.assertEqual((pusher.hth_with, victim.hth_with), ([], []))

    def test_every_partner_a_figure_leaves_is_named_in_a_sentence(self):
        state = in_hand_to_hand(duel_state())
        state.combatants += [make_combatant(3, q=1, r=-1), make_combatant(4, q=0, r=1)]
        for partner_id in (3, 4):
            in_hand_to_hand(state, partner_id, 2)
        leaver = state.by_id(2)
        leaver.position = (6, 0)
        events = []
        runner_for(state, [], events)._part_those_left_behind(leaver)
        self.assertEqual(
            [event["message"] for event in events],
            [
                "Fighter 2 is no longer in hand-to-hand with Fighter 1, Fighter 3 "
                "and Fighter 4"
            ],
        )

    def test_a_push_the_pusher_follows_parts_the_pair_too(self):
        """Side by side still, and at weapon's length: the page's "Whatever
        moves the two of you apart" names being driven back (Spencer's ruling
        of 2026-12-16, tarmar-studio #385)."""
        state = in_hand_to_hand(duel_state())
        pusher, victim = state.by_id(1), state.by_id(2)
        events = []
        runner_for(state, [], events).push_back(pusher, victim)
        self.assertEqual(hexes.distance(pusher.position, victim.position), 1)
        self.assert_parted_after_the_move(state, events, victim, pusher)

    def test_a_push_leaves_the_pushers_other_partner_in_close_if_beside(self):
        """Only the one driven back is parted from the pusher by the push."""
        state = in_hand_to_hand(duel_state())
        state.combatants.append(make_combatant(3, q=1, r=-1))
        in_hand_to_hand(state, 1, 3)
        pusher, victim = state.by_id(1), state.by_id(2)
        runner_for(state, [], []).push_back(pusher, victim)
        self.assertEqual((pusher.hth_with, victim.hth_with), ([3], []))
        self.assertEqual(state.hand_to_hand_record_faults(), [])

    def assert_parted_after_the_move(self, state, events, mover, partner):
        """Both records parted, and the one status line saying so comes
        after the move's own line."""
        self.assertEqual((mover.hth_with, partner.hth_with), ([], []))
        kinds = [
            (event["event_type"], event["message"])
            for event in events
            if event["event_type"] in ("movement", "status")
            and "fatigue" not in event["message"]
        ]
        self.assertEqual(len(kinds), 2, kinds)
        self.assertEqual(kinds[0][0], "movement")
        self.assertEqual(
            kinds[1],
            (
                "status",
                f"{mover.name} is no longer in hand-to-hand with {partner.name}",
            ),
        )
        self.assertEqual(state.hand_to_hand_record_faults(), [])

    def leaving(self, **mover_fields):
        """Fighter 2, in hand-to-hand with Fighter 1, turned away from it, so
        a move that ends facing a target turns it (and a turn made before
        the move's line would part the pair first)."""
        state = in_hand_to_hand(duel_state())
        partner, mover = state.by_id(1), state.by_id(2)
        partner.facing = 3
        mover.facing = 0
        for field_name, value in mover_fields.items():
            setattr(mover, field_name, value)
        return state, mover, partner

    def test_a_shift_parts_the_pair(self):
        state, mover, partner = self.leaving(
            chosen_letter="k", chosen_destination=(2, 0), chosen_target=1
        )
        events = []
        runner_for(state, [], events).shift_to(mover)
        self.assertEqual(mover.facing, 3)
        self.assert_parted_after_the_move(state, events, mover, partner)

    def test_a_placed_move_parts_the_pair(self):
        state, mover, partner = self.leaving(
            chosen_letter="a", chosen_destination=(4, 0), chosen_target=1
        )
        events = []
        runner_for(state, [], events).move_to_destination(mover)
        self.assertEqual(mover.position, (4, 0))
        self.assertEqual(mover.facing, 3)
        self.assert_parted_after_the_move(state, events, mover, partner)

    def test_a_move_toward_a_target_parts_the_pair(self):
        state, mover, partner = self.leaving(chosen_letter="a", chosen_target=3)
        state.combatants.append(make_combatant(3, q=5, r=-2, facing=3))
        events = []
        runner_for(state, [], events).move_towards_target(mover)
        self.assertNotEqual(mover.position, (1, 0))
        self.assert_parted_after_the_move(state, events, mover, partner)

    def test_a_walk_slow_step_parts_the_pair(self):
        state, mover, partner = self.leaving(chosen_letter="f")
        events = []
        runner_for(state, [], events).kite_step(mover)
        self.assertEqual(mover.facing, 3)
        self.assert_parted_after_the_move(state, events, mover, partner)

    def test_a_plain_disengage_parts_the_pair(self):
        """A beast is never held in hand-to-hand (``movement.in_hand_to_hand``),
        so its n is the plain step even with a record naming a partner."""
        state, mover, partner = self.leaving(chosen_letter="n", is_beast=True)
        events = []
        runner_for(state, [], events).disengage_step(mover)
        self.assertEqual(mover.position, (2, 0))
        self.assert_parted_after_the_move(state, events, mover, partner)

    def long_body_beside_its_partner(self):
        """Fighter 1, three hexes long and facing east, has Fighter 2 beside
        its tail; facing west swings the tail away from it."""
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, size_hexes=3, hth_with=[2]),
                make_combatant(2, q=0, r=-2, facing=0, hth_with=[1]),
            ],
        )
        return state, state.by_id(1), state.by_id(2)

    def test_turning_a_long_body_away_parts_the_pair(self):
        state, body, partner = self.long_body_beside_its_partner()
        events = []
        runner_for(state, [], events).face_towards(body, (-5, 0))
        self.assertEqual(body.facing, 3)
        (parted,) = events
        self.assertEqual(
            (parted["event_type"], parted["message"], parted["payload"]),
            (
                "status",
                "Fighter 1 is no longer in hand-to-hand with Fighter 2",
                {engine.HTH_ENDED: [2]},
            ),
        )
        self.assertEqual((body.hth_with, partner.hth_with), ([], []))

    def test_a_move_that_only_turns_a_long_body_parts_the_pair(self):
        """Its target already beside it, the MOVE takes no step and writes
        no movement line, but turning to face the target still parts it."""
        state, body, partner = self.long_body_beside_its_partner()
        state.combatants.append(make_combatant(3, q=-1, r=1, facing=0))
        body.chosen_letter, body.chosen_target = "a", 3
        events = []
        runner_for(state, [], events).move_towards_target(body)
        self.assertEqual(body.position, (0, 0))
        self.assertEqual(
            [(event["event_type"], event["message"]) for event in events],
            [("status", "Fighter 1 is no longer in hand-to-hand with Fighter 2")],
        )
        self.assertEqual((body.hth_with, partner.hth_with), ([], []))

    def test_a_felled_partner_is_neither_parted_nor_reported(self):
        """It is out of the fight; the next turn's start prunes it."""
        state, mover, partner = self.leaving(
            chosen_letter="k", chosen_destination=(2, 0), chosen_target=1
        )
        partner.alive = False
        events = []
        runner_for(state, [], events).shift_to(mover)
        self.assertEqual(events_of_type(events, "status"), [])
        self.assertEqual((mover.hth_with, partner.hth_with), ([1], [2]))
        self.assertEqual(state.hand_to_hand_record_faults(), [])

    def test_the_break_away_forecast_parts_only_the_pair(self):
        """The AI's forecast board after Fighter 1 breaks away from Fighter
        2 parts that pair on both records and keeps Fighter 2's hand-to-hand
        with Fighter 3, as the engine's break-away would; the board it was
        copied from is untouched."""
        state = in_hand_to_hand(duel_state())
        state.combatants.append(make_combatant(3, q=2, r=0, facing=3))
        in_hand_to_hand(state, 2, 3)
        board = policy._board_once_parted(state, state.by_id(1), [state.by_id(2)])
        self.assertEqual(
            [board.by_id(figure).hth_with for figure in (1, 2, 3)], [[], [3], [2]]
        )
        self.assertEqual(board.hand_to_hand_record_faults(), [])
        self.assertEqual(
            [state.by_id(figure).hth_with for figure in (1, 2, 3)],
            [[2], [1, 3], [2]],
        )

    def test_the_retreat_helper_parts_the_records_too(self):
        """``MeleeStyleForcedRetreat.force_retreat`` pushes Fighter 2 back a
        hex; with no advance the pair stand two hexes apart and both records
        part, and with the advance they stay together and keep it."""
        for advance, records in ((False, ([], [])), (True, ([2], [1]))):
            with self.subTest(advance=advance):
                state = in_hand_to_hand(duel_state())
                first, second = state.by_id(1), state.by_id(2)
                rules = retreat.MeleeStyleForcedRetreat()
                rules.record_hit(first, second, damage=3, ranged=False)
                rules.force_retreat(state, first, second, advance=advance)
                self.assertEqual(second.position, (2, 0))
                self.assertEqual((first.hth_with, second.hth_with), records)
                self.assertEqual(state.hand_to_hand_record_faults(), [])

    def test_the_faults_name_each_disagreement(self):
        state = in_hand_to_hand(duel_state())
        state.by_id(2).position = (3, 0)
        state.by_id(1).hth_with.append(3)
        state.combatants.append(make_combatant(3, q=-3, r=0, facing=0))
        faults = state.hand_to_hand_record_faults()
        self.assertIn(
            "Fighter 1 and Fighter 2 are recorded in hand-to-hand and are not "
            "beside each other",
            faults,
        )
        self.assertTrue(any("is not named back" in fault for fault in faults))

    def test_a_record_that_disagrees_stops_the_turn_where_it_happened(self):
        """The turn checks the records after each movement phase, each action
        and the Forced Retreat. Each of those steps, standing in for a move
        that forgot to part a pair, leaves Fighter 2 naming Fighter 1 and not
        named back; :meth:`.TurnRunner.run` raises naming that step."""
        steps = {
            "phase_initial_movement": "after Initial Movement",
            "phase_final_movement": "after Final Movement",
            "execute_action": "after Fighter 1's action",
            "phase_forced_retreat": "after Forced Retreat",
        }

        def unparts(state):
            def step(*_args):
                state.by_id(1).hth_with.clear()

            return step

        for breaking, where in steps.items():
            with self.subTest(step=breaking):
                state = in_hand_to_hand(duel_state())
                runner = runner_for(state)
                runner.phase_initiative = lambda: []
                runner.phase_renew_spells = lambda: None
                for name in steps:
                    setattr(
                        runner,
                        name,
                        unparts(state) if name == breaking else lambda *_args: None,
                    )
                with self.assertRaises(engine.HandToHandRecordError) as raised:
                    runner.run(lambda _state, _actor: None)
                self.assertTrue(str(raised.exception).startswith(where))
                self.assertIn("is not named back", str(raised.exception))
