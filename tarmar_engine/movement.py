"""Where a figure may move: gait allowances and placed destinations.

movement.md's Speed table gives each gait its hexes, and action-options.md's
Move column says which gait (or which one-hex shift) each option allows. Most
of the engine's movement is derived from a target: MOVE and CHARGE close on
the chosen enemy, DODGE jogs toward the missile threat, all along
:func:`approach_route` at the option's gait (:func:`default_approach`, which
the AI also prices a charge's reach by, with :func:`charge_reaches`). A few
moves are placed instead, at a hex the figure picks (tarmar-engine #20, from
tarmar-studio #819 and #866):

* **Shift** — the engaged options whose Move column reads "Shift/still"
  (j, k, m, o, r; s DISBELIEVE is not implemented) may move one hex during
  movement: special-combat-situations.md, "Shift 1 hex or stand still during
  movement". The figure stays engaged with every enemy it was engaged with:
  leaving an engagement is DISENGAGE's (n), with its strike from a slower
  enemy (coordinator's ruling under the standing rule; Spencer may
  overrule). An option that needs its target beside it
  (:func:`_needs_beside`) also keeps it there, though the target may not
  engage it. A figure in hand-to-hand or in a
  grapple has no such move.
* **Step** — DISENGAGE (n), "Move 1 hex any direction instead of attack",
  and the hand-to-hand DISENGAGE (v), "stand, move to adjacent", take their
  hex in the Actions phase. A held figure's Struggle Free is v too.
* **Gait** — MOVE (a, at the Run; "sprint" at the Sprint), DODGE (c) and
  DROP (d) at "Jog or less", and the yielded MOVE and DODGE, may end at any
  hex the gait reaches along a clear path. A CHARGE, either ending
  (``actions.CHARGE_OPTIONS``), goes at its target and takes no hex.

``Candidate.destination`` carries the hex; ``None`` keeps the derived move.
The engine checks a destination with :func:`refusal` when the option is
chosen and again when the move is made, and moves the figure only to a hex
this module allows. :func:`legal_destinations` is the same rule as a set, for
a game that lets a person pick the hex.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from . import actions, combat_math, hexes
from .state import BattleState, CombatantState

Hex = tuple[int, int]

# Gait by movement option: the gait each phase-3/4 mover moves at toward its
# target (movement.md's Speed table; action-options.md's Move column). DODGE
# is "Jog or less" and moves toward the missile threat it dodges (#819). A
# CHARGE ATTACK jogs at its target whichever way it ends (tarmar-engine #116).
MOVEMENT_GAITS: dict[str, str] = {
    "a": "run",
    "sprint": "sprint",
    "b": "jog",
    "c": "jog",
    actions.CHARGE_HTH_OPTION: "jog",
}

#: movement.md's Speed table: the Fatigue a combat turn at each gait costs.
RUN_FATIGUE_COST = 1
SPRINT_FATIGUE_COST = 6


@dataclass(frozen=True)
class GaitFatigue:
    """What a combat turn at a gait that costs Fatigue charges.

    Attributes:
        cost: The Fatigue the turn costs.
        reason: How the narration names the gait ("spends 1 fatigue
            running").
    """

    cost: int
    reason: str


#: The gaits that cost Fatigue in combat, each with its cost and its
#: narration; a gait not named (walk, jog) is free. The engine charges it.
GAIT_FATIGUE: dict[str, GaitFatigue] = {
    "run": GaitFatigue(RUN_FATIGUE_COST, "running"),
    "sprint": GaitFatigue(SPRINT_FATIGUE_COST, "sprinting"),
}
#: The Fatigue a turn moving at each gait costs, by gait, read off
#: :data:`GAIT_FATIGUE`; the policy's SPRINT rationale and the drift test
#: name it (tarmar-engine #58).
GAIT_FATIGUE_COSTS: dict[str, int] = {
    gait: charge.cost for gait, charge in GAIT_FATIGUE.items()
}

#: The options that move at "Walk (slow)" (movement.md: "Cast Spell,
#: Missile"): the engine steps their figure back from the nearest enemy in
#: Final Movement, after every other figure's move.
WALK_SLOW_OPTIONS: frozenset[str] = frozenset({"f", "h"})

#: Options whose move may end at a placed hex, and the gait that bounds it:
#: the target-derived movers less the CHARGE (either ending), plus DROP ("Jog
#: or less").
PLACED_GAITS: dict[str, str] = {
    **{
        key: gait
        for key, gait in MOVEMENT_GAITS.items()
        if key not in actions.CHARGE_OPTIONS
    },
    "d": "jog",
}

#: The engaged options whose Move column is "Shift/still" and that the engine
#: implements (action-options.md, Engaged Figures). n is a step, below.
SHIFT_OPTIONS: frozenset[str] = frozenset(
    {"j", "k", "m", "o", "r", "w", actions.STEP_INSIDE_OPTION}
)

#: The options whose Shift must end beside the enemy they are aimed at, ATTACK,
#: ATTEMPT HTH and STEP INSIDE (tarmar-engine #132, tarmar-studio #369).
#: Keeping its engagements does not see to that for an enemy that engages
#: nobody there, one facing away or down. Of the other options that Shift,
#: DEFEND, CHANGE WEAPON and SHEATHE WEAPON are aimed at no one, and CAST
#: SPELL reaches any enemy, but a friend only beside it (:func:`_needs_beside`).
BESIDE_TARGET_OPTIONS: frozenset[str] = frozenset(
    {"j", "o", actions.STEP_INSIDE_OPTION}
)

#: Options that move one hex in the Actions phase.
STEP_OPTIONS: frozenset[str] = frozenset(
    {actions.DISENGAGE_OPTION, actions.HTH_DISENGAGE_OPTION}
)


def gait_allowance(combatant: CombatantState, gait: str) -> int:
    """Hexes the figure may cover at ``gait`` (0 = a gait it may not use).

    movement.md: CHARGE ATTACK, DODGE and DROP move at "Jog or less", so a
    figure barred from jogging (a Heavy load) moves at its walk. The engine
    moves at this allowance and the policy prices a charge's reach by it
    (tarmar-engine #17), so the two read one rule.
    """
    if gait == "sprint":
        return combatant.move_sprint
    if gait == "run":
        return combatant.move_run
    if gait == "jog":
        return combatant.move_jog if combatant.move_jog > 0 else combatant.move_walk
    return combatant.move_walk


def footprint_clear(
    state: BattleState, combatant: CombatantState, anchor: Hex, facing: int
) -> bool:
    """Would the combatant's footprint fit at ``anchor`` facing ``facing``?"""
    occupied = state.occupied_hexes() - set(combatant.footprint)
    return all(
        cell not in occupied and hexes.in_arena(cell, state.arena_radius)
        for cell in hexes.footprint(anchor, facing, combatant.size_hexes)
    )


def turn_towards(
    state: BattleState, combatant: CombatantState, target_hex: Hex
) -> bool:
    """Turn the figure to face ``target_hex``, and say whether it turned.

    A multi-hex footprint rotates with its facing; when the rotated body would
    overlap another figure or leave the arena, the figure keeps its old facing
    (the rules publish no partial-rotation case).
    """
    new_facing = hexes.direction_towards(combatant.position, target_hex)
    if new_facing == combatant.facing:
        return False
    if combatant.size_hexes > 1 and not footprint_clear(
        state, combatant, combatant.position, new_facing
    ):
        return False
    combatant.facing = new_facing
    return True


def step_away_hex(
    state: BattleState, combatant: CombatantState, threat: CombatantState
) -> Hex | None:
    """The nearest clear hex stepping ``combatant`` away from ``threat``.

    Straight back first, then either flank. This is the engine's own choice
    for a DISENGAGE or a Struggle Free that names no hex, and the hex the AI
    names for one.
    """
    away = hexes.direction_towards(threat.position, combatant.position)
    for direction in (away, (away + 1) % 6, (away - 1) % 6):
        destination = hexes.add(combatant.position, direction)
        if footprint_clear(state, combatant, destination, combatant.facing):
            return destination
    return None


def _partners_beside(
    state: BattleState, combatant: CombatantState
) -> list[CombatantState]:
    """The active figures beside ``combatant`` that its ``hth_with`` names,
    in that order: whom it is in hand-to-hand with as the board stands."""
    partners = [state.by_id(partner_id) for partner_id in combatant.hth_with]
    return [
        partner
        for partner in partners
        if partner.active and combat_math.figures_adjacent(combatant, partner)
    ]


def left_behind(
    state: BattleState, actor: CombatantState, letter: str
) -> list[CombatantState]:
    """The figures a step away (``n`` or ``v``) leaves, the one it steps from first.

    * DISENGAGE (``n``): every active enemy beside the figure, in the state's
      order. The engine records them as ``disengaged_from``, so a slower one
      may strike as the figure goes (#777).
    * Struggle Free (``v`` for a held figure): its captor.
    * HTH DISENGAGE (``v`` otherwise): every active partner beside the figure
      that it is in hand-to-hand with, in ``hth_with`` order; a success
      leaves hand-to-hand with each of them.

    The held branch checks neither that the captor is active nor that it is
    beside the figure: a hold locks both sides in place, so neither
    can move apart, and death or unconsciousness releases it
    (``TurnRunner._release_grapples_involving``), so a live hold's captor is
    always active and beside its captive.

    Args:
        state: The board as it stands.
        actor: The figure stepping away.
        letter: The step option, ``n`` or ``v`` (:data:`STEP_OPTIONS`).

    Returns:
        The figures, possibly none.

    Raises:
        ValueError: ``letter`` is not a step option.
    """
    if letter not in STEP_OPTIONS:
        raise ValueError(
            f"{letter!r} is not a step-away option ({sorted(STEP_OPTIONS)})"
        )
    if letter == actions.DISENGAGE_OPTION:
        return [
            enemy
            for enemy in state.enemies_of(actor)
            if combat_math.figures_adjacent(actor, enemy)
        ]
    if actor.grappled_by is not None:
        return [state.by_id(actor.grappled_by)]
    return _partners_beside(state, actor)


def step_away_from(
    state: BattleState, actor: CombatantState, letter: str
) -> CombatantState | None:
    """Whom a step away (``n`` or ``v``) steps from when no hex is picked.

    The first of :func:`left_behind`: the engine steps straight back from
    this figure, then to either flank (:func:`step_away_hex`), and the AI's
    forecast names the same hex (tarmar-engine #62).

    Args:
        state: The board as it stands.
        actor: The figure stepping away.
        letter: The step option, ``n`` or ``v`` (:data:`STEP_OPTIONS`).

    Returns:
        The figure, or ``None`` when there is nobody to step away from.

    Raises:
        ValueError: ``letter`` is not a step option.
    """
    figures = left_behind(state, actor, letter)
    return figures[0] if figures else None


def step_away(state: BattleState, actor: CombatantState, letter: str) -> Hex | None:
    """The hex a step away (``n`` or ``v``) takes when no hex is picked.

    Straight back from :func:`step_away_from`'s figure, then either flank
    (:func:`step_away_hex`), as the engine steps when the figure acts. The
    AI takes n DISENGAGE only when this is a hex (tarmar-engine #85), and
    each step's forecast prints it (#62).

    Args:
        state: The board as it stands.
        actor: The figure stepping away.
        letter: The step option, ``n`` or ``v`` (:data:`STEP_OPTIONS`).

    Returns:
        The hex, or ``None`` when there is nobody to step away from or no
        clear hex back or to either flank.

    Raises:
        ValueError: ``letter`` is not a step option.
    """
    threat = step_away_from(state, actor, letter)
    return None if threat is None else step_away_hex(state, actor, threat)


def in_hand_to_hand(state: BattleState, combatant: CombatantState) -> bool:
    """Is the figure in hand-to-hand with an active enemy beside it?

    ``CombatantState.hth_with`` is pruned at the start of each turn; this
    reads it against the board as it stands, so a partner felled or moved
    since does not hold the figure in. A beast has no hands and keeps its
    own menu (hand-to-hand-and-grappling.md's table is "Bare hands or
    dagger").
    """
    if combatant.is_beast:
        return False
    return bool(_partners_beside(state, combatant))


def why_no_free_strike(
    state: BattleState,
    enemy: CombatantState,
    stepper: CombatantState,
    anchor: Hex | None = None,
) -> str | None:
    """Why ``enemy`` gets no free attack at ``stepper`` as it steps inside
    its longer weapon, in words that follow the enemy's name, or ``None``
    when it gets one.

    special-combat-situations.md, "Stepping Inside": "There is no free
    attack, and you are simply inside, if the enemy is down, unconscious,
    held in a grapple or already in hand-to-hand with someone else, if you
    aren't in one of the hexes in front of it, or if it has already made one
    this turn" (Spencer's direction of 2026-12-15, tarmar-studio #369). Read
    off the board as it stands, for a pair not yet in hand-to-hand; with an
    ``anchor``, as it would stand with the stepper shifted there first.
    """
    body = stepper.footprint if anchor is None else _shifted_body(stepper, anchor)
    if not enemy.active:
        return "is out of the fight"
    if enemy.prone:
        return "is down"
    if combat_math.is_held(enemy):
        return "is held"
    if in_hand_to_hand(state, enemy):
        return "is in hand-to-hand already"
    if enemy.front_hexes.isdisjoint(body):
        return f"does not have {stepper.name} in front"
    if enemy.free_strike_made_this_turn:
        return "has made their free attack this turn"
    return None


def _paths(
    state: BattleState, combatant: CombatantState, allowance: int
) -> dict[Hex, list[Hex]]:
    """Every hex the figure can reach within ``allowance`` steps, with a path.

    Breadth first over clear footprints, facing the way each step goes, as
    the engine moves a figure. A figure stops the moment it is engaged
    (movement.md), so a hex where it would be engaged ends a path: it can be
    reached but not passed through, and a figure engaged where it stands
    reaches nothing.
    """
    engagers = combat_math.engaging_fronts(state, combatant)
    occupied = state.occupied_hexes() - set(combatant.footprint)

    def fits(anchor: Hex, facing: int) -> tuple[Hex, ...] | None:
        body = hexes.footprint(anchor, facing, combatant.size_hexes)
        if any(
            cell in occupied or not hexes.in_arena(cell, state.arena_radius)
            for cell in body
        ):
            return None
        return body

    start = combatant.position
    if hexes.figure_engaged(combatant.footprint, combatant.size_hexes, engagers):
        return {}
    paths: dict[Hex, list[Hex]] = {start: []}
    frontier: deque[Hex] = deque([start])
    while frontier:
        here = frontier.popleft()
        if len(paths[here]) >= allowance:
            continue
        for direction in range(6):
            there = hexes.add(here, direction)
            if there in paths:
                continue
            body = fits(there, direction)
            if body is None:
                continue
            paths[there] = [*paths[here], there]
            if not hexes.figure_engaged(body, combatant.size_hexes, engagers):
                frontier.append(there)
    del paths[start]
    return paths


@dataclass(frozen=True)
class Approach:
    """Where a figure closing on a target goes this move.

    ``route`` is each anchor it steps onto with the facing it takes there,
    in order; ``distance`` is the figure distance to the target at the end,
    once the mover has turned to face it.
    """

    route: tuple[tuple[Hex, int], ...]
    distance: int


def _line_towards(
    state: BattleState,
    combatant: CombatantState,
    target: CombatantState,
    allowance: int,
) -> tuple[Approach, bool]:
    """The straight-line walk (:func:`hexes.step_towards`), cut at its closest.

    One step at a time, facing the target, stopping when adjacent, when
    engaged (movement.md) or when boxed in, and never stepping back onto a
    hex stood on this move. Sidesteps that end the walk no nearer than it
    already got are dropped: a figure that cannot gain ground stands rather
    than shuffling a hex aside and back again on the next turn (#37).

    Returns the walk and whether the board blocked it: a sidestep taken, or
    no step to take. A walk that engagement stopped is not blocked, since
    movement.md stops an engaged figure where it is.
    """
    occupied = state.occupied_hexes() - set(combatant.footprint)
    engagers = combat_math.engaging_fronts(state, combatant)
    anchor = combatant.position
    body = combatant.footprint
    stood_on = {anchor}
    route: list[tuple[Hex, int]] = []
    distances: list[int] = []
    blocked = False
    for _step in range(allowance):
        if hexes.figure_engaged(body, combatant.size_hexes, engagers):
            return _closest_of(combatant, target, route, distances), False
        if hexes.figures_adjacent(body, target.footprint):
            break
        stepped = hexes.step_towards(
            anchor,
            target.position,
            occupied,
            state.arena_radius,
            combatant.size_hexes,
            avoid=stood_on,
        )
        if hexes.distance(stepped, target.position) >= hexes.distance(
            anchor, target.position
        ):
            blocked = True
        if stepped == anchor:
            break
        anchor = stepped
        facing = hexes.direction_towards(anchor, target.position)
        body = hexes.footprint(anchor, facing, combatant.size_hexes)
        stood_on.add(anchor)
        route.append((anchor, facing))
        distances.append(hexes.figure_distance(body, target.footprint))
    return _closest_of(combatant, target, route, distances), blocked


def _closest_of(
    combatant: CombatantState,
    target: CombatantState,
    route: list[tuple[Hex, int]],
    distances: list[int],
) -> Approach:
    """A walk cut at the first step of its closest approach, or no walk at
    all when no step got nearer than the start."""
    start_distance = combat_math.figure_distance(combatant, target)
    closest = min(distances, default=start_distance)
    if closest >= start_distance:
        return Approach(route=(), distance=start_distance)
    return Approach(
        route=tuple(route[: distances.index(closest) + 1]), distance=closest
    )


def _arrival_distance(
    state: BattleState,
    combatant: CombatantState,
    target: CombatantState,
    anchor: Hex,
    facing: int,
) -> int:
    """Figure distance to ``target`` from ``anchor`` once turned to face it.

    The engine turns a mover to its target after the move, unless a
    multi-hex body has no room to swing (``TurnRunner.face_towards``).
    """
    turned = hexes.direction_towards(anchor, target.position)
    if footprint_clear(state, combatant, anchor, turned):
        facing = turned
    body = hexes.footprint(anchor, facing, combatant.size_hexes)
    return hexes.figure_distance(body, target.footprint)


def approach_route(
    state: BattleState,
    combatant: CombatantState,
    target: CombatantState,
    allowance: int,
) -> Approach:
    """How a MOVE, CHARGE or DODGE closes on ``target`` within ``allowance``.

    The straight line toward the target first (:func:`_line_towards`), as the
    engine has always walked it. When that is blocked short of the target, a
    clear path round (:func:`_paths`, the search a placed move walks) is
    taken instead if it ends strictly nearer, the shortest such path first.
    A figure no path brings nearer stays where it is (tarmar-engine #37). An
    unblocked line is never searched past, so a move in the open walks the
    straight line it always has; and a line that stops because the figure is
    engaged stays stopped: movement.md stops a figure the moment it is
    engaged, and the search is for a way round what blocks the line, not
    round an enemy that holds the figure.

    The engine walks this route and the AI prices a charge's reach by it, so
    the two read one rule.
    """
    line, blocked = _line_towards(state, combatant, target, allowance)
    if not blocked or line.distance <= 1:
        return line
    best = line
    # _paths is breadth first, so the first path to a distance is a shortest.
    for anchor, path in _paths(state, combatant, allowance).items():
        before = path[-2] if len(path) > 1 else combatant.position
        arrival = _arrival_distance(
            state, combatant, target, anchor, hexes.direction_towards(before, anchor)
        )
        if arrival < best.distance:
            route = tuple(
                (cell, hexes.direction_towards(previous, cell))
                for previous, cell in zip([combatant.position, *path], path)
            )
            best = Approach(route=route, distance=arrival)
    return best


#: The figure distance a CHARGE ATTACK's approach must end within to strike:
#: beside its target. Footprints never overlap out of a grapple, so such an
#: approach ends adjacent, and ``TurnRunner.melee_attack`` (and
#: ``TurnRunner.charge_into_hand_to_hand`` for the HTH ending) strikes an
#: adjacent target (``combat_math.figures_adjacent``) and logs "charge fell
#: short" of any other; a test holds the two equal.
CHARGE_REACH = 1


def option_gait(option_key: str) -> str:
    """The gait a target-derived move for this option goes at
    (:data:`MOVEMENT_GAITS`): MOVE runs, SPRINT sprints, CHARGE ATTACK and
    DODGE jog, and a yielded variant at its own option's gait.

    Raises:
        ValueError: for an option that makes no target-derived move.
    """
    gait = MOVEMENT_GAITS.get(actions.base_option(option_key))
    if gait is None:
        raise ValueError(f"option {option_key!r} makes no move toward a target")
    return gait


def option_allowance(combatant: CombatantState, option_key: str) -> int:
    """Hexes this option's target-derived move may cover: the
    :func:`gait_allowance` of its :func:`option_gait`.

    Raises:
        ValueError: for an option that makes no target-derived move.
    """
    return gait_allowance(combatant, option_gait(option_key))


def default_approach(
    state: BattleState,
    combatant: CombatantState,
    option_key: str,
    target: CombatantState,
) -> Approach:
    """Where this option's default move toward ``target`` ends: the
    :func:`approach_route` at the option's :func:`option_allowance`.

    The one derivation, option key to gait to allowance to route, that
    ``TurnRunner.move_towards_target`` walks and the policy prices MOVE,
    CHARGE ATTACK and DODGE by, public so a caller asks it rather than
    restating it (tarmar-engine #50). An empty ``route`` is a move that
    stands; :func:`charge_reaches` says whether a charge's approach strikes.

    Args:
        state: The battle.
        combatant: The mover.
        option_key: A target-derived moving option's key (MOVE, SPRINT,
            CHARGE ATTACK, DODGE, or a yielded one).
        target: The figure it closes on.

    Raises:
        ValueError: for an option that makes no target-derived move.
    """
    return approach_route(
        state, combatant, target, option_allowance(combatant, option_key)
    )


def charge_reaches(approach: Approach) -> bool:
    """Does a CHARGE ATTACK whose jog is ``approach`` (:func:`default_approach`
    for the charge, either ending) end within :data:`CHARGE_REACH` of its
    target, and so strike?"""
    return approach.distance <= CHARGE_REACH


def path_to(
    state: BattleState, combatant: CombatantState, key: str, destination: Hex
) -> list[Hex] | None:
    """The hexes a gait option's figure walks to ``destination``, or ``None``."""
    gait = PLACED_GAITS.get(actions.base_option(key))
    if gait is None:
        return None
    return _paths(state, combatant, gait_allowance(combatant, gait)).get(destination)


def _adjacent_clear(state: BattleState, combatant: CombatantState) -> list[Hex]:
    return [
        cell
        for cell in hexes.neighbors(combatant.position)
        if footprint_clear(state, combatant, cell, combatant.facing)
    ]


def _shifted_body(combatant: CombatantState, anchor: Hex) -> tuple[Hex, ...]:
    """The hexes the figure fills once shifted to ``anchor``: a Shift turns it
    no way."""
    return hexes.footprint(anchor, combatant.facing, combatant.size_hexes)


def _engagers(
    state: BattleState, combatant: CombatantState, body: tuple[Hex, ...]
) -> set[int]:
    """The enemies whose front hexes would hold part of ``body``."""
    cells = set(body)
    return {
        enemy.combatant_id
        for enemy in state.enemies_of(combatant)
        if combat_math.engages(enemy) and enemy.front_hexes & cells
    }


def keeps_engagement(
    state: BattleState, combatant: CombatantState, anchor: Hex
) -> bool:
    """Would a Shift to ``anchor`` leave the figure engaged with every enemy
    it is engaged with now? A Shift that leaves one is a DISENGAGE (n)."""
    return _engagers(state, combatant, combatant.footprint) <= _engagers(
        state, combatant, _shifted_body(combatant, anchor)
    )


def _needs_beside(
    state: BattleState, combatant: CombatantState, key: str, target: CombatantState
) -> bool:
    """Must the figure be beside ``target`` to do ``key`` to it? An option of
    :data:`BESIDE_TARGET_OPTIONS` must, and so must a cast put on a friend
    (``spells.Spell.friend_beside``, the only casts that name one)."""
    base = actions.base_option(key)
    return base in BESIDE_TARGET_OPTIONS or (
        base in actions.CAST_OPTIONS and target in state.teammates_of(combatant)
    )


def _target_left(
    state: BattleState,
    combatant: CombatantState,
    key: str,
    anchor: Hex,
    target_id: int | None,
) -> CombatantState | None:
    """The target a Shift to ``anchor`` would leave the figure not beside,
    where ``key`` needs it there (:func:`_needs_beside`); ``None`` where it
    would be beside it, or no target is named."""
    if target_id is None:
        return None
    target = state.by_id(target_id)
    if not _needs_beside(state, combatant, key, target) or hexes.figures_adjacent(
        _shifted_body(combatant, anchor), target.footprint
    ):
        return None
    return target


def placement(state: BattleState, combatant: CombatantState, key: str) -> str:
    """Which kind of placed move ``key`` allows this figure, or "".

    "shift", "step" or "gait" (module docstring). A grappled or grappling
    figure, or one in hand-to-hand, has only the DISENGAGE step (v): the
    hand-to-hand table has no Move column, and a hold locks both figures in
    place.
    """
    base = actions.base_option(key)
    held = hexes.figure_locked_by_grapple(combatant.grappled_by, combatant.grappling)
    if held or in_hand_to_hand(state, combatant):
        return "step" if base == actions.HTH_DISENGAGE_OPTION else ""
    if base in STEP_OPTIONS:
        return "step"
    if base in SHIFT_OPTIONS and not actions.is_yielded(key):
        return "shift"
    if base in PLACED_GAITS:
        return "gait"
    return ""


def legal_destinations(
    state: BattleState,
    combatant: CombatantState,
    key: str,
    target_id: int | None = None,
) -> frozenset[Hex]:
    """Every hex ``key`` may place this figure at, as the board stands.

    Aimed at ``target_id``, an option whose Shift must end beside its target
    has only the hexes that do, which may be none: ATTACK, ATTEMPT HTH and
    STEP INSIDE, and CAST SPELL on a friend. Every other option has the same
    hexes whoever it is aimed at.
    """
    kind = placement(state, combatant, key)
    if kind == "shift":
        return frozenset(
            cell
            for cell in _adjacent_clear(state, combatant)
            if keeps_engagement(state, combatant, cell)
            and _target_left(state, combatant, key, cell, target_id) is None
        )
    if kind == "step":
        return frozenset(_adjacent_clear(state, combatant))
    if kind == "gait":
        gait = PLACED_GAITS[actions.base_option(key)]
        return frozenset(_paths(state, combatant, gait_allowance(combatant, gait)))
    return frozenset()


#: Why a hex is not one an option may place the figure at, as a
#: :class:`MoveRefusal` carries it, so a game can word each reason from its
#: own configuration (tarmar-engine #97).
NO_PLACED_MOVE = "no_placed_move"
NOT_NEXT_TO = "not_next_to"
NOT_CLEAR = "not_clear"
LEAVES_ENGAGEMENT = "leaves_engagement"
LEAVES_TARGET = "leaves_target"
OUT_OF_REACH = "out_of_reach"

#: Every :class:`MoveRefusal` code.
MOVE_REFUSAL_CODES: tuple[str, ...] = (
    NO_PLACED_MOVE,
    NOT_NEXT_TO,
    NOT_CLEAR,
    LEAVES_ENGAGEMENT,
    LEAVES_TARGET,
    OUT_OF_REACH,
)


@dataclass(frozen=True)
class MoveRefusal:
    """Why a hex is not one an option may place the figure at
    (tarmar-engine #97).

    Attributes:
        code: One of :data:`MOVE_REFUSAL_CODES`.
        key: The option's key as chosen, a yielded copy's included.
        placement: :func:`placement`'s kind for it: ``"shift"``, ``"step"``,
            ``"gait"``, or ``""`` for an option that takes no placed move.
        text: The engine's own words for the reason, which follow the line
            naming the hex by its bearing, so they say "that hex".
        gait: For :data:`OUT_OF_REACH`, the gait that bounds the move.
        allowance: For :data:`OUT_OF_REACH`, the hexes that gait allows.
        instead_key: For :data:`LEAVES_ENGAGEMENT`, the option that may
            leave an engagement, DISENGAGE (:data:`.actions.DISENGAGE_OPTION`),
            the one option that may and a Shift may not.
    """

    code: str
    key: str
    placement: str
    text: str
    gait: str | None = None
    allowance: int | None = None
    instead_key: str | None = None

    def payload(self) -> dict[str, object]:
        """The reason as an event payload carries it: the code and the facts
        its words use, without the engine's words."""
        return {
            "code": self.code,
            "key": self.key,
            "placement": self.placement,
            "gait": self.gait,
            "allowance": self.allowance,
            "instead_key": self.instead_key,
        }


def move_refusal(
    state: BattleState,
    combatant: CombatantState,
    key: str,
    destination: Hex,
    target_id: int | None = None,
) -> MoveRefusal | None:
    """Why ``destination`` is not a hex ``key``, aimed at ``target_id``, may
    place the figure at, or None (:func:`legal_destinations`).

    The engine's line names the hex by its bearing
    (``engine.TurnRunner._placed_destination``), and the refusal's ``text``
    follows it, so it says "that hex" and never names it by its coordinates
    (tarmar-engine #97).
    """
    kind = placement(state, combatant, key)
    if not kind:
        return MoveRefusal(
            NO_PLACED_MOVE,
            key,
            kind,
            f"{actions.option_name(key)} takes no placed move",
        )
    if kind in ("shift", "step"):
        if not hexes.is_adjacent(combatant.position, destination):
            return MoveRefusal(
                NOT_NEXT_TO, key, kind, f"that hex is not next to {combatant.name}"
            )
        if not footprint_clear(state, combatant, destination, combatant.facing):
            return MoveRefusal(NOT_CLEAR, key, kind, "that hex is not clear")
        if kind == "shift" and not keeps_engagement(state, combatant, destination):
            return MoveRefusal(
                LEAVES_ENGAGEMENT,
                key,
                kind,
                f"a Shift there would take {combatant.name} out of an engagement, "
                f"which only {actions.option_name(actions.DISENGAGE_OPTION)} "
                f"({actions.DISENGAGE_OPTION}) does",
                instead_key=actions.DISENGAGE_OPTION,
            )
        left = _target_left(state, combatant, key, destination, target_id)
        if left is not None:
            return MoveRefusal(
                LEAVES_TARGET, key, kind, f"that hex is not beside {left.name}"
            )
        return None
    gait = PLACED_GAITS[actions.base_option(key)]
    allowance = gait_allowance(combatant, gait)
    if destination not in _paths(state, combatant, allowance):
        return MoveRefusal(
            OUT_OF_REACH,
            key,
            kind,
            f"that hex is not within {combatant.name}'s {allowance}-hex {gait} "
            "along a clear path",
            gait=gait,
            allowance=allowance,
        )
    return None


def refusal(
    state: BattleState,
    combatant: CombatantState,
    key: str,
    destination: Hex,
    target_id: int | None = None,
) -> str | None:
    """:func:`move_refusal`'s words alone, or None for a hex ``key`` may
    take."""
    refused = move_refusal(state, combatant, key, destination, target_id)
    return None if refused is None else refused.text
