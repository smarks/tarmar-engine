"""Unit tests for the axial hex spatial layer (DB-free)."""

from unittest import TestCase

from tarmar_engine import combat_math, hexes


class DistanceAndNeighborsTest(TestCase):
    def test_distance_zero_for_same_hex(self):
        self.assertEqual(hexes.distance((2, -1), (2, -1)), 0)

    def test_distance_of_neighbours_is_one(self):
        for neighbour in hexes.neighbors((0, 0)):
            self.assertEqual(hexes.distance((0, 0), neighbour), 1)

    def test_distance_along_axis(self):
        self.assertEqual(hexes.distance((0, 0), (3, 0)), 3)
        self.assertEqual(hexes.distance((0, 0), (0, -4)), 4)
        self.assertEqual(hexes.distance((0, 0), (2, -5)), 5)

    def test_neighbors_are_distinct(self):
        self.assertEqual(len(set(hexes.neighbors((1, 1)))), 6)

    def test_add_wraps_direction(self):
        self.assertEqual(hexes.add((0, 0), 6), hexes.add((0, 0), 0))

    def test_is_adjacent(self):
        self.assertTrue(hexes.is_adjacent((0, 0), (1, 0)))
        self.assertFalse(hexes.is_adjacent((0, 0), (2, 0)))
        self.assertFalse(hexes.is_adjacent((0, 0), (0, 0)))


class FacingArcTest(TestCase):
    def test_directly_ahead_is_front(self):
        # Facing 0 = towards (+1, 0).
        self.assertEqual(hexes.arc_of((0, 0), 0, (1, 0)), "front")

    def test_flanking_front_hexes(self):
        self.assertEqual(hexes.arc_of((0, 0), 0, (1, -1)), "front")
        self.assertEqual(hexes.arc_of((0, 0), 0, (0, 1)), "front")

    def test_side_hexes(self):
        self.assertEqual(hexes.arc_of((0, 0), 0, (0, -1)), "side")
        self.assertEqual(hexes.arc_of((0, 0), 0, (-1, 1)), "side")

    def test_rear_hex(self):
        self.assertEqual(hexes.arc_of((0, 0), 0, (-1, 0)), "rear")

    def test_distant_attacker_uses_line_direction(self):
        # Attacker far away directly behind a figure facing direction 0.
        self.assertEqual(hexes.arc_of((0, 0), 0, (-5, 0)), "rear")
        self.assertEqual(hexes.arc_of((0, 0), 0, (6, 0)), "front")

    def test_arc_bonus_values(self):
        self.assertEqual(hexes.arc_to_hit_bonus("front"), 0)
        self.assertEqual(hexes.arc_to_hit_bonus("side"), hexes.SIDE_HEX_BONUS)
        self.assertEqual(hexes.arc_to_hit_bonus("rear"), hexes.REAR_HEX_BONUS)

    def test_prone_defender_counts_as_rear_from_any_arc(self):
        # movement.md: prone/crawling — all hexes count as rear.
        self.assertEqual(
            hexes.arc_to_hit_bonus("front", defender_prone=True),
            hexes.REAR_HEX_BONUS,
        )

    def test_direction_towards_same_hex(self):
        self.assertEqual(hexes.direction_towards((3, 3), (3, 3)), 0)


class RangeBandTest(TestCase):
    def test_megahex_range_rounds_up(self):
        self.assertEqual(hexes.megahex_range(0), 0)
        self.assertEqual(hexes.megahex_range(1), 1)
        self.assertEqual(hexes.megahex_range(3), 1)
        self.assertEqual(hexes.megahex_range(4), 2)
        self.assertEqual(hexes.megahex_range(6), 2)
        self.assertEqual(hexes.megahex_range(7), 3)

    def test_missile_penalty_bands_match_dex_adjustments_table(self):
        # dex-adjustments.md: 0-2 MH -> 0, 3-4 -> -1, 5-6 -> -2, 7-8 -> -3.
        expectations = {1: 0, 2: 0, 3: -1, 4: -1, 5: -2, 6: -2, 7: -3, 8: -3}
        for megahexes, penalty in expectations.items():
            distance_hexes = megahexes * hexes.HEXES_PER_MEGAHEX_STEP
            self.assertEqual(
                hexes.missile_range_penalty(distance_hexes),
                penalty,
                f"{megahexes} MH should be {penalty}",
            )

    def test_missile_penalty_continues_minus_one_per_two_megahexes(self):
        self.assertEqual(
            hexes.missile_range_penalty(10 * hexes.HEXES_PER_MEGAHEX_STEP), -4
        )

    def test_thrown_penalty_per_hex(self):
        self.assertEqual(hexes.thrown_range_penalty(0), 0)
        self.assertEqual(hexes.thrown_range_penalty(5), -5)


