"""The 2026-09-29 battle-rules pass: one class per tarmar-studio issue.

Each test quotes the rules page it holds the engine to. Pages live in
tarmar-studio's ``reference/content/``; the ones vendored under
``tarmar_engine/spec/`` are asserted verbatim where a table allows it.
"""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import TestCase

import tarmar_engine
from tarmar_engine import actions, combat_math, engine, hexes, policy, weapons
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.state import BattleState, GroundWeapon, RunawayState, WeaponState

from .test_counterspell import example_counterspell_rules
from .test_craft import KNOTWORK_LEVEL, craft_rules
from .test_engine import (
    PurposeRoller,
    ScriptedRoller,
    SeededStubRoller,
    duel_state,
    events_of_type,
    rolls_of,
)
from .test_magic import CASTING_FAILURE_PROFILE, wizard_state
from .test_runaway import example_runaway_rules
from .test_state import make_combatant
from .test_true_magic import KNOT_SKILL

SPEC = Path(tarmar_engine.__file__).resolve().parent / "spec"

SMALL_BOW = WeaponState(
    item_id="small_bow",
    name="Small Bow",
    weapon_class="Missile — Bows",
    damage="1d6-1",
    str_req=9,
    is_missile=True,
)
DAGGER = WeaponState(
    item_id="dagger",
    name="Dagger",
    weapon_class="Piercing",
    damage="1d6-1",
    is_thrown=True,
    hth_usable=True,
)
THROWN_ROCK = WeaponState(
    item_id="thrown_rock",
    name="Thrown Rock",
    weapon_class="Missile — Bows",
    damage="1d6-4",
    is_missile=True,
    is_thrown=True,
)
BROADSWORD = WeaponState(
    item_id="broadsword",
    name="Broadsword",
    weapon_class="Striking",
    damage="2d6",
    str_req=12,
)


def letters(state, combatant_id):
    decision = policy.choose_option(state, state.by_id(combatant_id))
    return [candidate.letter for candidate in decision.candidates]


def runner_for(state, faces=(), events=None, **kwargs):
    sink = events.append if events is not None else (lambda _event: None)
    return engine.TurnRunner(state, ScriptedRoller(list(faces)), sink, **kwargs)


def fixed_choice(letter, target_id=None, spell_key=""):
    """A choose_option that always picks one option (a player's choice)."""

    def choose(_state, _actor):
        chosen = Candidate(
            letter, actions.option_name(letter), 1.0, "test", target_id, spell_key
        )
        return Decision(chosen=chosen, candidates=[chosen])

    return choose


class OneLastShotTest(TestCase):
    """#776 — action-options.md: "l | ONE LAST SHOT | Still | Fire missile
    (if ready before engaged)"."""

    def engaged_archer(self):
        state = duel_state()
        archer = state.by_id(1)
        archer.weapon = SMALL_BOW
        return state, archer

    def test_an_archer_charged_before_loosing_takes_one_last_shot(self):
        state, archer = self.engaged_archer()
        archer.chosen_letter = "f"
        archer.chosen_target = 2
        events = []
        runner_for(state, [[15], [4]], events).missile_attack(archer)
        self.assertFalse(archer.defending)
        self.assertTrue(archer.last_shot_spent)
        self.assertIn("One Last Shot", events_of_type(events, "info")[0]["message"])
        shot = events_of_type(events, "action")[0]
        self.assertTrue(shot["payload"]["ranged"])
        self.assertEqual(shot["payload"]["outcome"], "hit")

    def test_the_menu_offers_l_until_the_shot_is_spent(self):
        state, archer = self.engaged_archer()
        self.assertIn("l", letters(state, 1))
        self.assertNotIn("j", letters(state, 1))  # a bow is no melee weapon
        archer.last_shot_spent = True
        self.assertNotIn("l", letters(state, 1))

    #: Every weapon shape the last-shot test reads, with its reading: a
    #: fired missile weapon loaded and unspent has the shot; spent, reloading,
    #: thrown, melee or bare hands has none.
    WEAPON_SHAPES = (
        ("small bow, loaded, unspent", SMALL_BOW, False, True),
        ("small bow, shot spent", SMALL_BOW, True, False),
        ("small bow, reloading", replace(SMALL_BOW, reload_turns_left=1), False, False),
        ("thrown rock", THROWN_ROCK, False, False),
        ("thrown dagger", DAGGER, False, False),
        ("broadsword", BROADSWORD, False, False),
        ("bare hands", WeaponState(), False, False),
    )

    def test_has_last_shot_reads_weapon_reload_and_spent_shot(self):
        """tarmar-engine #71: one public test of the shot."""
        for label, weapon, spent, expected in self.WEAPON_SHAPES:
            with self.subTest(label):
                state, archer = self.engaged_archer()
                archer.weapon = weapon
                archer.last_shot_spent = spent
                self.assertIs(weapons.has_last_shot(archer), expected)

    def test_the_menu_and_the_engine_read_the_same_test(self):
        """tarmar-engine #71: the menu offers l exactly when the engine would
        turn an engaged MISSILE ATTACK into One Last Shot, on every shape."""
        for label, weapon, spent, expected in self.WEAPON_SHAPES:
            with self.subTest(label):
                state, archer = self.engaged_archer()
                archer.weapon = weapon
                archer.last_shot_spent = spent
                self.assertIs("l" in letters(state, 1), expected)
                archer.chosen_letter = "f"
                archer.chosen_target = 2
                events = []
                runner_for(state, [[15], [4]], events).missile_attack(archer)
                self.assertIs(not archer.defending, expected)

    def test_a_turn_begun_disengaged_restores_the_shot(self):
        state, archer = self.engaged_archer()
        archer.last_shot_spent = True
        runner_for(state)._start_of_turn_missile_state()
        self.assertTrue(archer.last_shot_spent)  # still engaged
        state.by_id(2).position = (5, 0)
        runner_for(state)._start_of_turn_missile_state()
        self.assertFalse(archer.last_shot_spent)


class DisengagePenaltyTest(TestCase):
    """#777 — special-combat-situations.md: "Faster enemies (higher adjDEX)
    can still strike" / "Slower enemies attack at penalty = difference in
    adjDEX"."""

    def test_a_slower_enemy_strikes_the_disengager_at_the_adjdex_gap(self):
        quick = make_combatant(1, name="Quick", dexterity=14, q=0, r=0, facing=0)
        slow = make_combatant(2, name="Slow", dexterity=11, q=1, r=0, facing=3)
        state = BattleState(arena_radius=6, combatants=[quick, slow])
        quick.chosen_letter = "n"
        slow.chosen_letter = "j"
        slow.chosen_target = 1
        events = []
        # d20 18 - 3 = 15 meets TN 15 (Striking 13 + DEX 14 dodge 2).
        runner_for(state, [[18], [3, 3]], events).phase_actions()
        self.assertEqual(quick.position, (-1, 0))
        self.assertIn("as they disengage", events_of_type(events, "info")[0]["message"])
        attack = events_of_type(events, "roll")[0]
        # DEX 11 is +0 to hit; the gap to DEX 14 is 3.
        self.assertEqual(attack["payload"]["modifier"], -3)
        # 2d6 [3, 3] and Slow's STR 12 +1 to damage (tarmar-rules#4).
        self.assertEqual(quick.fatigue, quick.max_fatigue - 7)

    def test_an_enemy_the_disengager_never_stood_beside_gets_no_strike(self):
        """Its ATTACK cannot reach, and says so; a CHARGE ATTACK's falls
        short (tarmar-engine #116: a j is no charge)."""
        for letter, said in (
            ("j", "Fighter 2 could not reach Fighter 1 to attack"),
            ("b", "Fighter 2's charge fell short of Fighter 1"),
        ):
            with self.subTest(letter=letter):
                state = duel_state()
                state.by_id(2).position = (3, 0)
                state.by_id(2).chosen_letter = letter
                state.by_id(2).chosen_target = 1
                events = []
                runner_for(state, events=events).melee_attack(state.by_id(2))
                (line,) = events_of_type(events, "info")
                self.assertEqual(line["message"], said)
                self.assertEqual(events_of_type(events, "roll"), [])


class RunBarsTest(TestCase):
    """#778 — armor-and-shields.md: "Chainmail | 3 | −3 | 200 | 30.0 | Cannot
    Run or Sprint"; movement.md: "Medium | STR×1.5+1 to STR×2 | −2 | Cannot
    Run or Sprint"."""

    def test_the_armour_row_is_as_quoted(self):
        text = (SPEC / "equipment" / "armor-and-shields.md").read_text()
        self.assertIn(
            "| Chainmail     | 3     | −3  | 200   | 30.0     | Cannot Run or Sprint |",
            text,
        )

    def test_a_figure_that_cannot_run_is_not_offered_move(self):
        state = BattleState(
            arena_radius=10,
            combatants=[
                make_combatant(1, q=-6, r=0, move_run=0),
                make_combatant(2, q=6, r=0),
            ],
        )
        menu = letters(state, 1)
        self.assertNotIn("a", menu)
        self.assertNotIn("a_yield", menu)
        self.assertIn("b", menu)

    def test_a_charge_that_cannot_jog_moves_at_a_walk_with_no_fatigue(self):
        mover = make_combatant(1, q=-8, r=0, move_jog=0, move_walk=3)
        state = BattleState(
            arena_radius=10, combatants=[mover, make_combatant(2, q=8, r=0)]
        )
        mover.chosen_letter = "b"
        mover.chosen_target = 2
        events = []
        runner_for(state, events=events).move_towards_target(mover)
        self.assertEqual(mover.position, (-5, 0))
        self.assertEqual(mover.fatigue, mover.max_fatigue)


