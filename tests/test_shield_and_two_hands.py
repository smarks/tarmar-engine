"""A shield beside a weapon that takes both hands (tarmar-engine #128).

armor-and-shields.md: beside one, "a shield gives you nothing". Its Target
Number bonus, its stops and its DEX penalty come and go together, with the
weapon in hand at that moment.
"""

import ast
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

import tarmar_engine
from tarmar_engine import actions, combat_math, engine, policy, weapons
from tarmar_engine.spells import get_spell
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    GroundWeapon,
    WeaponState,
)

from .test_cast_pieces import hand_to_hand
from .test_craft import crafter
from .test_engine import (
    ScriptedRoller,
    SeededStubRoller,
    duel_state,
    events_of_type,
    rolls_of,
)
from .test_forecast_penalties import engine_rolls, option
from .test_magic import wizard_state
from .test_policy import bow
from .test_state import make_combatant
from .test_true_magic_menu import menu

SWORD = make_combatant().weapon
HAMMER = WeaponState(
    item_id="great_hammer",
    name="Great Hammer",
    weapon_class="Striking",
    damage="3d6",
    str_req=12,
    two_handed=True,
)
DAGGER = WeaponState(
    item_id="dagger",
    name="Dagger",
    weapon_class="Piercing",
    damage="1d6",
    hth_usable=True,
)
BARE = WeaponState(damage="1d6-2")
#: A shield's numbers here: invented, and unlike each other.
SHIELD = {"shield_bonus": 3, "shield_stops": 2, "shield_dex_penalty": -1}
OUT_OF_USE = (
    "Fighter 1's shield (+3 TN, 2 stops, -1 DEX) is out of use: the Great "
    "Hammer takes both hands"
)
BACK_IN_USE = "Fighter 1's shield (+3 TN, 2 stops, -1 DEX) is back in use"


def bearer(weapon: WeaponState, combatant_id: int = 1, **fields) -> CombatantState:
    """A figure with a shield, 5 stops in all and DEX 12, ``weapon`` in hand."""
    return make_combatant(
        combatant_id, **{"stops": 5, **SHIELD, **fields}, weapon=weapon
    )


def bearers_duel(weapon: WeaponState, **fields) -> BattleState:
    """A shield-bearer beside an enemy."""
    state = duel_state()
    state.combatants[0] = bearer(weapon, **fields)
    return state


class WhatTheShieldGivesTest(TestCase):
    def numbers(self, figure: CombatantState) -> tuple[int, int, int]:
        """The Target Number to hit the figure, its stops and its DEX."""
        striker = make_combatant(2, q=1, r=0, facing=3)
        target = combat_math.attack_numbers(striker, figure, ranged=False)
        return (
            target.target_number,
            combat_math.stops_counted(figure),
            figure.adjusted_dexterity,
        )

    def test_all_three_together_or_none(self):
        unshielded = self.numbers(make_combatant(dexterity=13, stops=3))
        target_number, stops, _dexterity = unshielded
        with_shield = (target_number + 3, stops + 2, 12)
        for weapon, expected in (
            (SWORD, with_shield),
            (BARE, with_shield),
            (DAGGER, with_shield),
            (HAMMER, unshielded),
            (replace(bow(), two_handed=True), unshielded),
        ):
            with self.subTest(weapon=weapon.name):
                self.assertEqual(self.numbers(bearer(weapon)), expected)

    def test_a_held_figures_shield_protects_nothing_and_still_weighs(self):
        figure = bearer(SWORD, grappled_by=9)
        self.assertFalse(combat_math.shield_protects(figure))
        self.assertEqual(combat_math.stops_counted(figure), 3)
        self.assertEqual(figure.adjusted_dexterity, 12)

    def test_a_penalty_that_adds_to_dex_is_refused(self):
        with self.assertRaises(ValueError) as refused:
            make_combatant(shield_dex_penalty=1)
        self.assertIn("shield_dex_penalty", str(refused.exception))

    def test_a_battle_saved_before_the_fields_counts_the_shield(self):
        state = bearers_duel(HAMMER)
        saved = state.to_dict()
        for key in [key for key in saved if key.endswith("_additions")]:
            del saved[key]
        old = BattleState.from_dict(saved).by_id(1)
        self.assertTrue(old.shield_counts)
        self.assertEqual(old.adjusted_dexterity, 12)

    def test_the_dex_that_comes_back_orders_the_turn(self):
        """DEX 12 with the shield's 1 taken off, after an even 12 with the
        lower id, and before it at 13."""
        even = make_combatant(1)
        for weapon, first in ((SWORD, 1), (HAMMER, 2)):
            with self.subTest(weapon=weapon.name):
                order = sorted(
                    [bearer(weapon, 2), even], key=combat_math.action_order_key
                )
                self.assertEqual(order[0].combatant_id, first)

    def test_a_finesse_weapon_is_weighed_at_the_dex_it_would_have(self):
        """A quick figure's DEX bonus to damage, at the DEX with that weapon in
        hand and not the one it holds now."""
        pike = replace(HAMMER, weapon_class="Piercing")
        spear = replace(pike, two_handed=False)
        figure = bearer(SWORD, strength=10, dexterity=15, shield_dex_penalty=-5)
        self.assertGreater(
            combat_math.blow_damage_bonus(figure, pike),
            combat_math.blow_damage_bonus(figure, spear),
        )


