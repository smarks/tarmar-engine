"""Weapon reach by closeness (Spencer's direction of 2026-12-15, tarmar-studio
#369). At weapon's length every weapon strikes as it did. Inside, which is
hand-to-hand, a long weapon strikes no one and parries nothing, a medium one
swings at −4 and a short one strikes at +4."""

from dataclasses import replace
from typing import Any
from unittest import TestCase

from tarmar_engine import actions, combat_math, hexes, movement, policy, weapons
from tarmar_engine.state import BattleState, WeaponLength, WeaponState

from .test_battle_rules_pass import (
    BROADSWORD,
    DAGGER,
    SMALL_BOW,
    THROWN_ROCK,
    letters,
)
from .test_cast_pieces import runner_on
from .test_engine import duel_state, events_of_type
from .test_forecast_penalties import option
from .test_hth_table_and_destinations import (
    OPTIONS_PAGE,
    SITUATIONS_PAGE,
    break_away_forecast,
    in_hand_to_hand,
)
from .test_rules_drift import _table_rows
from .test_state import make_combatant

BARE_HANDS = WeaponState()
PIKE = WeaponState(
    item_id="pike",
    name="Pike",
    weapon_class="Heavy Thrusting",
    damage="2d6+1",
    str_req=12,
    two_handed=True,
    length=WeaponLength.LONG,
)
WHIP = WeaponState(
    item_id="whip",
    name="Whip",
    weapon_class="Flexible / Snare",
    damage="1d6-1",
    str_req=8,
    length=WeaponLength.LONG,
)
CESTUS = WeaponState(
    item_id="cestus",
    name="Cestus",
    weapon_class="Striking",
    damage="1d6+1",
    length=WeaponLength.SHORT,
)
#: A hit that is no critical, and a miss that is no fumble.
HIT, MISS = [19], [2]
#: The fumble rolls that drop the weapon, and that stress it: a weapon
#: stressed already breaks.
DROPPED, STRESSED = 4, 6


def armed_duel(
    weapon: WeaponState, *, inside: bool, other: WeaponState = BROADSWORD, **fields
) -> BattleState:
    """A duel whose first fighter holds ``weapon``, the pair in hand-to-hand
    or at weapon's length."""
    state = duel_state()
    first, second = state.by_id(1), state.by_id(2)
    first.weapon, second.weapon = replace(weapon), replace(other)
    first.weapon_skills = {weapon.item_id: 2}
    first.weapon_skill_level = 2
    for name, value in fields.items():
        setattr(first, name, value)
    return in_hand_to_hand(state) if inside else state


def acts(
    state: BattleState, letter: str, faces=(MISS,), target_id: int = 2, actor_id=1
) -> list[dict]:
    """The events of the figure's action, ``letter`` at ``target_id``."""
    actor = state.by_id(actor_id)
    actor.chosen_letter, actor.chosen_target = letter, target_id
    runner, events = runner_on(state, faces)
    runner.execute_action(actor)
    return events


def to_hit(events: list[dict]) -> int:
    """The bonus of the one blow among the events."""
    (blow,) = (e for e in events if "to_hit_bonus" in e["payload"])
    return blow["payload"]["to_hit_bonus"]


class LengthTest(TestCase):
    def test_what_is_in_hand(self):
        for weapon, length in (
            (BARE_HANDS, WeaponLength.SHORT),
            (DAGGER, WeaponLength.SHORT),
            (CESTUS, WeaponLength.SHORT),
            (BROADSWORD, WeaponLength.MEDIUM),
            (PIKE, WeaponLength.LONG),
            (WHIP, WeaponLength.LONG),
            (SMALL_BOW, None),
            (THROWN_ROCK, None),
        ):
            with self.subTest(weapon=weapon.name):
                figure = make_combatant(weapon=weapon)
                self.assertEqual(weapons.length_in_hand(figure), length)
                self.assertIsNone(
                    weapons.length_in_hand(replace(figure, is_beast=True))
                )

    def test_a_dagger_saved_before_the_field_is_short(self):
        self.assertEqual(DAGGER.length, WeaponLength.MEDIUM)
        self.assertTrue(weapons.fits_in_close(DAGGER))

    def test_one_that_is_no_length_is_refused(self):
        with self.assertRaisesRegex(
            ValueError, "Pike: length must be one of long, medium, short, not 'lnog'"
        ):
            replace(PIKE, length="lnog")


