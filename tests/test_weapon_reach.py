"""Weapon reach by closeness (Spencer's direction of 2026-12-15, tarmar-studio
#369). At weapon's length every weapon strikes as it did. Inside, which is
hand-to-hand, a long weapon strikes no one and parries nothing, a medium one
swings at −4 and a short one strikes at +4."""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import actions, combat_math, hexes, policy, weapons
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
from .test_hth_table_and_destinations import in_hand_to_hand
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