class SprintTest(TestCase):
    """#818 — movement.md: "Sprint | 18 + modifier | 6 per turn | None"."""

    def test_sprint_is_on_the_menu_and_costs_six_fatigue(self):
        mover = make_combatant(1, q=-10, r=0, move_sprint=18)
        state = BattleState(
            arena_radius=12, combatants=[mover, make_combatant(2, q=10, r=0)]
        )
        decision = policy.choose_option(state, mover)
        sprint = next(c for c in decision.candidates if c.letter == "sprint")
        self.assertEqual(sprint.score, 0.0)  # the AI keeps to the run
        self.assertNotEqual(decision.chosen.letter, "sprint")
        mover.chosen_letter = "sprint"
        mover.chosen_target = 2
        events = []
        runner_for(state, events=events).move_towards_target(mover)
        self.assertEqual(mover.position, (8, 0))  # 18 hexes, stopped adjacent
        self.assertEqual(mover.fatigue, mover.max_fatigue - engine.SPRINT_FATIGUE_COST)
        self.assertIn("sprints", events_of_type(events, "movement")[0]["message"])

    def test_no_sprint_distance_means_no_sprint(self):
        state = BattleState(
            arena_radius=10,
            combatants=[make_combatant(1, q=-6, r=0), make_combatant(2, q=6, r=0)],
        )
        self.assertNotIn("sprint", letters(state, 1))


class ForcedRetreatDirectionTest(TestCase):
    """#779 — special-combat-situations.md: "Push enemy back 1 hex in any
    direction" / "Choose to advance into vacated hex or stand still" / "No
    retreat hex → enemy rolls 3d6 ≤ DEX or falls"."""

    def rim_push(self, **runner_kwargs):
        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        victim.position = (6, 0)
        pusher.position = (5, 0)
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner_for(state, [[6, 6, 6]], events, **runner_kwargs).phase_forced_retreat()
        return pusher, victim, events

    def test_a_blocked_straight_back_pushes_to_a_clear_side_hex(self):
        pusher, victim, events = self.rim_push()
        self.assertIn(victim.position, [(6, -1), (5, 1)])
        self.assertFalse(victim.prone)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertEqual(pusher.position, (6, 0))

    def test_the_pusher_may_stand_still(self):
        def stand(state, pusher, victim, hexes, may_follow):
            return policy.RetreatChoice(destination=hexes[0], advance=False)

        pusher, victim, events = self.rim_push(choose_retreat=stand)
        self.assertEqual(pusher.position, (5, 0))
        self.assertNotIn("advances", events_of_type(events, "movement")[0]["message"])

    def test_the_pusher_may_let_them_be(self):
        """Nobody moves, nobody saves, and the log says so (tarmar-studio
        #385), whether or not the enemy had a hex to go to."""

        def let_them_be(state, pusher, victim, hexes, may_follow):
            self.offered = (hexes, may_follow)
            return policy.RetreatChoice(destination=None, advance=False, push=False)

        pusher, victim, events = self.rim_push(choose_retreat=let_them_be)
        self.assertEqual((pusher.position, victim.position), ((5, 0), (6, 0)))
        self.assertEqual(self.offered, ([(6, -1), (5, 1)], [(6, -1), (5, 1)]))
        (said,) = events_of_type(events, "info")
        self.assertEqual(said["message"], "Fighter 1 does not push Fighter 2 back")
        self.assertEqual(
            said["payload"], {engine.RETREAT_NOT_FORCED: True, "victim": 2}
        )
        self.assertEqual(events_of_type(events, "movement"), [])

        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        victim.position, pusher.position = (6, 0), (5, 0)
        state.combatants += [
            make_combatant(3, q=6, r=-1),
            make_combatant(4, q=5, r=1),
        ]
        events = []
        runner_for(state, [], events, choose_retreat=let_them_be).push_back(
            pusher, victim
        )
        self.assertEqual(self.offered, ([], []))
        self.assertFalse(victim.prone)
        self.assertEqual(events_of_type(events, "roll"), [])

    def test_a_push_nobody_was_asked_about_is_not_made_and_not_logged(self):
        """A host may close the turn before its player has answered: the log
        must not say that they declined."""
        for label, others in (
            ("free to go", []),
            (
                "nowhere to go",
                [make_combatant(3, q=6, r=-1), make_combatant(4, q=5, r=1)],
            ),
        ):
            with self.subTest(label):
                state = duel_state()
                pusher, victim = state.by_id(1), state.by_id(2)
                victim.position, pusher.position = (6, 0), (5, 0)
                state.combatants += others
                before, events = state.to_dict(), []
                runner_for(
                    state, [], events, choose_retreat=lambda *_board: None
                ).push_back(pusher, victim)
                self.assertEqual(events, [])
                self.assertEqual(state.to_dict(), before)

    def test_the_ai_with_a_dagger_stays_in_close_with_a_longer_weapon(self):
        """A push ends hand-to-hand: a dagger gives that up only against an
        enemy with nothing longer to use outside it."""
        broadsword = make_combatant().weapon
        pushes = policy.RetreatChoice(destination=(2, 0), advance=True)
        stays = policy.RetreatChoice(destination=None, advance=False, push=False)
        bare = WeaponState()
        for label, mine, theirs, slung, lying, in_close, expected in (
            ("a sword in their hand", DAGGER, broadsword, [], [], True, stays),
            ("a sword slung", DAGGER, bare, [broadsword], [], True, stays),
            ("a sword at their feet", DAGGER, bare, [], [broadsword], True, stays),
            ("a bow in their hand", DAGGER, SMALL_BOW, [], [], True, pushes),
            ("a dagger each", DAGGER, DAGGER, [], [], True, pushes),
            ("their bare hands", DAGGER, bare, [DAGGER], [DAGGER], True, pushes),
            ("my bare hands", bare, broadsword, [], [], True, pushes),
            ("not in close", DAGGER, broadsword, [], [], False, pushes),
        ):
            with self.subTest(label):
                state = duel_state()
                pusher, victim = state.by_id(1), state.by_id(2)
                pusher.weapon, victim.weapon = mine, theirs
                victim.spare_weapons = slung
                state.ground_weapons = [
                    GroundWeapon(q=victim.q, r=victim.r, weapon=weapon)
                    for weapon in lying
                ]
                if in_close:
                    pusher.hth_with, victim.hth_with = [2], [1]
                self.assertEqual(
                    policy.choose_retreat(state, pusher, victim, [(2, 0)], [(2, 0)]),
                    expected,
                )

    def test_the_dagger_stays_only_where_a_push_would_cost_it(self):
        """Nothing is lost by pushing an enemy with nowhere to go, who is not
        parted; nor a beast, or an enemy whose sword lies out of reach."""
        for label, hexes_open, beast, sword_at in (
            ("nowhere to go", [], False, (0, 0)),
            ("a beast", [(2, 0)], True, (0, 0)),
            ("a sword out of reach", [(2, 0)], False, (2, 0)),
        ):
            with self.subTest(label):
                state = duel_state()
                pusher, victim = state.by_id(1), state.by_id(2)
                pusher.weapon, victim.weapon = DAGGER, WeaponState()
                victim.is_beast = beast
                pusher.hth_with, victim.hth_with = [2], [1]
                state.ground_weapons = [
                    GroundWeapon(
                        q=victim.q + sword_at[0],
                        r=victim.r + sword_at[1],
                        weapon=make_combatant().weapon,
                    )
                ]
                choice = policy.choose_retreat(
                    state, pusher, victim, hexes_open, hexes_open
                )
                self.assertTrue(choice.push)

    def test_a_follow_is_offered_only_where_it_can_be_made(self):
        """Every placing of a larger enemy about a one-hex pusher: each
        follow offered moves the pusher one hex, into the hex the enemy stood
        in, and any other is refused rather than dropped."""
        followed = refused = 0
        for size in (1, 3, 7):
            for position in hexes.hexes_around((0, 0), 2):
                for facing in range(6):
                    for cell in range(6):

                        def follow(state, pusher, victim, offered, may_follow):
                            self.may_follow = may_follow
                            if len(offered) <= cell:  # noqa: B023
                                return policy.RetreatChoice(None, False, push=False)
                            self.picked = offered[cell]  # noqa: B023
                            return policy.RetreatChoice(self.picked, advance=True)

                        state = duel_state()
                        pusher, victim = state.by_id(1), state.by_id(2)
                        pusher.position = (0, 0)
                        victim.size_hexes = size
                        victim.position, victim.facing = position, facing
                        if pusher.position in victim.footprint or not (
                            hexes.figures_adjacent(pusher.footprint, victim.footprint)
                        ):
                            continue
                        self.picked = None
                        runner = runner_for(state, [], [], choose_retreat=follow)
                        if self._refuses(runner, pusher, victim):
                            self.assertNotIn(self.picked, self.may_follow)
                            self.assertEqual(victim.position, position)
                            refused += 1
                        elif self.picked is not None:
                            self.assertEqual(pusher.position, position)
                            self.assertEqual(hexes.distance((0, 0), position), 1)
                            self.assertNotIn(position, victim.footprint)
                            followed += 1
        self.assertGreater(followed, 100)
        self.assertGreater(refused, 100)

    def _refuses(self, runner, pusher, victim) -> bool:
        """Does the runner refuse the follow its chooser asks for?"""
        try:
            runner.push_back(pusher, victim)
        except ValueError as refused:
            self.assertIn("cannot follow Fighter 2", str(refused))
            return True
        return False

    def test_a_push_that_names_no_hex_is_refused(self):
        def nowhere(state, pusher, victim, hexes, may_follow):
            return policy.RetreatChoice(destination=None, advance=False)

        with self.assertRaisesRegex(ValueError, "is pushed, and no hex is named"):
            self.rim_push(choose_retreat=nowhere)

    def test_a_hex_the_rules_do_not_offer_is_refused_by_its_bearing(self):
        """A chooser's hex outside the offered ones is a caller's error, named
        by how far and which way it lies and by its coordinates (#97)."""

        def too_far(state, pusher, victim, hexes, may_follow):
            return policy.RetreatChoice(destination=(9, 0), advance=False)

        with self.assertRaises(ValueError) as refused:
            self.rim_push(choose_retreat=too_far)
        self.assertEqual(
            str(refused.exception), "Fighter 2 cannot be pushed 3 hexes east, to (9, 0)"
        )