class ArenaAndSteppingTest(TestCase):
    def test_in_arena(self):
        self.assertTrue(hexes.in_arena((0, 0), 3))
        self.assertTrue(hexes.in_arena((3, 0), 3))
        self.assertFalse(hexes.in_arena((4, 0), 3))

    def test_step_towards_reduces_distance(self):
        stepped = hexes.step_towards((0, 0), (4, 0), set(), 8)
        self.assertLess(hexes.distance(stepped, (4, 0)), 4)

    def test_step_towards_avoids_occupied(self):
        # The straight-line hex is taken; the step sidesteps around it
        # (deterministically, first unoccupied equal-distance direction).
        stepped = hexes.step_towards((0, 0), (2, 0), {(1, 0)}, 8)
        self.assertEqual(stepped, (1, -1))
        # From the sidestep hex the next step is strictly closer.
        self.assertLess(
            hexes.distance(hexes.step_towards(stepped, (2, 0), {(1, 0)}, 8), (2, 0)),
            2,
        )

    def test_step_towards_never_steps_back_onto_a_hex_stood_on(self):
        # tarmar-engine #37: sidesteps alone took a blocked figure back where
        # it began. A hex already stood on this move is never stepped onto.
        first = hexes.step_towards((0, 0), (2, 0), {(1, 0)}, 8)
        other = hexes.step_towards((0, 0), (2, 0), {(1, 0)}, 8, avoid={first})
        self.assertNotIn(other, ((0, 0), first))
        self.assertEqual(hexes.distance(other, (2, 0)), 2)
        self.assertEqual(
            hexes.step_towards((0, 0), (2, 0), {(1, 0)}, 8, avoid={first, other}),
            (0, 0),
        )

    def test_step_towards_boxed_in_stays_put(self):
        occupied = set(hexes.neighbors((0, 0)))
        self.assertEqual(hexes.step_towards((0, 0), (4, 0), occupied, 8), (0, 0))

    def test_step_towards_respects_arena_edge(self):
        # Standing on the rim, target outside: no in-arena step improves.
        self.assertEqual(hexes.step_towards((2, 0), (4, 0), set(), 2), (2, 0))

    def test_step_towards_adjacent_target_hex_is_never_entered(self):
        # The target's own hex is occupied by the target.
        stepped = hexes.step_towards((1, 0), (2, 0), {(2, 0)}, 8)
        self.assertEqual(stepped, (1, 0))


def one_hex_enemy(
    position: tuple[int, int], facing: int
) -> tuple[frozenset[hexes.Hex], int]:
    """(front hexes, size) for a one-hex enemy, as figure_engaged consumes.

    The size is annotated ``int``, not left to inference: a bare ``1`` infers
    as ``Literal[1]``, and a list of those is not assignable to the
    ``list[tuple[frozenset[Hex], int]]`` ``figure_engaged`` takes.
    """
    return (hexes.front_hexes(position, facing, 1), 1)


