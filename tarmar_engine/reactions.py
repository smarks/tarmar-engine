"""Reactions to injury — the "what does being hurt do" area of the seam.

The two games disagree on what damage does to a figure beyond the numbers:

* :class:`TarmarReactions` — the pre-seam six-phase semantics exactly:
  either pool (Fatigue or Body) at or below zero means unconscious, and a
  pool deep below zero forces a 3d6 ≤ CON survival save every turn, with a
  penalty for how far past −max the pool sits (tarmar-studio's
  ``characters.models`` injury-thresholds semantics). Death happens only by
  failing a save.
* :class:`HitCountReactions` — melee's structural reaction mechanics
  ("Reactions to Injury"): enough hits in one turn wound you (a DX penalty
  next turn — the flag rolls forward at end of turn) or knock you down;
  the single-track pool (mapped onto ``fatigue``) reaching zero fells you
  and passing the death line kills. Every threshold and penalty is
  **injected** — this class carries the mechanism only, and the classic
  profile's actual rulebook numbers arrive in milestone 3's segregated data
  module, per the unification plan's copyright note.
"""

from __future__ import annotations

import math
from enum import StrEnum

from .state import BODY_POOL, FATIGUE_POOL, CombatantState

# Reaction verdicts (names shared with melee's ruleset constants).
DEAD = "dead"
UNCONSCIOUS = "unconscious"
KNOCKDOWN = "knockdown"

# injury-thresholds-death.md: the flat -2 band runs from 1 up to this value;
# above it (but at or below half the pool's starting value) the penalty is -1.
SEVERE_INJURY_BAND_TOP = 5


class KeptDownBy(StrEnum):
    """What keeps a healed figure unconscious (tarmar-studio #372). A pool's
    value is the pool's own name."""

    FATIGUE = FATIGUE_POOL
    BODY = BODY_POOL
    MANA = "mana"
    #: The rules give no cause, so a Game Master put it down or left it so.
    GAME_MASTER = "game_master"


#: Each cause as the log says it, after "Brin stays unconscious: ".
KEPT_DOWN_WORDS: dict[KeptDownBy, str] = {
    KeptDownBy.FATIGUE: "their Fatigue is still 0 or below",
    KeptDownBy.BODY: "their Body is still 0 or below",
    KeptDownBy.MANA: "a Runaway has emptied their mana",
    KeptDownBy.GAME_MASTER: (
        "their Fatigue and Body are above 0, so waking them is up to the Game Master"
    ),
}


class InjuryReactions:
    """Base of the reactions seam.

    The hooks below are what the six-phase TurnRunner consults after damage
    and in phase 6; a reactions variant that wants to ride that runner
    implements them.
    """

    def emptied_pools(self, combatant: CombatantState) -> tuple[KeptDownBy, ...]:
        """The pools that are low enough to fell the combatant."""
        raise NotImplementedError

    def unconscious(self, combatant: CombatantState) -> bool:
        """Is the combatant felled by its current pools?"""
        return bool(self.emptied_pools(combatant))

    def cause_is_known(self, combatant: CombatantState) -> bool:
        """Do the rules say why an unconscious figure is down: its pools, or
        a Runaway that emptied its mana? Healing wakes no figure a Game
        Master put down for a reason of their own (tarmar-studio #372)."""
        return self.unconscious(combatant) or combatant.emptied_by_runaway

    def what_keeps_down(self, combatant: CombatantState) -> tuple[KeptDownBy, ...]:
        """Whatever of that still holds, so that healing does not wake it."""
        emptied = self.emptied_pools(combatant)
        if combatant.emptied_by_runaway and combatant.mana <= 0:
            return (*emptied, KeptDownBy.MANA)
        return emptied

    def survival_save_penalty(self, combatant: CombatantState) -> int | None:
        """This turn's survival-save penalty, or ``None`` for no save."""
        raise NotImplementedError

    def survival_save_target(self, combatant: CombatantState) -> int:
        """The attribute a survival save rolls against."""
        raise NotImplementedError

    def injury_penalty(self, combatant: CombatantState) -> int:
        """This turn's -1/-2 "to your rolls" band penalty (a positive
        magnitude — callers subtract it), for the attack/casting/aim/escape
        rolls that carry it. Distinct from ``survival_save_penalty``, which
        covers the deep-negative-pool save arithmetic further down the same
        table and is untouched by this hook."""
        raise NotImplementedError