class DroppedWeaponTest(TestCase):
    """#780 — attack-rolls.md "4–5 drop weapon"; action-options.md: "q |
    PICK UP WEAPON | Still | Drop yours, grab from hex/adjacent", "m | CHANGE
    WEAPON | Shift/still | Drop current, ready new non-missile", "e | READY
    WEAPON | Walk | Re-sling current, ready new weapon/shield"."""

    def test_a_dropped_weapon_lies_in_the_hex_and_can_be_picked_up(self):
        state = duel_state()
        fighter = state.by_id(1)
        fighter.weapon_skill_level = 2
        runner_for(state, [[1], [4]]).resolve_attack(
            fighter, state.by_id(2), ranged=False
        )
        self.assertEqual(fighter.weapon.item_id, "")
        self.assertEqual(state.ground_weapons[0].position, fighter.position)
        decision = policy.choose_option(state, fighter)
        self.assertEqual(decision.chosen.letter, "q")
        self.assertNotIn("j", [c.letter for c in decision.candidates])
        runner_for(state).pick_up_weapon(fighter)
        self.assertEqual(fighter.weapon.item_id, "broadsword")
        self.assertEqual(fighter.weapon_skill_level, 2)
        self.assertEqual(state.ground_weapons, [])

    def test_change_weapon_drops_the_bow_and_readies_a_hand_weapon(self):
        state = duel_state()
        archer = state.by_id(1)
        archer.weapon = SMALL_BOW
        archer.spare_weapons = [DAGGER]
        archer.weapon_skills = {"dagger": 1}
        self.assertIn("m", letters(state, 1))
        runner_for(state).change_weapon(archer)
        self.assertEqual(archer.weapon.item_id, "dagger")
        self.assertEqual(archer.weapon_skill_level, 1)
        self.assertEqual(state.ground_weapons[0].weapon.item_id, "small_bow")

    def test_ready_weapon_slings_the_current_one(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=-5, r=0, spare_weapons=[DAGGER]),
                make_combatant(2, q=5, r=0),
            ],
        )
        fighter = state.by_id(1)
        self.assertIn("e", letters(state, 1))
        runner_for(state).ready_weapon(fighter)
        self.assertEqual(fighter.weapon.item_id, "dagger")
        self.assertEqual([w.item_id for w in fighter.spare_weapons], ["broadsword"])

    def test_ground_weapons_survive_the_snapshot(self):
        state = duel_state()
        state.ground_weapons.append(GroundWeapon(q=2, r=0, weapon=DAGGER))
        state.by_id(1).spare_weapons = [DAGGER]
        restored = BattleState.from_dict(state.to_dict())
        self.assertEqual(restored.ground_weapons[0].weapon, DAGGER)
        self.assertEqual(restored.by_id(1).spare_weapons, [DAGGER])


class NoTwinSwapTest(TestCase):
    """tarmar-engine #69: e, m and q never trade the weapon in hand for its
    twin, which changes nothing; a twin that differs is a real change."""

    def far_apart(self, **fighter) -> BattleState:
        return BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=-5, r=0, **fighter),
                make_combatant(2, q=5, r=0),
            ],
        )

    def test_a_twin_spare_is_no_ready_weapon(self):
        state = self.far_apart(spare_weapons=[replace(BROADSWORD)])
        self.assertNotIn("e", letters(state, 1))
        events: list = []
        runner_for(state, events=events).ready_weapon(state.by_id(1))
        self.assertEqual(state.by_id(1).spare_weapons, [BROADSWORD])
        self.assertEqual(events_of_type(events, "action"), [])

    def test_the_pick_skips_the_twin_for_the_other_spare(self):
        state = self.far_apart(spare_weapons=[replace(BROADSWORD), DAGGER])
        self.assertIn("e", letters(state, 1))
        runner_for(state).ready_weapon(state.by_id(1))
        self.assertEqual(state.by_id(1).weapon.item_id, "dagger")

    def test_a_twin_in_reach_is_no_pick_up(self):
        state = self.far_apart()
        state.ground_weapons.append(GroundWeapon(q=-5, r=0, weapon=replace(BROADSWORD)))
        self.assertNotIn("q", letters(state, 1))

    def test_a_twin_that_differs_is_a_real_change(self):
        # A stressed blade in hand, a sound one on the ground: worth the trade.
        state = self.far_apart(weapon=replace(BROADSWORD, stressed=True))
        state.ground_weapons.append(GroundWeapon(q=-5, r=0, weapon=replace(BROADSWORD)))
        self.assertIn("q", letters(state, 1))
        runner_for(state).pick_up_weapon(state.by_id(1))
        self.assertFalse(state.by_id(1).weapon.stressed)

    def test_a_twin_spare_is_no_change_weapon_while_engaged(self):
        state = duel_state()
        state.by_id(1).spare_weapons = [replace(BROADSWORD)]
        self.assertNotIn("m", letters(state, 1))


class RateOfFireTest(TestCase):
    """#781 — weapons.md: "2 shots/turn if adjDEX 15+" (small bow), 16+
    (horse bow), 18+ (longbow); light crossbow "Every other turn; every if
    14+"; heavy crossbow "Every 3rd turn; every other 16+"."""

    def test_the_weapons_table_notes_parse_to_the_rates(self):
        text = (SPEC / "equipment" / "weapons.md").read_text()
        notes = {}
        for line in text.splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) == 6 and cells[0].rstrip("†") in (
                "Small Bow",
                "Horse Bow",
                "Longbow",
                "Light Crossbow",
                "Heavy Crossbow",
            ):
                notes[cells[0].rstrip("†")] = weapons.missile_rate_from_note(cells[5])
        self.assertEqual(notes["Small Bow"].double_shot_dex, 15)
        self.assertEqual(notes["Horse Bow"].double_shot_dex, 16)
        self.assertEqual(notes["Longbow"].double_shot_dex, 18)
        self.assertEqual(
            notes["Light Crossbow"],
            weapons.MissileRate(
                reload_turns=2, quick_reload_dex=14, quick_reload_turns=1
            ),
        )
        self.assertEqual(
            notes["Heavy Crossbow"],
            weapons.MissileRate(
                reload_turns=3, quick_reload_dex=16, quick_reload_turns=2
            ),
        )

    def test_a_quick_longbowman_looses_twice(self):
        longbow = WeaponState(
            item_id="longbow",
            name="Longbow",
            weapon_class="Missile — Bows",
            damage="1d6+2",
            is_missile=True,
            double_shot_dex=18,
        )
        archer = make_combatant(1, q=-4, r=0, dexterity=18, weapon=longbow)
        state = BattleState(
            arena_radius=8, combatants=[archer, make_combatant(2, q=0, r=0)]
        )
        archer.chosen_target = 2
        events = []
        runner_for(state, [[2], [2]], events).missile_attack(archer)
        self.assertEqual(len(rolls_of(events, "attack")), 2)

    def test_the_second_shot_names_its_bow_with_the_right_article(self):
        # "for an Elven bow", not "for a Elven bow" (tarmar-engine #59).
        bow = WeaponState(
            item_id="elven_bow",
            name="Elven bow",
            weapon_class="Missile — Bows",
            damage="1d6",
            is_missile=True,
            double_shot_dex=18,
        )
        archer = make_combatant(1, q=-4, r=0, dexterity=18, weapon=bow)
        state = BattleState(
            arena_radius=8, combatants=[archer, make_combatant(2, q=0, r=0)]
        )
        archer.chosen_target = 2
        events = []
        runner_for(state, [[2], [2]], events).missile_attack(archer)
        second = [
            event
            for event in events_of_type(events, "info")
            if event["payload"].get("second_shot")
        ]
        self.assertEqual(len(second), 1)
        self.assertIn("18+ for an Elven bow)", second[0]["message"])

    def test_a_light_crossbow_shoots_every_other_turn(self):
        crossbow = WeaponState(
            item_id="light_crossbow",
            name="Light Crossbow",
            weapon_class="Missile — Crossbows",
            damage="2d6",
            is_missile=True,
            reload_turns=2,
            quick_reload_dex=14,
        )
        archer = make_combatant(1, q=-4, r=0, weapon=crossbow)
        state = BattleState(
            arena_radius=8, combatants=[archer, make_combatant(2, q=0, r=0)]
        )
        archer.chosen_target = 2
        runner_for(state, [[2]]).missile_attack(archer)
        runner = runner_for(state)
        runner._start_of_turn_missile_state()  # turn 2: still reloading
        self.assertNotIn("f", letters(state, 1))
        runner._start_of_turn_missile_state()  # turn 3: loaded
        self.assertIn("f", letters(state, 1))
        archer.dexterity = 14  # quick enough to shoot every turn
        runner_for(state, [[2]]).missile_attack(archer)
        self.assertEqual(archer.weapon.reload_turns_left, 0)

    def test_a_fired_crossbow_dropped_and_picked_up_is_still_unloaded(self):
        crossbow = WeaponState(
            item_id="light_crossbow",
            name="Light Crossbow",
            weapon_class="Missile — Crossbows",
            damage="2d6",
            is_missile=True,
            reload_turns=2,
        )
        archer = make_combatant(1, q=-4, r=0, weapon=crossbow)
        state = BattleState(
            arena_radius=8, combatants=[archer, make_combatant(2, q=0, r=0)]
        )
        archer.chosen_target = 2
        runner = runner_for(state, [[2]])
        runner.missile_attack(archer)
        runner._weapon_leaves_hand(archer, lands_at=archer.position)
        runner.pick_up_weapon(archer)
        self.assertEqual(archer.weapon.item_id, "light_crossbow")
        self.assertEqual(archer.weapon.reload_turns_left, 2)
        self.assertNotIn("f", letters(state, 1))