class NothingReadsTheRawFieldsTest(TestCase):
    """A roll, an order, a forecast or a score that read ``dexterity`` itself
    would keep the shield's penalty beside a two-handed weapon."""

    #: Each field, and the functions that may read it.
    READERS = {
        "dexterity": {"dexterity_with"},
        "shield_dex_penalty": {
            "__post_init__",
            "dexterity_with",
            "has_shield",
            "shield_change_text",
        },
        "shield_bonus": {"attack_numbers", "has_shield", "shield_change_text"},
        "shield_stops": {
            "__post_init__",
            "has_shield",
            "shield_change_text",
            "stops_counted",
        },
        "stops": {"__post_init__", "stops_counted"},
        "two_handed": {"shield_counts_beside"},
    }

    def reads(self, field: str) -> set[tuple[str, str]]:
        """Where the Tarmar engine reads the field, by module and function:
        as an attribute, or by its name in a string ``getattr`` could take."""
        found = set()
        package = Path(tarmar_engine.__file__).parent
        for path in sorted(package.glob("*.py")):
            if path.name in ("snapshot_baseline.py", "house_rulings.py"):
                continue
            tree = ast.parse(path.read_text())
            functions = [
                node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
            ]
            for node in ast.walk(tree):
                is_read = (
                    isinstance(node, ast.Attribute)
                    and node.attr == field
                    and isinstance(node.ctx, ast.Load)
                ) or (isinstance(node, ast.Constant) and node.value == field)
                if not is_read:
                    continue
                around = [
                    function.name
                    for function in functions
                    if function.lineno <= node.lineno <= (function.end_lineno or 0)
                ]
                found.add((path.name, around[-1] if around else ""))
        return found

    def test_only_the_readers_named_here(self):
        for field, readers in self.READERS.items():
            with self.subTest(field=field):
                self.assertEqual({name for _path, name in self.reads(field)}, readers)


