"""Where a spell that strikes an area bursts, and whom it strikes
(tarmar-studio #368).

The area is data on the spell (:class:`.spells.BurstRules`); this module reads
it against the board. The engine resolves a burst through it and the AI prices
one through it, so the two cannot strike different figures.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import hexes
from .spells import BurstRules
from .state import BattleState, CombatantState


@dataclass(frozen=True)
class StruckFigure:
    """A figure a burst strikes, and what its share of the damage is divided
    by: 1 for all of it."""

    figure: CombatantState
    divisor: int


@dataclass(frozen=True)
class Burst:
    """A spell's burst on the board as it stands.

    Attributes:
        center: The hex it bursts in, which may lie off the board.
        cells: The hexes of the board it covers, the center first.
        struck: Every living figure in them, conscious or not, once each, in
            the order of the cells and then by combatant id. One with any
            part of its body in the center takes the whole damage.
    """

    center: hexes.Hex
    cells: tuple[hexes.Hex, ...]
    struck: tuple[StruckFigure, ...]


def burst_at(state: BattleState, rules: BurstRules, center: hexes.Hex) -> Burst:
    """The burst of a spell with these rules in ``center``."""
    cells = tuple(
        cell
        for cell in hexes.hexes_around(center, rules.edge_radius)
        if hexes.in_arena(cell, state.arena_radius)
    )
    in_the_center = {
        figure.combatant_id
        for figure in state.figures_in([cell for cell in cells if cell == center])
    }
    return Burst(
        center,
        cells,
        tuple(
            StruckFigure(
                figure,
                1 if figure.combatant_id in in_the_center else rules.edge_divisor,
            )
            for figure in state.figures_in(cells)
        ),
    )


def center_on(caster: CombatantState, target: CombatantState) -> hexes.Hex:
    """The hex a burst aimed at a figure is centered on: the one it stands in
    or, for a body of several hexes, the one nearest the caster, the first in
    the body's own order where two are as near."""
    return min(target.footprint, key=lambda cell: hexes.distance(caster.position, cell))


def scattered_center(aimed_at: hexes.Hex, direction: int, distance: int) -> hexes.Hex:
    """Where a spell aimed at a hex lands when it goes ``distance`` hexes
    wide of it in one hex direction (0–5)."""
    center = aimed_at
    for _step in range(distance):
        center = hexes.add(center, direction)
    return center