class StrikingTest(TestCase):
    """The approved table: who strikes whom, and at what."""

    def test_at_weapons_length_every_weapon_strikes_as_it_did(self):
        for weapon in (PIKE, WHIP, CESTUS, DAGGER, BROADSWORD):
            for letter in sorted(actions.SWING_OPTIONS):
                with self.subTest(weapon=weapon.name, letter=letter):
                    state = armed_duel(weapon, inside=False)
                    plain = combat_math.attack_numbers(
                        state.by_id(1),
                        replace(state.by_id(2)),
                    ).bonus
                    self.assertEqual(to_hit(acts(state, letter)), plain)
                    medium = armed_duel(
                        replace(weapon, length=WeaponLength.MEDIUM), inside=False
                    )
                    self.assertEqual(to_hit(acts(medium, letter)), plain)

    def test_inside_the_length_decides(self):
        for weapon, shift in (
            (BROADSWORD, hexes.RANGE_ZERO_TO_HIT),
            (DAGGER, hexes.HTH_TO_HIT_BONUS),
            (CESTUS, hexes.HTH_TO_HIT_BONUS),
        ):
            for letter in sorted(actions.SWING_OPTIONS):
                with self.subTest(weapon=weapon.name, letter=letter):
                    apart = to_hit(acts(armed_duel(weapon, inside=False), letter))
                    inside = to_hit(acts(armed_duel(weapon, inside=True), letter))
                    self.assertEqual(inside - apart, shift)

    def test_a_long_weapon_inside_loses_the_attack_chosen(self):
        for weapon in (PIKE, WHIP):
            for letter in ("j", "b", actions.yield_key("b")):
                with self.subTest(weapon=weapon.name, letter=letter):
                    state = armed_duel(weapon, inside=True)
                    (line,) = acts(state, letter, faces=())
                    self.assertEqual(
                        (line["event_type"], line["message"]),
                        (
                            "info",
                            f"Fighter 1 is in hand-to-hand, where the {weapon.name} "
                            "is too long to strike with, and loses the attack chosen",
                        ),
                    )
                    self.assertEqual(
                        line["payload"],
                        {
                            "letter": actions.base_option(letter),
                            "stale_choice_refused": (
                                actions.REFUSED_LONG_WEAPON_IN_HAND_TO_HAND
                            ),
                        },
                    )
                    self.assertEqual(state.by_id(1).weapon, weapon)

    def test_nor_does_it_strike_a_figure_beside_the_pair_or_stepping_away(self):
        for stepped_away in (False, True):
            with self.subTest(stepped_away=stepped_away):
                state = armed_duel(PIKE, inside=True)
                third = make_combatant(3, q=0, r=1, facing=0)
                if stepped_away:
                    third.position = (0, 2)
                    third.disengaged_from = [1]
                state.combatants.append(third)
                (line,) = acts(state, "j", faces=(), target_id=3)
                self.assertIn("too long to strike with", line["message"])

    def test_it_strikes_again_once_no_enemy_is_inside(self):
        """A partner felled, or gone, since the choice holds nobody in close."""
        state = armed_duel(PIKE, inside=True)
        state.by_id(2).conscious = False
        state.combatants.append(make_combatant(3, q=0, r=1, facing=0))
        events = acts(state, "j", target_id=3)
        apart = armed_duel(PIKE, inside=False)
        apart.combatants.append(make_combatant(3, q=0, r=1, facing=0))
        self.assertEqual(to_hit(events), to_hit(acts(apart, "j", target_id=3)))

    def test_a_beast_has_no_length(self):
        for inside in (False, True):
            with self.subTest(inside=inside):
                state = armed_duel(PIKE, inside=inside, is_beast=True)
                self.assertEqual(
                    to_hit(acts(state, "j")),
                    to_hit(acts(armed_duel(PIKE, inside=False, is_beast=True), "j")),
                )