class OffBalanceNextActionTest(TestCase):
    """#811 — attack-rolls.md: "**1–3** off-balance (−2 to your next
    action)"."""

    def test_the_penalty_lands_on_a_casting_roll_and_is_spent(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.intelligence = 12
        caster.mana = caster.max_mana = 5
        caster.spells = ["shield"]
        caster.wisdom = 12
        caster.chosen_letter = "r"
        caster.chosen_spell = "shield"
        caster.off_balance = True
        events = []
        runner_for(state, [[4, 4, 4]], events).execute_action(caster)
        casting = events_of_type(events, "roll")[0]
        self.assertEqual(casting["payload"]["target_number"], 10)
        self.assertFalse(caster.off_balance)

    def test_defending_spends_it_too(self):
        state = duel_state()
        fighter = state.by_id(1)
        fighter.chosen_letter = "k"
        fighter.off_balance = True
        runner_for(state).execute_action(fighter)
        self.assertFalse(fighter.off_balance)

    def test_a_fumble_during_the_action_carries_to_the_next(self):
        state = duel_state()
        fighter = state.by_id(1)
        fighter.chosen_letter = "j"
        fighter.chosen_target = 2
        runner_for(state, [[1], [2]]).execute_action(fighter)
        self.assertTrue(fighter.off_balance)


class ThrownWeaponTest(TestCase):
    """#812 — dex-adjustments.md: "## Range (Thrown Weapons)" / "−1 to hit
    per hex to target"; action-options.md f: "Fire bow, crossbow, or thrown
    weapon"."""

    def test_the_page_says_so(self):
        text = (SPEC / "combat" / "action-options" / "dex-adjustments.md").read_text()
        self.assertIn("## Range (Thrown Weapons)\n\n−1 to hit per hex to target.", text)

    def test_a_thrown_rock_takes_the_thrown_range_table(self):
        thrower = make_combatant(1, q=0, r=0, weapon=THROWN_ROCK)
        archer = make_combatant(3, q=0, r=1, weapon=SMALL_BOW)
        target = make_combatant(2, q=3, r=0)
        self.assertEqual(
            combat_math.attack_numbers(thrower, target, ranged=True).range_penalty, -3
        )
        target.position = (6, 0)
        self.assertEqual(
            combat_math.attack_numbers(thrower, target, ranged=True).range_penalty, -6
        )
        self.assertEqual(
            combat_math.attack_numbers(archer, target, ranged=True).range_penalty, 0
        )

    def test_the_ai_keeps_its_only_hand_weapon(self):
        state = BattleState(
            arena_radius=12,
            combatants=[
                make_combatant(1, q=-9, r=0, weapon=DAGGER),
                make_combatant(2, q=9, r=0),
            ],
        )
        decision = policy.choose_option(state, state.by_id(1))
        throw = next(c for c in decision.candidates if c.letter == "f")
        self.assertEqual(throw.score, 0.0)
        self.assertNotEqual(decision.chosen.letter, "f")

    def test_a_dagger_can_be_thrown_and_lands_by_its_target(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=-4, r=0, weapon=DAGGER, spare_weapons=[BROADSWORD]),
                make_combatant(2, q=0, r=0),
            ],
        )
        self.assertIn("f", letters(state, 1))
        thrower = state.by_id(1)
        thrower.chosen_target = 2
        runner_for(state, [[18], [3]]).missile_attack(thrower)
        self.assertEqual(thrower.weapon.item_id, "")
        self.assertEqual(state.ground_weapons[0].position, (0, 0))


