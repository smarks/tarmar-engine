"""The step back an archer or a caster takes in Final Movement.

movement.md moves "Cast Spell, Missile" at "Walk (slow) | Up to 2 hex", after
every figure that did not yield has moved. The player does not choose the
step: the figure opens the range to its nearest enemy. The engine takes it
through :func:`take`, and the AI prices a charge at a figure about to take it
through the same function (tarmar-engine #140), so the forecast and the step
cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import actions, burst, combat_math, hexes, movement
from .spells import SPELLS
from .state import BattleState, CombatantState

#: Distance archers/casters try to keep open with their phase-4 adjustment.
PREFERRED_STANDOFF = 3
WALK_SLOW_MAX = 2


@dataclass(frozen=True)
class StepBack:
    """A step back, taken.

    Attributes:
        nearest: The enemy stepped back from.
        start: The hex the figure stood in.
        steps: How many hexes it went; 0 for a figure that only turned to
            face its enemy, or did not even that.
    """

    nearest: CombatantState
    start: hexes.Hex
    steps: int


def aimed_hex(combatant: CombatantState) -> hexes.Hex | None:
    """The hex the combatant's option is aimed at, or ``None`` for none: the
    one place the engine reads ``chosen_target_hex``, which a caller may have
    set to a list (:func:`.hexes.as_hex`). ``None`` too for what is no hex at
    all, which the engine refuses in words when the combatant acts."""
    if combatant.chosen_target_hex is None:
        return None
    try:
        return hexes.as_hex(combatant.chosen_target_hex)
    except ValueError:
        return None


def living_target(
    state: BattleState, combatant: CombatantState, target_id: int | None
) -> CombatantState | None:
    """The figure named if still a valid mark, else the nearest active enemy.

    Args:
        state: The board.
        combatant: Who acts.
        target_id: The figure the action names: the combatant's chosen
            target, or the one a casting carries.
    """
    if target_id is not None:
        target = state.by_id(target_id)
        if target.active:
            return target
    return nearest_enemy(state, combatant)


def nearest_enemy(
    state: BattleState, combatant: CombatantState
) -> CombatantState | None:
    """The active enemy whose hex is nearest, the lowest id of equals."""
    return min(
        state.enemies_of(combatant),
        key=lambda enemy: (
            hexes.distance(combatant.position, enemy.position),
            enemy.combatant_id,
        ),
        default=None,
    )


def recipient_named(
    state: BattleState, combatant: CombatantState
) -> CombatantState | None:
    """The figure the combatant's chosen cast names to have its spell put on,
    for a catalog spell that may go on the caster or a friend beside them
    (:attr:`.spells.Spell.friend_beside`); ``None`` for another option or
    spell, and for a cast that names no one, which is the caster's own."""
    if (
        actions.base_option(combatant.chosen_letter) not in actions.CAST_OPTIONS
        or combatant.chosen_target is None
    ):
        return None
    # A key no spell has is cast_spell's error to raise, not this one's.
    spell = SPELLS.get(combatant.chosen_spell)
    if spell is None or not spell.friend_beside:
        return None
    return state.by_id(combatant.chosen_target)


def hexes_aimed_at(
    state: BattleState, combatant: CombatantState
) -> frozenset[hexes.Hex]:
    """The hexes the combatant's chosen cast strikes if it lands where it is
    aimed, as the board stands: the hex it names, and the whole burst of a
    spell that has one, around that hex or the figure it names. None for
    another option, or a spell for one figure that names a figure."""
    if actions.base_option(combatant.chosen_letter) not in actions.CAST_OPTIONS:
        return frozenset()
    center = aimed_hex(combatant)
    # A key no spell has is cast_spell's error to raise, not a step's.
    spell = SPELLS.get(combatant.chosen_spell)
    if spell is None or spell.burst is None:
        return frozenset() if center is None else frozenset({center})
    if center is None:
        target = living_target(state, combatant, combatant.chosen_target)
        if target is None:
            return frozenset()
        center = burst.center_on(combatant, target)
    return frozenset(burst.burst_at(state, spell.burst, center).cells)


def is_owed(combatant: CombatantState) -> bool:
    """Has the figure chosen, this turn, an option that steps it back in
    Final Movement (:data:`.movement.WALK_SLOW_OPTIONS`)?"""
    return (
        combatant.active
        and combatant.yielded
        and actions.base_option(combatant.chosen_letter) in movement.WALK_SLOW_OPTIONS
    )


def take(state: BattleState, combatant: CombatantState) -> StepBack | None:
    """Open distance to the nearest enemy, moving the figure on ``state``.

    The player did not choose this step, so it never takes a caster into
    the hex their cast is aimed at, nor into the burst of one that
    strikes an area (house reading ``step_back_shuns_the_aim``): another
    hex farther from the enemy is taken, or none. The turn to face that
    enemy, made whether or not a step is, swings no part of a large body
    into it either: the caster then keeps its facing. A part that is in
    it already holds no turn back.

    Nor does either take a caster away from a friend beside them whom
    their cast names (:func:`recipient_named`; house reading
    ``step_back_stays_by_the_friend``).

    Args:
        state: The board; the figure's position and facing on it change.
        combatant: The figure, one of ``state``'s own.

    Returns:
        The step, or ``None`` with no enemy to step back from.
    """
    nearest = nearest_enemy(state, combatant)
    if nearest is None:
        return None
    shunned = hexes_aimed_at(state, combatant)
    friend = recipient_named(state, combatant)
    if friend is not None and not combat_math.figures_adjacent(combatant, friend):
        friend = None

    def leaves_the_friend(body: tuple[hexes.Hex, ...]) -> bool:
        return friend is not None and not hexes.figures_adjacent(body, friend.footprint)

    start = combatant.position
    steps = 0
    for _step in range(WALK_SLOW_MAX):
        if hexes.distance(combatant.position, nearest.position) >= PREFERRED_STANDOFF:
            break
        away = hexes.direction_towards(nearest.position, combatant.position)
        candidates = [away, (away + 1) % 6, (away - 1) % 6]
        moved = False
        for direction in candidates:
            destination = hexes.add(combatant.position, direction)
            if not movement.footprint_clear(
                state, combatant, destination, combatant.facing
            ):
                continue
            if hexes.distance(destination, nearest.position) <= hexes.distance(
                combatant.position, nearest.position
            ):
                continue
            # The body as it steps, and as it turns to the enemy after.
            turned = hexes.direction_towards(destination, nearest.position)
            bodies = [
                hexes.footprint(destination, facing, combatant.size_hexes)
                for facing in (combatant.facing, turned)
            ]
            if any(
                not shunned.isdisjoint(body) or leaves_the_friend(body)
                for body in bodies
            ):
                continue
            combatant.position = destination
            steps += 1
            moved = True
            break
        if not moved:
            break
    turned = hexes.direction_towards(combatant.position, nearest.position)
    body = hexes.footprint(combatant.position, turned, combatant.size_hexes)
    swung_into = set(body).difference(combatant.footprint)
    if shunned.isdisjoint(swung_into) and not leaves_the_friend(body):
        movement.turn_towards(state, combatant, nearest.position)
    return StepBack(nearest=nearest, start=start, steps=steps)