class InsideTheMenuTest(TestCase):
    def test_a_long_weapon_is_dropped_slung_or_taken_out(self):
        """No ATTACK; the strike, the draw, the way out and the sling."""
        state = armed_duel(PIKE, inside=True, spare_weapons=[replace(DAGGER)])
        self.assertEqual(letters(state, 1), ["t", "u", "v", "x"])
        medium = armed_duel(BROADSWORD, inside=True)
        self.assertEqual(letters(medium, 1), ["t", "v", "j", "x"])

    def test_dropped_free_the_hands_strike_at_plus_four(self):
        state = armed_duel(PIKE, inside=True)
        bare = armed_duel(BARE_HANDS, inside=True)
        strike = option(state, "t")
        events = acts(state, "t")
        self.assertIn("drops the Pike to fight in close", events[0]["message"])
        self.assertEqual([w.weapon.name for w in state.ground_weapons], ["Pike"])
        self.assertEqual(to_hit(events), to_hit(acts(bare, "t")))
        assert strike.forecast is not None
        self.assertEqual(strike.forecast.bonus, to_hit(events))

    def test_a_cestus_strikes_with_its_own_skill_and_is_never_dropped(self):
        """It is worn on the fist. A dagger in hand is struck with the same."""
        for weapon in (CESTUS, DAGGER):
            with self.subTest(weapon=weapon.name):
                state = armed_duel(weapon, inside=True)
                self.assertEqual(letters(state, 1), ["t", "v", "x"])
                strike = option(state, "t")
                events = acts(state, "t", faces=[HIT, [4]])
                self.assertEqual(state.ground_weapons, [])
                self.assertEqual(state.by_id(1).weapon, weapon)
                (blow,) = (e for e in events if "to_hit_bonus" in e["payload"])
                self.assertEqual(blow["payload"]["weapon"], weapon.name)
                assert strike.forecast is not None
                self.assertEqual(strike.forecast.bonus, to_hit(events))
                (damage,) = (
                    e
                    for e in events_of_type(events, "roll")
                    if e["payload"]["purpose"] == "damage"
                )
                self.assertIn(
                    f"damage {strike.forecast.damage_expression}:", damage["message"]
                )
                apart = to_hit(acts(armed_duel(weapon, inside=False), "j"))
                self.assertEqual(to_hit(events), apart + hexes.HTH_TO_HIT_BONUS)

    def test_nor_dropped_to_grapple_or_to_strike_back(self):
        state = armed_duel(CESTUS, inside=True)
        acts(state, "o")
        self.assertEqual(state.by_id(1).weapon, CESTUS)
        held = armed_duel(CESTUS, inside=True, grappled_by=2)
        held.by_id(2).grappling = 1
        (blow,) = (e for e in acts(held, "t") if "to_hit_bonus" in e["payload"])
        self.assertEqual(blow["payload"]["weapon"], "Cestus")

    def test_a_dagger_drawn_is_weighed_against_the_cestus(self):
        state = armed_duel(CESTUS, inside=True, spare_weapons=[replace(DAGGER)])
        strike = option(state, "t")
        draw = option(state, "u").rationale
        self.assertIn(f"where the Cestus strikes for {strike.score:.3f}", draw)
        self.assertIn("Striking with the Cestus deals", draw)
        self.assertNotIn("bare", draw)

    def test_a_long_swing_that_deals_nothing_is_forecast_all_the_same(self):
        """No blow of the whip's gets through 16 stops at STR 9, and breaking
        away from such an enemy, or by it, is still priced."""
        for actor_id in (1, 2):
            with self.subTest(actor=actor_id):
                state = armed_duel(WHIP, inside=True, strength=9)
                state.by_id(2).stops = 16
                menu = policy.choose_option(state, state.by_id(actor_id))
                (away,) = (c for c in menu.candidates if c.letter == "v")
                self.assertNotIn("a swing of the Whip", away.rationale)

    def test_the_blow_expected_of_a_long_weapon_is_the_hands(self):
        """It has no swing to choose instead, whoever asks."""
        for weapon, swings in ((PIKE, False), (WHIP, False), (BROADSWORD, True)):
            with self.subTest(weapon=weapon.name):
                state = armed_duel(weapon, inside=True)
                first, second = state.by_id(1), state.by_id(2)
                swing = policy._swing_in_close(first, second)
                self.assertEqual(swing is not None, swings)
                if not swings:
                    self.assertEqual(
                        policy._blow_in_close(state, first, second),
                        option(state, "t").forecast,
                    )

    def test_a_short_weapon_is_none_to_get_free_for(self):
        for length, better in (
            (WeaponLength.SHORT, False),
            (WeaponLength.MEDIUM, True),
        ):
            with self.subTest(length=length):
                heavy = replace(CESTUS, damage="3d6", length=length)
                state = armed_duel(BARE_HANDS, inside=True, spare_weapons=[heavy])
                self.assertEqual(
                    break_away_forecast(state).better_weapon_to_free, better
                )

    def test_the_ai_may_close_with_a_cestus(self):
        """It keeps a weapon it would have to drop out of close, and a cestus
        is not one."""
        state = armed_duel(CESTUS, inside=False)
        state.by_id(2).prone = True
        self.assertGreater(option(state, "t").score, 0)
        state.by_id(1).weapon = replace(PIKE)
        self.assertEqual(option(state, "t").score, policy.PLAYER_ONLY_SCORE)