class ForcedRetreatHitsTest(TestCase):
    """#813 — special-combat-situations.md: "If you dealt physical hits and
    took none"."""

    def test_spell_damage_does_not_arm_a_push(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.intelligence = 14
        caster.mana = caster.max_mana = 5
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        runner_for(state, [[3, 3, 3], [3, 3, 3], [5]]).cast_spell(caster)
        self.assertTrue(caster.dealt_damage_this_turn)
        self.assertFalse(caster.dealt_physical_hit_this_turn)
        self.assertFalse(engine.TARMAR.retreat.pusher_eligible(caster))

    def test_a_blow_the_armour_stopped_is_not_a_physical_hit(self):
        # Review ruling: a physical hit is post-armour damage above 0.
        state = duel_state()
        state.by_id(2).stops = 12
        attacker = state.by_id(1)
        runner_for(state, [[18], [1, 1]]).resolve_attack(
            attacker, state.by_id(2), ranged=False
        )
        self.assertFalse(attacker.dealt_physical_hit_this_turn)
        self.assertFalse(engine.TARMAR.retreat.pusher_eligible(attacker))
        self.assertFalse(state.by_id(2).took_physical_hit_this_turn)

    def test_a_blow_that_gets_through_is(self):
        state = duel_state()
        attacker = state.by_id(1)
        runner_for(state, [[18], [3, 3]]).resolve_attack(
            attacker, state.by_id(2), ranged=False
        )
        self.assertTrue(engine.TARMAR.retreat.pusher_eligible(attacker))


class StressedWeaponTest(TestCase):
    """#814 — attack-rolls.md: "**6** weapon takes stress (breaks on a
    second fumble)"."""

    def test_any_second_fumble_breaks_a_stressed_weapon(self):
        for fumble_face, off_balance in (([2], True), ([4], False), ([6], False)):
            state = duel_state()
            fighter = state.by_id(1)
            fighter.weapon = WeaponState(**{**BROADSWORD.__dict__, "stressed": True})
            events = []
            runner_for(state, [[1], fumble_face], events).resolve_attack(
                fighter, state.by_id(2), ranged=False
            )
            self.assertEqual(fighter.weapon.item_id, "", fumble_face)
            self.assertEqual(
                state.ground_weapons, [], fumble_face
            )  # broken, not dropped
            self.assertEqual(fighter.off_balance, off_balance, fumble_face)
            self.assertIn("breaks", events_of_type(events, "status")[0]["message"])


class BareHandedIsHthTest(TestCase):
    """#815 — hand-to-hand-and-grappling.md: bare-handed fighting happens
    "only ... once you and an enemy share the tight, in-close range HTH
    requires"; "No Weapon skill applies; there is no bare-hands entry in the
    skill catalog"."""

    def test_bare_hands_get_no_plain_attack(self):
        state = duel_state()
        state.by_id(1).weapon = WeaponState()
        menu = letters(state, 1)
        self.assertNotIn("j", menu)
        self.assertNotIn("t", menu)  # no way in: front, equally quick

    def test_a_bare_handed_strike_takes_the_hth_four_and_no_skill(self):
        state = duel_state()
        brawler = state.by_id(1)
        brawler.weapon = WeaponState(damage="1d6-2")
        brawler.weapon_skill_level = 3  # a "brawling" level: the rules have none
        state.by_id(2).movement_modifier = -1
        decision = policy.choose_option(state, brawler)
        self.assertIn("t", [c.letter for c in decision.candidates])
        brawler.chosen_target = 2
        events = []
        runner_for(state, [[10], [4]], events).hth_strike(brawler)
        roll = events_of_type(events, "roll")[0]
        self.assertEqual(roll["payload"]["modifier"], 1 + 4)  # DEX +1, HTH +4
        self.assertIn("bare hands", events_of_type(events, "action")[0]["message"])

    def test_a_beast_keeps_its_natural_attack(self):
        state = duel_state()
        state.by_id(1).weapon = WeaponState(name="bite", damage="1d6")
        state.by_id(1).is_beast = True
        self.assertIn("j", letters(state, 1))


class ManaOnFailureTest(TestCase):
    """#816 — a spell's mana is spent on success and on the failing natural
    totals the injected casting failure rules name; every other failure keeps
    it. The page's totals are DM-only (tarmar-engine #46), so these are
    ``test_magic``'s invented rules: mana lost on 12 and 14, a floor of 12."""

    def cast(self, faces):
        state = duel_state()
        caster = state.by_id(1)
        caster.intelligence = 10
        caster.mana = caster.max_mana = 10
        caster.chosen_spell = "fire_missile"
        events = []
        runner_for(state, [faces], events, profile=CASTING_FAILURE_PROFILE).cast_spell(
            caster
        )
        return caster, events

    def test_an_ordinary_failure_keeps_the_mana(self):
        # 11 over INT 10; 13 past the floor but not a mana-lost total.
        for faces in ([4, 4, 3], [5, 4, 4]):
            caster, events = self.cast(faces)
            self.assertEqual(caster.mana, 10, faces)
            self.assertIn(
                "no mana spent", events_of_type(events, "action")[0]["message"]
            )

    def test_a_mana_lost_total_loses_it(self):
        for faces in ([4, 4, 4], [5, 5, 4]):  # 12 and 14
            caster, _events = self.cast(faces)
            self.assertEqual(caster.mana, 9, faces)

    def test_success_pays(self):
        caster, _events = self.cast([2, 2, 2])
        self.assertEqual(caster.mana, 9)


class InjuryPenaltyEverywhereTest(TestCase):
    """#817 — injury-thresholds-death.md: "Between 1 and 5 | −2 to
    your rolls"."""

    def test_the_page_says_so(self):
        text = (SPEC / "characters" / "injury-thresholds-death.md").read_text()
        self.assertIn("| Between 1 and 5              | −2 to your rolls ", text)

    def test_initiative_carries_the_band(self):
        state = duel_state()
        state.by_id(1).fatigue = 3
        events = []
        runner_for(state, [[4], [4]], events).phase_initiative()
        rolls = {
            e["actor"]: e["payload"]["modifier"] for e in events_of_type(events, "roll")
        }
        self.assertEqual(rolls["Fighter 1"], state.by_id(1).dex_bonus - 2)
        self.assertEqual(rolls["Fighter 2"], state.by_id(2).dex_bonus)

    def test_the_retreat_save_carries_the_band(self):
        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        victim.position, pusher.position = (6, 0), (5, 0)
        for offset, cell in enumerate(((6, -1), (5, 1))):
            state.combatants.append(
                make_combatant(90 + offset, q=cell[0], r=cell[1], team="walls")
            )
        victim.fatigue = 3
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner_for(state, [[4, 4, 3]], events).phase_forced_retreat()
        save = events_of_type(events, "roll")[0]
        self.assertEqual(save["payload"]["target_number"], victim.dexterity - 2)
        self.assertTrue(victim.prone)  # 11 over 10


class YieldingTest(TestCase):
    """#819 — turn-sequence.md: "any combatant may hold their Initial
    Movement and move in Final Movement instead"; movement.md's Jog row
    lists "Charge Attack, Dodge, Drop"."""

    def test_the_menu_offers_yielded_movement(self):
        state = BattleState(
            arena_radius=10,
            combatants=[make_combatant(1, q=-6, r=0), make_combatant(2, q=6, r=0)],
        )
        menu = letters(state, 1)
        self.assertIn("a_yield", menu)
        self.assertIn("b_yield", menu)
        self.assertNotEqual(
            policy.choose_option(state, state.by_id(1)).chosen.letter, "a_yield"
        )

    def test_a_yielded_move_waits_for_final_movement(self):
        mover = make_combatant(1, q=-6, r=0)
        state = BattleState(
            arena_radius=10, combatants=[mover, make_combatant(2, q=6, r=0)]
        )
        runner = runner_for(state)
        runner.phase_initial_movement([mover], fixed_choice("a_yield", target_id=2))
        self.assertEqual(mover.position, (-6, 0))
        runner.phase_final_movement([mover])
        self.assertNotEqual(mover.position, (-6, 0))

    def test_dodge_jogs_toward_the_missile_threat(self):
        dodger = make_combatant(1, q=-6, r=0)
        archer = make_combatant(2, q=6, r=0, weapon=SMALL_BOW)
        state = BattleState(arena_radius=10, combatants=[dodger, archer])
        dodge = next(
            c for c in policy.choose_option(state, dodger).candidates if c.letter == "c"
        )
        self.assertEqual(dodge.target_id, 2)
        runner_for(state).phase_initial_movement(
            [dodger], fixed_choice("c", target_id=2)
        )
        self.assertEqual(dodger.position, (1, 0))  # a 7-hex jog


class EngagersAreArmedAndStandingTest(TestCase):
    """#820 — movement.md: "One-hex figure | In an armed enemy's front hex";
    "Prone/crawling: All hexes count as rear"."""

    def test_prone_and_unarmed_enemies_do_not_engage(self):
        state = duel_state()
        self.assertTrue(combat_math.is_engaged(state, state.by_id(1)))
        state.by_id(2).prone = True
        self.assertFalse(combat_math.is_engaged(state, state.by_id(1)))
        state.by_id(2).prone = False
        state.by_id(2).weapon = WeaponState()
        self.assertFalse(combat_math.is_engaged(state, state.by_id(1)))
        self.assertFalse(engine.TARMAR.engagement.is_engaged(state, state.by_id(1)))
        state.by_id(2).is_beast = True  # natural weapons are arms
        self.assertTrue(combat_math.is_engaged(state, state.by_id(1)))


class GrappledCasterTest(TestCase):
    """#821 — hand-to-hand-and-grappling.md: "A grappled caster can only
    renew a spell that needs no gestures (Spell Mastery 2+); anything else
    lapses." and "Spellcasting is limited to a spell you can cast with no
    hand gestures and no verbal component — Spell Mastery level 2 and 3
    respectively"."""

    def held_caster(self):
        state = duel_state()
        caster, captor = state.by_id(1), state.by_id(2)
        caster.grappled_by, captor.grappling = 2, 1
        caster.intelligence = caster.wisdom = 14
        caster.mana = caster.max_mana = 10
        return state, caster

    def test_mastery_two_spells_are_renewed_and_the_rest_lapse(self):
        state, caster = self.held_caster()
        caster.active_spells = ["shield", "blur"]
        caster.spell_mastery = {"shield": 2}
        runner_for(state).phase_renew_spells()
        self.assertEqual(caster.active_spells, ["shield"])
        self.assertEqual(caster.mana, 9)

    def test_only_a_mastery_three_spell_is_cast(self):
        state, caster = self.held_caster()
        caster.chosen_spell = "shield"
        caster.spell_mastery = {"shield": 2}
        events = []
        runner_for(state, [[3, 3, 3]], events).cast_spell(caster)
        self.assertEqual(caster.active_spells, [])
        self.assertIn("cannot cast", events_of_type(events, "info")[0]["message"])
        caster.spell_mastery = {"shield": 3}
        caster.spells = ["shield"]
        runner_for(state, [[3, 3, 3]]).cast_spell(caster)
        self.assertEqual(caster.active_spells, ["shield"])
        held_menu = [c.letter for c in policy.choose_option(state, caster).candidates]
        self.assertNotIn("r", held_menu)  # shield is already up
        caster.active_spells = []
        caster.spells = ["shield"]
        held_menu = [c.letter for c in policy.choose_option(state, caster).candidates]
        self.assertIn("r", held_menu)


class StrikeBackWithADaggerTest(TestCase):
    """#822 — hand-to-hand-and-grappling.md: "**Strike Back** — a normal
    unarmed strike (or dagger, if already drawn)". tarmar-engine #102: a held
    figure cannot "ready a new weapon", so it draws no dagger to strike back
    with; drawing one in hand-to-hand is
    ``test_hth_table_and_destinations.DrawDaggerInHandToHandTest``."""

    def held(self):
        state = duel_state()
        held, captor = state.by_id(1), state.by_id(2)
        held.grappled_by, captor.grappling = 2, 1
        return state, held

    def test_strike_back_uses_a_drawn_dagger_and_its_skill(self):
        state, held = self.held()
        held.weapon = DAGGER
        held.weapon_skill_level = 2
        events = []
        runner_for(state, [[10], [4]], events).grapple_strike_back(held)
        self.assertIn("with Dagger", events_of_type(events, "action")[0]["message"])
        self.assertEqual(
            events_of_type(events, "roll")[0]["payload"]["modifier"], 1 + 2 + 4
        )

    def test_a_held_figure_is_offered_no_draw(self):
        """Struggle Free, Strike Back and Hold still, and nothing else, for a
        held figure with a dagger carried and no spell to cast."""
        state, held = self.held()
        held.spare_weapons = [DAGGER]
        self.assertIsNotNone(weapons.dagger_to_draw(held))
        self.assertEqual(letters(state, 1), ["v", "t", "hold_still"])


class HeldFigureReadiesNoWeaponTest(TestCase):
    """tarmar-engine #102 — hand-to-hand-and-grappling.md: a held figure
    cannot "ready a new weapon". Its menu offers no READY WEAPON, CHANGE
    WEAPON, PICK UP WEAPON or DRAW DAGGER, and a figure grappled after
    choosing one in Initial Movement is refused it when it acts: no roll,
    nothing readied, the weapons where they were."""

    REFUSAL = "is held and cannot ready a new weapon"

    def armed_with_a_dagger_to_hand(self, held: bool) -> BattleState:
        """The duel's figure 1, a broadsword in hand, with a dagger carried
        and another lying in its hex; held by figure 2 or not."""
        state = duel_state()
        figure = state.by_id(1)
        figure.spare_weapons = [DAGGER]
        state.ground_weapons = [GroundWeapon(0, 0, DAGGER)]
        if held:
            figure.grappled_by, state.by_id(2).grappling = 2, 1
        return state

    def assert_refused(self, letter: str) -> None:
        """Held, the option is refused; free, the same option readies the
        dagger, so the refusal is the hold's."""
        state = self.armed_with_a_dagger_to_hand(held=True)
        figure = state.by_id(1)
        sword = figure.weapon
        figure.chosen_letter = letter
        events = []
        runner_for(state, [[2, 2, 2]], events).execute_action(figure)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertEqual(figure.weapon, sword)
        self.assertEqual(figure.spare_weapons, [DAGGER])
        self.assertEqual(state.ground_weapons, [GroundWeapon(0, 0, DAGGER)])
        (refusal,) = events_of_type(events, "info")
        self.assertIn(self.REFUSAL, refusal["message"])
        self.assertEqual(
            refusal["payload"],
            {"letter": letter, "stale_choice_refused": actions.REFUSED_WHILE_HELD},
        )

        free = self.armed_with_a_dagger_to_hand(held=False)
        free.by_id(1).chosen_letter = letter
        runner_for(free, [[2, 2, 2]]).execute_action(free.by_id(1))
        self.assertEqual(free.by_id(1).weapon.item_id, "dagger")

    def test_the_set_is_the_three_rearming_options_and_the_draw(self):
        self.assertEqual(actions.NEW_WEAPON_OPTIONS, {"e", "m", "q", "u"})

    def test_ready_weapon_is_refused(self):
        self.assert_refused("e")

    def test_change_weapon_is_refused(self):
        self.assert_refused("m")

    def test_pick_up_weapon_is_refused(self):
        self.assert_refused("q")

    def test_draw_dagger_is_refused(self):
        self.assert_refused("u")

    def test_a_grapple_landing_before_the_figure_acts_refuses_its_choice(self):
        """A full turn: figure 1 chooses CHANGE WEAPON, figure 2, quicker and
        facing a slower figure, attempts hand-to-hand and lands it first in
        the Actions phase; figure 1's change is then refused."""
        state = duel_state()
        changer, grappler = state.by_id(1), state.by_id(2)
        changer.spare_weapons = [DAGGER]
        changer.movement_modifier = -1
        changer.dexterity, grappler.dexterity = 10, 15
        sword = changer.weapon
        grappler_sword = grappler.weapon
        choices = {1: ("m", None), 2: ("o", 1)}

        def choose(_state, actor):
            letter, target_id = choices[actor.combatant_id]
            chosen = Candidate(
                letter, actions.option_name(letter), 1.0, "test", target_id
            )
            return Decision(chosen=chosen, candidates=[chosen])

        events = []
        engine.run_turn(
            state, PurposeRoller({"grapple attempt": [[19]]}), events.append, choose
        )
        self.assertEqual(changer.grappled_by, 2)
        acted = [
            (event["actor"], event["event_type"], event["message"])
            for event in events
            if event["event_type"] in ("action", "info") and event["actor"]
        ]
        self.assertEqual(
            acted,
            [
                ("Fighter 2", "action", "Fighter 2 grapples and holds Fighter 1"),
                ("Fighter 1", "info", f"Fighter 1 {self.REFUSAL}"),
            ],
        )
        self.assertTrue(
            any(
                (event.get("payload") or {}).get(engine.DROPPED_TO_CLOSE)
                for event in events
            )
        )
        self.assertEqual(changer.weapon, sword)
        self.assertEqual(changer.spare_weapons, [DAGGER])
        # The one weapon on the ground is the grappler's, dropped to grapple
        # (tarmar-engine #116); the changer's stays in its hand.
        self.assertEqual(
            [(lying.position, lying.weapon.name) for lying in state.ground_weapons],
            [(grappler.position, grappler_sword.name)],
        )


#: The ``stale_choice_refused`` payload of a stale choice refused on each side.
REFUSED_ON = {
    "held": actions.REFUSED_WHILE_HELD,
    "holding": actions.REFUSED_WHILE_HOLDING,
}


def refused_in_a_grapple(event: dict) -> bool:
    """Is the event a stale choice refused in a grapple (#122)?"""
    return event["payload"].get("stale_choice_refused") in REFUSED_ON.values()


def choosing_by_figure(choices: dict[int, tuple[str, int | None]]):
    """A choose_option that picks, for each figure by id, the option and
    target given (players' choices)."""

    def choose(_state, actor):
        letter, target_id = choices[actor.combatant_id]
        chosen = Candidate(letter, actions.option_name(letter), 1.0, "test", target_id)
        return Decision(chosen=chosen, candidates=[chosen])

    return choose


def board_of(state: BattleState) -> dict:
    """The figures and the weapons on the ground, as the state records them:
    what an action changes, without the event counter its log line moves."""
    recorded = state.to_dict()
    return {
        "combatants": recorded["combatants"],
        "ground_weapons": recorded["ground_weapons"],
    }


def _arm_with_a_bow(figure) -> None:
    figure.weapon = SMALL_BOW


def _lay_down(figure) -> None:
    figure.prone = True


def _nothing_to_set_up(_figure) -> None:
    return None


#: Each option a figure in a live grapple may have chosen before it took
#: hold, outside its side's menu, with its target and what the figure needs
#: to take it (tarmar-engine #122). READY WEAPON, CHANGE WEAPON, PICK UP
#: WEAPON and DRAW DAGGER, refused to a held figure since #102, are
#: :class:`HeldFigureReadiesNoWeaponTest`'s.
STALE_CHOICES: dict[str, tuple[int | None, Callable[[Any], None]]] = {
    "j": (2, _nothing_to_set_up),
    "b": (2, _nothing_to_set_up),
    "f": (2, _arm_with_a_bow),
    "l": (2, _arm_with_a_bow),
    "k": (None, _nothing_to_set_up),
    "c": (None, _nothing_to_set_up),
    "d": (None, _nothing_to_set_up),
    "g": (None, _lay_down),
    "p": (None, _lay_down),
    "n": (None, _nothing_to_set_up),
    "o": (2, _nothing_to_set_up),
}
#: What the grappler may have chosen besides, outside its own menu: the held
#: figure's own options and the weapon options.
HOLDER_STALE_CHOICES = {
    **STALE_CHOICES,
    "v": (1, _nothing_to_set_up),
    "t": (1, _nothing_to_set_up),
    "hold_still": (None, _nothing_to_set_up),
    "e": (None, _nothing_to_set_up),
    "m": (None, _nothing_to_set_up),
    "q": (None, _nothing_to_set_up),
    "u": (None, _nothing_to_set_up),
}
#: The held figure's stale choices of the grappler's own options.
HELD_STALE_CHOICES = {
    **STALE_CHOICES,
    "maintain": (None, _nothing_to_set_up),
    "squeeze": (2, _nothing_to_set_up),
    "release": (None, _nothing_to_set_up),
}


class StaleChoiceInAGrappleTest(TestCase):
    """tarmar-engine #122 — hand-to-hand-and-grappling.md gives each side of
    a live grapple its whole menu: the held figure Struggle Free, Strike Back
    and Hold still, the grappler Maintain, Squeeze and Release, each with
    the casts the page allows. An option chosen before the grapple took hold
    and outside that menu is refused with one line when the figure acts, and
    its turn is lost: no roll, no stance, no drop or rise. Each case runs the
    same option for a figure in no grapple, which is not refused."""

    def acting(self, letter: str, side: str, stale: dict):
        """The duel with figure 1 held by figure 2 (``side`` "held" or
        "holding", whose figure acts) or in no grapple ("free", figure 1
        acts), the actor set up for ``letter`` as ``stale`` says and its
        choice made, aimed at the other figure where it is aimed at all."""
        state = duel_state()
        state.ground_weapons = [GroundWeapon(0, 0, DAGGER), GroundWeapon(1, 0, DAGGER)]
        if side != "free":
            state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
        actor = state.by_id(2 if side == "holding" else 1)
        other = state.by_id(1 if side == "holding" else 2)
        aimed, set_up = stale[letter]
        actor.spare_weapons = [DAGGER]
        set_up(actor)
        actor.chosen_letter = letter
        actor.chosen_target = None if aimed is None else other.combatant_id
        return state, actor

    @staticmethod
    def control_side(letter: str, side: str) -> str:
        """Where the option is not refused: the other side of the grapple
        for an option on its menu, else a figure in no grapple."""
        if side == "held" and letter in actions.HOLDING_MENU:
            return "holding"
        if side == "holding" and letter in actions.HELD_MENU:
            return "held"
        return "free"

    def assert_refused(self, letter: str, side: str) -> None:
        stale = HOLDER_STALE_CHOICES if side == "holding" else HELD_STALE_CHOICES
        state, actor = self.acting(letter, side, stale)
        before = board_of(state)
        events = []
        runner_for(state, [[19], [4, 4], [2, 2, 2]], events).execute_action(actor)
        words = "is held" if side == "held" else f"is holding {state.by_id(1).name}"
        refused = (
            "ready a new weapon"
            if letter in actions.NEW_WEAPON_OPTIONS
            else "take the action chosen"
        )
        self.assertEqual(
            [
                (event["event_type"], event["message"], event["payload"])
                for event in events
            ],
            [
                (
                    "info",
                    f"{actor.name} {words} and cannot {refused}",
                    {"letter": letter, "stale_choice_refused": REFUSED_ON[side]},
                )
            ],
        )
        self.assertEqual(board_of(state), before)

        control = self.control_side(letter, side)
        allowed, figure = self.acting(letter, control, stale)
        events = []
        runner_for(allowed, [[19], [4, 4], [2, 2, 2]], events).execute_action(figure)
        self.assertTrue(events, f"{letter} does nothing for a {control} figure")
        self.assertFalse(
            [event for event in events if refused_in_a_grapple(event)],
            f"{letter} is refused to a {control} figure",
        )

    def test_no_defend_or_dodge_line_for_a_held_figure(self):
        """The "+4 TN" stance line appears only for a figure in no grapple."""
        for letter, words in (("k", "defends (+4 TN"), ("c", "dodges (+4 TN")):
            with self.subTest(letter):
                state, held = self.acting(letter, "held", HELD_STALE_CHOICES)
                events = []
                runner_for(state, [], events).execute_action(held)
                self.assertFalse([e for e in events if words in e["message"]])
                self.assertFalse(held.defending or held.dodging)
                free, figure = self.acting(letter, "free", HELD_STALE_CHOICES)
                events = []
                runner_for(free, [], events).execute_action(figure)
                self.assertTrue([e for e in events if words in e["message"]])

    def test_every_option_outside_a_sides_menu_is_refused(self):
        """Refused by default: every key the engine knows, past the two
        menus and MOVE (whose movement is made before any grapple takes
        hold), a working's craft included."""
        known = {
            *actions.ALL_OPTIONS,
            *actions.MOVE_VARIANTS,
            *actions.MAGIC_ACTIONS,
            actions.ANCHOR_OPTION,
            *actions.GRAPPLED_ACTIONS,
            *actions.GRAPPLER_ACTIONS,
        } - {"a", "sprint"}
        for side, menu in (
            ("held", actions.HELD_MENU),
            ("holding", actions.HOLDING_MENU),
        ):
            for letter in sorted(known - menu):
                with self.subTest(side=side, letter=letter):
                    state = duel_state()
                    state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
                    actor = state.by_id(2 if side == "holding" else 1)
                    actor.chosen_letter = letter
                    events = []
                    runner_for(state, [], events).execute_action(actor)
                    (event,) = events
                    self.assertEqual(
                        event["payload"],
                        {"letter": letter, "stale_choice_refused": REFUSED_ON[side]},
                    )

    def test_each_sides_offered_menu_is_within_what_the_engine_takes(self):
        """What the menu offers either side, the engine does not refuse."""
        state = duel_state()
        state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
        for figure_id, menu in ((1, actions.HELD_MENU), (2, actions.HOLDING_MENU)):
            offered = {
                actions.base_option(candidate.letter)
                for candidate in policy.choose_option(
                    state, state.by_id(figure_id), every_target=True
                ).candidates
            }
            self.assertLessEqual(offered, menu)

    def test_a_casters_offered_menu_is_within_what_the_engine_takes(self):
        """Two mages at Spell Mastery 3, one held and one holding, under
        Push, Borrowing, Counterspell, True Magic and Runaway: every key
        either side's menu offers is on its grapple menu, and the magic the
        grapple leaves (a cast, a counter, an anchor) is among them, so the
        check is not empty. Each side is read with no Runaway running and
        with one running on both figures, which is what puts an anchor on
        the menu."""
        magic = replace(
            craft_rules(),
            counterspell=example_counterspell_rules(),
            runaway=example_runaway_rules(),
        )
        mage = {
            "intelligence": 18,
            "spells": ["fire_missile", "shield", "heal"],
            "spell_mastery": {"fire_missile": 3, "shield": 3, "heal": 3},
            "skill_levels": {KNOT_SKILL: KNOTWORK_LEVEL},
            "mana": 10,
            "max_mana": 10,
        }
        offered_anywhere: set[str] = set()
        borrowed = False
        for runaways in (False, True):
            state = wizard_state(q=2, **mage)
            other = state.by_id(2)
            for field, value in mage.items():
                setattr(other, field, value)
            # Short of mana, so a cast past the purse is offered borrowing.
            state.by_id(1).mana = other.mana = 1
            state.by_id(1).grappled_by, other.grappling = 2, 1
            if runaways:
                for figure in state.combatants:
                    figure.runaway = RunawayState("fire_missile", 1)
            for figure_id, menu in (
                (1, actions.HELD_MENU),
                (2, actions.HOLDING_MENU),
            ):
                with self.subTest(runaways=runaways, figure=figure_id):
                    candidates = policy.choose_option(
                        state,
                        state.by_id(figure_id),
                        magic=magic,
                        every_target=True,
                    ).candidates
                    offered = {
                        actions.base_option(candidate.letter)
                        for candidate in candidates
                    }
                    self.assertLessEqual(offered, menu)
                    offered_anywhere |= offered
                    borrowed |= any(candidate.borrow for candidate in candidates)
        self.assertLessEqual(
            {"r", actions.COUNTER_OPTION, actions.ANCHOR_OPTION}, offered_anywhere
        )
        self.assertTrue(borrowed, "no borrowing cast was offered")

    def test_a_held_figures_attack_is_refused_once_the_grapple_lands(self):
        """A full turn: figure 1 chooses ATTACK, figure 2, quicker and facing
        a slower figure, lands hand-to-hand first in the Actions phase;
        figure 1's swing is then refused."""
        state = duel_state()
        swinger, grappler = state.by_id(1), state.by_id(2)
        swinger.movement_modifier = -1
        swinger.dexterity, grappler.dexterity = 10, 15
        events = []
        engine.run_turn(
            state,
            PurposeRoller({"grapple attempt": [[19]]}),
            events.append,
            choosing_by_figure({1: ("j", 2), 2: ("o", 1)}),
        )
        self.assertEqual(swinger.grappled_by, 2)
        self.assertEqual(
            [
                (event["actor"], event["event_type"], event["message"])
                for event in events
                if event["event_type"] in ("action", "info", "status")
                and event["actor"]
            ],
            [
                # Hand-to-hand needs free hands: the grappler's sword drops
                # first (tarmar-engine #116).
                (
                    "Fighter 2",
                    "status",
                    "Fighter 2 drops the Broadsword to fight in close",
                ),
                ("Fighter 2", "action", "Fighter 2 grapples and holds Fighter 1"),
                (
                    "Fighter 1",
                    "info",
                    "Fighter 1 is held and cannot take the action chosen",
                ),
            ],
        )
        self.assertEqual(
            [
                (event["actor"], event["payload"]["purpose"])
                for event in events_of_type(events, "roll")
            ],
            [
                ("Fighter 1", "initiative"),
                ("Fighter 2", "initiative"),
                ("Fighter 2", "grapple attempt"),
            ],
        )
        self.assertEqual(grappler.fatigue, grappler.max_fatigue)

    def test_a_grapplers_attack_is_refused_in_a_full_turn(self):
        """A full turn with the hold taken on an earlier one. Only its own
        action puts a figure in a hold, so a grappler cannot be caught by
        one between choosing and acting as a held figure can; this is the
        same refusal reached through a whole turn, for a choice the
        grappler's menu does not hold (a client's, or a stale one)."""
        state = duel_state()
        state.by_id(1).grappled_by, state.by_id(2).grappling = 2, 1
        events = []
        engine.run_turn(
            state,
            PurposeRoller({}),
            events.append,
            choosing_by_figure({1: ("hold_still", None), 2: ("j", 1)}),
        )
        grappler_lines = [
            (event["event_type"], event["message"])
            for event in events
            if event["actor"] == "Fighter 2"
            and event["event_type"] != "decision"
            and not (
                event["event_type"] == "roll"
                and event["payload"]["purpose"] == "initiative"
            )
        ]
        self.assertEqual(
            grappler_lines,
            [
                (
                    "info",
                    "Fighter 2 is holding Fighter 1 and cannot take the action chosen",
                )
            ],
        )
        self.assertEqual(state.by_id(1).fatigue, state.by_id(1).max_fatigue)


def _refusal_test(letter: str, side: str):
    def test(self):
        self.assert_refused(letter, side)

    test.__doc__ = f"{side}: {actions.option_name(letter)} ({letter}) is refused"
    return test


for _side, _stale in (("held", HELD_STALE_CHOICES), ("holding", HOLDER_STALE_CHOICES)):
    for _letter in _stale:
        setattr(
            StaleChoiceInAGrappleTest,
            f"test_{_side}_{_letter}_is_refused",
            _refusal_test(_letter, _side),
        )


class HthEntryConditionsTest(TestCase):
    """#823 — hand-to-hand-and-grappling.md: "only if one of these holds: the
    enemy has their back to a wall, is down/prone/kneeling, has a lower
    movement modifier than you, you're attacking from their rear, or they
    simply agree"."""

    def test_no_condition_no_grapple(self):
        state = duel_state()
        self.assertNotIn("o", letters(state, 1))
        attacker = state.by_id(1)
        attacker.chosen_target = 2
        events = []
        runner_for(state, [[20]], events).attempt_grapple(attacker)
        self.assertIsNone(attacker.grappling)
        self.assertEqual(
            events_of_type(events, "info")[0]["payload"]["grapple_refused"], "no_entry"
        )

    def test_the_grapple_candidate_names_an_admitted_target(self):
        # Two adjacent enemies: the lower id is face on and equally quick,
        # the other is slower — only the second may be grappled.
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=1, r=0, facing=3),
                make_combatant(3, q=0, r=1, facing=4, movement_modifier=-1),
            ],
        )
        grapple = next(
            c
            for c in policy.choose_option(state, state.by_id(1)).candidates
            if c.letter == "o"
        )
        self.assertEqual(grapple.target_id, 3)

    def test_each_condition_admits_it(self):
        cases = {
            "from their rear": {"facing": 0},
            "their back is to the wall": {"q": 6, "r": 0, "facing": 3},
            "they are slower": {"movement_modifier": -1},
        }
        for reason, overrides in cases.items():
            state = duel_state()
            defender = state.by_id(2)
            if "q" in overrides:
                state.by_id(1).position = (5, 0)
            for field, value in overrides.items():
                setattr(defender, field, value)
            self.assertEqual(
                combat_math.hth_entry_reason(state, state.by_id(1), defender), reason
            )
        state = duel_state()
        state.by_id(2).prone = True
        self.assertEqual(
            combat_math.hth_entry_reason(state, state.by_id(1), state.by_id(2)),
            "they are down",
        )


