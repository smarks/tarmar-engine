"""The Ball's burst and scatter (tarmar-studio #368).

Spencer, 2026-12-15: a Ball that hits does its full damage in the hex it is
aimed at and half in the six around it, to everyone there, the caster and
friends included; one that misses lands off target and bursts there the same
way, one hex wide for an aim missed by 1 to 3, two by 4 to 6, three by 7 or
more, in the direction of a 1d6. These tests play each out: whom a burst
strikes and for how much, where a miss carries it, the board's edge, large
figures, casters who burn themselves, and what the log says.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import burst, engine, hexes, policy
from tarmar_engine.policy import Candidate
from tarmar_engine.profile import TARMAR
from tarmar_engine.spells import (
    DODGE_DEX_CHECK_PENALTY,
    ELEMENTS,
    SPELLS,
    BurstRules,
    MissBand,
    get_spell,
)
from tarmar_engine.state import BattleState, CombatantState

from .test_aimed_spells import CAST, chooser, refusals
from .test_borrowing import BORROWING_PROFILE
from .test_channel import CHANNEL_PROFILE
from .test_counterspell import (
    CASTER_LOW,
    COUNTER_PROFILE,
    DEFENDER_HIGH,
    choose_counter,
    runner,
)
from .test_craft import CRAFT_PROFILE, STEADY, choose_craft, craft
from .test_engine import PurposeRoller, ScriptedRoller, events_of_type, rolls_of
from .test_magic import status_payloads
from .test_state import make_combatant
from .test_true_cast import TRUE_CAST_PROFILE
from .test_true_magic import KNOT_SKILL

#: An aim that hits at DEX 12, on the nose.
ON_TARGET = [4, 4, 4]
#: An aim that hits for a caster near falling, whose DEX is down.
SURE_AIM = [1, 1, 1]
#: A Ball's dice: 9, so a half is 4 and the odd point is lost.
NINE = [5, 4]

BALL_RULES = BurstRules(
    edge_divisor=2,
    edge_radius=1,
    scatter_dice="1d6",
    miss_bands=(MissBand(1, 1), MissBand(4, 2), MissBand(7, 3)),
)


def ball_state(
    *figures: CombatantState, arena_radius: int = 8, **caster_fields
) -> BattleState:
    """A caster (INT 14, DEX 12, 10 mana) at (-4, 0) and the figures given."""
    fields = {
        "q": -4,
        "r": 0,
        "intelligence": 14,
        "wisdom": 12,
        "spells": ["fire_ball", "fire_missile", "fire_bolt"],
        "mana": 10,
        "max_mana": 10,
    }
    fields.update(caster_fields)
    return BattleState(
        arena_radius=arena_radius,
        combatants=[make_combatant(1, **fields), *figures],
    )


def choose_ball(
    state: BattleState,
    *,
    at: int | None = None,
    cell: hexes.Hex | None = None,
    spell: str = "fire_ball",
) -> CombatantState:
    """Mark the caster's choice: the Ball at a figure or at a hex."""
    caster = state.by_id(1)
    caster.chosen_letter = "h"
    caster.chosen_spell = spell
    caster.chosen_target = at
    caster.chosen_target_hex = cell
    return caster


def throw(
    state: BattleState,
    faces,
    *,
    at: int | None = None,
    cell: hexes.Hex | None = None,
    spell: str = "fire_ball",
    profile=TARMAR,
) -> list[dict]:
    """Cast the Ball, its casting roll a success, on scripted dice."""
    caster = choose_ball(state, at=at, cell=cell, spell=spell)
    turn_runner, events = runner(state, [CAST, *faces], profile)
    turn_runner.cast_spell(caster)
    return events


def the_burst(events: list[dict]) -> dict:
    """The payload of the one event that says where the Ball burst."""
    (payload,) = status_payloads(events, "burst")
    return payload


def taken(events: list[dict]) -> dict[int, int]:
    """The damage each struck figure took after armour, in the order taken."""
    return {
        event["payload"]["target"]: event["payload"]["net"]
        for event in events_of_type(events, "damage")
    }