class ParryingTest(TestCase):
    def added_by_a_defend(self, weapon: WeaponState, *, inside: bool) -> int:
        """What the first fighter's Defend adds to the Target Number the
        second's blow is rolled against."""
        faced = []
        for defending in (False, True):
            state = armed_duel(
                weapon, inside=inside, weapon_parry_level=2, defending=defending
            )
            (blow,) = (
                e
                for e in acts(state, "j", target_id=1, actor_id=2)
                if "target_number" in e["payload"] and "weapon" in e["payload"]
            )
            faced.append(blow["payload"]["target_number"])
        return faced[1] - faced[0]

    def test_a_long_weapon_parries_nothing_inside(self):
        defend = hexes.DEFEND_DODGE_TN_BONUS
        for weapon, inside, outside in (
            (PIKE, 0, 2),
            (WHIP, 0, 2),
            (BROADSWORD, 2, 2),
            (DAGGER, 2, 2),
            (CESTUS, 2, 2),
            (BARE_HANDS, 0, 0),
        ):
            with self.subTest(weapon=weapon.name):
                self.assertEqual(
                    (
                        self.added_by_a_defend(weapon, inside=True),
                        self.added_by_a_defend(weapon, inside=False),
                    ),
                    (defend + inside, defend + outside),
                )

    def test_the_defend_line_says_what_it_is_worth_there(self):
        """A DEFEND chosen before the enemy came inside."""
        for inside, words, parry in (
            (False, "+6 TN vs melee this turn: +4 Defend, +2 Weapon Parry", 2),
            (True, "+4 TN vs melee this turn", None),
        ):
            with self.subTest(inside=inside):
                state = armed_duel(PIKE, inside=inside, weapon_parry_level=2)
                (line,) = acts(state, "k", faces=())
                self.assertEqual(line["message"], f"Fighter 1 defends ({words})")
                self.assertEqual(line["payload"].get("weapon_parry"), parry)

    def test_the_board_decides_and_not_the_record(self):
        """The enemy inside is felled, and another's blow meets the parry: the
        record of the first stands until the next turn's start."""
        state = armed_duel(PIKE, inside=True, weapon_parry_level=2, defending=True)
        state.by_id(2).conscious = False
        state.combatants.append(make_combatant(3, q=0, r=1, facing=0))
        (blow,) = (
            e
            for e in acts(state, "j", target_id=1, actor_id=3)
            if "target_number" in e["payload"] and "weapon" in e["payload"]
        )
        state.by_id(1).hth_with = []
        self.assertEqual(
            blow["payload"]["target_number"],
            combat_math.attack_numbers(state.by_id(3), state.by_id(1)).target_number,
        )

    def test_the_defend_line_reads_the_board(self):
        """The enemy inside is felled and away, its record still standing:
        the menu and the log both count the pike's parry again."""
        state = armed_duel(PIKE, inside=True, weapon_parry_level=2)
        felled = state.by_id(2)
        felled.conscious, felled.position = False, (4, 0)
        state.combatants.append(make_combatant(3, q=1, r=0, facing=3))
        self.assertIn("+6 TN", option(state, "k").rationale)
        (line,) = acts(state, "k", faces=())
        self.assertIn("+6 TN", line["message"])

    def test_a_strike_that_closes_is_forecast_past_the_parry(self):
        """The strike puts the pair in close before it is rolled, as a grapple
        attempt does, so the menu and the dice meet one Target Number."""
        for weapon in (PIKE, BROADSWORD):
            with self.subTest(weapon=weapon.name):
                state = armed_duel(
                    weapon,
                    inside=False,
                    other=DAGGER,
                    weapon_parry_level=2,
                    defending=True,
                    movement_modifier=-1,
                )
                strike = option(state, "t", actor_id=2)
                (blow,) = (
                    e["payload"]
                    for e in acts(state, "t", target_id=1, actor_id=2)
                    if "to_hit_bonus" in e["payload"]
                )
                assert strike.forecast is not None
                self.assertEqual(strike.forecast.target_number, blow["target_number"])

    def test_a_grapple_attempt_comes_inside_the_parry(self):
        """The attempt puts the pair in close before it is rolled."""
        faced = {}
        for weapon in (PIKE, BROADSWORD):
            for level in (0, 2):
                state = armed_duel(
                    weapon,
                    inside=False,
                    weapon_parry_level=level,
                    defending=True,
                    movement_modifier=-1,
                )
                runner, events = runner_on(state, [MISS])
                state.by_id(2).chosen_target = 1
                runner.attempt_grapple(state.by_id(2))
                (attempt,) = (
                    e
                    for e in events_of_type(events, "roll")
                    if e["payload"]["purpose"] == "grapple attempt"
                )
                faced[weapon.name, level] = attempt["payload"]["target_number"]
        self.assertEqual(faced["Pike", 2], faced["Pike", 0])
        self.assertEqual(faced["Broadsword", 2] - faced["Broadsword", 0], 2)