class CriticalModifierOnceTest(TestCase):
    """#824 — attack-rolls.md: "**Natural 20** → auto-hit regardless of TN,
    and a **critical**: roll the weapon's damage dice **twice**"."""

    def test_the_page_says_so(self):
        text = (SPEC / "combat" / "action-options" / "attack-rolls.md").read_text()
        self.assertIn("roll the weapon's\n  damage dice **twice**", text)

    def test_the_dice_roll_twice_and_the_modifier_counts_once(self):
        state = duel_state()
        attacker = state.by_id(1)
        attacker.weapon = WeaponState(
            item_id="great_hammer",
            name="Great Hammer",
            weapon_class="Heavy Striking",
            damage="2d6+2",
        )
        events = []
        runner_for(state, [[20], [1], [3, 3], [4, 4]], events).resolve_attack(
            attacker, state.by_id(2), ranged=False
        )
        damage_rolls = rolls_of(events, "damage")
        # The hammer's +2 and the wielder's STR 12 +1 (tarmar-rules#4) are
        # one modifier, added with the first roll only.
        self.assertEqual(
            [r["payload"]["specification"] for r in damage_rolls], ["2d6+3", "2d6"]
        )
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - (6 + 3 + 8))


class UnconsciousCasterTest(TestCase):
    """#826 — casting-spells.md: "Continuing spells require mana payment each
    turn during Phase 2 of combat. Unrenewed spells end immediately."."""

    def test_an_unconscious_casters_spells_end(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.active_spells = ["shield"]
        caster.mana = 5
        caster.conscious = False
        events = []
        runner_for(state, events=events).phase_renew_spells()
        self.assertEqual(caster.active_spells, [])
        self.assertEqual(caster.mana, 5)
        self.assertIn("unconscious", events_of_type(events, "status")[0]["message"])


class HthByAgreementTest(TestCase):
    """#867 (landed in this pass on review) — hand-to-hand-and-grappling.md:
    "or they simply agree. Once you're sharing a hex, **both combatants get
    +4** to their to-hit rolls"."""

    def bare_pair(self, **second):
        first = make_combatant(
            1, q=0, r=0, facing=0, weapon=WeaponState(damage="1d6-2")
        )
        other = make_combatant(
            2, q=1, r=0, facing=3, weapon=WeaponState(damage="1d6-2"), **second
        )
        return BattleState(arena_radius=6, combatants=[first, other])

    def test_two_bare_handed_figures_fight_hand_to_hand(self):
        state = self.bare_pair()
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, "t")
        self.assertEqual(
            combat_math.hth_entry_reason(state, state.by_id(1), state.by_id(2)),
            "both bare-handed",
        )

    def test_the_struck_figure_strikes_back_at_plus_four(self):
        state = self.bare_pair()
        first, second = state.by_id(1), state.by_id(2)
        first.chosen_target, second.chosen_target = 2, 1
        runner_for(state, [[2]]).hth_strike(first)
        self.assertEqual(second.hth_with, [1])
        # Armed now: no bare-handed agreement, but the pair is in HTH.
        second.weapon = DAGGER
        self.assertEqual(
            combat_math.hth_entry_reason(state, second, first),
            "already in hand-to-hand",
        )
        events = []
        runner_for(state, [[10], [3]], events).hth_strike(second)
        self.assertEqual(
            events_of_type(events, "roll")[0]["payload"]["modifier"], 1 + 4
        )

    def test_bare_hands_against_a_weapon_keep_the_conditions(self):
        state = self.bare_pair()
        state.by_id(2).weapon = BROADSWORD
        self.assertIsNone(
            combat_math.hth_entry_reason(state, state.by_id(1), state.by_id(2))
        )

    def test_an_enemy_closing_on_you_agrees(self):
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        second.chosen_letter, second.chosen_target = "o", 1
        self.assertEqual(
            combat_math.hth_entry_reason(state, first, second), "they close in too"
        )

    def test_hand_to_hand_ends_when_the_pair_parts(self):
        state = self.bare_pair()
        first, second = state.by_id(1), state.by_id(2)
        first.chosen_target = 2
        runner = runner_for(state, [[2]])
        runner.hth_strike(first)
        second.position = (3, 0)
        runner._start_of_turn_missile_state()
        self.assertEqual(first.hth_with, [])
        self.assertEqual(second.hth_with, [])