class BurstRulesTest(TestCase):
    def test_every_elements_ball_bursts_and_nothing_else_does(self):
        for element in ELEMENTS:
            self.assertEqual(get_spell(f"{element}_ball").burst, BALL_RULES)
        self.assertEqual(
            {key for key, spell in SPELLS.items() if spell.burst is not None},
            {f"{element}_ball" for element in ELEMENTS},
        )

    def test_a_miss_goes_as_far_as_its_band(self):
        for missed_by, distance in (
            (1, 1),
            (3, 1),
            (4, 2),
            (6, 2),
            (7, 3),
            (15, 3),
        ):
            with self.subTest(missed_by=missed_by):
                self.assertEqual(BALL_RULES.scatter_distance(missed_by), distance)
        with self.assertRaisesRegex(ValueError, "did not miss"):
            BALL_RULES.scatter_distance(0)

    def test_an_area_that_makes_no_sense_is_refused(self):
        for changes, words in (
            ({"edge_divisor": 0}, "must each be 1 or more"),
            ({"edge_radius": 0}, "must each be 1 or more"),
            ({"scatter_dice": "1d8"}, "one face"),
            ({"scatter_dice": "2d6"}, "one face"),
            ({"scatter_dice": "1d6+1"}, "one face"),
            ({"miss_bands": ()}, "begin at 1 and rise"),
            ({"miss_bands": (MissBand(2, 1),)}, "begin at 1 and rise"),
            (
                {"miss_bands": (MissBand(1, 1), MissBand(7, 3), MissBand(4, 2))},
                "begin at 1 and rise",
            ),
            (
                {"miss_bands": (MissBand(1, 1), MissBand(1, 2))},
                "begin at 1 and rise",
            ),
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, words),
            ):
                replace(BALL_RULES, **changes)

    def test_only_a_damaging_spell_that_is_aimed_may_burst(self):
        for key in ("shield", "wound", "heal"):
            with (
                self.subTest(spell=key),
                self.assertRaisesRegex(ValueError, "must be aimed and deal damage"),
            ):
                replace(get_spell(key), burst=BALL_RULES)
        with self.assertRaisesRegex(ValueError, "never cast"):
            replace(
                get_spell("counter_1"), targeted=True, damage="1d6", burst=BALL_RULES
            )