class FootprintTest(TestCase):
    def test_size_class_rounds_to_implemented_footprints(self):
        # 1 stays 1; 2 rounds up to the triangle; 4 rounds down to it;
        # 5-6 round up to the megahex (module docstring).
        expected = {1: 1, 2: 3, 3: 3, 4: 3, 5: 7, 6: 7, 7: 7, 9: 7}
        for size, footprint_class in expected.items():
            self.assertEqual(hexes.footprint_size_class(size), footprint_class)

    def test_one_hex_footprint_is_the_anchor(self):
        self.assertEqual(hexes.footprint((2, -1), 4, 1), ((2, -1),))

    def test_three_hex_footprint_is_a_triangle_behind_the_head(self):
        # Facing 0: body hexes in directions 2 and 3.
        self.assertEqual(hexes.footprint((0, 0), 0, 3), ((0, 0), (0, -1), (-1, 0)))

    def test_three_hex_footprint_hexes_are_mutually_adjacent(self):
        for facing in range(6):
            cluster = hexes.footprint((0, 0), facing, 3)
            for first in cluster:
                for second in cluster:
                    if first != second:
                        self.assertTrue(hexes.is_adjacent(first, second))

    def test_seven_hex_footprint_is_the_megahex(self):
        cluster = hexes.footprint((1, 1), 2, 7)
        self.assertEqual(len(cluster), 7)
        self.assertEqual(set(cluster), {(1, 1)} | set(hexes.neighbors((1, 1))))

    def test_front_hexes_of_one_hex_figure_are_the_classic_three(self):
        # Facing 0: the faced hex and its two flanking directions.
        self.assertEqual(
            hexes.front_hexes((0, 0), 0, 1), frozenset({(1, 0), (1, -1), (0, 1)})
        )

    def test_front_hexes_exclude_the_body(self):
        for size in (3, 7):
            body = set(hexes.footprint((0, 0), 0, size))
            self.assertFalse(hexes.front_hexes((0, 0), 0, size) & body)

    def test_figure_distance_uses_closest_footprint_hexes(self):
        # A megahex at the origin reaches one hex further than its anchor.
        big = hexes.footprint((0, 0), 0, 7)
        small = hexes.footprint((3, 0), 0, 1)
        self.assertEqual(hexes.figure_distance(big, small), 2)
        self.assertTrue(hexes.figures_adjacent(big, hexes.footprint((2, 0), 0, 1)))


class EngagementTest(TestCase):
    def test_thresholds_follow_the_movement_md_size_bands(self):
        expected = {1: 1, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2, 7: 3, 9: 3}
        for size, threshold in expected.items():
            self.assertEqual(hexes.engagement_threshold(size), threshold)

    def test_one_hex_figure_engaged_in_enemy_front_hex(self):
        # Enemy at (1,0) facing 3 (towards (-1,0)): our hex (0,0) is its front.
        body = hexes.footprint((0, 0), 0, 1)
        self.assertTrue(hexes.figure_engaged(body, 1, [one_hex_enemy((1, 0), 3)]))

    def test_one_hex_figure_not_engaged_in_enemy_rear_hex(self):
        body = hexes.footprint((0, 0), 0, 1)
        self.assertFalse(hexes.figure_engaged(body, 1, [one_hex_enemy((1, 0), 0)]))

    def test_one_hex_figure_not_engaged_when_not_adjacent(self):
        body = hexes.footprint((0, 0), 0, 1)
        self.assertFalse(hexes.figure_engaged(body, 1, [one_hex_enemy((3, 0), 3)]))

    def test_not_engaged_with_no_enemies(self):
        self.assertFalse(hexes.figure_engaged(hexes.footprint((0, 0), 0, 1), 1, []))

    def test_three_hex_figure_needs_two_one_hex_engagers(self):
        # movement.md: 3-6 hex figure engaged in front hexes of 2+ one-hex
        # figures. Two enemies whose front arcs cover the triangle's hexes.
        body = hexes.footprint((0, 0), 0, 3)  # (0,0), (0,-1), (-1,0)
        first = one_hex_enemy((1, 0), 3)  # front covers (0,0)
        second = one_hex_enemy((-2, 0), 0)  # front covers (-1,0)
        self.assertFalse(hexes.figure_engaged(body, 3, [first]))
        self.assertTrue(hexes.figure_engaged(body, 3, [first, second]))

    def test_three_hex_figure_engaged_by_one_multi_hex_enemy(self):
        body = hexes.footprint((0, 0), 0, 3)
        # A 3-hex enemy headed at (1,0) facing 3: its front covers (0,0).
        enemy = (hexes.front_hexes((1, 0), 3, 3), 3)
        self.assertTrue(hexes.figure_engaged(body, 3, [enemy]))

    def test_seven_hex_figure_needs_three_one_hex_engagers(self):
        body = hexes.footprint((0, 0), 0, 7)
        engagers = [
            one_hex_enemy((2, 0), 3),  # front covers (1,0)
            one_hex_enemy((-2, 0), 0),  # front covers (-1,0)
            one_hex_enemy((0, 2), 2),  # front covers (0,1)
        ]
        self.assertFalse(hexes.figure_engaged(body, 7, engagers[:2]))
        self.assertTrue(hexes.figure_engaged(body, 7, engagers))

    def test_seven_hex_figure_engaged_by_one_multi_hex_enemy(self):
        body = hexes.footprint((0, 0), 0, 7)
        enemy = (hexes.front_hexes((3, 0), 3, 7), 7)
        self.assertTrue(hexes.figure_engaged(body, 7, [enemy]))