class TheLogSaysSoTest(TestCase):
    """Every way a weapon is taken up or leaves the hand."""

    def lines(self, state: BattleState, act, faces=()) -> list[dict]:
        """The events that speak of the shield, after ``act`` on the runner;
        each is the one after the line that tells of the change."""
        events: list[dict] = []
        act(
            engine.TurnRunner(state, ScriptedRoller(list(faces)), events.append),
            state.by_id(1),
        )
        told = [event for event in events if "shield_counts" in event["payload"]]
        for event in told:
            self.assertEqual(
                (event["event_type"], event["actor"]), ("status", "Fighter 1")
            )
            self.assertIs(
                event["payload"]["shield_counts"], state.by_id(1).shield_counts
            )
            self.assertGreater(events.index(event), 0)
        return [event["message"] for event in told]

    def rearming(self, in_hand: WeaponState, taken: WeaponState):
        """Each option that takes ``taken`` up, with a board to play it on."""
        yield (
            "ready",
            bearers_duel(in_hand, spare_weapons=[taken]),
            (engine.TurnRunner.ready_weapon),
        )
        yield (
            "change",
            bearers_duel(in_hand, spare_weapons=[taken]),
            (engine.TurnRunner.change_weapon),
        )
        lying = bearers_duel(in_hand)
        lying.ground_weapons = [GroundWeapon(0, 0, taken)]
        yield "pick up", lying, engine.TurnRunner.pick_up_weapon

    def test_a_two_handed_weapon_taken_up(self):
        for in_hand in (SWORD, BARE):
            for name, state, act in self.rearming(in_hand, HAMMER):
                with self.subTest(option=name, in_hand=in_hand.name):
                    self.assertEqual(self.lines(state, act), [OUT_OF_USE])

    def test_one_changed_for_a_one_handed_weapon(self):
        for name, state, act in self.rearming(HAMMER, SWORD):
            with self.subTest(option=name):
                self.assertEqual(self.lines(state, act), [BACK_IN_USE])

    def test_one_that_leaves_the_hand(self):
        fumble = engine.TurnRunner.apply_fumble
        thrown = replace(HAMMER, is_thrown=True)
        for name, weapon, act, faces in (
            ("sheathed", HAMMER, engine.TurnRunner.sheathe_weapon, []),
            (
                "fumbled",
                HAMMER,
                lambda runner, figure: fumble(
                    runner, figure, {"key": "drop_weapon", "effect": ""}
                ),
                [],
            ),
            (
                "broken",
                replace(HAMMER, stressed=True),
                lambda runner, figure: fumble(
                    runner, figure, {"key": "weapon_stress", "effect": ""}
                ),
                [],
            ),
            ("thrown", thrown, self.throw, [[2]]),
            ("dropped to close", HAMMER, self.close, [[2]]),
        ):
            with self.subTest(way=name):
                state = bearers_duel(weapon)
                if name == "thrown":
                    state.by_id(2).position = (3, 0)
                state.by_id(2).prone = name == "dropped to close"
                self.assertEqual(self.lines(state, act, faces), [BACK_IN_USE])
                self.assertEqual(state.by_id(1).weapon.item_id, "")

    @staticmethod
    def throw(runner: engine.TurnRunner, figure: CombatantState) -> None:
        figure.chosen_target = 2
        runner.missile_attack(figure)

    @staticmethod
    def close(runner: engine.TurnRunner, figure: CombatantState) -> None:
        figure.chosen_target = 2
        runner.hth_strike(figure)

    def test_a_dagger_drawn_while_held(self):
        """Held, the shield does nothing yet, and the line says so."""
        state = bearers_duel(HAMMER, spare_weapons=[DAGGER], grappled_by=2)
        state.by_id(2).grappling = 1
        self.assertEqual(
            self.lines(state, engine.TurnRunner.draw_dagger, [[1, 1, 1]]),
            [f"{BACK_IN_USE} once nobody holds them"],
        )

    def test_nothing_where_nothing_changes(self):
        plain = {"shield_bonus": 0, "shield_stops": 0, "shield_dex_penalty": 0}
        maul = replace(HAMMER, item_id="maul", name="Maul")
        club = replace(SWORD, item_id="club", name="Club")
        for in_hand, taken, fields in (
            (SWORD, HAMMER, plain),
            (HAMMER, SWORD, plain),
            (SWORD, club, {}),
            (HAMMER, maul, {}),
        ):
            with self.subTest(in_hand=in_hand.name, taken=taken.name):
                state = bearers_duel(in_hand, spare_weapons=[taken], **fields)
                self.assertEqual(self.lines(state, engine.TurnRunner.change_weapon), [])

    def test_each_part_is_named_only_where_the_shield_has_it(self):
        for fields, words in (
            ({"shield_stops": 1, "shield_dex_penalty": 0}, "(+3 TN, 1 stop)"),
            ({"shield_bonus": 0, "shield_stops": 0}, "(-1 DEX)"),
        ):
            with self.subTest(fields=fields):
                state = bearers_duel(HAMMER, spare_weapons=[SWORD], **fields)
                (line,) = self.lines(state, engine.TurnRunner.change_weapon)
                self.assertEqual(line, f"Fighter 1's shield {words} is back in use")

    def test_a_fumble_that_costs_no_weapon_says_nothing(self):
        state = bearers_duel(HAMMER)
        for key in ("off_balance", "weapon_stress"):
            detail = {"key": key, "effect": ""}
            self.assertEqual(
                self.lines(
                    state,
                    lambda runner, figure, detail=detail: runner.apply_fumble(
                        figure, detail
                    ),
                ),
                [],
            )


