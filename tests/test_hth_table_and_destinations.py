"""The hand-to-hand menu (tarmar-engine #19) and placed destinations (#20).

Spencer's rulings of 2026-10-09 (tarmar-studio #867, #819, #866): once a
figure is in hand-to-hand the HTH table is its menu, and a turn choice may
carry the hex the rules let the figure pick. Each test quotes the page it
holds the engine to; the pages are the vendored ones under
``tarmar_engine/spec/``.
"""

import json
from pathlib import Path
from unittest import TestCase

import tarmar_engine
from tarmar_engine import actions, combat_math, engine, hexes, movement, policy
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.state import BattleState, WeaponState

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
        self.assertIn(
            "disengages from hand-to-hand",
            events_of_type(events, "movement")[0]["message"],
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
        self.assertIn("toward (-1, 0)", disengage.rationale)
        figure, partner = state.by_id(1), state.by_id(2)
        self.assertEqual(disengage.score, break_away_score(state, figure, partner))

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


def break_away_score(state, figure, partner) -> float:
    """v's score worked by hand (tarmar-engine #38, #64) for a figure held by
    one partner, owing no off-balance, that lives to get free, both weapons
    swinging or shooting every turn; every figure rounded as printed.

    Free in an expected 1 / p turns (1 + (1 - p) / p), the figure fells the
    partner at its weapon's forecast, and falls in what the partner's blows
    in close leave of its Fatigue over the partner's freed weapon. Whichever
    comes first ends the fight. If the figure falls first, and trades worse
    blows free than in close, the score is what it deals by then over the
    turns the fight in close lasts. Otherwise it is the rate, what it deals
    over the fight's turns, times the share, that damage over what striking
    in close deals before its own fight ends, and no more than all of it.
    """
    rounded = policy.round_score
    injury, _off_balance = policy.action_roll_penalties(figure)
    chance = rounded(policy.four_d6_at_most(figure.dexterity - injury))
    escape = rounded(1 + (1 - chance) / chance)
    weapon = policy._attack_forecast(
        figure, partner, ranged=figure.weapon.is_missile, next_turn=True
    )[0].score
    strike = policy._hth_strike_forecast(state, figure, partner, next_turn=True)[
        0
    ].score
    struck = policy._hth_strike_forecast(state, partner, figure, next_turn=True)[
        0
    ].score
    freed = policy._attack_forecast(
        partner, figure, ranged=partner.weapon.is_missile, next_turn=True
    )[0].score
    fells = rounded(escape + rounded(partner.fatigue / weapon))
    left = rounded(figure.fatigue - policy.product_of(struck, escape))
    falls = rounded(escape + rounded(left / freed))
    held_fells = rounded(partner.fatigue / strike)
    held_falls = rounded(figure.fatigue / struck)
    if fells <= falls:
        dealt = float(partner.fatigue)
        rate = rounded(dealt / fells)
    else:
        dealt = policy.product_of(weapon, rounded(falls - escape))
        rate = rounded(dealt / falls)
        if policy.product_of(weapon, struck) < policy.product_of(strike, freed):
            return rounded(dealt / min(held_fells, held_falls))
    if held_fells <= held_falls:
        held_dealt = float(partner.fatigue)
    else:
        held_dealt = policy.product_of(strike, held_falls)
    if dealt >= held_dealt:
        return rate
    return policy.product_of(rate, rounded(dealt / held_dealt))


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


#: The #38 board's seeded fights (tarmar-engine #64): how many seeds, and the
#: most turns each runs.
SEEDED_FIGHTS = 100
SEEDED_FIGHT_TURNS = 60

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
    the archer falls."""
    turns_taken = []
    for seed in range(SEEDED_FIGHTS):
        state = fighter_and_archer(fighter_dexterity=10)
        archer = state.by_id(2)
        archer.fatigue = archer_fatigue
        roller = SeededStubRoller(seed)
        turns = 0
        while archer.conscious and turns < SEEDED_FIGHT_TURNS:
            turns += 1
            engine.run_turn(state, roller, lambda _event: None, holding_to(letter))
        assert not archer.conscious, f"seed {seed}: the archer still stands"
        turns_taken.append(turns)
    return sum(turns_taken) / len(turns_taken)


class HthBreakAwayTest(TestCase):
    """#38, #64 — v is scored by what breaking away buys over the rest of
    the fight: the rate the figure deals damage at once it starts rolling,
    times the share of its damage in close it lives to deal."""

    def test_the_armoured_swordsman_breaks_away_from_the_archer(self):
        # DEX 10 and 11 struck bare-handed while the break-away was valued
        # over two turns (tarmar-engine #64); only DEX 12 broke away.
        for dexterity in (10, 11, 12):
            with self.subTest(dexterity=dexterity):
                state = fighter_and_archer(fighter_dexterity=dexterity)
                fighter, archer = state.by_id(1), state.by_id(2)
                decision = policy.choose_option(state, fighter)
                self.assertEqual(decision.chosen.letter, "v")
                self.assertEqual(
                    decision.chosen.score, break_away_score(state, fighter, archer)
                )
                self.assertIn("the Broadsword", decision.chosen.rationale)
                self.assertGreater(decision.chosen.score, scores(decision)["t"])

    def test_the_working_is_printed(self):
        # DEX 10: P(4d6 ≤ 10) = 206/1296, printed 0.159. The archer's 40
        # Fatigue fall to the Broadsword's 1.605 a turn after the 6.289 turns
        # rolling, long before the fighter falls, and no later than the
        # 126.582 turns the strike's 0.316 would take.
        state = fighter_and_archer(fighter_dexterity=10)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(
            decision.chosen.rationale,
            "Break away toward (-1, 0): 4d6 ≤ DEX 10 — P(escape) 0.159, free in "
            "an expected 1 + (1 - 0.159) / 0.159 = 6.289 turns. Once free, the "
            "Broadsword 1.605 a turn fells Archer (40 Fatigue) at turn 6.289 + "
            "40 / 1.605 = 31.211; Fighter (40 Fatigue), struck 0.136 a turn in "
            "close and then by Archer with the Small Bow 0.158 a turn, stands "
            "to turn 6.289 + (40 - 0.136 x 6.289) / 0.158 = 254.042. So Archer "
            "falls first: 40 damage over 31.211 turns = 1.282 a turn; striking "
            "in close deals 40 (Archer falls in 40 / 0.316 = 126.582 turns) "
            "before that fight ends, no more = 1.282",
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
        the less the turns rolling to get free are worth. Whole fights on
        both courses say where the line is: over 400 seeds, a DEX 10
        swordsman holding to t fells an archer with 2, 3, 4 and 5 Fatigue in
        6.08, 7.86, 8.92 and 10.11 turns, and holding to v in 7.44, 8.11,
        8.54 and 8.89. The forecast draws the line between 2 and 3 (at 3,
        9.494 turns striking against 8.158 breaking away), within the
        quarter turn the fights at 3 are apart. This holds the AI to the
        fights on either side, 2 and 8, measured here on both courses."""
        for fatigue, faster, slower in ((2, "t", "v"), (8, "v", "t")):
            with self.subTest(fatigue=fatigue):
                self.assertLess(
                    mean_turns_to_fell_the_archer(fatigue, faster),
                    mean_turns_to_fell_the_archer(fatigue, slower),
                )
                state = fighter_and_archer(fighter_dexterity=10)
                fighter, archer = state.by_id(1), state.by_id(2)
                archer.fatigue = fatigue
                decision = policy.choose_option(state, fighter)
                self.assertEqual(decision.chosen.letter, faster)
                self.assertEqual(
                    scores(decision)["v"], break_away_score(state, fighter, archer)
                )

    def test_the_archer_stays_in_close_with_the_swordsman(self):
        """Its bow is a little better than its bare hands (0.158 a turn to
        0.136), but breaking away frees the Broadsword too, which fells it in
        27.312 turns where the swordsman's bare hands take 126.582: parting
        hands the swordsman the better of it, and the 3.845 the archer would
        live to deal is little beside the 17.215 it deals in close."""
        state = fighter_and_archer()
        archer, fighter = state.by_id(2), state.by_id(1)
        decision = policy.choose_option(state, archer)
        self.assertEqual(decision.chosen.letter, "t")
        self.assertEqual(
            scores(decision)["v"], break_away_score(state, archer, fighter)
        )
        self.assertIn(
            "So Archer falls first, having dealt 0.158 x (27.312 - 2.976) = "
            "3.845, and the blows it trades are worse free (0.158 for 1.605) "
            "than in close (0.136 for 0.316), so that counts over the 126.582 "
            "turns the fight in close lasts (Archer falls in 40 / 0.316): "
            "3.845 / 126.582 = 0.030",
            scores_rationale(decision, "v"),
        )

    def test_a_fight_won_in_close_is_not_left_for_one_lost_free(self):
        """A swordsman in heavy armour with 5 Fatigue left, against an
        unarmoured one with 40: in close its partner's bare hands scarcely
        touch it and its own fell the partner in 44 turns; free, its sword
        is far the better weapon (2.5 a turn to its bare hands' 1.1), but the
        partner's sword fells it first. Its rate free is higher than the
        strike's, and it still stays."""
        state = in_hand_to_hand(duel_state())
        figure, partner = state.by_id(1), state.by_id(2)
        figure.fatigue = 5
        figure.armour_tier, figure.stops = "Heavy", 5
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, "t")
        self.assertEqual(
            scores(decision)["v"], break_away_score(state, figure, partner)
        )
        rationale = scores_rationale(decision, "v")
        self.assertIn(f"So {figure.name} falls first", rationale)
        self.assertIn("the blows it trades are worse free", rationale)
        self.assertIn(f"({partner.name} falls in 40 / ", rationale)

    def test_a_doomed_figure_no_worse_off_free_is_scaled_by_its_share(self):
        """Evenly armed, a fresh figure with half its partner's Fatigue falls
        first either way, and trades the same blows free as in close.
        Breaking away it deals its damage sooner, but less of it, for the
        turns spent rolling: the rate, times the share of its damage in
        close."""
        state = in_hand_to_hand(duel_state())
        figure, partner = state.by_id(1), state.by_id(2)
        for combatant in state.combatants:
            combatant.armour_tier, combatant.stops = "Medium", 3
        figure.max_fatigue = figure.fatigue = 20
        self.assertEqual(policy.action_roll_penalties(figure), (0, 0))
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, "v")
        self.assertEqual(
            scores(decision)["v"], break_away_score(state, figure, partner)
        )
        rationale = scores_rationale(decision, "v")
        self.assertIn(f"So {figure.name} falls first", rationale)
        self.assertNotIn("worse free", rationale)
        self.assertRegex(rationale, r"before that fight ends, so x [\d.]+ / [\d.]+ \(")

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
                fighter.weapon = WeaponState(
                    item_id="club",
                    name="Club",
                    weapon_class="Striking",
                    damage=strike.damage_expression,
                )
                decision = policy.choose_option(state, fighter)
                self.assertEqual(decision.chosen.letter, "t")
                self.assertLess(scores(decision)["v"], scores(decision)["t"])

    def test_a_bare_handed_figure_gains_nothing_by_breaking_away(self):
        state = fighter_and_archer(fighter_weapon=WeaponState())
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        # Free, it has nothing to fight with.
        self.assertIn(
            "once free, no weapon in hand, 0.000 a turn = 0.000",
            scores_rationale(decision, "v"),
        )
        self.assertEqual(scores(decision)["v"], 0.0)

    def test_a_figure_cut_down_on_the_way_out_stays_and_strikes(self):
        """A swordsman with 3 Fatigue left, held by a Greatsword-armed brawler
        whose blows in close fell it in under three turns, would be six
        turns getting free: it falls first, so the roll is worth nothing and
        it strikes while it can."""
        state = fighter_and_archer(fighter_dexterity=10)
        fighter, brawler = state.by_id(1), state.by_id(2)
        fighter.fatigue = 3
        fighter.armour_tier, fighter.stops = "None", 0
        brawler.strength = 30
        decision = policy.choose_option(state, fighter)
        self.assertEqual(decision.chosen.letter, "t")
        self.assertEqual(scores(decision)["v"], 0.0)
        self.assertIn(
            "but Fighter (3 Fatigue), struck", scores_rationale(decision, "v")
        )
        self.assertIn("falls before then = 0.000", scores_rationale(decision, "v"))

    def test_a_figure_that_can_never_get_free_scores_nothing(self):
        # 4d6 never rolls 3 or less.
        state = fighter_and_archer(fighter_dexterity=3)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        self.assertIn(
            "P(escape) 0.000, so never free = 0.000", scores_rationale(decision, "v")
        )

    def test_a_fight_neither_can_end_in_close_is_broken_away_from(self):
        """Armour no bare hand gets through: in close neither ever falls, so
        any weapon that can hurt is worth getting free for."""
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
            "striking in close deals nothing (0.000 a turn) before that fight "
            "ends, no more",
            decision.chosen.rationale,
        )

    def test_every_partner_is_counted_in_the_figures_fall(self):
        """Two partners in close: the figure takes both partners' blows while
        it rolls, and both freed weapons after."""
        state = fighter_and_archer(fighter_dexterity=10)
        fighter = state.by_id(1)
        second = make_combatant(
            3, name="Second", q=0, r=1, facing=4, armour_tier="Light", stops=2
        )
        alone = scores(policy.choose_option(state, fighter))["v"]
        state.combatants.append(second)
        fighter.hth_with.append(3)
        second.hth_with.append(1)
        decision = policy.choose_option(state, fighter)
        rationale = scores_rationale(decision, "v")
        self.assertIn(
            "struck (0.136 + 0.136) a turn in close and then by Archer with "
            "the Small Bow 0.158 a turn and Second with the Broadsword 1.313 a "
            "turn, stands to turn 6.289 + (40 - (0.136 + 0.136) x 6.289) / "
            "(0.158 + 1.313) = 32.318",
            rationale,
        )
        # It still fells the archer first, at turn 31.211.
        self.assertEqual(scores(decision)["v"], alone)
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
        )
        state.combatants.append(third)
        fighter.hth_with.append(4)
        third.hth_with.append(1)
        decision = policy.choose_option(state, fighter)
        self.assertIn("So Fighter falls first", scores_rationale(decision, "v"))
        self.assertLess(scores(decision)["v"], alone)

    def test_a_crossbow_is_priced_at_its_rate(self):
        """Free, a crossbow that shoots every third turn deals a third of its
        shot's forecast a turn (weapons.reload_cycle), not all of it."""
        state = fighter_and_archer(fighter_dexterity=10)
        archer = state.by_id(2)
        archer.weapon = LIGHT_CROSSBOW
        shot = policy._attack_forecast(archer, state.by_id(1), ranged=True)[0].score
        rate = policy.round_score(shot / 3)
        rationale = scores_rationale(policy.choose_option(state, state.by_id(1)), "v")
        self.assertIn(
            f"Archer with the Light Crossbow {policy.score_text(shot)} x 1 shot "
            f"/ 3 turns = {policy.score_text(rate)} a turn",
            rationale,
        )

    def test_a_thrown_missile_keeps_up_no_rate(self):
        state = fighter_and_archer(fighter_dexterity=10)
        state.by_id(2).weapon = THROWN_ROCK
        rationale = scores_rationale(policy.choose_option(state, state.by_id(1)), "v")
        self.assertIn("for its one throw, 0.000 a turn after", rationale)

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
        self.assertEqual(policy._blow_in_close(state, beast, fighter), bite)
        self.assertEqual(policy._weapon_rate(beast, fighter)[0], bite)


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
        self.assertIn(
            "shifts one hex", events_of_type(events, "movement")[0]["message"]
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
        self.assertIn("cannot move to (-2, 0)", refusal["message"])
        self.assertEqual(refusal["payload"]["destination_refused"], [-2, 0])

    def test_a_charge_takes_no_hex(self):
        state = duel_state()
        self.assertEqual(movement.legal_destinations(state, state.by_id(1), "b"), set())
        self.assertIn(
            "takes no placed move",
            movement.refusal(state, state.by_id(1), "b", (0, 1)) or "",
        )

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
        self.assertIn("toward (-1, 0)", disengage.rationale)  # straight back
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
        moved = events_of_type(events, "movement")[0]["payload"]
        self.assertEqual((moved["gait"], moved["hexes"]), ("run", 5))
        self.assertEqual(moved["destination"], [0, -5])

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
        self.assertIn("toward (-1, 0)", decision.chosen.rationale)
        self.assertEqual(movement.placement(state, held, "j"), "")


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
        list: the recorded v0.9.4 duels replay event for event."""
        from tarmar_engine import engine

        from .replay_scenarios import SCENARIOS, comparable, fixture_path
        from .test_engine import SeededStubRoller
        from .test_replay import _comparable

        for seed in (1, 2, 4):
            with self.subTest(seed=seed):
                state = SCENARIOS["duel"]()
                roller = SeededStubRoller(seed)
                events: list[dict] = []
                recorded = json.loads(fixture_path("duel", seed).read_text())
                while len(events) < len(recorded):
                    state = BattleState.from_dict(
                        json.loads(json.dumps(state.to_dict()))
                    )
                    engine.run_turn(state, roller, events.append, policy.choose_option)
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
        decision = policy.choose_option(state, figure)
        disengage = next(
            candidate for candidate in decision.candidates if candidate.letter == "n"
        )
        self.assertIn(f"toward {expected}", disengage.rationale)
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
        decision = policy.choose_option(state, figure)
        break_away = next(
            candidate for candidate in decision.candidates if candidate.letter == "v"
        )
        self.assertIn(f"toward {expected}", break_away.rationale)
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