class MultiHexSteppingTest(TestCase):
    def test_three_hex_figure_steps_where_its_whole_body_fits(self):
        stepped = hexes.step_towards((0, 0), (4, 0), set(), 8, size_hexes=3)
        self.assertEqual(stepped, (1, 0))

    def test_three_hex_figure_sidesteps_a_blocked_landing(self):
        # (1,0) is occupied, so the straight-line landing is invalid; the
        # first equal-distance sidestep in direction order is taken.
        stepped = hexes.step_towards((0, 0), (4, 0), {(1, 0)}, 8, size_hexes=3)
        self.assertEqual(stepped, (1, -1))

    def test_seven_hex_figure_respects_the_arena_edge(self):
        # A megahex anchored on the rim cannot step outward.
        self.assertEqual(
            hexes.step_towards((2, 0), (5, 0), set(), 3, size_hexes=7), (2, 0)
        )


class GrappleLockTest(TestCase):
    def test_hth_to_hit_bonus_is_four(self):
        self.assertEqual(hexes.HTH_TO_HIT_BONUS, 4)

    def test_neither_side_locked_when_no_grapple(self):
        self.assertFalse(hexes.figure_locked_by_grapple(None, None))

    def test_the_held_figure_is_locked(self):
        self.assertTrue(hexes.figure_locked_by_grapple(grappled_by=3, grappling=None))

    def test_the_grappler_is_locked(self):
        self.assertTrue(hexes.figure_locked_by_grapple(grappled_by=None, grappling=5))