class GrapplerCastsTest(TestCase):
    """#821 on review — both sides of a hold have their hands full:
    "one or both hands are occupied holding on or being held"."""

    def holder(self):
        state = duel_state()
        holder, held = state.by_id(1), state.by_id(2)
        holder.grappling, held.grappled_by = 2, 1
        holder.intelligence = holder.wisdom = 14
        holder.mana = holder.max_mana = 10
        return state, holder

    def test_the_grappler_renews_only_mastery_two_spells(self):
        state, holder = self.holder()
        holder.active_spells = ["shield", "blur"]
        holder.spell_mastery = {"shield": 2}
        events = []
        runner_for(state, events=events).phase_renew_spells()
        self.assertEqual(holder.active_spells, ["shield"])
        self.assertIn(
            "is holding a grapple", events_of_type(events, "status")[0]["message"]
        )

    def test_the_grappler_is_offered_a_mastery_three_cast(self):
        state, holder = self.holder()
        holder.spells = ["shield"]
        self.assertNotIn("r", letters(state, 1))
        holder.spell_mastery = {"shield": 3}
        self.assertIn("r", letters(state, 1))


def swings_of(events: list[dict], name: str) -> list[dict]:
    """The attack lines of the figure named, in order."""
    return [
        event
        for event in events_of_type(events, "action")
        if event["actor"] == name and "weapon" in event["payload"]
    ]