class ForecastIsTheEnginesRollTest(TestCase):
    def test_a_strike_that_drops_the_weapon_first(self):
        """The shield is back on the arm for the strike, its penalty with it."""
        for penalty in (0, -4):
            with self.subTest(penalty=penalty):
                state = bearers_duel(HAMMER, shield_dex_penalty=penalty)
                state.by_id(2).prone = True
                strike = option(state, "t")
                assert strike.forecast is not None
                rolls = engine_rolls(state, strike, [[2]])
                self.assertEqual(strike.forecast.bonus, rolls["attack"]["modifier"])
                self.assertEqual(state.by_id(1).weapon.item_id, "")

    def test_a_cast_that_drops_the_weapon_first(self):
        state = wizard_state(weapon=HAMMER, dexterity=12, stops=5, **SHIELD)
        caster, enemy = state.by_id(1), state.by_id(2)
        enemy.position = (-2, 0)
        caster.hth_with, enemy.hth_with = [2], [1]
        self.assertEqual(caster.adjusted_dexterity, 13)
        cast = option(state, "r", spell_key="fire_missile")
        rolls = engine_rolls(state, cast, [[1, 1, 1], [6, 6, 6]])
        self.assertEqual(rolls["spell aim"]["target_number"], 12)
        self.assertIn("12)", cast.rationale)
        self.assertNotIn("13)", cast.rationale)

    def closed_with(self, weapon: WeaponState, **fields) -> BattleState:
        """A True mage with a shield, in hand-to-hand, its casting needing
        its hands."""
        state = hand_to_hand(
            crafter(weapon=weapon, stops=5, spell_mastery={}, **SHIELD, **fields)
        )
        state.by_id(2).position = (-2, 0)
        return state

    def test_so_does_a_craft(self):
        works = [
            candidate
            for candidate in menu(self.closed_with(HAMMER)).candidates
            if candidate.letter == actions.CRAFT_OPTION and candidate.forecast
        ]
        self.assertTrue(works)
        for work in works:
            self.assertIn("DEX 12", work.rationale)
            self.assertNotIn("DEX 13", work.rationale)

    def test_the_casters_own_share_of_its_burst_meets_its_shield(self):
        ball = get_spell("fire_ball")
        assert ball.burst is not None
        worths = []
        for weapon in (HAMMER, BARE):
            state = self.closed_with(weapon)
            caster = state.by_id(1)
            worths.append(
                policy._BurstWorths(state, caster).of(ball, ball.burst, caster.position)
            )
        self.assertEqual(worths[0], worths[1])

    def test_out_of_hand_to_hand_nothing_is_dropped_to_cast(self):
        state = wizard_state(
            weapon=HAMMER, dexterity=12, stops=5, spell_mastery={}, **SHIELD
        )
        cast = option(state, "h", spell_key="fire_missile")
        rolls = engine_rolls(state, cast, [[1, 1, 1], [6, 6, 6]])
        self.assertEqual(rolls["spell aim"]["target_number"], 13)
        self.assertIn("13)", cast.rationale)

    def test_a_bow_shoots_as_often_as_the_dex_without_the_shield(self):
        """Two shots a turn from DEX 13, which the shield's penalty hid."""
        quick = replace(bow(), two_handed=True, double_shot_dex=13)
        for weapon, shots in ((quick, 2), (replace(quick, two_handed=False), 1)):
            with self.subTest(two_handed=weapon.two_handed):
                state = bearers_duel(weapon)
                foe = state.by_id(2)
                foe.position = (4, 0)
                figure = state.by_id(1)
                one = policy._attack_forecast(figure, foe, ranged=True)[0].score
                self.assertEqual(
                    policy._kept_up_at(figure, foe)[0],
                    policy.round_score(one * shots),
                )
                figure.chosen_target = 2
                events: list[dict] = []
                engine.TurnRunner(
                    state, ScriptedRoller([[2]] * shots), events.append
                ).missile_attack(figure)
                self.assertEqual(len(rolls_of(events, "attack")), shots)