class FarHexBearingTest(TestCase):
    """tarmar-engine #97 — a hex more than a step away is named by how far
    and which way it lies, from the one compass table #92's words come from."""

    def test_the_six_words_are_the_compass_points_nearest_each_line(self):
        self.assertEqual(
            hexes.DIRECTION_NAMES,
            ("east", "north-east", "north-west", "west", "south-west", "south-east"),
        )
        for word in hexes.DIRECTION_NAMES:
            self.assertIn(word, hexes.COMPASS_POINTS)

    def test_a_hex_on_a_line_is_named_by_its_distance_and_compass_point(self):
        for direction, word in enumerate(hexes.DIRECTION_NAMES):
            with self.subTest(word):
                target = (2, -1)
                for _ in range(3):
                    target = hexes.add(target, direction)
                found = hexes.bearing((2, -1), target)
                self.assertEqual(found.text, f"3 hexes {word}")
                self.assertEqual(
                    found.payload(),
                    {
                        "distance": 3,
                        "direction": word,
                        "direction_hexes": 3,
                        "aside": None,
                        "aside_hexes": 0,
                        "compass": None,
                    },
                )

    def test_a_neighbour_reads_as_one_hex_the_way_its_step_does(self):
        for neighbour in hexes.neighbors((0, 0)):
            with self.subTest(neighbour=neighbour):
                self.assertEqual(
                    hexes.bearing((0, 0), neighbour).text,
                    f"1 hex {hexes.direction_name((0, 0), neighbour)}",
                )

    def test_a_hex_off_the_lines_is_named_by_its_two_legs_longer_first(self):
        cases = (
            ((3, -1), "3 hexes (2 east, 1 north-east)"),
            ((1, -3), "3 hexes (2 north-west, 1 north-east)"),
            ((-2, 3), "3 hexes (2 south-west, 1 south-east)"),
            # Equal legs: the first counter-clockwise of the pair leads.
            ((2, -1), "2 hexes (1 east, 1 north-east)"),
            ((-4, 2), "4 hexes (2 west, 2 south-west)"),
        )
        for target, text in cases:
            with self.subTest(target=target):
                self.assertEqual(hexes.bearing((0, 0), target).text, text)

    def test_the_same_hex_has_a_distance_and_no_direction(self):
        found = hexes.bearing((4, -2), (4, -2))
        self.assertEqual(found.text, "0 hexes")
        self.assertEqual(found.payload()["direction"], None)

    def test_the_legs_walk_to_the_hex_named_and_no_other(self):
        """Never rounded: walking the legs from the origin reaches the hex,
        for every hex within six, and the longer leg comes first."""
        origin = (1, 2)
        for q in range(-6, 7):
            for r in range(-6, 7):
                target = (origin[0] + q, origin[1] + r)
                span = hexes.distance(origin, target)
                if span == 0 or span > 6:
                    continue
                with self.subTest(target=target):
                    found = hexes.bearing(origin, target)
                    self.assertEqual(found.distance, span)
                    self.assertEqual(found.direction_hexes + found.aside_hexes, span)
                    self.assertGreaterEqual(found.direction_hexes, found.aside_hexes)
                    walked = origin
                    legs = [(found.direction, found.direction_hexes)]
                    if found.aside is not None:
                        legs.append((found.aside, found.aside_hexes))
                    for word, count in legs:
                        for _ in range(count):
                            walked = hexes.add(
                                walked, hexes.DIRECTION_NAMES.index(word)
                            )
                    self.assertEqual(walked, target)

    def test_equal_legs_at_a_compass_point_are_named_by_that_point(self):
        """Every hex within six whose two equal legs run exactly at a
        compass point: on the Tarmar board, north between north-east and
        north-west and south between south-west and south-east. Every other
        pair of equal legs keeps its two legs."""
        origin = (1, 2)
        at_a_point: dict[tuple[str | None, str | None], str] = {
            ("north-east", "north-west"): "north",
            ("south-west", "south-east"): "south",
        }
        named = []
        for q in range(-6, 7):
            for r in range(-6, 7):
                target = (origin[0] + q, origin[1] + r)
                found = hexes.bearing(origin, target)
                if found.aside is None or found.direction_hexes != found.aside_hexes:
                    continue
                with self.subTest(target=target):
                    point = at_a_point.get((found.direction, found.aside))
                    self.assertEqual(found.compass, point)
                    if point is None:
                        self.assertEqual(
                            found.text,
                            f"{hexes.hexes_text(found.distance)} "
                            f"({found.direction_hexes} {found.direction}, "
                            f"{found.aside_hexes} {found.aside})",
                        )
                    else:
                        self.assertEqual(
                            found.text, f"{hexes.hexes_text(found.distance)} {point}"
                        )
                        named.append((found.distance, point))
        self.assertEqual(
            sorted(named),
            sorted((span, point) for span in (2, 4, 6) for point in ("north", "south")),
        )

    def test_a_hex_at_a_compass_point_keeps_its_legs_in_the_payload(self):
        found = hexes.bearing((0, 0), (1, -2))
        self.assertEqual(found.text, "2 hexes north")
        self.assertEqual(
            found.payload(),
            {
                "distance": 2,
                "direction": "north-east",
                "direction_hexes": 1,
                "aside": "north-west",
                "aside_hexes": 1,
                "compass": "north",
            },
        )
        self.assertEqual(hexes.bearing((0, 0), (-1, 2)).text, "2 hexes south")

    def test_before_the_move_a_bearing_counts_from_where_they_will_stand(self):
        for cell, said in (
            ((1, -2), "2 hexes north of where they will stand"),
            ((4, -1), "4 hexes from where they will stand (3 east, 1 north-east)"),
            ((0, 0), "at the hex they will stand in"),
        ):
            with self.subTest(cell=cell):
                self.assertEqual(
                    hexes.aimed_hex_text(
                        (0, 0), cell, preposition="at", before_the_move=True
                    ),
                    said,
                )

    def test_a_bearing_says_what_it_is_counted_from(self):
        """On a line or at a compass point "of" follows the way it lies; off
        them the place comes before the two legs. One's own hex has its own
        words."""
        for cell, said in (
            ((3, 0), "3 hexes east of where they stand"),
            ((1, -2), "2 hexes north of where they stand"),
            ((4, -1), "4 hexes from where they stand (3 east, 1 north-east)"),
            ((0, 0), "in their own hex"),
        ):
            with self.subTest(cell=cell):
                self.assertEqual(
                    hexes.aimed_hex_text((0, 0), cell, preposition="in"), said
                )

    def test_a_far_hex_is_not_a_neighbour_by_its_bearing(self):
        with self.assertRaisesRegex(
            ValueError, r"^\(2, 0\) lies 2 hexes east from \(0, 0\), not next to it$"
        ):
            hexes.direction_name((0, 0), (2, 0))

    def test_combat_math_says_reach_with_the_same_words(self):
        self.assertIs(combat_math.hexes_text, hexes.hexes_text)
        self.assertEqual(hexes.hexes_text(1), "1 hex")
        self.assertEqual(hexes.hexes_text(8), "8 hexes")