class BurstOnTheBoardTest(TestCase):
    def test_it_covers_the_center_and_the_six_around_it(self):
        landed = burst.burst_at(ball_state(), BALL_RULES, (2, -1))
        self.assertEqual(landed.cells[0], (2, -1))
        self.assertEqual(len(landed.cells), 7)
        self.assertEqual(set(landed.cells[1:]), set(hexes.neighbors((2, -1))))

    def test_only_hexes_on_the_board_are_covered(self):
        state = ball_state(arena_radius=4)
        for center, count in (
            ((4, 0), 4),  # a corner
            ((4, -2), 5),  # the middle of a side
            ((5, -2), 2),  # one hex off a side
            ((5, 0), 1),  # one hex off a corner
            ((6, 0), 0),
        ):
            with self.subTest(center=center):
                cells = burst.burst_at(state, BALL_RULES, center).cells
                self.assertEqual(len(cells), count)
                for cell in cells:
                    self.assertTrue(hexes.in_arena(cell, 4))

    def test_a_figure_takes_one_share_the_whole_if_any_of_it_is_in_the_center(self):
        # A megahex beast at (2, 0) covers (1, 0) to (3, 0) and more.
        beast = make_combatant(2, q=2, r=0, size_hexes=7)
        for center, divisor in (((2, 0), 1), ((3, 0), 1), ((4, 0), 2), ((0, 0), 2)):
            with self.subTest(center=center):
                struck = burst.burst_at(ball_state(beast), BALL_RULES, center).struck
                self.assertEqual(
                    [(strike.figure, strike.divisor) for strike in struck],
                    [(beast, divisor)],
                )

    def test_the_fallen_are_struck_and_the_dead_are_not(self):
        fallen = make_combatant(2, q=0, r=0, conscious=False)
        dead = make_combatant(3, q=1, r=0, alive=False)
        dead_in_the_center = make_combatant(4, q=0, r=0, alive=False)
        struck = burst.burst_at(
            ball_state(fallen, dead, dead_in_the_center), BALL_RULES, (0, 0)
        ).struck
        self.assertEqual([(s.figure, s.divisor) for s in struck], [(fallen, 1)])

    def test_the_order_is_the_boards_and_never_the_lists(self):
        around = [
            make_combatant(index, q=q, r=r)
            for index, (q, r) in enumerate([(0, 0), *hexes.neighbors((0, 0))], start=2)
        ]
        forwards = burst.burst_at(ball_state(*around), BALL_RULES, (0, 0)).struck
        backwards = burst.burst_at(ball_state(*around[::-1]), BALL_RULES, (0, 0)).struck
        self.assertEqual(len(forwards), 7)
        self.assertEqual(forwards, backwards)
        self.assertEqual(forwards[0].figure.position, (0, 0))

    def test_aimed_at_a_figure_it_centers_on_the_hex_nearest_the_caster(self):
        caster = ball_state().by_id(1)
        for size_hexes, facing, center in (
            (1, 0, (2, 0)),
            (7, 0, (1, 0)),
            # A triangle facing east trails two hexes: (1, 0) lies nearer the
            # caster than the head. Facing west, the head is nearest.
            (3, 0, (1, 0)),
            (3, 3, (2, 0)),
        ):
            with self.subTest(size=size_hexes, facing=facing):
                target = make_combatant(
                    2, q=2, r=0, size_hexes=size_hexes, facing=facing
                )
                self.assertEqual(burst.center_on(caster, target), center)

    def test_of_two_hexes_as_near_it_takes_the_bodys_first(self):
        caster = make_combatant(1, q=0, r=0)
        for facing in range(6):
            with self.subTest(facing=facing):
                target = make_combatant(2, q=3, r=-1, size_hexes=3, facing=facing)
                near = min(hexes.distance((0, 0), cell) for cell in target.footprint)
                first = next(
                    cell
                    for cell in target.footprint
                    if hexes.distance((0, 0), cell) == near
                )
                self.assertEqual(burst.center_on(caster, target), first)