class RangeZeroSwingTest(TestCase):
    """tarmar-engine #116, Spencer's rulings of 2026-12-08: a weapon kept in
    hand-to-hand, any but a dagger, swings at the figure's partner at range
    zero, −4 to hit overall, the HTH +4 not added; an attack chosen before an
    enemy's strike put the pair in close is made so, not lost."""

    @staticmethod
    def swing(*, in_close: bool, weapon: WeaponState | None = None) -> list[dict]:
        """Figure 1's ATTACK (j) at figure 2 in the duel, the pair in
        hand-to-hand or not; the events it logs."""
        state = duel_state()
        first = state.by_id(1)
        if weapon is not None:
            first.weapon = weapon
        if in_close:
            first.hth_with, state.by_id(2).hth_with = [2], [1]
        first.chosen_letter, first.chosen_target = "j", 2
        events: list[dict] = []
        runner_for(state, [[10], [3, 3]], events).execute_action(first)
        return events

    def test_a_swing_at_a_partner_is_four_less_to_hit_and_says_so(self):
        (apart,) = swings_of(self.swing(in_close=False), "Fighter 1")
        (close,) = swings_of(self.swing(in_close=True), "Fighter 1")
        self.assertEqual(hexes.RANGE_ZERO_TO_HIT, -4)
        self.assertEqual(
            close["payload"]["to_hit_bonus"],
            apart["payload"]["to_hit_bonus"] + hexes.RANGE_ZERO_TO_HIT,
        )
        self.assertEqual(
            close["payload"][engine.RANGE_ZERO_TO_HIT_KEY], hexes.RANGE_ZERO_TO_HIT
        )
        self.assertNotIn(engine.RANGE_ZERO_TO_HIT_KEY, apart["payload"])
        self.assertIn(
            "with Broadsword at range zero (-4 to hit) (d20", close["message"]
        )
        self.assertIn("with Broadsword at 1 hex (d20", apart["message"])
        # Nothing else about the swing changes: the weapon, the Target Number.
        for key in ("weapon", "target_number", "distance"):
            self.assertEqual(close["payload"][key], apart["payload"][key], key)

    def test_a_dagger_swung_in_close_is_a_dagger_strike_at_the_hth_bonus(self):
        """Ruling 5 on tarmar-engine #116: the HTH +4 is for bare hands and a
        dagger, so a melee attack made with a dagger in close takes it."""
        (close,) = swings_of(self.swing(in_close=True, weapon=DAGGER), "Fighter 1")
        (apart,) = swings_of(self.swing(in_close=False, weapon=DAGGER), "Fighter 1")
        self.assertEqual(
            close["payload"]["to_hit_bonus"],
            apart["payload"]["to_hit_bonus"] + hexes.HTH_TO_HIT_BONUS,
        )
        self.assertNotIn(engine.RANGE_ZERO_TO_HIT_KEY, close["payload"])

    def test_a_beast_is_not_in_hand_to_hand_and_swings_as_ever(self):
        state = duel_state()
        first = state.by_id(1)
        first.is_beast = True
        first.hth_with = [2]
        self.assertFalse(combat_math.in_close(first))
        self.assertFalse(combat_math.swings_at_range_zero(first, close=True))

    def test_a_held_figure_has_no_swing_on_its_menu(self):
        """Ruling 6: a held figure's menu is the hold's (#122)."""
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        first.grappled_by, second.grappling = 2, 1
        first.hth_with, second.hth_with = [2], [1]
        self.assertNotIn("j", letters(state, 1))
        self.assertNotIn("j", letters(state, 2))

    def test_an_attack_chosen_before_the_enemy_closes_swings_at_range_zero(self):
        """Figure 1, slower than figure 2, attacks it; figure 2 strikes it in
        close (an entry condition holds: "they are slower"), its own sword
        dropped first. Whoever has the higher DEX acts first. Figure 2 first:
        the pair are in hand-to-hand when figure 1 acts, and its ATTACK is
        made at range zero. Figure 1 first: it is made at 1 hex."""
        for figure_one_dexterity, at_range_zero in ((10, True), (14, False)):
            with self.subTest(figure_one_dexterity=figure_one_dexterity):
                state = duel_state()
                first, second = state.by_id(1), state.by_id(2)
                first.movement_modifier, first.dexterity = -1, figure_one_dexterity
                second.dexterity = 12
                events: list[dict] = []
                engine.run_turn(
                    state,
                    SeededStubRoller(1),
                    events.append,
                    choosing_by_figure({1: ("j", 2), 2: ("t", 1)}),
                )
                (swing,) = [
                    event
                    for event in swings_of(events, first.name)
                    if event["payload"]["weapon"] == "Broadsword"
                ]
                self.assertEqual(
                    engine.RANGE_ZERO_TO_HIT_KEY in swing["payload"], at_range_zero
                )
                self.assertEqual(first.hth_with, [2])
                self.assertFalse(weapons.holds_weapon_unusable_in_close(second))


class FreeHandsToCloseTest(TestCase):
    """tarmar-engine #116, Spencer's rulings of 2026-12-08: hand-to-hand needs
    free hands or a dagger in hand. A figure holding another weapon is
    offered o, t and the CHARGE ATTACK into hand-to-hand, and drops the
    weapon, free, to its hex as it closes; the line's payload says so."""

    @staticmethod
    def closing(letter: str, faces: list[list[int]], **figure_one) -> tuple:
        """Figure 1 takes ``letter`` at figure 2, which is slower, so an entry
        condition holds; the state, figure 1 and the events."""
        state = duel_state()
        first = state.by_id(1)
        state.by_id(2).movement_modifier = -1
        for field, value in figure_one.items():
            setattr(first, field, value)
        first.chosen_letter, first.chosen_target = letter, 2
        events: list[dict] = []
        runner_for(state, faces, events).execute_action(first)
        return state, first, events

    def dropped(self, events: list[dict]) -> list[dict]:
        return [
            event
            for event in events
            if (event.get("payload") or {}).get(engine.DROPPED_TO_CLOSE)
        ]

    def test_an_hth_attack_drops_the_sword_and_strikes_bare_handed(self):
        state, first, events = self.closing("t", [[10], [3]])
        (drop,) = self.dropped(events)
        self.assertEqual(
            (drop["event_type"], drop["message"], drop["payload"]),
            (
                "status",
                "Fighter 1 drops the Broadsword to fight in close",
                {
                    engine.DROPPED_TO_CLOSE: True,
                    "weapon": "Broadsword",
                    "lands_at": [0, 0],
                },
            ),
        )
        self.assertEqual(first.weapon.item_id, "")
        self.assertEqual(
            [(lying.position, lying.weapon.name) for lying in state.ground_weapons],
            [((0, 0), "Broadsword")],
        )
        (strike,) = swings_of(events, first.name)
        self.assertNotEqual(strike["payload"]["weapon"], "Broadsword")
        self.assertLess(events.index(drop), events.index(strike))

    def test_a_grapple_attempt_drops_the_sword_first(self):
        _state, first, events = self.closing("o", [[2]])
        self.assertEqual(len(self.dropped(events)), 1)
        self.assertEqual(first.weapon.item_id, "")

    def test_a_dagger_or_bare_hands_drop_nothing(self):
        for weapon in (DAGGER, WeaponState()):
            with self.subTest(weapon=weapon.name):
                _state, first, events = self.closing("t", [[10], [3]], weapon=weapon)
                self.assertEqual(self.dropped(events), [])
                self.assertEqual(first.weapon, weapon)

    def test_a_strike_with_no_way_in_keeps_the_sword(self):
        state, first, events = self.closing("t", [], movement_modifier=-1)
        self.assertEqual(self.dropped(events), [])
        self.assertEqual(first.weapon.name, "Broadsword")
        self.assertEqual(state.ground_weapons, [])

    def test_the_menu_offers_a_sword_holder_the_strike_and_says_it_drops(self):
        state = duel_state()
        first = state.by_id(1)
        state.by_id(2).movement_modifier, first.movement_modifier = -1, 0
        decision = policy.choose_option(state, first)
        (strike,) = [c for c in decision.candidates if c.letter == "t"]
        self.assertIn("bare hands, the Broadsword dropped first", strike.rationale)
        self.assertIn("o", [c.letter for c in decision.candidates])

    def test_in_close_a_sword_holder_chooses_between_swing_and_strike(self):
        state = duel_state()
        first, second = state.by_id(1), state.by_id(2)
        first.hth_with, second.hth_with = [2], [1]
        decision = policy.choose_option(state, first)
        offered = {c.letter: c for c in decision.candidates}
        # x, SHEATHE WEAPON, last: Spencer's ruling 14 on tarmar-engine #116.
        self.assertEqual(list(offered), ["t", "v", "j", "x"])
        self.assertIn("at range zero (-4 to hit)", offered["j"].rationale)
        self.assertIn("the Broadsword dropped first", offered["t"].rationale)
        swing = offered["j"].forecast
        apart = policy._attack_forecast(
            replace(first, hth_with=[]), second, ranged=False
        )[0]
        assert swing is not None and swing.bonus is not None
        assert apart.bonus is not None
        self.assertEqual(swing.bonus, apart.bonus + hexes.RANGE_ZERO_TO_HIT)