class TheComputersScoreTest(TestCase):
    """House reading ``ai_counts_the_shield_a_weapon_costs``."""

    def score(self, state: BattleState, letter: str = "m") -> policy.Candidate:
        return option(state, letter)

    def printed_sum(self, rationale: str) -> float:
        """The sum a rationale prints, reckoned from its own numbers."""
        terms = rationale.rsplit(": ", 1)[1].split(" = ")[0].split(", but")[0]
        total, sign = 0.0, 1
        for word in terms.split():
            if word in ("+", "-"):
                sign = 1 if word == "+" else -1
            elif word.replace(".", "").isdigit():
                total += sign * float(word)
        return round(total, 3)

    def test_a_bare_hand_weighs_the_shield_a_weapon_costs(self):
        costly = self.score(bearers_duel(BARE, spare_weapons=[HAMMER]))
        free = self.score(
            bearers_duel(BARE, spare_weapons=[replace(HAMMER, two_handed=False)])
        )
        self.assertEqual(free.score, policy.REARM_SCORE)
        self.assertEqual(free.rationale, "rearm with the Great Hammer = 1.500")
        self.assertLess(costly.score, free.score)
        self.assertGreaterEqual(costly.score, policy.REARM_LEAST_SCORE)
        self.assertIn(OUT_OF_USE.removeprefix("Fighter 1's "), costly.rationale)

    def test_never_so_low_that_it_stands_unarmed(self):
        state = bearers_duel(BARE, spare_weapons=[HAMMER], shield_bonus=9)
        candidate = self.score(state)
        self.assertLess(self.printed_sum(candidate.rationale), 1.1)
        self.assertEqual(candidate.score, policy.REARM_LEAST_SCORE)
        self.assertTrue(candidate.rationale.endswith(", but at least 1.100 = 1.100"))
        self.assertEqual(policy.choose_option(state, state.by_id(1)).chosen.letter, "m")

    def test_a_bow_once_engaged_gains_the_shield_for_a_sword(self):
        held = replace(bow(), two_handed=True)
        state = bearers_duel(held, spare_weapons=[SWORD])
        candidate = self.score(state)
        self.assertGreater(candidate.score, policy.REARM_SCORE)
        self.assertEqual(candidate.score, self.printed_sum(candidate.rationale))

    def test_a_full_hand_gives_up_its_blows_for_the_shield(self):
        """A hammer that cannot hurt plate, against a foe who hurts: the
        shield is worth the turn. One that can is kept."""
        sword = replace(SWORD, damage="1d6")
        for hammer, changes in (("1d6-5", True), ("3d6", False)):
            with self.subTest(hammer=hammer):
                state = bearers_duel(
                    replace(HAMMER, damage=hammer),
                    spare_weapons=[sword],
                    shield_bonus=6,
                )
                state.by_id(2).stops = 5
                state.by_id(2).weapon = replace(SWORD, damage="4d6")
                candidate = self.score(state)
                self.assertEqual(
                    candidate.score,
                    max(0.0, self.printed_sum(candidate.rationale)),
                )
                chosen = policy.choose_option(state, state.by_id(1)).chosen
                self.assertEqual(chosen.letter == "m", changes)

    def test_the_shield_is_never_given_up_for_a_better_blow(self):
        state = bearers_duel(SWORD, spare_weapons=[HAMMER])
        self.assertEqual(self.score(state).score, policy.PLAYER_ONLY_SCORE)

    def test_shots_count_and_a_blade_out_of_reach_deals_nothing(self):
        """READY WEAPON, engaged by no one: an archer under fire gains a
        shield for its sword and gives up every shot it has."""
        held = replace(bow(), two_handed=True)
        state = bearers_duel(held, spare_weapons=[SWORD])
        enemy = state.by_id(2)
        enemy.position, enemy.weapon = (5, 0), bow()
        candidate = self.score(state, "e")
        now, then = (
            policy._incoming_damage(state, figure)
            for figure in (
                state.by_id(1),
                policy._holding(state.by_id(1), SWORD),
            )
        )
        self.assertGreater(now, then)
        lost = policy._kept_up_at(state.by_id(1), enemy)[0]
        self.assertGreater(lost, 0)
        self.assertEqual(
            self.printed_sum(candidate.rationale), round(now - then - lost, 3)
        )

    def test_sheathing_says_what_becomes_of_the_shield(self):
        self.assertIn(
            BACK_IN_USE.removeprefix("Fighter 1's "),
            self.score(bearers_duel(HAMMER), "w").rationale,
        )
        self.assertNotIn("shield", self.score(bearers_duel(SWORD), "w").rationale)

    def test_bare_hands_are_the_engines(self):
        figure = bearer(HAMMER)
        self.assertEqual(
            weapons.bare_hands(figure).damage,
            combat_math.bare_handed_expression(figure),
        )


class AWholeFightTest(TestCase):
    def test_the_line_follows_every_change(self):
        """Played by the computer with fumbles in it: the shield goes out of
        use or comes back exactly where a line says so."""
        told = 0
        for seed in range(40):
            state = bearers_duel(
                replace(HAMMER, stressed=True), spare_weapons=[SWORD, DAGGER]
            )
            counted = state.by_id(1).shield_counts
            events: list[dict] = []
            roller = SeededStubRoller(seed)
            for _turn in range(8):
                if len(state.active_combatants()) < 2:
                    break
                engine.run_turn(state, roller, events.append, policy.choose_option)
            for event in events_of_type(events, "status"):
                if "shield_counts" in event["payload"]:
                    told += 1
                    self.assertNotEqual(event["payload"]["shield_counts"], counted)
                    counted = event["payload"]["shield_counts"]
            self.assertEqual(state.by_id(1).shield_counts, counted)
        self.assertGreater(told, 0)