class HitTest(TestCase):
    def test_full_in_the_hex_aimed_at_and_half_around_it(self):
        state = ball_state(
            make_combatant(2, q=0, r=0),
            make_combatant(3, q=1, r=0),
            make_combatant(4, q=-1, r=1),
            make_combatant(5, q=2, r=0),
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(taken(events), {2: 9, 3: 4, 4: 4})
        self.assertEqual(
            [state.by_id(index).fatigue for index in (1, 2, 3, 4, 5)],
            [40, 31, 36, 36, 40],
        )
        self.assertEqual(state.by_id(1).mana, 8)

    def test_the_events_come_in_order_and_carry_what_the_interface_says(self):
        state = ball_state(make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0))
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(
            [
                (event["event_type"], event["payload"].get("purpose"))
                for event in events
            ],
            [
                ("roll", "casting"),
                ("action", None),
                ("roll", "spell aim"),
                ("status", None),
                ("roll", "spell damage"),
                ("damage", None),
                ("damage", None),
            ],
        )
        self.assertEqual(
            events[3]["payload"],
            {
                "spell": "fire_ball",
                "burst": True,
                "center": [0, 0],
                "hexes": [
                    list(cell)
                    for cell in burst.burst_at(state, BALL_RULES, (0, 0)).cells
                ],
                "struck": [2, 3],
                "scattered": 0,
            },
        )
        self.assertEqual(
            events[3]["message"],
            "Fighter 1's Fire Ball bursts in the hex 4 hexes east and strikes "
            "Fighter 2, Fighter 3",
        )
        self.assertEqual(events[3]["actor"], "Fighter 1")

    def test_a_halved_share_says_so_and_a_full_one_reads_as_it_did(self):
        state = ball_state(
            make_combatant(2, q=0, r=0, stops=2),
            make_combatant(3, q=1, r=0, stops=2),
            make_combatant(4, q=0, r=1, stops=6),
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        lines = {
            event["payload"]["target"]: event
            for event in events_of_type(events, "damage")
        }
        self.assertEqual(
            lines[2]["message"],
            "Fighter 2 takes 7 damage (9 rolled less 2 stopped by armour; "
            "fatigue 33/40)",
        )
        self.assertFalse({"rolled", "divisor"} & set(lines[2]["payload"]))
        self.assertEqual(
            lines[3]["message"],
            "Fighter 3 takes 2 damage (half of 9 is 4, less 2 stopped by armour; "
            "fatigue 38/40)",
        )
        halved = lines[3]["payload"]
        self.assertEqual(
            {
                key: halved[key]
                for key in ("rolled", "divisor", "raw", "stopped", "net")
            },
            {"rolled": 9, "divisor": 2, "raw": 4, "stopped": 2, "net": 2},
        )
        self.assertEqual(
            lines[4]["message"],
            "Fighter 4's armour stops the blow (half of 9 is 4, all of it stopped)",
        )
        self.assertEqual(
            {
                key: lines[4]["payload"][key]
                for key in ("rolled", "divisor", "raw", "stopped", "net")
            },
            {"rolled": 9, "divisor": 2, "raw": 4, "stopped": 4, "net": 0},
        )

    def test_half_of_one_is_nothing_and_no_armours_doing(self):
        state = ball_state(make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0))
        # The catalog's 2d6 cannot roll a 1; scripted faces can.
        events = throw(state, [ON_TARGET, [1, 0]], at=2)
        self.assertEqual(
            events[-1]["message"], "Fighter 3 takes no damage (half of 1 is 0)"
        )
        self.assertEqual(state.by_id(3).fatigue, 40)

    def test_what_the_casting_adds_is_added_before_the_halving(self):
        state = ball_state(
            make_combatant(2, q=0, r=0),
            make_combatant(3, q=1, r=0),
            spell_skill_levels={"fire_ball": 3},
        )
        state.by_id(1).chosen_push_mana = 1
        events = throw(state, [[3, 3], ON_TARGET, NINE], at=2, profile=CHANNEL_PROFILE)
        (bonus,) = (
            payload["effect_bonus"]
            for payload in status_payloads(events, "effect_bonus")
        )
        self.assertGreater(bonus, 0)
        self.assertEqual(taken(events), {2: 9 + bonus, 3: (9 + bonus) // 2})

    def test_friends_and_the_caster_are_struck(self):
        state = ball_state(
            make_combatant(2, q=-3, r=0, team="blue"),
            make_combatant(3, q=-3, r=1, team="red"),
            team="red",
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(taken(events), {2: 9, 1: 4, 3: 4})
        self.assertTrue(state.by_id(1).took_damage_this_turn)

    def test_aimed_at_their_own_hex_the_caster_takes_the_whole_of_it(self):
        state = ball_state(make_combatant(2, q=-3, r=0))
        events = throw(state, [ON_TARGET, NINE], cell=(-4, 0))
        self.assertEqual(taken(events), {1: 9, 2: 4})
        self.assertIn("bursts in their own hex and strikes", events[3]["message"])

    def test_an_empty_hex_still_bursts_round_it(self):
        state = ball_state(make_combatant(2, q=1, r=0))
        events = throw(state, [ON_TARGET, NINE], cell=(0, 0))
        self.assertEqual(taken(events), {2: 4})
        self.assertEqual(
            rolls_of(events, "spell aim")[0]["payload"]["target_hex"], [0, 0]
        )

    def test_with_nobody_in_it_the_log_says_so_and_no_damage_is_rolled(self):
        state = ball_state(make_combatant(2, q=4, r=0))
        events = throw(state, [ON_TARGET, NINE], cell=(0, 0))
        self.assertEqual(the_burst(events)["struck"], [])
        self.assertEqual(
            events[-1]["message"],
            "Fighter 1's Fire Ball bursts in the hex 4 hexes east and strikes nobody",
        )
        self.assertEqual(rolls_of(events, "spell damage"), [])
        self.assertEqual(state.by_id(1).mana, 8)

    def test_aimed_at_a_large_figure_it_bursts_on_the_near_side(self):
        # The beast at (0, 0) covers (-1, 0), where the Ball is centered, two
        # hexes short of the figure behind it.
        state = ball_state(
            make_combatant(2, q=0, r=0, size_hexes=7),
            make_combatant(3, q=2, r=0),
            make_combatant(4, q=-2, r=0),
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(the_burst(events)["center"], [-1, 0])
        self.assertEqual(taken(events), {2: 9, 4: 4})

    def test_the_rim_of_the_board_bursts_on_what_board_there_is(self):
        state = ball_state(make_combatant(2, q=8, r=0), make_combatant(3, q=7, r=0))
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(len(the_burst(events)["hexes"]), 4)
        self.assertEqual(taken(events), {2: 9, 3: 4})

    def test_a_missile_and_a_bolt_strike_one_figure(self):
        for spell, faces in (("fire_missile", [5]), ("fire_bolt", [3, 3, 3])):
            with self.subTest(spell=spell):
                state = ball_state(
                    make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0)
                )
                events = throw(state, [ON_TARGET, faces], at=2, spell=spell)
                self.assertEqual(taken(events), {2: sum(faces)})
                self.assertEqual(status_payloads(events, "burst"), [])
                state = ball_state(make_combatant(2, q=0, r=0))
                events = throw(state, [[6, 6, 6]], at=2, spell=spell)
                self.assertIn("misses Fighter 2", events[-1]["message"])


class ScatterTest(TestCase):
    def test_each_band_goes_its_own_distance(self):
        # Aim totals against DEX 11: the band edges 1, 3, 4, 6 and 7.
        for faces, missed_by, wide in (
            ([4, 4, 4], 1, 1),
            ([5, 5, 4], 3, 1),
            ([5, 5, 5], 4, 2),
            ([6, 6, 5], 6, 2),
            ([6, 6, 6], 7, 3),
        ):
            with self.subTest(missed_by=missed_by):
                state = ball_state(make_combatant(2, q=0, r=0), dexterity=11)
                self.assertEqual(sum(faces) - 11, missed_by)
                events = throw(state, [faces, [1], NINE], at=2)
                landed = the_burst(events)
                self.assertEqual(landed["scattered"], wide)
                self.assertEqual(landed["center"], [wide, 0])
                self.assertEqual(taken(events), {2: 4} if wide == 1 else {})

    def test_an_aim_exactly_on_dex_hits_and_rolls_no_direction(self):
        state = ball_state(make_combatant(2, q=0, r=0), dexterity=11)
        events = throw(state, [[4, 4, 3], NINE], at=2)
        self.assertEqual(rolls_of(events, "spell scatter"), [])
        self.assertEqual(the_burst(events)["scattered"], 0)
        self.assertEqual(taken(events), {2: 9})

    def test_the_die_counts_the_directions_from_east_round(self):
        for face, name, center in (
            (1, "east", [2, 0]),
            (2, "north-east", [2, -2]),
            (3, "north-west", [0, -2]),
            (4, "west", [-2, 0]),
            (5, "south-west", [-2, 2]),
            (6, "south-east", [0, 2]),
        ):
            with self.subTest(face=face):
                state = ball_state(make_combatant(2, q=0, r=0), q=-6)
                events = throw(state, [[6, 5, 5], [face], NINE], at=2)
                (scatter,) = rolls_of(events, "spell scatter")
                self.assertEqual(scatter["payload"]["outcome"], name)
                self.assertEqual(the_burst(events)["center"], center)
                self.assertIn(
                    f", 2 hexes {name} of its mark, and strikes nobody",
                    events[-1]["message"],
                )

    def test_the_events_of_a_miss_come_in_order(self):
        state = ball_state(make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0))
        events = throw(state, [[5, 4, 4], [1], NINE], at=2)
        self.assertEqual(
            [
                (event["event_type"], event["payload"].get("purpose"))
                for event in events[2:]
            ],
            [
                ("roll", "spell aim"),
                ("info", None),
                ("roll", "spell scatter"),
                ("status", None),
                ("roll", "spell damage"),
                ("damage", None),
                ("damage", None),
            ],
        )
        self.assertEqual(events[3]["message"], "Fighter 1's Fire Ball misses Fighter 2")
        self.assertEqual(
            events[5]["message"],
            "Fighter 1's Fire Ball bursts in the hex 5 hexes east, 1 hex east of "
            "its mark, and strikes Fighter 3, Fighter 2",
        )
        # It bursts there the same way: the new center whole, the mark half.
        self.assertEqual(taken(events), {3: 9, 2: 4})
        self.assertEqual(state.by_id(1).mana, 8)

    def test_a_miss_may_come_back_on_the_caster(self):
        state = ball_state(make_combatant(2, q=-2, r=0))
        events = throw(state, [[6, 5, 5], [4], NINE], at=2)
        self.assertEqual(the_burst(events)["center"], [-4, 0])
        self.assertEqual(taken(events), {1: 9})

    def test_the_targets_dodge_makes_the_miss_wider(self):
        for dodging, wide in ((False, 1), (True, 2)):
            for named in ("figure", "hex"):
                with self.subTest(dodging=dodging, named=named):
                    state = ball_state(make_combatant(2, q=0, r=0, dodging=dodging))
                    at, cell = (2, None) if named == "figure" else (None, (0, 0))
                    # A 13 against DEX 12 misses by 1; against 12 - 4, by 5.
                    events = throw(state, [[5, 4, 4], [1], NINE], at=at, cell=cell)
                    self.assertEqual(
                        rolls_of(events, "spell aim")[0]["payload"]["target_number"],
                        12 - (DODGE_DEX_CHECK_PENALTY if dodging else 0),
                    )
                    self.assertEqual(the_burst(events)["scattered"], wide)

    def test_nobody_but_the_target_dodges_a_burst(self):
        state = ball_state(
            make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0, dodging=True)
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(
            rolls_of(events, "spell aim")[0]["payload"]["target_number"], 12
        )
        self.assertEqual(taken(events), {2: 9, 3: 4})

    def test_off_the_board_only_the_board_is_struck(self):
        # One wide of the corner (8, 0) to the east, (9, 0): its burst reaches
        # back to the corner alone.
        state = ball_state(make_combatant(2, q=8, r=0), make_combatant(3, q=7, r=0))
        events = throw(state, [[5, 4, 4], [1], NINE], at=2)
        landed = the_burst(events)
        self.assertEqual(landed["center"], [9, 0])
        self.assertEqual(landed["hexes"], [[8, 0]])
        self.assertEqual(taken(events), {2: 4})
        self.assertIn(
            "1 hex east of its mark and off the board, and strikes Fighter 2",
            next(e["message"] for e in events if e["payload"].get("burst")),
        )

    def test_far_enough_off_it_strikes_nobody(self):
        state = ball_state(make_combatant(2, q=8, r=0))
        events = throw(state, [[6, 5, 5], [1], NINE], at=2)
        landed = the_burst(events)
        self.assertEqual((landed["hexes"], landed["struck"]), ([], []))
        self.assertEqual(rolls_of(events, "spell damage"), [])


class EveryoneAtOnceTest(TestCase):
    def test_a_caster_it_fells_still_strikes_the_rest(self):
        state = ball_state(
            make_combatant(2, q=-5, r=0),
            make_combatant(3, q=-5, r=-1),
            make_combatant(4, q=-5, r=1),
            make_combatant(5, q=-6, r=0),
            fatigue=3,
        )
        events = throw(state, [SURE_AIM, NINE], at=2)
        self.assertEqual(taken(events), {1: 4, 2: 9, 3: 4, 4: 4, 5: 4})
        self.assertFalse(state.by_id(1).conscious)
        struck = the_burst(events)["struck"]
        self.assertEqual(list(taken(events)), struck)
        # Somebody comes after the caster, so the order was put to the test.
        self.assertLess(struck.index(1), len(struck) - 1)

    def test_everyone_may_fall_to_one_ball_and_the_turn_goes_on(self):
        """The saves come in their own phase, after everyone has fallen; each
        death cites the Ball's dice; and a turn with nobody up still runs."""
        state = ball_state(
            make_combatant(2, q=-3, r=0, fatigue=-19, conscious=False),
            make_combatant(3, q=-3, r=1, fatigue=2),
            fatigue=3,
        )
        aimed = policy.aimed_at_hex(
            state,
            state.by_id(1),
            Candidate("h", "CAST", 0.0, "", spell_key="fire_ball"),
            (-3, 0),
        )
        # An engaged figure steps nowhere; the third stands and defends.
        events: list[dict] = []
        roller = PurposeRoller(
            {
                "casting": [CAST],
                "spell aim": [SURE_AIM],
                "spell damage": [NINE],
                "survival": [[6, 6, 6]],
            }
        )
        engine.run_turn(
            state, roller, events.append, chooser({1: replace(aimed, letter="r")})
        )
        self.assertEqual(taken(events), {2: 9, 1: 4, 3: 4})
        self.assertEqual(state.active_combatants(), [])
        (death,) = events_of_type(events, "death")
        self.assertEqual(death["actor"], "Fighter 2")
        (damage_roll,) = rolls_of(events, "spell damage")
        self.assertIn(damage_roll["sequence"], death["payload"]["fatal_chain"])
        last_damage = max(
            events.index(event) for event in events_of_type(events, "damage")
        )
        self.assertGreater(events.index(death), last_damage)
        engine.run_turn(state, ScriptedRoller(), events.append, chooser({}))

    def test_a_figure_already_dead_is_struck_by_nothing(self):
        state = ball_state(
            make_combatant(2, q=0, r=0), make_combatant(3, q=1, r=0, alive=False)
        )
        events = throw(state, [ON_TARGET, NINE], at=2)
        self.assertEqual(the_burst(events)["struck"], [2])
        self.assertEqual(state.by_id(3).fatigue, 40)

    def test_a_share_that_lands_breaks_a_craft_and_one_stopped_does_not(self):
        for stops, rolls in ((0, 1), (4, 0)):
            with self.subTest(stops=stops):
                # Figure 1 crafts, at the edge of a Ball figure 2 throws.
                state = ball_state(
                    make_combatant(
                        2,
                        q=0,
                        r=0,
                        intelligence=14,
                        mana=10,
                        max_mana=10,
                        spells=["fire_ball"],
                        spell_skill_levels={"fire_ball": 3},
                    ),
                    make_combatant(3, q=3, r=0),
                    skill_levels={KNOT_SKILL: 2},
                    stops=stops,
                )
                choose_craft(state, **STEADY)
                craft(state)
                crafter = state.by_id(1)
                self.assertIsNotNone(crafter.crafting)
                thrower = state.by_id(2)
                thrower.chosen_letter = "h"
                thrower.chosen_spell = "fire_ball"
                thrower.chosen_target_hex = (-3, 0)
                turn_runner, events = runner(
                    state, [CAST, ON_TARGET, NINE], CRAFT_PROFILE
                )
                turn_runner.cast_spell(thrower)
                self.assertEqual(taken(events), {1: 4 - stops})
                after = events[events.index(events_of_type(events, "damage")[0]) + 1 :]
                self.assertEqual(len(events_of_type(after, "roll")), rolls)


class EveryKindOfBallTest(TestCase):
    def test_every_elements_ball_bursts(self):
        for element in ELEMENTS:
            with self.subTest(element=element):
                key = f"{element}_ball"
                state = ball_state(
                    make_combatant(2, q=0, r=0),
                    make_combatant(3, q=1, r=0),
                    spells=[key],
                )
                events = throw(state, [ON_TARGET, NINE], at=2, spell=key)
                self.assertEqual(taken(events), {2: 9, 3: 4})
                self.assertIn(get_spell(key).name, events[3]["message"])

    def test_a_borrowed_ball_that_fells_its_caster_rolls_no_debt(self):
        for fatigue, debt_rolls in ((3, 0), (40, 1)):
            with self.subTest(fatigue=fatigue):
                state = ball_state(
                    make_combatant(2, q=-3, r=0), mana=1, fatigue=fatigue
                )
                state.by_id(1).chosen_borrow = True
                events = throw(
                    state, [SURE_AIM, NINE, [1, 1]], at=2, profile=BORROWING_PROFILE
                )
                self.assertEqual(len(rolls_of(events, "debt")), debt_rolls)
                self.assertEqual(state.by_id(1).debt, 1)

    def test_a_true_cast_ball_bursts_and_drains_the_caster_it_fells(self):
        state = ball_state(
            make_combatant(2, q=-3, r=0), fatigue=3, skill_levels={KNOT_SKILL: 2}
        )
        caster = state.by_id(1)
        caster.chosen_true_cast = True
        caster.chosen_push_mana = 1
        events = throw(state, [[3, 3], SURE_AIM, NINE], at=2, profile=TRUE_CAST_PROFILE)
        self.assertEqual(list(taken(events)), [2, 1])
        self.assertFalse(caster.conscious)
        drains = [
            payload
            for payload in (e["payload"] for e in events_of_type(events, "status"))
            if payload.get("reason") == engine.DRAIN_REASON
        ]
        self.assertEqual(len(drains), 1)

    def test_a_countered_ball_bursts_nowhere_and_its_hex_is_kept(self):
        state = ball_state(
            make_combatant(2, q=0, r=0, intelligence=14, mana=10, max_mana=10)
        )
        caster = choose_ball(state, cell=(0, 0))
        choose_counter(state, 3)
        turn_runner, events = runner(
            state, [CASTER_LOW, DEFENDER_HIGH], COUNTER_PROFILE
        )
        turn_runner.declare_counter(state.by_id(2))
        turn_runner.cast_spell(caster)
        self.assertEqual(status_payloads(events, "burst"), [])
        self.assertEqual(len(status_payloads(events, "spell_countered")), 1)
        assert caster.contest is not None
        self.assertEqual(caster.contest.target_hex, (0, 0))

    def test_a_ball_at_a_hex_off_the_board_is_refused(self):
        state = ball_state(make_combatant(2, q=0, r=0))
        events = throw(state, [], cell=(9, 0))
        self.assertEqual(len(refusals(events)), 1)
        self.assertEqual(state.by_id(1).mana, 10)


class StepBackFromABurstTest(TestCase):
    """House reading ``step_back_shuns_the_aim`` for a spell with an area."""

    def stepped(self, *others: CombatantState, letter: str = "h", **aim) -> hexes.Hex:
        """Where a caster at the centre, an enemy two hexes to the east, ends
        its step back once it has chosen a spell, or another option."""
        state = ball_state(make_combatant(2, q=2, r=0), *others, q=0, r=0)
        caster = choose_ball(state, **aim)
        caster.chosen_letter = letter
        caster.yielded = True
        engine.TurnRunner(state, ScriptedRoller(), [].append).phase_final_movement(
            [caster]
        )
        return caster.position

    def test_a_ball_at_the_enemy_before_it_changes_no_step(self):
        self.assertEqual(self.stepped(at=2), (-1, 0))

    def test_it_never_steps_into_the_burst(self):
        # A Ball at (-2, 0) reaches (-1, 0), straight back.
        position = self.stepped(cell=(-2, 0))
        covered = burst.burst_at(ball_state(), BALL_RULES, (-2, 0)).cells
        self.assertIn((-1, 0), covered)
        self.assertNotEqual(position, (0, 0))
        self.assertNotIn(position, covered)
        # The same aim with one hex to it costs the caster nothing.
        self.assertEqual(self.stepped(cell=(-2, 0), spell="fire_missile"), (-1, 0))

    def test_a_figure_that_casts_nothing_shuns_nothing(self):
        # A MISSILE ATTACK takes the same step back.
        self.assertEqual(self.stepped(cell=(-2, 0), letter="f"), (-1, 0))

    def test_with_every_hex_back_in_the_burst_it_stands(self):
        self.assertEqual(self.stepped(cell=(-1, 0)), (0, 0))

    def test_aimed_at_a_figure_behind_it_steps_out_of_that_burst_too(self):
        behind = make_combatant(3, q=-3, r=1)
        self.assertEqual(self.stepped(behind, at=2), (-1, 0))
        covered = burst.burst_at(ball_state(), BALL_RULES, (-2, 0)).cells
        position = self.stepped(make_combatant(3, q=-2, r=0), at=3)
        self.assertNotIn(position, covered)
        self.assertEqual(
            self.stepped(make_combatant(3, q=-2, r=0), at=3, spell="fire_missile"),
            (-1, 0),
        )