def stepping(
    weapon: WeaponState = DAGGER,
    longer: WeaponState = PIKE,
    enemy: dict[str, Any] | None = None,
) -> BattleState:
    """The first fighter, with ``weapon``, at weapon's length from the
    second's ``longer`` one, the second's other fields as ``enemy`` has them."""
    state = armed_duel(weapon, inside=False, other=longer)
    for name, value in (enemy or {}).items():
        setattr(state.by_id(2), name, value)
    return state


def inside(state: BattleState, first_id: int = 1, second_id: int = 2) -> bool:
    """Are the two in hand-to-hand, on both records?"""
    first, second = state.by_id(first_id), state.by_id(second_id)
    named = (second_id in first.hth_with, first_id in second.hth_with)
    assert named[0] == named[1]
    return named[0]


def blows(events: list[dict]) -> list[tuple[str, int]]:
    """Who struck at whom, in order."""
    return [
        (event["actor"], event["payload"]["target"])
        for event in events
        if "attack_roll" in event["payload"]
    ]


STEP = actions.STEP_INSIDE_OPTION


class StepInsideTest(TestCase):
    """STEP INSIDE (y): the entry, and the one free attack it draws."""

    def test_the_page_lists_it_and_says_what_each_length_does(self):
        self.assertIn(
            "| y      | STEP INSIDE    | Shift/still | Get inside a longer "
            "weapon than yours; its holder strikes first |",
            OPTIONS_PAGE,
        )
        table = _table_rows(SITUATIONS_PAGE, "## Weapon Length")
        rows = {row[0]: row[1:] for row in table}
        usual = "Strikes as usual"
        self.assertEqual(rows["Long"], [usual, "Can't strike anyone"])
        self.assertEqual(rows["Medium"], [usual, f"−{-hexes.RANGE_ZERO_TO_HIT} to hit"])
        self.assertEqual(
            rows["Short, or bare hands"],
            [usual, f"+{hexes.HTH_TO_HIT_BONUS} to hit"],
        )

    def test_offered_beside_a_longer_weapon_and_no_other(self):
        for weapon, longer, offered in (
            (DAGGER, PIKE, True),
            (DAGGER, BROADSWORD, True),
            (BARE_HANDS, BROADSWORD, True),
            (CESTUS, WHIP, True),
            (BROADSWORD, PIKE, True),
            (BROADSWORD, BROADSWORD, False),
            (PIKE, BROADSWORD, False),
            (DAGGER, CESTUS, False),
            (DAGGER, BARE_HANDS, False),
            (DAGGER, SMALL_BOW, False),
            (SMALL_BOW, PIKE, False),
        ):
            with self.subTest(weapon=weapon.name, longer=longer.name):
                state = stepping(weapon, longer)
                self.assertEqual(letters(state, 1)[-1] == STEP, offered)
                self.assertEqual(STEP in letters(state, 1), offered)

    def test_not_offered_to_or_against_a_beast_nor_down_held_or_inside(self):
        for who, fields in (
            (1, {"is_beast": True}),
            (2, {"is_beast": True}),
            (1, {"prone": True}),
            (1, {"grappled_by": 2}),
            (1, {"hth_with": [2]}),
        ):
            with self.subTest(who=who, **fields):
                state = stepping()
                for name, value in fields.items():
                    setattr(state.by_id(who), name, value)
                self.assertNotIn(STEP, letters(state, 1))
        apart = stepping()
        apart.by_id(2).position = (4, 0)
        self.assertNotIn(STEP, letters(apart, 1))

    def test_offered_at_each_longer_weapon_beside_it(self):
        state = stepping()
        for spot, weapon in ((3, WHIP), (4, CESTUS)):
            other = make_combatant(spot, q=0, r=[1, -1][spot - 3], weapon=weapon)
            state.combatants.append(other)
        menu = policy.choose_option(state, state.by_id(1), every_target=True)
        self.assertEqual(
            [c.target_id for c in menu.candidates if c.letter == STEP], [2, 3]
        )

    def test_it_may_shift_first(self):
        state = stepping()
        self.assertEqual(movement.placement(state, state.by_id(1), STEP), "shift")

    def test_a_miss_lets_it_in(self):
        state = stepping()
        events = acts(state, STEP, faces=[MISS])
        self.assertEqual(blows(events), [("Fighter 2", 1)])
        self.assertTrue(inside(state))
        self.assertEqual(
            (events[0]["message"], events[-1]["message"]),
            (
                "Fighter 2 gets a free attack as Fighter 1 steps in",
                "Fighter 1 steps inside Fighter 2's Pike, into hand-to-hand",
            ),
        )
        self.assertEqual(
            events[-1]["payload"], {"letter": STEP, "target": 2, "stepped_inside": True}
        )

    def test_a_blow_that_does_damage_stops_it(self):
        state = stepping()
        events = acts(state, STEP, faces=[HIT, [4, 4]])
        self.assertEqual(blows(events), [("Fighter 2", 1)])
        self.assertFalse(inside(state))
        self.assertGreater(state.by_id(1).hits_this_turn, 0)
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1 is stopped by the blow, outside Fighter 2's Pike",
        )
        self.assertEqual(
            events[-1]["payload"],
            {"letter": STEP, "target": 2, "stepped_inside": False},
        )

    def test_one_the_armour_stops_does_not(self):
        """Nor does an earlier wound of the same turn."""
        state = stepping()
        stepper = state.by_id(1)
        stepper.stops, stepper.hits_this_turn = 60, 3
        stepper.took_physical_hit_this_turn = True
        acts(state, STEP, faces=[HIT, [4, 4]])
        self.assertTrue(inside(state))

    def test_one_that_fells_it_ends_there(self):
        state = stepping()
        state.by_id(1).fatigue = 1
        events = acts(state, STEP, faces=[HIT, [4, 4]])
        self.assertFalse(state.by_id(1).conscious)
        self.assertFalse(inside(state))
        self.assertFalse([e for e in events if "stepped_inside" in e["payload"]])

    def test_the_free_strike_is_an_ordinary_one_at_weapons_length(self):
        """No −4 of range zero and no HTH +4, though the next hex is where
        hand-to-hand is fought."""
        for longer in (PIKE, WHIP, BROADSWORD):
            with self.subTest(longer=longer.name):
                state = stepping(longer=longer)
                events = acts(state, STEP, faces=[MISS])
                plain = acts(stepping(longer=longer), "j", target_id=1, actor_id=2)
                self.assertEqual(to_hit(events), to_hit(plain))

    def test_it_takes_nothing_from_the_strikers_turn(self):
        state = stepping(
            enemy={"off_balance": True, "chosen_target": 3, "chosen_letter": "k"}
        )
        events = acts(state, STEP, faces=[MISS])
        striker = state.by_id(2)
        self.assertTrue(striker.off_balance)
        self.assertEqual(
            to_hit(events), to_hit(acts(stepping(), STEP, faces=[MISS])), "no -2"
        )
        self.assertEqual((striker.chosen_letter, striker.chosen_target), ("k", 3))
        self.assertEqual(striker.facing, 3)

    def test_the_enemy_then_acts_with_a_weapon_too_long(self):
        state = stepping()
        acts(state, STEP, faces=[MISS])
        (line,) = acts(state, "j", faces=(), target_id=1, actor_id=2)
        self.assertIn("too long to strike with", line["message"])

    def test_when_there_is_no_free_strike(self):
        """special-combat-situations.md, Stepping Inside."""
        for fields, why in (
            ({"prone": True}, "is down"),
            ({"grappled_by": 3}, "is held"),
            ({"hth_with": [3]}, "is in hand-to-hand already"),
            ({"facing": 0}, "does not have Fighter 1 in front"),
            (
                {"free_strike_made_this_turn": True},
                "has made its free attack this turn",
            ),
            ({"conscious": False}, "is out of the fight"),
        ):
            with self.subTest(why=why):
                state = stepping(enemy=fields)
                third = make_combatant(3, q=2, r=0)
                third.hth_with = [2] if "hth_with" in fields else []
                state.combatants.append(third)
                (line,) = acts(state, STEP, faces=())
                self.assertTrue(inside(state))
                self.assertEqual(
                    line["message"],
                    "Fighter 1 steps inside Fighter 2's Pike, into hand-to-hand: "
                    f"no free attack, for Fighter 2 {why}",
                )
                self.assertEqual(line["payload"]["no_free_strike"], why)

    def test_one_free_strike_a_turn(self):
        """The first is stopped by it, and the second walks in."""
        state = stepping()
        second = make_combatant(3, q=1, r=-1, weapon=replace(DAGGER))
        state.combatants.append(second)
        self.assertIn(second.position, state.by_id(2).front_hexes)
        self.assertEqual(
            blows(acts(state, STEP, faces=[HIT, [1, 1]])), [("Fighter 2", 1)]
        )
        self.assertFalse(inside(state))
        self.assertEqual(blows(acts(state, STEP, faces=(), actor_id=3)), [])
        self.assertTrue(inside(state, 3))

    def test_and_another_the_next_turn(self):
        state = stepping(enemy={"free_strike_made_this_turn": True})
        state.by_id(2).reset_for_turn()
        self.assertEqual(blows(acts(state, STEP)), [("Fighter 2", 1)])

    def test_the_damage_counts_for_forced_retreat(self):
        for chosen, pushed in ((1, True), (None, False)):
            with self.subTest(chosen=chosen):
                state = stepping(enemy={"chosen_target": chosen})
                runner, _events = runner_on(state, [HIT, [1, 1]])
                stepper = state.by_id(1)
                stepper.chosen_letter, stepper.chosen_target = STEP, 2
                runner.execute_action(stepper)
                self.assertTrue(stepper.took_physical_hit_this_turn)
                runner.phase_forced_retreat()
                self.assertEqual(stepper.position != (0, 0), pushed)

    def test_a_fumble_lets_it_in_past_the_weapon_named(self):
        """Whatever the fumble does to the weapon, the line names the one it
        stepped inside."""
        for face in range(1, 7):
            with self.subTest(face=face):
                state = stepping()
                events = acts(state, STEP, faces=[[1], [face]])
                self.assertTrue(inside(state))
                self.assertIn("inside Fighter 2's Pike", events[-1]["message"])

    def test_a_weapon_fumbled_away_takes_the_attack_chosen_with_it(self):
        """Bare hands make no ATTACK: dropped or broken, the weapon's blow is
        lost, and the next turn is the figure's own again."""
        for letter in sorted(actions.SWING_OPTIONS):
            for stressed, face in ((False, DROPPED), (True, STRESSED)):
                for longer in (PIKE, BROADSWORD):
                    with self.subTest(letter=letter, face=face, longer=longer.name):
                        state = stepping(longer=replace(longer, stressed=stressed))
                        acts(state, STEP, faces=[[1], [face]])
                        striker = state.by_id(2)
                        self.assertEqual(striker.weapon.item_id, "")
                        (line,) = acts(state, letter, (), target_id=1, actor_id=2)
                        self.assertEqual(
                            line["message"],
                            "Fighter 2 loses the attack chosen: the "
                            f"{longer.name} is out of their hands",
                        )
                        self.assertEqual(
                            line["payload"],
                            {"letter": letter, "stale_choice_refused": "weapon_lost"},
                        )
                        striker.reset_for_turn()
                        self.assertEqual(striker.weapon_lost_this_turn, "")

    def test_one_kept_through_a_fumble_still_swings(self):
        state = stepping(longer=BROADSWORD)
        acts(state, STEP, faces=[[1], [STRESSED]])
        self.assertTrue(state.by_id(2).weapon.stressed)
        events = acts(state, "j", target_id=1, actor_id=2)
        self.assertEqual(blows(events), [("Fighter 2", 1)])

    def test_bare_hands_still_strike_in_close(self):
        """Only the swing goes with the weapon."""
        state = stepping()
        acts(state, STEP, faces=[[1], [DROPPED]])
        events = acts(state, "t", target_id=1, actor_id=2)
        self.assertEqual(blows(events), [("Fighter 2", 1)])

    def test_the_board_says_who_is_in_hand_to_hand(self):
        """The enemy's partner was felled earlier this turn: its record
        stands until the next turn, and its free attack is its own again."""
        state = stepping(enemy={"hth_with": [3]})
        third = make_combatant(3, q=2, r=0)
        third.hth_with, third.conscious = [2], False
        state.combatants.append(third)
        self.assertEqual(blows(acts(state, STEP)), [("Fighter 2", 1)])

    def test_a_long_body_is_in_front_by_any_hex_of_it(self):
        state = stepping(enemy={"position": (3, 0)})
        stepper = state.by_id(1)
        stepper.size_hexes, stepper.facing = 3, 3
        stepper.position = (0, 0)
        state.by_id(2).position = next(
            cell
            for cell in hexes.neighbors(stepper.footprint[-1])
            if cell not in stepper.footprint
            and hexes.distance(cell, stepper.position) > 1
        )
        target = state.by_id(2)
        target.facing = hexes.direction_towards(target.position, stepper.footprint[-1])
        self.assertNotIn(stepper.position, target.front_hexes)
        self.assertEqual(blows(acts(state, STEP)), [("Fighter 2", 1)])

    def test_one_drawn_into_hand_to_hand_meanwhile_still_steps_inside(self):
        state = stepping()
        third = make_combatant(3, q=0, r=1)
        state.by_id(1).hth_with, third.hth_with = [3], [1]
        state.combatants.append(third)
        self.assertEqual(blows(acts(state, STEP)), [("Fighter 2", 1)])
        self.assertTrue(inside(state))
        self.assertTrue(inside(state, 1, 3))

    def test_what_changed_since_the_choice_is_checked(self):
        not_longer = "Fighter 2 does not have the longer weapon"
        no_weapon = "Fighter 2 has no melee weapon to step inside of"
        for fields, code, target, why in (
            ({"alive": False, "conscious": False}, "no_target", 2, "is dead"),
            ({}, "no_target", None, "no one"),
            ({"position": (3, 0)}, "out_of_reach", 2, "too far"),
            ({"weapon": replace(DAGGER)}, "not_longer", 2, not_longer),
            ({"weapon": replace(BARE_HANDS)}, "not_longer", 2, not_longer),
            ({"weapon": replace(SMALL_BOW)}, "not_longer", 2, no_weapon),
            ({"is_beast": True}, "not_longer", 2, no_weapon),
        ):
            with self.subTest(code=code, **fields):
                state = stepping(enemy=fields)
                stepper = state.by_id(1)
                stepper.chosen_letter, stepper.chosen_target = STEP, target
                runner, events = runner_on(state)
                runner.execute_action(stepper)
                (line,) = events
                self.assertIn(why, line["message"])
                self.assertEqual(
                    line["payload"],
                    {"letter": STEP, "step_inside_refused": code, "target": target},
                )
                self.assertFalse(inside(state))
        archer = stepping(SMALL_BOW)
        (line,) = acts(archer, STEP, faces=())
        self.assertEqual(
            line["message"],
            "Fighter 1 cannot step inside: the Small Bow is no melee weapon",
        )
        closed = in_hand_to_hand(stepping())
        (line,) = acts(closed, STEP, faces=())
        self.assertEqual(line["payload"]["step_inside_refused"], "already_inside")

    def test_the_old_ways_in_draw_no_free_strike(self):
        state = stepping(enemy={"movement_modifier": -1})
        self.assertEqual(blows(acts(state, "t")), [("Fighter 1", 2)])
        self.assertFalse(state.by_id(2).free_strike_made_this_turn)

    def test_stepping_in_agrees_to_hand_to_hand(self):
        """ "Both of you choose to close with each other this turn"."""
        state = stepping()
        first, second = state.by_id(1), state.by_id(2)
        self.assertIsNone(combat_math.hth_entry_reason(state, second, first))
        first.chosen_letter, first.chosen_target = STEP, 2
        self.assertEqual(
            combat_math.hth_entry_reason(state, second, first), "they close in too"
        )

    def test_a_long_body_does_not_swing_out_of_reach(self):
        state = stepping(enemy={"position": (2, 0)})
        stepper = state.by_id(1)
        stepper.size_hexes, stepper.facing = 3, 3
        self.assertTrue(combat_math.figures_adjacent(stepper, state.by_id(2)))
        acts(state, STEP, faces=[MISS])
        self.assertEqual(stepper.facing, 3)
        self.assertTrue(inside(state))
        small = stepping()
        small.by_id(1).facing = 2
        acts(small, STEP, faces=[MISS])
        self.assertEqual(small.by_id(1).facing, 0)