class TarmarReactions(InjuryReactions):
    """Fatigue/Body pool semantics, verbatim from the pre-seam engine."""

    def emptied_pools(self, combatant: CombatantState) -> tuple[KeptDownBy, ...]:
        """Either pool at or below zero fells the combatant."""
        return tuple(
            cause
            for cause, pool_value in (
                (KeptDownBy.FATIGUE, combatant.fatigue),
                (KeptDownBy.BODY, combatant.body),
            )
            if pool_value <= 0
        )

    def survival_save_penalty(self, combatant: CombatantState) -> int | None:
        """The turn's survival-save penalty, or ``None`` when no save is due.

        A pool at or below −ceil(max/2) forces a save every turn; past −max
        the save is penalized by how far past that threshold the pool sits.
        The worst pool governs.
        """
        worst_penalty: int | None = None
        for pool_value, pool_maximum in (
            (combatant.fatigue, combatant.max_fatigue),
            (combatant.body, combatant.max_body),
        ):
            save_at = -math.ceil(pool_maximum / 2)
            if pool_value > save_at:
                continue
            penalized_at = -pool_maximum
            penalty = max(0, penalized_at - pool_value)
            if worst_penalty is None or penalty > worst_penalty:
                worst_penalty = penalty
        return worst_penalty

    def survival_save_target(self, combatant: CombatantState) -> int:
        """The save rolls :data:`tarmar_engine.engine.SURVIVAL_SAVE_DICE` at
        or under CON."""
        return combatant.constitution

    def injury_penalty(self, combatant: CombatantState) -> int:
        """injury-thresholds-death.md: down to half a pool's starting value
        (but still above :data:`SEVERE_INJURY_BAND_TOP`) costs -1 on rolls;
        between :data:`SEVERE_INJURY_BAND_TOP` and 1 it costs -2. At or
        below zero the combatant is already unconscious (a separate row)
        and takes no more rolls for this band to touch. The worst pool
        (Fatigue or Body) governs, matching ``survival_save_penalty``.
        """
        worst = 0
        for pool_value, pool_maximum in (
            (combatant.fatigue, combatant.max_fatigue),
            (combatant.body, combatant.max_body),
        ):
            if pool_value <= 0:
                continue
            if pool_value <= SEVERE_INJURY_BAND_TOP:
                penalty = 2
            elif pool_value <= pool_maximum // 2:
                penalty = 1
            else:
                penalty = 0
            worst = max(worst, penalty)
        return worst


class HitCountReactions(InjuryReactions):
    """Melee's reaction structure, thresholds injected by the caller.

    Args:
        knockdown_hits: Hits in one turn that knock the figure down.
        wound_hits: Hits in one turn that wound it (DX penalty next turn).
        wound_dx_penalty: Magnitude of that one-turn penalty (positive).
        unconscious_at: Pool value at or below which the figure is felled.
        dead_at: Pool value at or below which it is dead.
        low_pool_threshold: Pool value at or below which a lasting DX
            penalty applies (``None`` disables the rule).
        low_pool_dx_penalty: Magnitude of the lasting penalty (positive).
    """

    def __init__(
        self,
        *,
        knockdown_hits: int,
        wound_hits: int,
        wound_dx_penalty: int,
        unconscious_at: int = 0,
        dead_at: int = -1,
        low_pool_threshold: int | None = None,
        low_pool_dx_penalty: int = 0,
    ) -> None:
        self.knockdown_hits = knockdown_hits
        self.wound_hits = wound_hits
        self.wound_dx_penalty = wound_dx_penalty
        self.unconscious_at = unconscious_at
        self.dead_at = dead_at
        self.low_pool_threshold = low_pool_threshold
        self.low_pool_dx_penalty = low_pool_dx_penalty

    def pool(self, combatant: CombatantState) -> int:
        """The single damage track. Mapped onto ``fatigue`` — the classic
        profile runs one pool, and fatigue is the package pool that drains
        first and fells at zero."""
        return combatant.fatigue

    def status_after_hit(self, combatant: CombatantState) -> str | None:
        """The verdict after a damaging hit, worst first."""
        if self.pool(combatant) <= self.dead_at:
            return DEAD
        if self.pool(combatant) <= self.unconscious_at:
            return UNCONSCIOUS
        if combatant.hits_this_turn >= self.knockdown_hits:
            return KNOCKDOWN
        return None

    def dx_penalty(self, combatant: CombatantState) -> int:
        """The figure's current injury DX penalty, as a number ≤ 0."""
        penalty = 0
        if combatant.wounded_last_turn:
            penalty -= self.wound_dx_penalty
        if (
            self.low_pool_threshold is not None
            and self.pool(combatant) <= self.low_pool_threshold
        ):
            penalty -= self.low_pool_dx_penalty
        return penalty

    def end_of_turn(self, combatant: CombatantState) -> None:
        """Roll the wound flag forward: this turn's hits set next turn's
        penalty (melee's ``end_turn`` bookkeeping)."""
        combatant.wounded_last_turn = combatant.hits_this_turn >= self.wound_hits
