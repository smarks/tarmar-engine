"""Axial hex-grid geometry for the battle arena.

Implements the spatial rules from
``reference/content/public-rules/combat/action-options/movement.md``:
facing (front/side/rear hexes), engagement on adjacency, megahex range bands
for missiles (``dex-adjustments.md``), and straight-line stepping across an
open circular arena.

Coordinates are axial ``(q, r)`` on a pointy-top hex grid; the six neighbour
directions are indexed 0–5 and double as facing values.

Pure hex coordinate math (adjacency, distance, direction-finding, rings) is
the shared :mod:`hexarena.axial` package's job (issue #238) — this module
keeps battle's own ``(q, r)`` tuple surface (the type every call site and
the frontend's serialized state already use) and layers Tarmar's domain
rules on top: facing arcs, multi-hex figure footprints, and engagement. None
of that domain logic — what counts as a figure's front hexes, how many
engagers stop it, the megahex range table — belongs in hexarena, which knows
nothing about any particular game's rules.

Multi-hex figures (movement.md's engagement table, arrived with the beasts
of #181): a figure of ``size_hexes`` > 1 occupies a *footprint* of hexes
anchored on its head hex. The rules publish the 1-hex, "3–6 hex" and 7-hex
engagement rows but no cluster geometry, so the implemented footprints are
the two shapes the source game uses — a 3-hex triangle (head plus the two
hexes behind it) and the 7-hex megahex (head plus its six neighbours) — and
intermediate sizes round to the nearest implemented footprint: 2 rounds up
to the triangle (a 2-hex body cannot fit one hex), 4 rounds down to it, and
5–6 round up to the megahex. Engagement *thresholds*, by contrast, follow
the table's own size bands exactly (1 / 3–6 / 7+), drift-guarded against
``movement.md``; a 2-hex figure uses the 3–6 row it rounds into.

Deliberately out of scope for v1 (each is covered by the rules but not
modelled here):

* Terrain, obstacles and line-of-sight blockers — ``movement.md`` shadows/
  broken ground and the ``dex-adjustments.md`` shadow-hex modifiers assume
  map features the open arena does not have.
* Jousting, and HTH generally beyond the grapple sub-flow: entering HTH
  literally shares a hex with the enemy (``hand-to-hand-and-grappling.md``'s
  "Entering Hand-to-Hand"), which this module never models — two footprints
  are never allowed to overlap (``test_no_two_living_combatants_share_a_hex``
  guards this). Grappling (issue #231) instead treats an already-engaged,
  adjacent pair as close enough to attempt and resolve HTH actions in place;
  :func:`figure_locked_by_grapple` is what actually keeps a grappled pair
  from drifting apart once the attempt lands. A standalone HTH strike (t)
  and the grapple attempt (o) both need one of "Entering Hand-to-Hand"'s
  conditions (``combat_math.hth_entry_reason``).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from hexarena.axial import (
    AXIAL_DIRECTIONS,
    AxialHex,
    axial_add,
    axial_direction_to,
    axial_distance,
    axial_is_adjacent,
    axial_neighbors,
    axial_ring,
)

# movement.md: a megahex is 7 hexes (1 centre + 6 surrounding) — one megahex
# "step" of range therefore spans 3 hexes of distance (centre to centre).
HEXES_PER_MEGAHEX_STEP = 3

# dex-adjustments.md positional advantage, applied to the attacker's to-hit.
SIDE_HEX_BONUS = 2
REAR_HEX_BONUS = 4

# special-combat-situations.md: Defend/Dodge add +4 to your Target Number.
DEFEND_DODGE_TN_BONUS = 4

# hand-to-hand-and-grappling.md: "Once you're sharing a hex, both combatants
# get +4 to their to-hit rolls" — applies to a grapple attempt, a grappled
# figure's Strike Back, and a grappler's Squeeze (all HTH-range rolls).
HTH_TO_HIT_BONUS = 4

# Spencer's rulings of 2026-12-08 (tarmar-engine #116): a weapon kept in
# hand-to-hand, any but a dagger, swings at the figure's partner there at
# range zero, −4 to hit. The HTH +4 above is the Hand-to-Hand Combat
# table's, for bare hands or a dagger, and is not added to it.
RANGE_ZERO_TO_HIT = -4

Hex = tuple[int, int]

#: The eight points of the compass, counter-clockwise from east, 45 degrees
#: apart: the one table every word for a hex direction is read from, on the
#: Tarmar board and the classic one alike (tarmar-engine #92, #97). A hex
#: direction takes the point nearest the bearing it is drawn at, which on
#: either board is never halfway between two.
COMPASS_POINTS: tuple[str, ...] = (
    "east",
    "north-east",
    "north",
    "north-west",
    "west",
    "south-west",
    "south",
    "south-east",
)

#: Degrees between neighbouring hex directions.
_DEGREES_PER_DIRECTION = 60

#: Degrees between neighbouring points of :data:`COMPASS_POINTS`.
_DEGREES_PER_COMPASS_POINT = 45


def compass_point(direction: int, *, zero_bearing: int = 0) -> str:
    """The compass point a hex direction faces on the board as it is drawn.

    Args:
        direction: An axial direction index (0–5), as :func:`add` steps it.
        zero_bearing: The bearing direction 0 is drawn at, in degrees
            counter-clockwise from east. 0 on the Tarmar board; a board drawn
            otherwise says its own (``classic.arena.Arena.bearing``).

    Returns:
        One of :data:`COMPASS_POINTS`, e.g. ``"north-west"``.
    """
    drawn_at = direction * _DEGREES_PER_DIRECTION + zero_bearing
    return COMPASS_POINTS[
        round(drawn_at / _DEGREES_PER_COMPASS_POINT) % len(COMPASS_POINTS)
    ]


def _compass_point_exactly_at(drawn_at: int) -> str | None:
    """The compass point a bearing lies exactly on, or ``None`` between two."""
    if drawn_at % _DEGREES_PER_COMPASS_POINT:
        return None
    return COMPASS_POINTS[drawn_at // _DEGREES_PER_COMPASS_POINT % len(COMPASS_POINTS)]


#: The six neighbour directions, indexed as :func:`add` steps them, by the
#: compass point each faces on the Tarmar board as it is drawn: pointy-top,
#: north at the top, ``q`` running east and ``r`` running south-east, so
#: east, north-east, north-west, west, south-west, south-east. The words a
#: player reads for a one-hex step (tarmar-engine #92).
DIRECTION_NAMES: tuple[str, ...] = tuple(
    compass_point(direction) for direction in range(len(AXIAL_DIRECTIONS))
)


def hexes_text(distance: int) -> str:
    """``"1 hex"`` / ``"8 hexes"`` — a distance that reads as English.

    The AI's forecast and the engine's resolution log say the same thing
    about reach through it (``combat_math`` re-exports it there), and
    :class:`HexBearing` says how far a hex lies with it.
    """
    return f"{distance} hex" if distance == 1 else f"{distance} hexes"


@dataclass(frozen=True)
class HexBearing:
    """Where a hex lies from another, as a player reads it off the board:
    how far, and which way (tarmar-engine #97).

    A hex on one of the six lines out of the first lies all one way. Any
    other lies between two neighbouring lines, and is reached by going
    some hexes along one and the rest along the other: ``direction`` is the
    longer of those two legs (the first counter-clockwise of the pair when
    they are equal) and ``aside`` the shorter. Two equal legs that run
    exactly at a compass point together, as north does between the Tarmar
    board's north-east and north-west lines, put the hex at that point:
    ``compass`` names it, and the legs stay as they are, so the payload
    still says how to count the hex out.

    Attributes:
        distance: Hexes between the two, :func:`distance`'s count.
        direction: The compass point of the longer leg, or ``None`` for the
            same hex.
        direction_hexes: That leg's length.
        aside: The compass point of the shorter leg, or ``None`` when the
            hex lies on a line.
        aside_hexes: That leg's length; 0 on a line.
        compass: The compass point the hex lies exactly at when it is off
            the six lines with two equal legs that run at one, else
            ``None``.
    """

    distance: int
    direction: str | None
    direction_hexes: int
    aside: str | None
    aside_hexes: int
    compass: str | None = None

    @property
    def text(self) -> str:
        """The bearing in prose: ``"3 hexes north-east"``, or for a hex off
        the six lines ``"3 hexes (2 north-east, 1 east)"`` (``"2 hexes
        north"`` where the two legs are equal and run at a compass point),
        or ``"0 hexes"`` for the same hex."""
        if self.direction is None:
            return hexes_text(self.distance)
        if self.compass is not None:
            return f"{hexes_text(self.distance)} {self.compass}"
        if self.aside is None:
            return f"{hexes_text(self.distance)} {self.direction}"
        return f"{hexes_text(self.distance)} {self._legs_text}"

    def text_from(self, place: str) -> str:
        """The bearing with the ``place`` it is counted from: ``"3 hexes
        north-east of where they stand"``, or for a hex off the six lines
        ``"3 hexes from where they stand (2 north-east, 1 east)"``."""
        if self.aside is None or self.compass is not None:
            return f"{self.text} of {place}"
        return f"{hexes_text(self.distance)} from {place} {self._legs_text}"

    @property
    def _legs_text(self) -> str:
        """The two legs to a hex off the six lines, in brackets."""
        return (
            f"({self.direction_hexes} {self.direction}, "
            f"{self.aside_hexes} {self.aside})"
        )

    def payload(self) -> dict[str, object]:
        """The bearing as an event payload carries it, so a reader can word
        it from its own configuration: the compass points are
        :data:`COMPASS_POINTS`' words, used as keys."""
        return {
            "distance": self.distance,
            "direction": self.direction,
            "direction_hexes": self.direction_hexes,
            "aside": self.aside,
            "aside_hexes": self.aside_hexes,
            "compass": self.compass,
        }


def bearing(origin: Hex, target: Hex, *, zero_bearing: int = 0) -> HexBearing:
    """How far ``target`` lies from ``origin``, and which way: the one way a
    hex more than a step away is named (tarmar-engine #97).

    A hex on one of the six lines is named by its distance and compass
    point, ``"3 hexes north-east"``, as a one-hex step is
    (:func:`step_text`). A hex off them is named by the two legs that reach
    it along the neighbouring lines, longer first, so a player can count it
    out on the board: ``"3 hexes (2 north-east, 1 east)"``. Two equal legs
    that run exactly at a compass point are named by that point, ``"2 hexes
    north"`` on the Tarmar board, ``"2 hexes east"`` on the classic one. The
    words are never rounded to the nearer line, which would name a
    different hex.

    Args:
        origin: The hex counted from, in this module's axial ``(q, r)``.
        target: The hex named.
        zero_bearing: As :func:`compass_point` takes it; 0 on the Tarmar
            board.

    Returns:
        The :class:`HexBearing`.
    """
    span = distance(origin, target)
    if span == 0:
        return HexBearing(span, None, 0, None, 0)
    offset = (target[0] - origin[0], target[1] - origin[1])
    count = len(AXIAL_DIRECTIONS)
    for first in range(count):
        second = (first + 1) % count
        first_q, first_r = AXIAL_DIRECTIONS[first]
        second_q, second_r = AXIAL_DIRECTIONS[second]
        # A hex between two neighbouring lines is reached by ``along`` hexes
        # on the first and the rest of its distance on the second.
        for along in range(1, span + 1):
            rest = span - along
            if (
                along * first_q + rest * second_q,
                along * first_r + rest * second_r,
            ) != offset:
                continue
            first_word = compass_point(first, zero_bearing=zero_bearing)
            if rest == 0:
                return HexBearing(span, first_word, along, None, 0)
            second_word = compass_point(second, zero_bearing=zero_bearing)
            if along == rest:
                # Halfway between the two lines, which may be a compass point.
                return HexBearing(
                    span,
                    first_word,
                    along,
                    second_word,
                    rest,
                    _compass_point_exactly_at(
                        first * _DEGREES_PER_DIRECTION
                        + _DEGREES_PER_DIRECTION // 2
                        + zero_bearing
                    ),
                )
            if along > rest:
                return HexBearing(span, first_word, along, second_word, rest)
            return HexBearing(span, second_word, rest, first_word, along)
    raise AssertionError(f"no two neighbouring lines reach {offset}")


def _to_axial(position: Hex) -> AxialHex:
    return AxialHex(position[0], position[1])


def _from_axial(hex_position: AxialHex) -> Hex:
    return (hex_position.q, hex_position.r)


def add(position: Hex, direction: int) -> Hex:
    """The hex one step from ``position`` in ``direction`` (0–5)."""
    return _from_axial(axial_add(_to_axial(position), direction))


def neighbors(position: Hex) -> list[Hex]:
    """The six adjacent hexes, in direction order."""
    return [
        _from_axial(hex_position)
        for hex_position in axial_neighbors(_to_axial(position))
    ]


def distance(a: Hex, b: Hex) -> int:
    """Hex distance between two axial coordinates."""
    return axial_distance(_to_axial(a), _to_axial(b))


def is_adjacent(a: Hex, b: Hex) -> bool:
    """Are two hexes exactly one step apart?"""
    return axial_is_adjacent(_to_axial(a), _to_axial(b))


def direction_towards(origin: Hex, target: Hex) -> int:
    """The direction index (0–5) that best points from ``origin`` at ``target``.

    Chosen as the neighbour direction whose step most reduces the distance to
    the target (ties broken by lowest index, so the choice is deterministic).
    For ``origin == target`` the answer is direction 0.
    """
    return axial_direction_to(_to_axial(origin), _to_axial(target))


def direction_name(origin: Hex, target: Hex) -> str:
    """The compass point a player reads for the neighbouring hex ``target``.

    Only a neighbour lies exactly at one of the six points; a farther hex or
    the same hex has no single word, so either is refused rather than
    rounded.

    Args:
        origin: The hex the figure stands in.
        target: A hex next to it.

    Returns:
        One of :data:`DIRECTION_NAMES`, e.g. ``"north-west"``.

    Raises:
        ValueError: ``target`` is not next to ``origin``.
    """
    if distance(origin, target) != 1:
        raise ValueError(
            f"{target} lies {bearing(origin, target).text} from {origin}, not "
            "next to it"
        )
    return DIRECTION_NAMES[direction_towards(origin, target)]


def step_text(origin: Hex, step: Hex) -> str:
    """A one-hex step as a player reads it, e.g. ``"to the west"``: the one
    phrasing for every forecast and log line that names such a step
    (tarmar-engine #92).

    Args:
        origin: The hex the figure stands in.
        step: The neighbouring hex it steps to.

    Returns:
        ``"to the "`` and the :func:`direction_name` of the step.

    Raises:
        ValueError: ``step`` is not next to ``origin``.
    """
    return f"to the {direction_name(origin, step)}"


def ring(radius: int) -> list[Hex]:
    """The hexes exactly ``radius`` steps from the origin, walked in order.

    Used to seed starting positions around the arena rim. ``radius`` 0 is
    just the origin.
    """
    return [
        _from_axial(hex_position) for hex_position in axial_ring(AxialHex(0, 0), radius)
    ]


def arc_of(defender: Hex, facing: int, attacker: Hex) -> str:
    """Which arc of the defender the attacker occupies: front, side, or rear.

    movement.md: each figure faces one hex side, determining front, side and
    rear hexes. A one-hex figure's three front hexes are the facing direction
    and its two flanking directions; the single rear hex is directly behind;
    the remaining two are side hexes. For a non-adjacent attacker (missiles),
    the arc is read from the straight-line direction to the attacker.
    """
    towards_attacker = direction_towards(defender, attacker)
    offset = (towards_attacker - facing) % 6
    if offset in (0, 1, 5):
        return "front"
    if offset == 3:
        return "rear"
    return "side"


def arc_to_hit_bonus(arc: str, *, defender_prone: bool = False) -> int:
    """Attacker's to-hit bonus for the defender arc (dex-adjustments.md).

    Side +2, rear +4. movement.md: prone/crawling figures count every hex as
    rear, so a prone defender always yields the rear bonus.
    """
    if defender_prone:
        return REAR_HEX_BONUS
    if arc == "rear":
        return REAR_HEX_BONUS
    if arc == "side":
        return SIDE_HEX_BONUS
    return 0


def megahex_range(distance_hexes: int) -> int:
    """Distance expressed in megahexes for the missile-range table.

    A megahex spans :data:`HEXES_PER_MEGAHEX_STEP` hexes of centre-to-centre
    distance; the band is the number of megahex steps, rounded up.
    """
    return -(-distance_hexes // HEXES_PER_MEGAHEX_STEP)


def missile_range_penalty(distance_hexes: int) -> int:
    """Missile to-hit penalty from range (dex-adjustments.md).

    0–2 MH → 0, 3–4 → −1, 5–6 → −2, 7–8 → −3, then −1 per further 2 MH —
    a single formula: ``−max(0, (MH − 1) // 2)``.
    """
    bands = megahex_range(distance_hexes)
    return -max(0, (bands - 1) // 2)


def thrown_range_penalty(distance_hexes: int) -> int:
    """Thrown-weapon to-hit penalty: −1 per hex to target (dex-adjustments.md)."""
    return -distance_hexes


def in_arena(position: Hex, radius: int) -> bool:
    """Is the hex inside the open circular arena of the given radius?"""
    return distance((0, 0), position) <= radius


def as_hex(named: object) -> Hex:
    """A hex a caller names, as the tuple every comparison in the engine
    needs: the one place a hex that came as a list, as JSON brings it, is
    made one (tarmar-studio #365).

    Raises:
        ValueError: ``named`` is not a pair of whole numbers, in words that
            follow "cannot aim at [it]: ".
    """
    if (
        isinstance(named, (list, tuple))
        and len(named) == 2
        # A bool is an int to Python, and no coordinate.
        and all(type(coordinate) is int for coordinate in named)
    ):
        return (named[0], named[1])
    raise ValueError("a hex is named by two whole numbers")


def aimed_hex_text(
    origin: Hex, cell: Hex, *, preposition: str, before_the_move: bool = False
) -> str:
    """Where a hex something is aimed at lies, for a figure standing in
    ``origin`` (tarmar-engine #97: by its bearing, never by its coordinates).

    Args:
        origin: The hex the bearing is counted from.
        cell: The hex aimed at.
        preposition: What the sentence needs before ``origin`` itself.
        before_the_move: True for a line told before the figure moves to
            ``origin``, which then names it as where they will stand.

    Returns:
        "3 hexes north-east of where they stand", or "at their own hex";
        before the move, "3 hexes north-east of where they will stand", or
        "at the hex they will stand in".
    """
    if cell == origin:
        own = "the hex they will stand in" if before_the_move else "their own hex"
        return f"{preposition} {own}"
    return bearing(origin, cell).text_from(
        "where they will stand" if before_the_move else "where they stand"
    )


def arena_hexes(radius: int) -> tuple[Hex, ...]:
    """Every hex of the open circular arena of the given radius: the centre,
    then each :func:`ring` out to the rim."""
    return tuple(cell for span in range(radius + 1) for cell in ring(span))


def hexes_around(center: Hex, radius: int) -> tuple[Hex, ...]:
    """Every hex within ``radius`` steps of ``center``: itself, then each
    :func:`ring` out, whether or not a board holds them."""
    return tuple((center[0] + q, center[1] + r) for q, r in arena_hexes(radius))


def step_towards(
    origin: Hex,
    target: Hex,
    occupied: set[Hex],
    radius: int,
    size_hexes: int = 1,
    avoid: Collection[Hex] = frozenset(),
) -> Hex:
    """One straight-line step of a figure's anchor toward ``target``.

    Picks the in-arena neighbour that most reduces the distance to the target
    (ties broken by direction order) among those where the figure's whole
    footprint — oriented toward the target from the candidate anchor, the
    facing the mover will adopt — lands clear of ``occupied``. When the
    straight line is blocked and no neighbour is strictly closer, an
    equal-distance sidestep is taken instead (again first by direction order)
    so a single blocker does not freeze the mover. Returns ``origin``
    unchanged only when boxed in outright. ``occupied`` must not include the
    mover's own footprint.

    ``avoid`` holds the anchors the mover has already stood on this move,
    which it never steps back onto. Sidesteps alone can otherwise return a
    blocked figure to where it began: the step is a pure function of the
    board, so a figure back on a hex it left repeats the same steps for the
    rest of its gait (tarmar-engine #37). A strictly closer hex is never one
    already stood on, since the walk never moves away, so only sidesteps are
    affected.
    """
    origin_distance = distance(origin, target)
    sidestep = None
    best = origin
    best_distance = origin_distance
    for direction in range(6):
        candidate = add(origin, direction)
        if candidate in avoid:
            continue
        landing = footprint(candidate, direction_towards(candidate, target), size_hexes)
        if any(cell in occupied or not in_arena(cell, radius) for cell in landing):
            continue
        candidate_distance = distance(candidate, target)
        if candidate_distance < best_distance:
            best = candidate
            best_distance = candidate_distance
        elif candidate_distance == origin_distance and sidestep is None:
            sidestep = candidate
    if best != origin:
        return best
    if sidestep is not None and origin_distance > 1:
        return sidestep
    return origin


def figure_locked_by_grapple(grappled_by: int | None, grappling: int | None) -> bool:
    """Is a figure locked in place by a grapple (hand-to-hand-and-grappling.md)?

    The turn-sequence table's Phases 3-4 row: "Neither combatant moves —
    both are locked in place, side by side, until the grapple ends." True for
    either side of the hold — the captive (``grappled_by`` set) or the
    captor (``grappling`` set).
    """
    return grappled_by is not None or grappling is not None


def footprint_size_class(size_hexes: int) -> int:
    """The implemented footprint (1, 3 or 7 hexes) a figure size rounds to.

    See the module docstring: 1 stays 1; 2 rounds up to the 3-hex triangle
    (a 2-hex body cannot fit one hex); 4 rounds down to it; 5–6 round up to
    the 7-hex megahex.
    """
    if size_hexes <= 1:
        return 1
    if size_hexes <= 4:
        return 3
    return 7


def footprint(anchor: Hex, facing: int, size_hexes: int) -> tuple[Hex, ...]:
    """The hex cluster a figure occupies, head at ``anchor``, oriented by facing.

    1-hex: the anchor alone. 3-hex triangle: the anchor plus its neighbours
    in directions ``facing+2`` and ``facing+3`` — two mutually adjacent hexes
    behind the head (the grid offers no symmetric pair straight behind, so
    the trailing pair is taken rear-left of the axis, deterministically).
    7-hex megahex: the anchor plus all six neighbours.
    """
    size_class = footprint_size_class(size_hexes)
    if size_class == 1:
        return (anchor,)
    if size_class == 3:
        return (anchor, add(anchor, facing + 2), add(anchor, facing + 3))
    return (anchor, *neighbors(anchor))


def front_hexes(anchor: Hex, facing: int, size_hexes: int) -> frozenset[Hex]:
    """The hexes a figure attacks into and engages through (movement.md).

    A figure's front hexes are the hexes adjacent to its footprint, outside
    it, that lie in its front arc as read from the head hex. For a one-hex
    figure this is exactly the classic three front hexes; for multi-hex
    figures the same rule extends the arc around the footprint boundary.
    """
    body = set(footprint(anchor, facing, size_hexes))
    result = set()
    for cell in body:
        for neighbor in neighbors(cell):
            if neighbor in body:
                continue
            if arc_of(anchor, facing, neighbor) == "front":
                result.add(neighbor)
    return frozenset(result)


def figure_distance(a: tuple[Hex, ...], b: tuple[Hex, ...]) -> int:
    """Hex distance between two figures: the closest pair of footprint hexes."""
    return min(distance(hex_a, hex_b) for hex_a in a for hex_b in b)


def figures_adjacent(a: tuple[Hex, ...], b: tuple[Hex, ...]) -> bool:
    """Are two figures in reach of each other's edges (footprints one apart)?"""
    return figure_distance(a, b) == 1


def engagement_threshold(size_hexes: int) -> int:
    """How many engaging one-hex enemies it takes to stop this figure.

    movement.md's engagement table, by the figure's *actual* size band:
    one-hex figures are engaged by 1, 3–6 hex figures by 2+, 7-hex figures
    by 3+. A 2-hex figure uses the 3–6 row it rounds into (module docstring).
    """
    if size_hexes >= 7:
        return 3
    if size_hexes >= 2:
        return 2
    return 1


def figure_engaged(
    body: tuple[Hex, ...],
    size_hexes: int,
    enemies: list[tuple[frozenset[Hex], int]],
) -> bool:
    """Is the figure occupying ``body`` engaged (movement.md's table)?

    ``enemies`` is ``(front hexes, size_hexes)`` per living, armed enemy. An
    enemy engages when any of its front hexes holds part of this figure's
    footprint. One-hex engagers must number at least
    :func:`engagement_threshold`; a single engaging multi-hex enemy always
    suffices ("or 1 multi-hex", every row).
    """
    threshold = engagement_threshold(size_hexes)
    body_hexes = set(body)
    engaging_one_hex = 0
    for enemy_front, enemy_size in enemies:
        if not (enemy_front & body_hexes):
            continue
        if enemy_size > 1:
            return True
        engaging_one_hex += 1
    return engaging_one_hex >= threshold
