"""The battle turn loop — six phases per ``turn-sequence.md``.

Pure: mutates a :class:`~tarmar_engine.state.BattleState`, consumes a seeded
``common.rolling.Roller``, and emits every event through a sink callback.
No Django, no ORM, no module-global randomness — the same seed and state
always reproduce the same event stream.

Phase map (turn-sequence.md):

1. **Initiative** — every combatant rolls 1d6 + their adjDEX on the shared
   STR/DEX attribute ladder (``tarmar_rules.dex_modifier``, which reads
   ``tarmar_rules.attribute_bonus``; tarmar-rules#4); the per-combatant roll
   is the codified rule as of issue #199, no longer a free-for-all
   adaptation.
   Higher totals act earlier; ties break by higher combat DEX, then
   combatant id.
2. **Renew Spells** — DEX+INT+WIS order, high→low; continuing spells are
   paid for (mana = level) or end immediately.
3. **Initial Movement** — initiative order. Each actor's policy first picks
   the turn's action option (the option constrains both movement and the
   phase-5 action); movers move now, ranged/static options yield.
4. **Final Movement** — those who yielded take their (small) move now.
5. **Actions** — adjusted-DEX order, high→low. Attacks resolve through
   ``tarmar_rules`` (via :mod:`.resolution`) with situational modifiers from
   ``tarmar_engine.combat_math``; an armed hit's damage adds the wielder's
   STR or finesse bonus once (:func:`.combat_math.blow_damage_expression`).
   A grappled pair's Struggle Free/Strike Back/Hold Still and
   Maintain/Squeeze/Release also resolve here (issue #231,
   ``hand-to-hand-and-grappling.md``).
6. **Forced Retreat** — those who dealt damage and took none push their
   victim back one hex (special-combat-situations.md); a victim with no
   retreat hex rolls 3d6 ≤ DEX or falls. Not available against or to a
   grappled figure. Survival saves for combatants deep below zero
   (tarmar-studio's characters.models injury_thresholds semantics) are also
   rolled here —
   "every turn" — and a failed save is death.

Rules gaps deliberately noted rather than invented: bleeding from a severe
critical is reported as a status event but not ticked (the rules publish no
rate — same stance as ``tarmar_rules``'s report-only flags). The casting
success tiers, Push, Channel, Borrowing and Runaway's later turns run only
on a profile with injected :class:`~tarmar_engine.magic.MagicRules`
(tarmar-engine #26/#27/#29/#28/#30/#31), which carry every number they use.
A Runaway feeds on its caster in phase 2, before the renewals, and is
anchored as a phase-5 action. A counter is declared as a phase-5 action and
meets its caster's spell when the spell is cast, before the casting roll,
whatever the two figures' DEX order (house reading
``counter_resolves_at_the_cast``). With injected True Magic rules
(tarmar-engine #77) a caster with a level in the True skill may craft a
working over several turns, a phase-5 action each
(:meth:`TurnRunner.craft_working`); choosing any other action in phase 3
ends the craft, abandoned or, where no cast may be made, blocked; damage
that lands on the crafter forces a roll to keep
it (:meth:`TurnRunner._interruption_roll`), and unconsciousness or a grapple
that takes hold ends it. A working whose last craft turn is taken goes off
at the end of phase 5, after every action
(:meth:`TurnRunner._complete_workings`).
HTH (options o/t/u/v — ``tarmar_engine.actions`` module docstring) never
literally shares a hex with the enemy the way "Entering Hand-to-Hand"
describes; it treats an adjacent pair as HTH range instead, since merging
footprints would break every occupied-hex invariant the rest of the engine
relies on. A caster in a grapple casts only a spell known at Spell Mastery 3
and renews only one known at 2 or better (``CombatantState.spell_mastery``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Protocol

from . import actions, burst, combat_math, hexes, movement, policy, weapons
from . import resolution as combat
from .dice import parse_dice_expression
from .magic import (
    CHANNEL,
    COUNTER_BOUNDS,
    LIFTED_BOUNDS_KEY,
    PUSH_CAP,
    BorrowingRules,
    CastingEnding,
    CastingFailureRules,
    CastingSuccessTier,
    CounterspellRules,
    FamiliaritySource,
    MagicRules,
    PushRules,
    RunawayRules,
    TrueMagicRules,
    WorkingEffect,
    attribute_score,
    bound_lifted,
    casting_mana,
    casting_success_ceiling,
    failed_band,
    is_working_key,
    runaway_band,
    spell_effect_kind,
    spell_for,
)
from .profile import TARMAR, RulesProfile
from .reactions import KEPT_DOWN_WORDS, KeptDownBy
from .spells import (
    AIM_DICE,
    SPELLS,
    BurstRules,
    Spell,
    get_spell,
)
from .state import (
    BODY_POOL,
    CASTER_POOLS,
    FATIGUE_POOL,
    BattleState,
    CombatantState,
    ContestState,
    CounterState,
    CraftState,
    FriendSpell,
    GroundWeapon,
    RunawayState,
    WeaponState,
)

#: The dice every casting roll throws, a catalog spell's and a working's
#: alike (casting-spells.md: "3d6 ≤ INT or WIS").
CASTING_DICE = "3d6"
#: The dice a survival save throws, at or under CON
#: (injury-thresholds-death.md: "Survival save each turn (3d6 ≤ CON)").
#: :meth:`TurnRunner.survival_saves` rolls them, and tarmar-studio's sheet,
#: help and Games Master prompt read them from here (tarmar-studio #168).
SURVIVAL_SAVE_DICE = "3d6"
#: The payload key naming, by ``combatant_id``, the figure a survival save
#: was rolled for. It rides on the save's ``roll`` event, made or failed,
#: and on the ``info`` event of a save made, beside the figure's Fatigue and
#: Body at the roll under :data:`~.state.FATIGUE_POOL` and
#: :data:`~.state.BODY_POOL`, so a game can tell two figures of one name
#: apart and record the pools the save was rolled at (tarmar-studio #248).
SURVIVAL_SAVER_KEY = "saver"
#: The payload keys of what a roll was for and how it came out. Every ``roll``
#: event carries both, and so does the line after a roll that says in words
#: what came of it, so a game can mark that line while the dice are hidden
#: (tarmar-studio #363): the roll's own words (:func:`told_by`), or an
#: attack's for a spell's aim (:func:`aim_told`).
ROLL_PURPOSE_KEY = "purpose"
ROLL_OUTCOME_KEY = "outcome"
#: What an attack roll is for, and how it came out where it struck or did
#: not, as :func:`tarmar_rules.combat.resolve_attack` words it.
ATTACK_PURPOSE = "attack"
ATTACK_HIT = "hit"
ATTACK_MISS = "miss"
#: How a roll to keep hold of something came out where it was made: a pushed
#: spell, a craft through a hit, a debt, a Runaway anchored.
ROLL_HELD = "held"
#: How a debt or an anchor roll came out where it was not.
ROLL_FAILED = "failed"
#: Who settles a severe critical's bleeding, as its status line says: the
#: engine marks it and does not tick it (tarmar-studio #198 named the Game
#: Master here, where the line said "GM-adjudicated").
BLEEDING_ADJUDICATION = "for the Game Master to adjudicate, not ticked by the engine"
#: Why a figure pays a drain, as the event that takes it says
#: (:meth:`TurnRunner._take_drain`).
DRAIN_REASON = "on the drain of their casting"
#: How a craft action's event names it (tarmar-engine #77): the action that
#: begins a craft, and each that carries one on.
CRAFT_BEGUN = "begun"
CRAFT_CONTINUED = "continued"
#: Why a craft ended before its working went off, by its ending, as the log
#: says it. An ending with no entry is one nothing loses a craft by.
CRAFT_LOSS_REASONS: dict[CastingEnding, str] = {
    CastingEnding.ABANDONED: "abandoned for another action",
    CastingEnding.BLOCKED: "they may not craft where they are",
    CastingEnding.UNPAID: "their mana cannot pay its share",
    CastingEnding.INTERRUPTED: "a hit broke their concentration",
    CastingEnding.UNCONSCIOUS: "they fell unconscious",
    CastingEnding.GRAPPLED: "they are held in a grapple",
    CastingEnding.COUNTERED: "countered",
}

# turn-sequence.md phase table: number -> name. Drift-guarded against the
# markdown by battle/tests/test_rules_drift.py.
PHASES: tuple[tuple[int, str], ...] = (
    (1, "Initiative"),
    (2, "Renew Spells"),
    (3, "Initial Movement"),
    (4, "Final Movement"),
    (5, "Actions"),
    (6, "Forced Retreat"),
)

#: Why a Counterspell contest ended (tarmar-engine #31), by the key its
#: ``contest_ended`` event carries, as the log says it.
CONTEST_END_REASONS: dict[str, str] = {
    "another_action": "chooses another action",
    "unopposed": "presses it again and no counter meets it",
    "through": "gets past the counter",
    "unconscious": "has fallen unconscious",
}

# Gait by movement option and the Fatigue each gait costs, kept under these
# names for every reader of them; they live with the rest of the movement
# rules (tarmar_engine.movement; the costs since tarmar-engine #58).
MOVEMENT_GAITS = movement.MOVEMENT_GAITS
RUN_FATIGUE_COST = movement.RUN_FATIGUE_COST
SPRINT_FATIGUE_COST = movement.SPRINT_FATIGUE_COST
GAIT_FATIGUE_COSTS = movement.GAIT_FATIGUE_COSTS

#: The payload key of a CHARGE ATTACK into hand-to-hand that ended short of
#: its target (tarmar-engine #116); its ``target`` names the figure.
CHARGE_FELL_SHORT = "charge_fell_short"
#: The payload key of an ATTACK (j) whose target is no longer beside its
#: maker when it acts, as a hand-to-hand partner that has broken away with
#: DISENGAGE (v) is not (tarmar-engine #116); its ``target`` names the
#: figure. A CHARGE ATTACK's is "charge fell short" instead.
ATTACK_OUT_OF_REACH = "attack_out_of_reach"
#: The payload key of a figure dropping the weapon in hand to fight in close
#: (tarmar-engine #116); its ``weapon`` names the weapon and ``lands_at`` the
#: hex it lies in.
DROPPED_TO_CLOSE = "dropped_to_close"
#: The payload key of a crafting caster dropping the weapon in hand to craft
#: on in hand-to-hand (Spencer's ruling of 2026-12-08, tarmar-engine #116);
#: its ``weapon`` and ``lands_at`` as for :data:`DROPPED_TO_CLOSE`.
DROPPED_TO_CRAFT = "dropped_to_craft"
#: The payload key of a caster dropping the weapon in hand to cast in
#: hand-to-hand (Spencer's ruling of 2026-12-08, tarmar-engine #116); its
#: ``weapon`` and ``lands_at`` as for :data:`DROPPED_TO_CLOSE`.
DROPPED_TO_CAST = "dropped_to_cast"
#: The payload key of a weapon swung at range zero in hand-to-hand
#: (tarmar-engine #116), its value the to-hit modifier
#: (``hexes.RANGE_ZERO_TO_HIT``).
RANGE_ZERO_TO_HIT_KEY = "range_zero_to_hit"
#: The payload key of SHEATHE WEAPON's line (Spencer's ruling of 2026-12-08,
#: tarmar-engine #116); its ``weapon`` names the weapon slung.
SHEATHED = "sheathed"
#: The payload key of the line that says a figure's shield is out of use, with
#: a weapon in hand that takes both hands, or back in (tarmar-engine #128):
#: whether it counts now.
SHIELD_COUNTS = "shield_counts"
#: The payload key naming the figures a pair's hand-to-hand ended with: a v
#: DISENGAGE's movement line, and the status line of a figure parted from a
#: partner by any move that leaves it (Spencer's ruling 17 of 2026-12-09,
#: tarmar-engine #116).
HTH_ENDED = "hth_ended"
#: The payload key of the line saying a forced retreat that was owed is not
#: made, naming which of the two were in a grapple that ended this turn
#: (tarmar-studio #372).
RETREAT_BARRED_BY_A_HOLD = "retreat_barred_by_a_hold"
#: The payload key of a DEFEND's line for what Weapon Parry adds to its Target
#: Number bonus, present only when it adds something (tarmar-studio #372).
WEAPON_PARRY_KEY = "weapon_parry"
#: The payload key of the line saying a DISENGAGE (n) chosen while engaged,
#: before an enemy came into hand-to-hand with the figure, is made as the
#: hand-to-hand one, v (ruling 17); its value is
#: :data:`.actions.HTH_DISENGAGE_OPTION`.
STALE_CHOICE_BECAME = "stale_choice_became"


class HandToHandRecordError(RuntimeError):
    """Two figures' hand-to-hand records disagree with each other or with
    where they stand (:meth:`.BattleState.hand_to_hand_record_faults`): an
    engine defect, raised where it is first seen rather than left for a
    later turn to read wrong."""


# Distance archers/casters try to keep open with their phase-4 adjustment.
PREFERRED_STANDOFF = 3
WALK_SLOW_MAX = 2

EventSink = Callable[[dict], None]


def _net_text(start: tuple[int, int], end: tuple[int, int]) -> str:
    """The ground a move covered, for a movement line that counts its steps:
    where it ended, by its bearing from the start (tarmar-engine #97).

    Steps taken and ground covered differ when a figure goes round or is
    turned aside: a line that read "jogs 9 hex(es)" for nine steps ending a
    hex from the start was read as nine hexes covered (tarmar-engine #37).
    """
    ended = hexes.bearing(start, end)
    if ended.distance == 0:
        return ", ending where they started"
    return f", ending {ended.text} of their start"


def _share_name(divisor: int) -> str:
    """A share of the damage as a line names it: "half"."""
    return "half" if divisor == 2 else f"one part in {divisor}"


def _movement_payload(
    start: tuple[int, int], end: tuple[int, int], gait: str, steps: int
) -> dict[str, object]:
    """A counted move's payload: where it began and ended, at what gait,
    the steps it took, the ground it covered, and the bearing it ended at
    (tarmar-engine #97), so a game can word the line itself."""
    ended = hexes.bearing(start, end)
    return {
        "from": list(start),
        "to": list(end),
        "gait": gait,
        "hexes": steps,
        "net_hexes": ended.distance,
        "bearing": ended.payload(),
    }


#: Chooses a forced retreat's hex and whether the pusher advances:
#: ``(state, pusher, victim, hexes, may_advance) -> RetreatChoice``.
RetreatChooser = Callable[..., "policy.RetreatChoice"]


class RollRecord(Protocol):
    """One roll as the injected roller records it: the fields the engine
    reads (``common.rolling.Roller``'s record, or a test's stand-in)."""

    @property
    def purpose(self) -> str: ...

    @property
    def specification(self) -> str: ...

    @property
    def faces(self) -> tuple[int, ...]: ...

    @property
    def modifier(self) -> int: ...

    @property
    def total(self) -> int: ...

    @property
    def target_number(self) -> int | None: ...

    @property
    def outcome(self) -> str | None: ...


@dataclass(frozen=True)
class RollUnder:
    """A roll-under magic roll, thrown and not yet logged.

    The Control Roll (tarmar-engine #27) and the debt roll (#28) share it:
    each rolls injected dice under a target, fails on certain natural totals
    whatever the target, and logs the roll with an outcome only it can name.

    Attributes:
        record: The roller's record, to hand to :meth:`TurnRunner.emit_roll`.
        natural_total: The dice faces summed, no modifier.
        margin: How far the total exceeded the target; 0 or less made it.
        automatic: Was the natural total on the injected automatic list?
    """

    record: RollRecord
    natural_total: int
    margin: int
    automatic: bool


def told_by(record: RollRecord, outcome: str) -> dict[str, object]:
    """What a roll was for and how it came out, for the payload of the line
    that says in words what came of it.

    Each roll is told once: a later line about what it led to (the cost of a
    failed debt, a craft lost, a Ball that went wide) does not repeat it.

    Args:
        record: The roll.
        outcome: The word the roll's own event ends in.
    """
    return {ROLL_PURPOSE_KEY: record.purpose, ROLL_OUTCOME_KEY: outcome}


def aim_told(missed_by: int) -> dict[str, object]:
    """How a spell's aim came out, in an attack's words, for the payload of
    the line that says where the spell went.

    Args:
        missed_by: What the aim missed by; 0 or under for a hit.
    """
    return {
        ROLL_PURPOSE_KEY: ATTACK_PURPOSE,
        ROLL_OUTCOME_KEY: ATTACK_MISS if missed_by > 0 else ATTACK_HIT,
    }


class TurnRunner:
    """Runs exactly one full turn, keeping the event-sequence bookkeeping.

    ``profile`` is the rules-profile seam (``tarmar_engine.profile``): the
    runner consults it for engagement, forced-retreat, injury-reaction, and
    grapple decisions. The default — :data:`~tarmar_engine.profile.TARMAR` —
    reproduces the pre-seam six-phase behavior exactly.
    """

    def __init__(
        self,
        state: BattleState,
        roller,
        sink: EventSink,
        profile: RulesProfile | None = None,
        choose_retreat: RetreatChooser | None = None,
    ) -> None:
        self.state = state
        self.roller = roller
        self.sink = sink
        self.profile = profile or TARMAR
        self.phase = 0
        # special-combat-situations.md lets the pusher choose the retreat hex
        # and whether to advance (#779); the default is the AI's choice.
        self.choose_retreat = choose_retreat or policy.choose_retreat
        # The combatant whose phase-5 action is being taken off-balance: the
        # fumble's "−2 to your next action" lands on that one action, whatever
        # it is, and is spent by it (#811).
        self._off_balance_actor: int | None = None
        self._acting = False
        # The defenders whose counter action has been taken this Actions
        # phase, at their own action or at their caster's cast, whichever
        # came first (tarmar-engine #31).
        self._counters_taken: set[int] = set()
        # The combatants who lost a craft this turn (tarmar-engine #77): a
        # record of the whole turn, since a craft can end in any phase.
        self._crafts_ended: set[int] = set()

    # ------------------------------------------------------------------ events
    def emit(
        self,
        event_type: str,
        message: str,
        *,
        actor: str = "",
        payload: dict | None = None,
    ) -> int:
        """Emit one event; returns its battle-global sequence number."""
        sequence = self.state.next_sequence
        self.state.next_sequence += 1
        self.sink(
            {
                "turn": self.state.turn,
                "phase": self.phase,
                "sequence": sequence,
                "event_type": event_type,
                "actor": actor,
                "payload": payload or {},
                "message": message,
            }
        )
        return sequence

    def roll_unlogged(
        self,
        specification: str,
        *,
        purpose: str,
        modifier: int = 0,
        target_number: int | None = None,
    ):
        """Roll without emitting, for a verdict only known after later dice.

        Every roll taken this way must be handed to :meth:`emit_roll`. The
        pairing exists so an attack's d20 can be logged *with* its hit/miss
        verdict, which the resolver only knows once the crit-confirm and
        fumble dice have also been thrown (tarmar-studio #301). It is not a
        way to keep a die off the log.
        """
        return self.roller.roll(
            specification,
            purpose=purpose,
            modifier=modifier,
            target_number=target_number,
            outcome=None,
        )

    def emit_roll(
        self,
        record,
        *,
        actor: str,
        versus: str = "TN",
        roll_under: bool = False,
        outcome: str | None = None,
        extra_payload: Mapping[str, object] | None = None,
    ) -> int:
        """Emit one roll event; returns its sequence number.

        The message follows character creation's shape (``3d6: [4, 5, 3] =
        12``), then says what the total was measured against and how it came
        out::

            Wulf attack 1d20: [13] +5 = 18 vs TN 14 (need 14+) - hit
            Sara casting 3d6: [4, 5, 3] = 12 vs INT 12 (need 12 or less) - success

        ``roll_under`` is load-bearing: the engine tests some totals for "at
        least" (the d20 attack) and others for "at most" (3d6 attribute
        checks, retreat and survival saves), and a bare "vs TN 12" left a
        reader no way to tell which way the comparison ran.

        ``extra_payload`` adds the caller's own keys to the roll's payload,
        such as the figure a survival save was rolled for. A key the roll
        payload already has is refused with :class:`ValueError` rather than
        overwritten, since every reader of a roll event relies on those.
        """
        faces = ", ".join(str(face) for face in record.faces)
        message = f"{actor} {record.purpose} {record.specification}: [{faces}]"
        if record.modifier:
            message += f" {record.modifier:+d}"
        message += f" = {record.total}"
        if record.target_number is not None:
            need = (
                f"{record.target_number} or less"
                if roll_under
                else f"{record.target_number}+"
            )
            message += f" vs {versus} {record.target_number} (need {need})"
        verdict = outcome if outcome is not None else record.outcome
        if verdict:
            message += f" — {verdict}"
        payload: dict[str, object] = {
            "purpose": record.purpose,
            "specification": record.specification,
            "faces": list(record.faces),
            "modifier": record.modifier,
            "total": record.total,
            "target_number": record.target_number,
            "versus": versus,
            "roll_under": roll_under,
            "outcome": verdict,
        }
        if extra_payload:
            clashing = sorted(payload.keys() & extra_payload.keys())
            if clashing:
                raise ValueError(
                    f"extra_payload repeats the roll's own keys: {clashing}"
                )
            payload.update(extra_payload)
        return self.emit("roll", message, actor=actor, payload=payload)

    def roll(
        self,
        specification: str,
        *,
        purpose: str,
        actor: str,
        modifier: int = 0,
        target_number: int | None = None,
        outcome: str | None = None,
        versus: str = "TN",
        roll_under: bool = False,
        judge=None,
        extra_payload: Mapping[str, object] | None = None,
    ):
        """Roll via the Roller and emit the roll event. Returns (record, seq).

        ``judge`` is called with the record and returns the verdict text for
        the log — the hook for a save whose made/failed reading lives at the
        call site rather than inside the roller. ``extra_payload`` is handed
        to :meth:`emit_roll`.
        """
        record = self.roller.roll(
            specification,
            purpose=purpose,
            modifier=modifier,
            target_number=target_number,
            outcome=outcome,
        )
        if outcome is None and judge is not None:
            outcome = judge(record)
        sequence = self.emit_roll(
            record,
            actor=actor,
            versus=versus,
            roll_under=roll_under,
            outcome=outcome,
            extra_payload=extra_payload,
        )
        return record, sequence

    def begin_phase(self, number: int, name: str, detail: str = "") -> None:
        self.phase = number
        message = f"Phase {number}: {name}"
        if detail:
            message += f" — {detail}"
        self.emit("phase", message, payload={"phase_name": name})

    # -------------------------------------------------------------- turn logic
    def run(self, choose_option) -> None:
        """Run the six phases of one turn. ``choose_option`` is the AI policy."""
        self.state.turn += 1
        self._crafts_ended = set()
        for combatant in self.state.combatants:
            combatant.reset_for_turn()
        self._start_of_turn_missile_state()

        order = self.phase_initiative()
        self.phase_renew_spells()
        self.phase_initial_movement(order, choose_option)
        self._check_hand_to_hand_records("Initial Movement")
        self.phase_final_movement(order)
        self._check_hand_to_hand_records("Final Movement")
        self.phase_actions()
        self.phase_forced_retreat()
        self._check_hand_to_hand_records("Forced Retreat")

    def _check_hand_to_hand_records(self, where: str) -> None:
        """Raise :class:`HandToHandRecordError` if any two figures'
        hand-to-hand records disagree with each other or with where they
        stand (Spencer's ruling 17 of 2026-12-09, tarmar-engine #116). Run
        after each movement phase, each action and the Forced Retreat, so a
        move that forgot to part a pair fails where it happened."""
        faults = self.state.hand_to_hand_record_faults()
        if faults:
            raise HandToHandRecordError(f"after {where}: " + "; ".join(faults))

    def _part_those_left_behind(self, *figures: CombatantState) -> None:
        """Part each figure that has just moved from every hand-to-hand
        partner it is no longer beside, on both records
        (:meth:`.BattleState.part_hand_to_hand_out_of_reach`), and say so:
        one ``status`` event a figure, its payload naming them
        (:data:`HTH_ENDED`). Every move calls it: a step, a shift, a push and
        the pusher's advance, a turn of a body more than a hex long (ruling
        17)."""
        for figure in figures:
            parted = self.state.part_hand_to_hand_out_of_reach(figure)
            if not parted:
                continue
            names = combat_math.listed_text(other.name for other in parted)
            self.emit(
                "status",
                f"{figure.name} is no longer in hand-to-hand with {names}",
                actor=figure.name,
                payload={HTH_ENDED: [other.combatant_id for other in parted]},
            )

    def _start_of_turn_missile_state(self) -> None:
        """A crossbow comes a turn closer to loaded; a figure that starts the
        turn disengaged has a fresh One Last Shot for its next engagement."""
        for combatant in self.state.combatants:
            # The weapon in hand is reloaded; one slung or on the ground is not.
            if combatant.weapon.reload_turns_left > 0:
                combatant.weapon = replace(
                    combatant.weapon,
                    reload_turns_left=combatant.weapon.reload_turns_left - 1,
                )
            if combatant.active and not self.profile.engagement.is_engaged(
                self.state, combatant
            ):
                combatant.last_shot_spent = False
            # Hand-to-hand lasts while the pair stays adjacent and fighting.
            combatant.hth_with = [
                other_id
                for other_id in combatant.hth_with
                if combatant.active
                and self.state.by_id(other_id).active
                and combat_math.figures_adjacent(combatant, self.state.by_id(other_id))
            ]

    def phase_initiative(self) -> list[CombatantState]:
        self.begin_phase(
            1,
            "Initiative",
            "every combatant rolls 1d6 + adjDEX modifier",
        )
        rolls: dict[int, int] = {}
        for combatant in self.state.active_combatants():
            # injury-thresholds-death.md: "−2 to your rolls" (or −1), the
            # initiative roll among those it lists (#817).
            record, _sequence = self.roll(
                "1d6",
                purpose="initiative",
                actor=combatant.name,
                modifier=combatant.dex_bonus
                - self.profile.reactions.injury_penalty(combatant),
            )
            rolls[combatant.combatant_id] = record.total
        # Descending total; ties to the higher adjDEX, then stable order.
        order = sorted(
            self.state.active_combatants(),
            key=lambda combatant: (
                -rolls[combatant.combatant_id],
                -combatant.adjusted_dexterity,
                combatant.combatant_id,
            ),
        )
        if order:
            self.emit(
                "info",
                "Movement order: " + ", ".join(c.name for c in order),
                payload={"order": [c.combatant_id for c in order]},
            )
        return order

    def _in_renewal_order(
        self, wanted: Callable[[CombatantState], bool]
    ) -> list[CombatantState]:
        """The living combatants ``wanted`` admits, in phase 2's DEX+INT+WIS
        order, high first."""
        return sorted(
            (c for c in self.state.combatants if c.alive and wanted(c)),
            key=lambda c: (-c.renewal_order_key, c.combatant_id),
        )

    def phase_renew_spells(self) -> None:
        """Phase 2: every Runaway feeds (with injected Runaway rules), then
        the continuing spells are renewed or end."""
        self.begin_phase(2, "Renew Spells", "DEX+INT+WIS order, high to low")
        magic = self.profile.magic
        if magic is not None and magic.runaway is not None:
            for caster in self._in_renewal_order(lambda c: c.runaway is not None):
                self._feed_runaway(caster, magic.runaway)
        self._end_cut_off_spells()
        for caster in self._in_renewal_order(
            lambda c: bool(self.state.spells_kept_by(c))
        ):
            for key, figure in self.state.spells_kept_by(caster):
                spell = get_spell(key)
                named = spell.name
                renewed: dict[str, str | int | bool] = {"spell": key}
                if figure is not caster:
                    named = f"{spell.name} on {figure.name}"
                    renewed["target"] = figure.combatant_id
                if not caster.active:
                    # casting-spells.md: "Unrenewed spells end immediately."
                    # An unconscious caster renews nothing (#826).
                    self._end_active_spell(caster, key, figure)
                    self.emit(
                        "status",
                        f"{caster.name} is unconscious and cannot renew "
                        f"{named}; it ends",
                        actor=caster.name,
                        payload={**renewed, "ended": True, "unconscious": True},
                    )
                    continue
                if (
                    self.profile.grapple.locks_movement(
                        caster.grappled_by, caster.grappling
                    )
                    and caster.spell_mastery.get(key, 1) < policy.HTH_NO_GESTURE_MASTERY
                ):
                    # hand-to-hand-and-grappling.md: "A grappled caster can
                    # only renew a spell that needs no gestures (Spell
                    # Mastery 2+); anything else lapses." (#821) Both sides
                    # of a hold have their hands full ("holding on or being
                    # held"), so the grappler too — coordinator's ruling.
                    self._end_active_spell(caster, key, figure)
                    held = (
                        "is grappled"
                        if caster.grappled_by is not None
                        else ("is holding a grapple")
                    )
                    self.emit(
                        "status",
                        f"{caster.name} {held} and cannot sustain {named}; it lapses",
                        actor=caster.name,
                        payload={**renewed, "ended": True, "grappled": True},
                    )
                    continue
                if caster.mana >= spell.level:
                    caster.mana -= spell.level
                    self.emit(
                        "action",
                        f"{caster.name} renews {named} "
                        f"({spell.level} mana, {caster.mana} left)",
                        actor=caster.name,
                        payload={**renewed, "mana_left": caster.mana},
                    )
                else:
                    self._end_active_spell(caster, key, figure)
                    self.emit(
                        "status",
                        f"{caster.name} cannot pay for {named}; it ends",
                        actor=caster.name,
                        payload={**renewed, "ended": True},
                    )

    @staticmethod
    def _put_spell(caster: CombatantState, key: str, figure: CombatantState) -> None:
        """A continuing spell goes up on a figure, the caster's to keep up.
        One the caster already keeps up on that figure is not put up twice
        (house reading ``two_shields_count_once``)."""
        if figure is caster:
            if key not in caster.active_spells:
                caster.active_spells.append(key)
            return
        kept = FriendSpell(key, caster.combatant_id)
        if kept not in figure.friend_spells:
            figure.friend_spells.append(kept)

    def _end_active_spell(
        self, caster: CombatantState, key: str, figure: CombatantState
    ) -> None:
        """A continuing spell its caster keeps up on a figure ends, and, once
        the caster keeps it up on no one, with it any growth an anchored
        Runaway of it earned (``anchored_turns_running``)."""
        if figure is caster:
            caster.active_spells.remove(key)
        else:
            figure.friend_spells.remove(FriendSpell(key, caster.combatant_id))
        if all(kept != key for kept, _figure in self.state.spells_kept_by(caster)):
            caster.anchored_turns_running.pop(key, None)

    def _end_cut_off_spells(self) -> None:
        """End, and log, every spell a friend keeps up on a figure whose
        caster has fallen, died, left the battle or is no longer a teammate,
        or which has died itself (tarmar-studio #372; house reading
        ``friend_spell_ends_with_either``).

        Called where the engine fells or kills a figure, and as phase 2
        begins, for a figure a Game Master has struck down, taken out of the
        battle or moved to another side between turns."""
        casters = {caster.combatant_id: caster for caster in self.state.combatants}
        for figure in self.state.combatants:
            for kept in list(figure.friend_spells):
                caster = casters.get(kept.caster_id)
                if not figure.alive:
                    reason = f"{figure.name} is dead"
                elif caster is None:
                    reason = "its caster has left the battle"
                elif not caster.active:
                    reason = f"{caster.name} can keep it up no longer"
                elif figure not in self.state.teammates_of(caster):
                    reason = f"{figure.name} and {caster.name} are no longer friends"
                else:
                    continue
                if caster is None:
                    figure.friend_spells.remove(kept)
                else:
                    self._end_active_spell(caster, kept.spell_key, figure)
                self.emit(
                    "status",
                    f"{get_spell(kept.spell_key).name} on {figure.name} ends: {reason}",
                    actor=(figure if caster is None else caster).name,
                    payload={
                        "spell": kept.spell_key,
                        "target": figure.combatant_id,
                        "ended": True,
                    },
                )

    @staticmethod
    def _decision_payload(decision: policy.Decision) -> dict:
        """A decision event's payload. Only a decision that withheld casts
        (the Channel, tarmar-engine #29) carries ``withheld``, so every other
        decision logs the payload it always has."""
        payload: dict = {
            "forecast": True,
            "chosen": decision.chosen.to_payload(),
            "candidates": [c.to_payload() for c in decision.candidates],
        }
        if decision.withheld:
            payload["withheld"] = list(decision.withheld)
        return payload

    def phase_initial_movement(self, order, choose_option) -> None:
        self.begin_phase(3, "Initial Movement", "initiative order; move or yield")
        for combatant in order:
            if not combatant.active:
                continue
            decision = choose_option(self.state, combatant)
            combatant.chosen_letter = decision.chosen.letter
            combatant.chosen_target = decision.chosen.target_id
            combatant.chosen_target_hex = decision.chosen.target_hex
            combatant.chosen_spell = decision.chosen.spell_key
            combatant.chosen_push_mana = decision.chosen.push_mana
            combatant.chosen_borrow = decision.chosen.borrow
            combatant.chosen_true_cast = decision.chosen.true_cast
            combatant.chosen_anchor = decision.chosen.anchor_target
            combatant.chosen_counter = self._counter_choice(decision.chosen)
            combatant.chosen_destination = decision.chosen.destination
            # "Forecast" up front because this block is written before any
            # die is thrown: its P(hit) is what the AI expected, not what
            # happened. The roll and damage events that follow are the record
            # of what actually happened, and a reader had no way to tell the
            # two kinds of line apart (#301).
            self.emit(
                "decision",
                f"Forecast — {combatant.name} chooses {decision.chosen.name} "
                f"({decision.chosen.letter}): {decision.chosen.rationale}",
                actor=combatant.name,
                payload=self._decision_payload(decision),
            )
            if combatant.contest is not None and not self._escalates(combatant):
                self._end_contest(combatant, "another_action")
            if combatant.crafting is not None:
                self._settle_craft_choice(combatant)
                if not combatant.active:
                    # What the abandoned or blocked working cost felled
                    # them: they neither move nor act.
                    continue
            # A hex the option may not take is refused here, in the log, and
            # the option makes its derived move instead (tarmar-engine #20).
            self._placed_destination(combatant)
            if self.profile.grapple.locks_movement(
                combatant.grappled_by, combatant.grappling
            ):
                # turn-sequence table: "Neither combatant moves — both are
                # locked in place, side by side, until the grapple ends."
                # Neither Initial nor Final Movement applies.
                continue
            option = actions.base_option(decision.chosen.letter)
            placed = combatant.chosen_destination is not None
            kind = movement.placement(self.state, combatant, decision.chosen.letter)
            if actions.is_yielded(decision.chosen.letter):
                combatant.yielded = True
            elif placed and kind == "gait":
                self.move_to_destination(combatant)
            elif placed and kind == "shift":
                # "Shift 1 hex or stand still during movement".
                self.shift_to(combatant)
            elif option in MOVEMENT_GAITS:
                self.move_towards_target(combatant)
            else:
                # Everyone else yields: a yielded mover (#819) takes its
                # movement in phase 4, the missile/cast options their
                # walk-slow step, and the rest stand.
                combatant.yielded = True

    def _settle_craft_choice(self, combatant: CombatantState) -> None:
        """Hold a crafting combatant's choice for the turn against the craft
        that stands: the one place the two are compared.

        The craft option chosen again is the craft's continuation. Any other
        option ends the working, here, where the choice is recorded, before
        the combatant moves (:meth:`_lose_working`). How it ends turns on
        whether the continuation was theirs to choose. A combatant where no
        cast may be made (:meth:`_cast_blocked`, which says why in the log)
        had none on the menu, and the working is lost as it would be at
        their craft action (:attr:`~.magic.CastingEnding.BLOCKED`, house
        reading ``what_else_breaks_a_craft``): a grapple. A weapon in hand in
        hand-to-hand is no such place: the craft action drops it and crafts
        on (Spencer's rulings of 2026-12-08, tarmar-engine #116), so the
        continuation is on the menu. Anywhere else the combatant chose
        otherwise with the continuation on offer, and the working is
        abandoned (:attr:`~.magic.CastingEnding.ABANDONED`, house reading
        ``another_action_abandons_the_craft``).

        Raises:
            ValueError: for the craft option naming another working, another
                push or another borrowing than the craft began with (house
                reading ``craft_fixes_push_and_borrow_at_the_start``). The
                menu offers a crafting combatant its continuation alone, so
                this is a caller's error. And with no True Magic rules
                injected.
            KeyError: for a craft whose key is not a working the injected
                rules build.
        """
        craft = combatant.crafting
        if craft is None:
            raise ValueError(f"{combatant.name} has no craft standing to settle")
        if actions.base_option(combatant.chosen_letter) != actions.CRAFT_OPTION:
            working = self._true_magic_rules(combatant).working_from_key(
                craft.spell_key
            )
            blocked = self._cast_blocked(combatant, working)
            self._lose_working(
                combatant,
                CastingEnding.BLOCKED if blocked else CastingEnding.ABANDONED,
            )
            return
        chosen = (
            combatant.chosen_spell,
            combatant.chosen_push_mana,
            combatant.chosen_borrow,
        )
        standing = (craft.spell_key, craft.push_mana, craft.borrow)
        if chosen != standing:
            raise ValueError(
                f"{combatant.name} chooses to craft {chosen} with the craft "
                f"{standing} standing (working, pushed mana, borrowing); a "
                "craft is carried on as it began or abandoned"
            )

    # Phase 4 -----------------------------------------------------------------
    def phase_final_movement(self, order) -> None:
        self.begin_phase(4, "Final Movement", "those who yielded now move")
        for combatant in order:
            if not combatant.active or not combatant.yielded:
                continue
            option = actions.base_option(combatant.chosen_letter)
            if actions.is_yielded(combatant.chosen_letter):
                if self._placed_destination(combatant) is not None:
                    self.move_to_destination(combatant)
                elif option in MOVEMENT_GAITS:
                    self.move_towards_target(combatant)
            elif option in movement.WALK_SLOW_OPTIONS:
                # MISSILE ATTACK and CAST SPELL move at "Walk (slow)". The
                # engaged cast (r) is "Shift/still" (action-options.md), so it
                # takes no walk-slow step, in hand-to-hand or out of it: it
                # shifts only to a chosen hex (tarmar-engine #20, #34).
                self.kite_step(combatant)

    def phase_actions(self) -> None:
        self.begin_phase(5, "Actions", "adjusted-DEX order, high to low")
        self._counters_taken = set()
        for combatant in self._in_action_order():
            if not combatant.may_act:
                continue  # felled earlier in this very phase, or woken in it
            self.execute_action(combatant)
            self._check_hand_to_hand_records(f"{combatant.name}'s action")
        self._complete_workings()
        self._lapse_counters()

    def _in_action_order(self) -> list[CombatantState]:
        """The active combatants in the Actions phase's order: adjusted DEX,
        high to low, ties by combatant id."""
        return sorted(self.state.active_combatants(), key=combat_math.action_order_key)

    # Phase 6 -----------------------------------------------------------------
    def phase_forced_retreat(self) -> None:
        """Eligibility and victim selection are the retreat seam's calls
        (``profile.retreat``); the runner keeps the pushing and the events."""
        self.begin_phase(6, "Forced Retreat")
        for combatant in self.state.combatants:
            if not combatant.may_act:
                continue
            if not self.profile.retreat.pusher_eligible(combatant):
                continue
            victim = self.profile.retreat.victim_of(self.state, combatant)
            if victim is None:
                continue
            # Asked last, so the log speaks of the wait only where a retreat
            # would otherwise have been forced.
            just_parted = self.profile.retreat.fresh_from_a_hold(combatant, victim)
            if just_parted:
                self._no_retreat_after_a_hold(combatant, victim, just_parted)
                continue
            self.push_back(combatant, victim)
        self.survival_saves()

    def _defend(
        self, combatant: CombatantState, words: str, *, plain_bonus_shown: bool = True
    ) -> None:
        """The figure defends for the rest of the turn, and the log says by
        how much: the Target Number bonus, and where Weapon Parry adds to it
        its two parts (:func:`.combat_math.defend_parts_text`), the skill's
        own in the payload too (:data:`WEAPON_PARRY_KEY`).

        Args:
            combatant: The figure defending.
            words: What the line says it does, after its name.
            plain_bonus_shown: Is the bonus printed when it is the +4 every
                Defend gives? Weapon Parry's always is.
        """
        combatant.defending = True
        close = movement.in_hand_to_hand(self.state, combatant)
        whole = combat_math.defend_bonus(combatant, close=close)
        bonus = f"{whole:+d} TN vs melee this turn"
        payload: dict[str, object] = {"defending": True}
        parts = combat_math.defend_parts_text(combatant, close=close)
        if parts:
            bonus = f"{bonus}: {parts}"
            payload[WEAPON_PARRY_KEY] = combat_math.weapon_parry_bonus(
                combatant, close=close
            )
        shown = f" ({bonus})" if parts or plain_bonus_shown else ""
        self.emit(
            "status",
            f"{combatant.name} {words}{shown}",
            actor=combatant.name,
            payload=payload,
        )

    def _no_retreat_after_a_hold(
        self,
        pusher: CombatantState,
        victim: CombatantState,
        just_parted: list[CombatantState],
    ) -> None:
        """Say why a retreat that was owed is not forced: ``just_parted``,
        one of the two or both, came out of a grapple this turn (Spencer's
        ruling of 2026-12-15, tarmar-studio #372)."""
        who = (
            f"{just_parted[0].name} was"
            if len(just_parted) == 1
            else "both of them were"
        )
        self.emit(
            "info",
            f"{pusher.name} cannot force {victim.name} back a hex: "
            f"{who} in a grapple that ended this turn",
            actor=pusher.name,
            payload={
                RETREAT_BARRED_BY_A_HOLD: [
                    figure.combatant_id for figure in just_parted
                ],
                "victim": victim.combatant_id,
            },
        )

    # ------------------------------------------------------------- subroutines
    def _footprint_clear(self, combatant: CombatantState, anchor, facing) -> bool:
        """Would the combatant's footprint fit at ``anchor`` facing ``facing``?"""
        return movement.footprint_clear(self.state, combatant, anchor, facing)

    def face_towards(
        self, combatant: CombatantState, target_hex, *, part: bool = True
    ) -> None:
        """Rotate toward ``target_hex`` — unless a multi-hex body cannot swing.

        A multi-hex footprint rotates with its facing; when the rotated body
        would overlap another figure or leave the arena, the figure keeps its
        old facing (the rules publish no partial-rotation case). A body that
        swings away from a hand-to-hand partner parts the pair
        (:meth:`_part_those_left_behind`, ruling 17); a move that turns its
        figure at the end passes ``part=False`` and parts after writing its
        own line, so the line saying the pair parted follows the move.
        """
        new_facing = hexes.direction_towards(combatant.position, target_hex)
        if new_facing == combatant.facing:
            return
        if combatant.size_hexes > 1 and not self._footprint_clear(
            combatant, combatant.position, new_facing
        ):
            return
        combatant.facing = new_facing
        if part:
            self._part_those_left_behind(combatant)

    def push_back(self, pusher: CombatantState, victim: CombatantState) -> None:
        """special-combat-situations.md's Forced Retreat, steps 1–3.

        "Push enemy back 1 hex in any direction", "Choose to advance into
        vacated hex or stand still", and only when there is no retreat hex
        at all, "enemy rolls 3d6 ≤ DEX or falls" (#779). The hex and the
        advance are the retreat chooser's; the rules offer the choices.
        """
        destinations = self.profile.retreat.retreat_hexes(self.state, pusher, victim)
        if not destinations:
            # injury-thresholds-death.md's "−2 to your rolls" reaches this
            # save too: the page lists it (#817).
            save_target = self.profile.retreat.blocked_save_target(
                victim
            ) - self.profile.reactions.injury_penalty(victim)
            fell = "falls"
            stood = "keeps their feet"
            record, _sequence = self.roll(
                self.profile.retreat.blocked_save_dice,
                purpose="retreat save",
                actor=victim.name,
                target_number=save_target,
                versus="DEX",
                roll_under=True,
                judge=lambda made: fell if made.total > save_target else stood,
            )
            if record.total > save_target:
                victim.prone = True
                self.emit(
                    "status",
                    f"{victim.name} has no retreat hex and falls",
                    actor=victim.name,
                    payload={"prone": True, **told_by(record, fell)},
                )
            else:
                self.emit(
                    "info",
                    f"{victim.name} has no retreat hex but keeps their feet",
                    actor=victim.name,
                    payload=told_by(record, stood),
                )
            return
        vacated = victim.position
        # A multi-hex pusher cannot follow one hex cleanly, so it may not
        # advance; a single-hex pusher may, unless the victim's shifted body
        # still covers the vacated hex.
        choice = self.choose_retreat(
            self.state,
            pusher,
            victim,
            destinations,
            hexes.footprint_size_class(pusher.size_hexes) == 1,
        )
        if choice.destination not in destinations:
            raise ValueError(
                f"{victim.name} cannot be pushed "
                f"{hexes.bearing(victim.position, choice.destination).text}, to "
                f"{choice.destination}"
            )
        destination = choice.destination
        victim.position = destination
        advanced = (
            choice.advance
            and hexes.footprint_size_class(pusher.size_hexes) == 1
            and vacated not in victim.footprint
        )
        if advanced:
            pusher.position = vacated
        self.emit(
            "movement",
            f"{pusher.name} forces {victim.name} back a hex"
            + (" and advances" if advanced else ""),
            actor=pusher.name,
            payload={
                "victim": victim.combatant_id,
                "victim_to": list(destination),
                "pusher_to": list(pusher.position),
            },
        )
        self._part_those_left_behind(victim, pusher)

    def survival_saves(self) -> None:
        """:data:`SURVIVAL_SAVE_DICE` ≤ CON for every combatant deep below
        zero; failure is death.

        Threshold arithmetic is the reactions seam's call
        (``profile.reactions`` — tarmar-studio's
        ``characters.models.Character.injury_thresholds`` semantics:
        a pool at or below −ceil(max/2) forces a save every turn, and past
        −max the save is penalized by how far past that threshold the pool
        sits). The fatal chain on a death references the rolls that put the
        combatant here plus this save.

        The save's ``roll`` event, and the ``info`` event of a save made,
        carry the figure's ``combatant_id`` under :data:`SURVIVAL_SAVER_KEY`
        and the Fatigue and Body it rolled at; a fatal save's ``roll`` event
        is the one its ``death`` event's fatal chain ends on.
        """
        for combatant in self.state.combatants:
            if not combatant.alive or combatant.conscious:
                continue
            worst_penalty = self.profile.reactions.survival_save_penalty(combatant)
            if worst_penalty is None:
                continue
            save_target = self.profile.reactions.survival_save_target(combatant)
            saver = {
                SURVIVAL_SAVER_KEY: combatant.combatant_id,
                FATIGUE_POOL: combatant.fatigue,
                BODY_POOL: combatant.body,
            }
            saved = "clings to life"
            record, sequence = self.roll(
                SURVIVAL_SAVE_DICE,
                purpose="survival",
                actor=combatant.name,
                modifier=worst_penalty,
                target_number=save_target,
                roll_under=True,
                judge=lambda save: saved if save.total <= save_target else "dies",
                extra_payload=saver,
            )
            if record.total <= save_target:
                self.emit(
                    "info",
                    f"{combatant.name} clings to life (survival save made)",
                    actor=combatant.name,
                    payload={**saver, **told_by(record, saved)},
                )
                continue
            combatant.fatal_chain.append(sequence)
            self._die(combatant)

    def _die(self, combatant: CombatantState) -> None:
        """The engine's one death: the combatant dies, the ``death`` event
        cites its fatal chain, the spells between it and its friends end
        (:meth:`_end_cut_off_spells`), its grapples end, and any Runaway ends
        with it."""
        combatant.alive = False
        combatant.runaway = None
        self.emit(
            "death",
            f"{combatant.name} dies",
            actor=combatant.name,
            payload={"fatal_chain": list(combatant.fatal_chain)},
        )
        self._end_cut_off_spells()
        # A corpse neither holds nor is held (#11).
        self._release_grapples_involving(combatant)

    def _placed_destination(self, combatant: CombatantState) -> tuple[int, int] | None:
        """The chosen hex, if the chosen option may still move there.

        Checked when the option is chosen and again when the move is made,
        since the board moves in between. A hex it may not take is refused in
        the log and dropped, and the option makes the move it makes with no
        hex: the derived move, a DISENGAGE straight back, a DROP in place, an
        engaged option standing still (tarmar-engine #20).
        """
        destination = combatant.chosen_destination
        if destination is None:
            return None
        refusal = movement.move_refusal(
            self.state,
            combatant,
            combatant.chosen_letter,
            destination,
            combatant.chosen_target,
        )
        if refusal is None:
            return destination
        combatant.chosen_destination = None
        refused = hexes.bearing(combatant.position, destination)
        self.emit(
            "info",
            f"{combatant.name} cannot move {refused.text}: {refusal.text}",
            actor=combatant.name,
            payload={
                "from": list(combatant.position),
                "destination_refused": list(destination),
                "bearing": refused.payload(),
                "reason": refusal.text,
                "refusal": refusal.payload(),
            },
        )
        return None

    def _face_chosen_target(
        self, combatant: CombatantState, *, part: bool = True
    ) -> None:
        """Face the chosen target, if it is up, or the hex the chosen cast is
        aimed at, unless the combatant stands in it (:meth:`face_towards`,
        whose ``part`` this passes on). A cast put on the combatant or on a
        friend beside it turns it nowhere (:meth:`_recipient_named`)."""
        aimed_hex = self._aimed_hex(combatant)
        if aimed_hex is not None and aimed_hex != combatant.position:
            self.face_towards(combatant, aimed_hex, part=part)
        if combatant.chosen_target is None or self._recipient_named(combatant):
            return
        target = self.state.by_id(combatant.chosen_target)
        if target.active:
            self.face_towards(combatant, target.position, part=part)

    def _recipient_named(self, combatant: CombatantState) -> CombatantState | None:
        """The figure the combatant's chosen cast names to have its spell put
        on, for a catalog spell that may go on the caster or a friend beside
        them (:attr:`.spells.Spell.friend_beside`); ``None`` for another
        option or spell, and for a cast that names no one, which is the
        caster's own."""
        if (
            actions.base_option(combatant.chosen_letter) not in actions.CAST_OPTIONS
            or combatant.chosen_target is None
        ):
            return None
        # A key no spell has is cast_spell's error to raise, not this one's.
        spell = SPELLS.get(combatant.chosen_spell)
        if spell is None or not spell.friend_beside:
            return None
        return self.state.by_id(combatant.chosen_target)

    def _recipient_refused(self, caster: CombatantState, spell: Spell) -> bool:
        """Does the chosen cast name a figure its spell may not be put on as
        the board now stands (:func:`.policy.recipient_refusal`)? The refusal
        is logged here and the caller makes no cast: the spell falls back on
        no one else, the caster included."""
        if not spell.friend_beside or caster.chosen_target is None:
            return False
        figure = self.state.by_id(caster.chosen_target)
        reason = policy.recipient_refusal(self.state, caster, figure)
        if reason is None:
            return False
        self.emit(
            "info",
            f"{caster.name} cannot cast {spell.name} on {figure.name}: {reason}",
            actor=caster.name,
            payload={
                "spell": spell.key,
                "target_refused": figure.combatant_id,
                "reason": reason,
            },
        )
        return True

    @staticmethod
    def _aimed_hex(combatant: CombatantState) -> hexes.Hex | None:
        """The hex the combatant's option is aimed at, or ``None`` for none:
        the one place the engine reads ``chosen_target_hex``, which a caller
        may have set to a list (:func:`.hexes.as_hex`). ``None`` too for what
        is no hex at all, which :meth:`_aim_refused` refuses in words when
        the combatant acts."""
        if combatant.chosen_target_hex is None:
            return None
        try:
            return hexes.as_hex(combatant.chosen_target_hex)
        except ValueError:
            return None

    def move_to_destination(self, combatant: CombatantState) -> None:
        """A gait option's move to its chosen hex (tarmar-engine #20).

        Along the shortest clear path within the option's gait, stopping the
        moment the mover is engaged (movement.md), then facing the option's
        target if it has one. The hex has been checked by
        :meth:`_placed_destination`.
        """
        destination = combatant.chosen_destination
        if destination is None:
            return
        key = combatant.chosen_letter
        gait = movement.PLACED_GAITS[actions.base_option(key)]
        path = movement.path_to(self.state, combatant, key, destination)
        if path is None:
            raise ValueError(
                f"{combatant.name} has no path to go "
                f"{hexes.bearing(combatant.position, destination).text}, to "
                f"{destination}; _placed_destination checks it first"
            )
        start = combatant.position
        steps = 0
        for cell in path:
            if self.profile.engagement.is_engaged(self.state, combatant):
                break
            combatant.facing = hexes.direction_towards(combatant.position, cell)
            combatant.position = cell
            steps += 1
        self._face_chosen_target(combatant, part=False)
        combatant.moved_this_turn = steps > 0
        if steps == 0:
            # Not reached today (_placed_destination has just found a path
            # from where the figure stands unengaged), but a long body that
            # only turned would still part from a partner it left.
            self._part_those_left_behind(combatant)
            return
        self.emit(
            "movement",
            f"{combatant.name} {gait}s {hexes.hexes_text(steps)}"
            f"{_net_text(start, combatant.position)}",
            actor=combatant.name,
            payload={
                **_movement_payload(start, combatant.position, gait, steps),
                "destination": list(destination),
            },
        )
        self._part_those_left_behind(combatant)
        self._pay_gait_fatigue(combatant, gait)

    def shift_to(self, combatant: CombatantState) -> None:
        """An engaged option's one-hex Shift to its chosen hex (#20).

        special-combat-situations.md: "Shift 1 hex or stand still during
        movement". The hex has been checked by :meth:`_placed_destination`.
        """
        destination = combatant.chosen_destination
        if destination is None:
            return
        start = combatant.position
        combatant.position = destination
        combatant.moved_this_turn = True
        self._face_chosen_target(combatant, part=False)
        self.emit(
            "movement",
            f"{combatant.name} shifts one hex {hexes.step_text(start, destination)}",
            actor=combatant.name,
            payload={"from": list(start), "to": list(destination), "gait": "shift"},
        )
        self._part_those_left_behind(combatant)

    def move_towards_target(self, combatant: CombatantState) -> None:
        """Movement toward the chosen target at the option's gait.

        Walks the chosen option's :func:`movement.default_approach` toward the
        chosen target, the straight line or, when that is blocked, a clear
        path round, stopping the moment the mover becomes engaged
        (movement.md: figures stop immediately when engaged). Running and
        sprinting cost the Fatigue :data:`movement.GAIT_FATIGUE_COSTS` names
        (movement.md); jogging is free in combat. The
        gait is the chosen option's (:func:`movement.option_gait`: MOVE runs,
        CHARGE ATTACK jogs).

        Raises:
            ValueError: for a chosen option that makes no move toward a
                target.
        """
        if combatant.chosen_target is None:
            return
        target = self.state.by_id(combatant.chosen_target)
        gait = movement.option_gait(combatant.chosen_letter)
        approach = movement.default_approach(
            self.state, combatant, combatant.chosen_letter, target
        )
        start = combatant.position
        steps = 0
        for cell, facing in approach.route:
            if self.profile.engagement.is_engaged(self.state, combatant):
                break
            combatant.position = cell
            combatant.facing = facing
            steps += 1
        self.face_towards(combatant, target.position, part=False)
        combatant.moved_this_turn = steps > 0
        if steps == 0:
            # A body more than a hex long may still have turned.
            self._part_those_left_behind(combatant)
            return
        self.emit(
            "movement",
            f"{combatant.name} {gait}s {hexes.hexes_text(steps)} toward "
            f"{target.name}{_net_text(start, combatant.position)}",
            actor=combatant.name,
            payload=_movement_payload(start, combatant.position, gait, steps),
        )
        self._part_those_left_behind(combatant)
        self._pay_gait_fatigue(combatant, gait)

    def kite_step(self, combatant: CombatantState) -> None:
        """Phase-4 walk-slow adjustment: open distance to the nearest enemy.

        The player did not choose this step, so it never takes a caster into
        the hex their cast is aimed at, nor into the burst of one that
        strikes an area (house reading ``step_back_shuns_the_aim``): another
        hex farther from the enemy is taken, or none. The turn to face that
        enemy, made whether or not a step is, swings no part of a large body
        into it either: the caster then keeps its facing. A part that is in
        it already holds no turn back.

        Nor does either take a caster away from a friend beside them whom
        their cast names (:meth:`_recipient_named`; house reading
        ``step_back_stays_by_the_friend``).
        """
        enemies = self.state.enemies_of(combatant)
        if not enemies:
            return
        nearest = min(
            enemies,
            key=lambda enemy: (
                hexes.distance(combatant.position, enemy.position),
                enemy.combatant_id,
            ),
        )
        shunned = self._hexes_aimed_at(combatant)
        friend = self._recipient_named(combatant)
        if friend is not None and not combat_math.figures_adjacent(combatant, friend):
            friend = None

        def leaves_the_friend(body: tuple[hexes.Hex, ...]) -> bool:
            return friend is not None and not hexes.figures_adjacent(
                body, friend.footprint
            )

        start = combatant.position
        steps = 0
        for _step in range(WALK_SLOW_MAX):
            if (
                hexes.distance(combatant.position, nearest.position)
                >= PREFERRED_STANDOFF
            ):
                break
            away = hexes.direction_towards(nearest.position, combatant.position)
            candidates = [away, (away + 1) % 6, (away - 1) % 6]
            moved = False
            for direction in candidates:
                destination = hexes.add(combatant.position, direction)
                if not self._footprint_clear(combatant, destination, combatant.facing):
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
            self.face_towards(combatant, nearest.position, part=False)
        if steps:
            combatant.moved_this_turn = True
            self.emit(
                "movement",
                f"{combatant.name} steps {hexes.hexes_text(steps)} back from "
                f"{nearest.name}{_net_text(start, combatant.position)}",
                actor=combatant.name,
                payload=_movement_payload(
                    start, combatant.position, "walk (slow)", steps
                ),
            )
        self._part_those_left_behind(combatant)

    def _hexes_aimed_at(self, combatant: CombatantState) -> frozenset[hexes.Hex]:
        """The hexes the combatant's chosen cast strikes if it lands where it
        is aimed, as the board stands: the hex it names, and the whole burst
        of a spell that has one, around that hex or the figure it names. None
        for another option, or a spell for one figure that names a figure."""
        if actions.base_option(combatant.chosen_letter) not in actions.CAST_OPTIONS:
            return frozenset()
        center = self._aimed_hex(combatant)
        # A key no spell has is cast_spell's error to raise, not a step's.
        spell = SPELLS.get(combatant.chosen_spell)
        if spell is None or spell.burst is None:
            return frozenset() if center is None else frozenset({center})
        if center is None:
            target = self._living_target(combatant, combatant.chosen_target)
            if target is None:
                return frozenset()
            center = burst.center_on(combatant, target)
        return frozenset(burst.burst_at(self.state, spell.burst, center).cells)

    def _pay_gait_fatigue(self, combatant: CombatantState, gait: str) -> None:
        """Charge a turn's movement at ``gait`` its Fatigue, if it costs any
        (:data:`movement.GAIT_FATIGUE`)."""
        charge = movement.GAIT_FATIGUE.get(gait)
        if charge is not None and charge.cost:
            self.apply_pool_cost(combatant, FATIGUE_POOL, charge.cost, charge.reason)

    def apply_pool_cost(
        self,
        combatant: CombatantState,
        pool: str,
        cost: int,
        reason: str,
        chain: list[int] | None = None,
    ) -> None:
        """Take a gait's or a debt band's cost from one of a combatant's own
        pools.

        The pool falls, the event names what is left, and the reactions
        seam's unconsciousness applies (and, through :meth:`survival_saves`,
        its death line) as for any other loss. With a ``chain``, the cost's
        rolls become the combatant's fatal chain, as :meth:`apply_damage`
        makes a blow's, so a later death cites them even when the combatant
        was already down.

        Args:
            combatant: Who pays.
            pool: The pool, one of :data:`state.CASTER_POOLS`.
            cost: How much; positive.
            reason: The narration's reason ("running", "on the failed debt
                for Fire Missile").
            chain: The roll sequence numbers behind the cost, for a fall
                into unconsciousness or a death to cite; ``None`` for none,
                which leaves the fatal chain as it was.
        """
        setattr(combatant, pool, getattr(combatant, pool) - cost)
        left = getattr(combatant, pool)
        self.emit(
            "status",
            f"{combatant.name} spends {cost} {pool} {reason} ({left} left)",
            actor=combatant.name,
            payload={pool: left, "cost": cost, "reason": reason},
        )
        if chain is not None:
            combatant.fatal_chain = list(chain)
        self.check_unconsciousness(combatant, [] if chain is None else chain)

    # ------------------------------------------------------------ action phase
    def execute_action(self, combatant: CombatantState) -> None:
        """Take one combatant's phase-5 action.

        A figure off-balance from a fumble takes this action at −2, whatever
        it is, and the penalty is spent by it (attack-rolls.md: "−2 to your
        next action"; #811).
        """
        self._acting = True
        self._off_balance_actor = None
        if combatant.off_balance:
            combatant.off_balance = False
            self._off_balance_actor = combatant.combatant_id
        try:
            self._execute_option(combatant)
        finally:
            self._acting = False
            self._off_balance_actor = None

    def _refused_in_a_grapple(self, combatant: CombatantState, letter: str) -> bool:
        """Refuse, in the log, an option outside the menu of the figure's side
        of a live grapple, and say whether it was refused.

        hand-to-hand-and-grappling.md gives each side its whole menu
        (:data:`.actions.HELD_MENU`, :data:`.actions.HOLDING_MENU`). Neither
        offers anything else, but a figure grappled after it chose in Initial
        Movement still holds that choice when it acts: an attack, a shot, a
        stance, a weapon to ready, a drop or a rise. It is refused and the
        turn is lost (tarmar-engine #102, #122). The payload carries the
        option's letter and the side (``stale_choice_refused``:
        :data:`.actions.REFUSED_WHILE_HELD` or
        :data:`.actions.REFUSED_WHILE_HOLDING`), so a consuming game words
        the line itself, as it does attempt_grapple's refusals; the engine's
        own line is plain prose that names no menu option.

        A craft the grapple ended this turn is the one exception: it already
        took the action, and :meth:`craft_working` says so in its own line,
        so the loss is logged once, not twice.
        """
        if (
            letter == actions.CRAFT_OPTION
            and combatant.combatant_id in self._crafts_ended
        ):
            return False
        if combatant.grappled_by is not None:
            if letter in actions.HELD_MENU:
                return False
            side, words = actions.REFUSED_WHILE_HELD, "is held"
        elif combatant.grappling is not None:
            if letter in actions.HOLDING_MENU:
                return False
            side = actions.REFUSED_WHILE_HOLDING
            words = f"is holding {self.state.by_id(combatant.grappling).name}"
        else:
            return False
        refused = (
            "ready a new weapon"
            if letter in actions.NEW_WEAPON_OPTIONS
            else "take the action chosen"
        )
        self.emit(
            "info",
            f"{combatant.name} {words} and cannot {refused}",
            actor=combatant.name,
            payload={"letter": letter, "stale_choice_refused": side},
        )
        return True

    def _shot_refused_in_hand_to_hand(
        self, combatant: CombatantState, letter: str
    ) -> bool:
        """Refuse, in the log, a shot chosen before an enemy came into
        hand-to-hand with the shooter, and say whether it was refused.

        Spencer's ruling of 2026-12-08 (tarmar-engine #116): a MISSILE
        ATTACK or ONE LAST SHOT (:data:`.actions.SHOT_OPTIONS`) whose shooter
        is in hand-to-hand when it acts is refused and the turn is lost,
        whatever the weapon (a bow, sling, crossbow or a weapon thrown). The
        Hand-to-Hand Combat table offers neither, so only a choice made in
        Initial Movement before an enemy's strike or charge put the pair in
        close reaches here; a shooter held in a grapple is refused first, by
        :meth:`_refused_in_a_grapple`. One ``info`` event, with the payload
        ``{"letter": <the option's key>, "stale_choice_refused":``
        :data:`.actions.REFUSED_SHOT_IN_HAND_TO_HAND` ``}``, the shape a
        grapple's refusal has, so a consuming game words the line itself.
        """
        if letter not in actions.SHOT_OPTIONS or not movement.in_hand_to_hand(
            self.state, combatant
        ):
            return False
        self.emit(
            "info",
            f"{combatant.name} is in hand-to-hand and cannot take the shot chosen",
            actor=combatant.name,
            payload={
                "letter": letter,
                "stale_choice_refused": actions.REFUSED_SHOT_IN_HAND_TO_HAND,
            },
        )
        return True

    def _long_weapon_refused_in_hand_to_hand(
        self, combatant: CombatantState, letter: str
    ) -> bool:
        """Refuse, in the log, a swing of a long weapon chosen before an enemy
        came into hand-to-hand with the figure, and say whether it was refused.

        Spencer's direction of 2026-12-15 (tarmar-studio #369): inside its
        reach a long weapon (:func:`.weapons.too_long_in_close`) strikes no
        one, its partner or a figure beside it, so the ATTACK or CHARGE
        ATTACK (:data:`.actions.SWING_OPTIONS`) is lost, and the turn with it.
        The hand-to-hand menu does not offer it. One ``info`` event, its
        payload the shape of :meth:`_shot_refused_in_hand_to_hand`'s with
        :data:`.actions.REFUSED_LONG_WEAPON_IN_HAND_TO_HAND`.
        """
        if (
            letter not in actions.SWING_OPTIONS
            or not weapons.too_long_in_close(combatant)
            or not movement.in_hand_to_hand(self.state, combatant)
        ):
            return False
        self.emit(
            "info",
            f"{combatant.name} is in hand-to-hand, where the "
            f"{combatant.weapon.name} is too long to strike with, and loses the "
            "attack chosen",
            actor=combatant.name,
            payload={
                "letter": letter,
                "stale_choice_refused": actions.REFUSED_LONG_WEAPON_IN_HAND_TO_HAND,
            },
        )
        return True

    def _swing_lost_with_its_weapon(
        self, combatant: CombatantState, letter: str
    ) -> bool:
        """Refuse, in the log, a swing whose weapon left the hand after it was
        chosen, and say whether it was refused.

        The free attack at an enemy stepping inside may fumble the weapon away
        or break it before the figure's own action comes. Bare hands make no
        ATTACK (:func:`.weapons.has_melee_weapon`), so the ATTACK or CHARGE
        ATTACK is lost and the turn with it, as a long weapon's is with the
        enemy inside (a reading of tarmar-studio #369). Nothing else takes a
        weapon from a figure before it acts. One ``info`` event, its payload
        the shape of :meth:`_shot_refused_in_hand_to_hand`'s with
        :data:`.actions.REFUSED_WEAPON_LOST`.
        """
        if letter not in actions.SWING_OPTIONS or not combatant.weapon_lost_this_turn:
            return False
        self.emit(
            "info",
            f"{combatant.name} loses the attack chosen: the "
            f"{combatant.weapon_lost_this_turn} is out of their hands",
            actor=combatant.name,
            payload={
                "letter": letter,
                "stale_choice_refused": actions.REFUSED_WEAPON_LOST,
            },
        )
        return True

    def _action_roll_penalty(self, combatant: CombatantState) -> int:
        """The situational penalty a roll the figure makes as its action owes.

        Two penalties, both properties of the figure rather than of the roll:
        injury-thresholds-death.md's -1/-2 band for a badly hurt figure (#296)
        and the off-balance -2 owed by the action being taken (#811). One
        reading for every such roll so none can drift (#12, tarmar-engine
        #43): the attack roll (both shots of a double shot) and its critical
        confirm roll, the grapple attempt, the hand-to-hand disengage and
        Struggle Free, drawing a dagger, a targeted spell's aim, the casting
        roll, the Control Roll, the debt roll, the anchor roll, the
        caster's side of a counter contest and a crafter's interruption roll.
        """
        return self.profile.reactions.injury_penalty(
            combatant
        ) + self._off_balance_penalty(combatant)

    def _off_balance_penalty(self, combatant: CombatantState) -> int:
        """The off-balance −2 owed by the action being taken, else 0.

        Inside a phase-5 action the flag was taken up when the action began,
        so a fumble during the action leaves the next one owing it. A roll
        method called on its own, outside any action (a caller resolving one
        attack), spends the flag on that roll, as it always has.
        """
        if combatant.combatant_id == self._off_balance_actor:
            return combat_math.OFF_BALANCE_PENALTY
        if not self._acting and combatant.off_balance:
            combatant.off_balance = False
            return combat_math.OFF_BALANCE_PENALTY
        return 0

    def _execute_option(self, combatant: CombatantState) -> None:
        letter = actions.base_option(combatant.chosen_letter)
        # A cast and a craft check the hex themselves, after their own
        # caller's errors; nothing else takes one.
        if letter not in policy.AIMING_OPTIONS and self._aim_refused(combatant):
            return
        if letter in ("a", "sprint"):
            # Movement only, and the movement is made in phase 3 or 4, before
            # any grapple of this turn takes hold: there is no action left to
            # refuse.
            return
        if self._refused_in_a_grapple(combatant, letter):
            return
        if self._shot_refused_in_hand_to_hand(combatant, letter):
            return
        if self._long_weapon_refused_in_hand_to_hand(combatant, letter):
            return
        if self._swing_lost_with_its_weapon(combatant, letter):
            return
        if letter in ("g", "p"):
            combatant.prone = False
            self.emit(
                "action",
                f"{combatant.name} stands up (entire turn)",
                actor=combatant.name,
                payload={"letter": letter},
            )
            return
        if letter == "c":
            combatant.dodging = True
            self.emit(
                "status",
                f"{combatant.name} dodges ({combat_math.DODGE_TEXT}, this turn)",
                actor=combatant.name,
                payload={"dodging": True},
            )
            return
        if letter == "d":
            self.drop_prone(combatant)
            return
        if letter == "e":
            self.ready_weapon(combatant)
            return
        if letter in actions.SHEATHE_OPTIONS:
            self.sheathe_weapon(combatant)
            return
        if letter == "m":
            self.change_weapon(combatant)
            return
        if letter == "q":
            self.pick_up_weapon(combatant)
            return
        if letter == "k":
            self._defend(combatant, "defends")
            return
        if letter == actions.DISENGAGE_OPTION:
            self.disengage_step(combatant)
            return
        if letter == "o":
            self.attempt_grapple(combatant)
            return
        # Struggle Free when held, else the HTH DISENGAGE.
        if letter == actions.HTH_DISENGAGE_OPTION:
            if combatant.grappled_by is not None:
                self.grapple_struggle_free(combatant)
            else:
                self.hth_disengage(combatant)
            return
        if letter == "t":
            if combatant.grappled_by is not None:
                self.grapple_strike_back(combatant)
            else:
                self.hth_strike(combatant)
            return
        if letter == actions.STEP_INSIDE_OPTION:
            self.step_inside(combatant)
            return
        if letter == "u":
            self.draw_dagger(combatant)
            return
        if letter == "hold_still":
            self.emit(
                "action",
                f"{combatant.name} holds still, waiting out the hold",
                actor=combatant.name,
                payload={"letter": letter},
            )
            return
        if letter == "maintain":
            target = (
                self.state.by_id(combatant.grappling)
                if combatant.grappling is not None
                else None
            )
            message = (
                f"{combatant.name} maintains the hold on {target.name}"
                if target is not None
                else f"{combatant.name} maintains the hold"
            )
            self.emit(
                "action", message, actor=combatant.name, payload={"letter": letter}
            )
            return
        if letter == "squeeze":
            self.grapple_squeeze(combatant)
            return
        if letter == "release":
            if combatant.grappling is not None:
                target = self.state.by_id(combatant.grappling)
                self._end_grapple(
                    combatant,
                    target,
                    message=f"{combatant.name} releases {target.name}",
                    actor_name=combatant.name,
                )
            return
        if letter in ("h", "r"):
            self.cast_spell(combatant)
            return
        if letter == policy.ANCHOR_OPTION:
            self.anchor_runaway(combatant)
            return
        if letter == actions.COUNTER_OPTION:
            self.declare_counter(combatant)
            return
        if letter == actions.CRAFT_OPTION:
            self.craft_working(combatant)
            return
        if letter in ("b", "j"):
            self.melee_attack(combatant)
            return
        if letter == actions.CHARGE_HTH_OPTION:
            self.charge_into_hand_to_hand(combatant)
            return
        if letter == "f":
            self.missile_attack(combatant)
            return
        if letter == "l":
            self.missile_attack(combatant, last_shot=True)

    def _living_target(
        self, combatant: CombatantState, target_id: int | None
    ) -> CombatantState | None:
        """The figure named if still a valid mark, else the nearest active
        enemy.

        Args:
            combatant: Who acts.
            target_id: The figure the action names: the combatant's chosen
                target, or the one a casting carries.
        """
        if target_id is not None:
            target = self.state.by_id(target_id)
            if target.active:
                return target
        enemies = self.state.enemies_of(combatant)
        if not enemies:
            return None
        return min(
            enemies,
            key=lambda enemy: (
                hexes.distance(combatant.position, enemy.position),
                enemy.combatant_id,
            ),
        )

    def _blow_lands_in_close(
        self, attacker: CombatantState, defender: CombatantState
    ) -> bool:
        """Is ``attacker``'s melee blow at ``defender`` made in hand-to-hand:
        the attacker in it, as the board stands, and the defender beside it
        (:func:`.combat_math.blow_lands_in_close`)?"""
        return combat_math.blow_lands_in_close(
            attacker,
            defender,
            attacker_in_close=movement.in_hand_to_hand(self.state, attacker),
        )

    def _melee_bonus_in_close(
        self, attacker: CombatantState, defender: CombatantState
    ) -> int:
        """The HTH +4 a melee attack with a short weapon takes when it lands in
        hand-to-hand (:meth:`_blow_lands_in_close`,
        :func:`.combat_math.strikes_short_in_close`), else 0. A medium weapon
        takes range zero's −4 instead, which
        :func:`.combat_math.attack_numbers` adds."""
        if combat_math.strikes_short_in_close(
            attacker, close=self._blow_lands_in_close(attacker, defender)
        ):
            return self.profile.grapple.to_hit_bonus
        return 0

    def melee_attack(self, combatant: CombatantState) -> None:
        """ATTACK (j) and CHARGE ATTACK (b): a swing of the weapon in hand.

        One its maker makes in hand-to-hand, at whoever it is aimed, whether
        chosen in close or chosen before an enemy's strike put the pair
        there, is made at range zero, −4 to hit, with a medium weapon
        (:func:`.combat_math.swings_at_range_zero`), and at the HTH +4 with a
        short one (:meth:`_melee_bonus_in_close`; Spencer's rulings of
        2026-12-08, tarmar-engine #116). A long weapon's never reaches here
        (:meth:`_long_weapon_refused_in_hand_to_hand`).
        """
        target = self._living_target(combatant, combatant.chosen_target)
        if target is None:
            return
        if not combat_math.figures_adjacent(combatant, target):
            if combatant.combatant_id in target.disengaged_from:
                self._strike_at_disengager(combatant, target)
            elif (
                actions.base_option(combatant.chosen_letter or "")
                in actions.CHARGE_OPTIONS
            ):
                self._charge_fell_short(combatant, target)
            else:
                self._attack_out_of_reach(combatant, target)
            return
        combatant.chosen_target = target.combatant_id
        self.face_towards(combatant, target.position)
        self.resolve_attack(
            combatant,
            target,
            ranged=False,
            extra_situational=self._melee_bonus_in_close(combatant, target),
        )

    def charge_into_hand_to_hand(self, combatant: CombatantState) -> None:
        """CHARGE ATTACK into hand-to-hand (tarmar-engine #116).

        action-options.md's row b, CHARGE ATTACK, is "Jog or less" and a
        "Melee attack, or CHARGE ATTACK (HTH): strike with bare hands or
        dagger". Spencer's
        ruling of 2026-12-08: the HTH ending is a strike with bare hands or a
        dagger under the entry conditions an HTH ATTACK (t) needs, not a
        grapple, a weapon in hand that is no dagger dropped first. The jog
        was phase 3's (or 4's, yielded); here a charge that ended short of
        its target says so, and one that arrived strikes as
        :meth:`hth_strike` does, which refuses it when no entry condition
        holds from where it ended. No
        strike at a disengager: that is a melee attack's (#777), and the
        charge's target is the figure it chose, not one beside it.
        """
        if combatant.chosen_target is not None:
            target = self.state.by_id(combatant.chosen_target)
            if target.active and not combat_math.figures_adjacent(combatant, target):
                self._charge_fell_short(
                    combatant,
                    target,
                    payload={
                        CHARGE_FELL_SHORT: True,
                        "target": target.combatant_id,
                    },
                )
                return
        self.hth_strike(combatant)

    def _charge_fell_short(
        self,
        combatant: CombatantState,
        target: CombatantState,
        *,
        payload: dict | None = None,
    ) -> None:
        """Log a CHARGE ATTACK that ended short of its target.

        Args:
            combatant: The charging figure.
            target: The figure it charged.
            payload: The line's structured payload. The melee ending's line
                has carried none since before the recorded event streams, so
                it passes none and they still match.
        """
        self.emit(
            "info",
            f"{combatant.name}'s charge fell short of {target.name}",
            actor=combatant.name,
            payload=payload,
        )

    def _attack_out_of_reach(
        self, attacker: CombatantState, target: CombatantState
    ) -> None:
        """Log an ATTACK (j) whose target is no longer beside it.

        A j is no charge, so it is not said to fall short: its target moved
        off between the choice and the Actions phase, as a hand-to-hand
        partner that broke away with DISENGAGE (v) does, and gives no strike
        as it goes (``hth_disengage_leaves_every_partner``). One ``info``
        event, worded as a grapple's refusal is ("could not close on"), its
        payload ``{"attack_out_of_reach": true, "target": <id>}``
        (:data:`ATTACK_OUT_OF_REACH`).
        """
        self.emit(
            "info",
            f"{attacker.name} could not reach {target.name} to attack",
            actor=attacker.name,
            payload={ATTACK_OUT_OF_REACH: True, "target": target.combatant_id},
        )

    def _strike_at_disengager(
        self, attacker: CombatantState, target: CombatantState
    ) -> None:
        """special-combat-situations.md, Disengaging: "Slower enemies attack
        at penalty = difference in adjDEX" (#777).

        The disengager stepped away at its own place in the adjDEX order, so
        a slower enemy it was next to reaches it now, a hex off, at a to-hit
        penalty of the gap between their adjDEX. (A faster one struck before
        the step; an equal one strikes at no penalty.) The strike is an
        ordinary melee attack even when the striker is in hand-to-hand with
        another figure: the disengager is no longer beside it, so neither
        range zero's −4 nor a dagger's HTH +4 applies
        (:meth:`_blow_lands_in_close`; Spencer's ruling 16 of 2026-12-09,
        tarmar-engine #116).
        """
        penalty = max(0, target.adjusted_dexterity - attacker.adjusted_dexterity)
        self.emit(
            "info",
            f"{attacker.name} strikes at {target.name} as they disengage "
            f"({-penalty:+d} to hit: adjDEX {attacker.adjusted_dexterity} against "
            f"{target.adjusted_dexterity})",
            actor=attacker.name,
            payload={"disengage_strike": True, "penalty": penalty},
        )
        attacker.chosen_target = target.combatant_id
        self.face_towards(attacker, target.position)
        self.resolve_attack(
            attacker,
            target,
            ranged=False,
            extra_situational=self._melee_bonus_in_close(attacker, target) - penalty,
        )

    def missile_attack(
        self, combatant: CombatantState, *, last_shot: bool = False
    ) -> None:
        """MISSILE ATTACK (f) and ONE LAST SHOT (l).

        An archer who chose f and was engaged before it could loose — charged
        in movement — takes One Last Shot instead when its missile weapon was
        ready before the engagement (action-options.md: "Fire missile (if
        ready before engaged)"; #776); otherwise it defends, as before. One
        put in hand-to-hand before it could loose never reaches here: its
        shot is refused (:meth:`_shot_refused_in_hand_to_hand`). A bow
        in quick enough hands looses twice (weapons.md "2 shots/turn if
        adjDEX N+"), a crossbow then needs its turns to reload, and a thrown
        weapon leaves the hand and lies where it fell (#781/#812).
        """
        target = self._living_target(combatant, combatant.chosen_target)
        if target is None:
            return
        engaged = self.profile.engagement.is_engaged(self.state, combatant)
        if engaged and not last_shot:
            if weapons.has_last_shot(combatant):
                self.emit(
                    "info",
                    f"{combatant.name} is engaged before loosing and takes "
                    "One Last Shot",
                    actor=combatant.name,
                    payload={"last_shot": True},
                )
                last_shot = True
            else:
                self._defend(
                    combatant,
                    "is engaged before loosing and defends instead",
                    plain_bonus_shown=False,
                )
                return
        if not weapons.can_shoot(combatant):
            self.emit(
                "info",
                f"{combatant.name} has nothing ready to loose",
                actor=combatant.name,
            )
            return
        weapon = combatant.weapon
        shots = (
            1
            if last_shot
            else weapons.shots_per_turn(weapon, combatant.adjusted_dexterity)
        )
        for shot in range(shots):
            if shot:
                if combatant.weapon is not weapon or not combatant.active:
                    break  # fumbled the bow away, or felled mid-volley
                target = self._living_target(combatant, combatant.chosen_target)
                if target is None:
                    break
                self.emit(
                    "info",
                    f"{combatant.name} looses a second shot this turn "
                    f"(adjDEX {combatant.adjusted_dexterity}, "
                    f"{weapon.double_shot_dex}+ for "
                    f"{combat_math.with_article(weapon.name)})",
                    actor=combatant.name,
                    payload={"second_shot": True},
                )
            combatant.chosen_target = target.combatant_id
            self.face_towards(combatant, target.position)
            self.resolve_attack(combatant, target, ranged=True)
            if weapon.is_thrown and combatant.weapon is weapon:
                self._weapon_leaves_hand(combatant, lands_at=target.position)
                self.emit(
                    "status",
                    f"{combatant.name}'s {weapon.name} lands in {target.name}'s hex",
                    actor=combatant.name,
                    payload={"thrown": True, "lands_at": list(target.position)},
                )
                self._tell_of_the_shield(combatant, weapon)
                break
        if last_shot:
            combatant.last_shot_spent = True
        if combatant.weapon is weapon:
            cycle = weapons.reload_cycle(weapon, combatant.adjusted_dexterity)
            if cycle > 1:
                combatant.weapon = replace(weapon, reload_turns_left=cycle)
                self.emit(
                    "status",
                    f"{combatant.name} must reload the {weapon.name}: it shoots "
                    f"again in {cycle} turns",
                    actor=combatant.name,
                    payload={"reload_turns": cycle},
                )

    def resolve_attack(
        self,
        attacker: CombatantState,
        defender: CombatantState,
        *,
        ranged: bool,
        weapon_override: WeaponState | None = None,
        extra_situational: int = 0,
        ignore_defender_bonuses: bool = False,
        verb: str = "attacks",
    ) -> None:
        """Resolve one attack roll through to damage.

        ``weapon_override``/``extra_situational``/``ignore_defender_bonuses``
        are the HTH grapple sub-flow's hooks (hand-to-hand-and-grappling.md):
        a grappled figure's Strike Back and a grappler's Squeeze both go
        through this exact same crit/fumble/damage pipeline, bare-handed and
        with the HTH +4, rather than duplicating it.
        """
        weapon = weapon_override or attacker.weapon
        numbers = combat_math.attack_numbers(
            attacker,
            defender,
            ranged=ranged,
            weapon_class=weapon.weapon_class,
            extra_situational=extra_situational,
            ignore_attacker_skill=weapon_override is not None,
            ignore_defender_bonuses=ignore_defender_bonuses,
            close=movement.in_hand_to_hand(self.state, attacker),
            defender_close=movement.in_hand_to_hand(self.state, defender),
        )
        bonus = numbers.bonus - self._action_roll_penalty(attacker)
        # The three dice are thrown first and logged after, so each one can
        # carry the verdict the resolver reaches — the d20 line says "hit",
        # not just a number a reader has to adjudicate themselves (#301).
        record = self.roll_unlogged(
            "1d20",
            purpose=ATTACK_PURPOSE,
            modifier=bonus,
            target_number=numbers.target_number,
        )
        die = record.faces[0]
        confirm_record = None
        confirm_roll = None
        if die == combat.DIE_FACES:
            confirm_record = self.roll_unlogged(
                "1d20",
                purpose="confirm",
                modifier=bonus,
                target_number=numbers.target_number,
            )
            confirm_roll = confirm_record.faces[0]
        fumble_record = None
        fumble_roll = None
        if die == 1:
            fumble_record = self.roll_unlogged("1d6", purpose="fumble")
            fumble_roll = fumble_record.faces[0]
        result = combat.resolve_attack(
            die,
            numbers.target_number,
            bonus,
            confirm_roll=confirm_roll,
            fumble_roll=fumble_roll,
        )
        attack_sequence = self.emit_roll(
            record, actor=attacker.name, outcome=result["outcome"]
        )
        if confirm_record is not None:
            self.emit_roll(
                confirm_record,
                actor=attacker.name,
                outcome=(
                    "severe critical confirmed"
                    if result["severe"]
                    else "not confirmed, ordinary critical"
                ),
            )
        if fumble_record is not None:
            detail = result["fumble_detail"] or {}
            self.emit_roll(
                fumble_record,
                actor=attacker.name,
                outcome=detail.get("label") or "fumble",
            )
        # Everything the score was forecast from, restated as what actually
        # faced the dice: weapon, reach, to-hit bonus and Target Number.
        arc_note = f" from the {numbers.arc}" if numbers.arc != "front" else ""
        payload = {
            "target": defender.combatant_id,
            "outcome": result["outcome"],
            "arc": numbers.arc,
            "ranged": ranged,
            "attack_roll": attack_sequence,
            "weapon": weapon.name,
            "distance": numbers.distance,
            "to_hit_bonus": bonus,
            "target_number": numbers.target_number,
        }
        if numbers.at_range_zero:
            # A weapon kept in hand-to-hand swings at range zero (Spencer's
            # rulings of 2026-12-08, tarmar-engine #116). Only then, so every
            # other swing's line is the one the recorded streams hold.
            payload[RANGE_ZERO_TO_HIT_KEY] = numbers.range_penalty
        self.emit(
            "action",
            f"{attacker.name} {verb} {defender.name}{arc_note} with "
            f"{weapon.name} at {combat_math.reach_text(numbers)} "
            f"(d20 {bonus:+d} vs TN {numbers.target_number}): "
            f"{result['outcome']}",
            actor=attacker.name,
            payload=payload,
        )
        if result["fumble"]:
            self.apply_fumble(attacker, result["fumble_detail"], weapon=weapon)
            return
        if not result["hit"]:
            return
        damage_total = 0
        damage_sequences: list[int] = []
        rolls_due = result["damage_multiplier"]
        # attack-rolls.md: a critical rolls "the weapon's damage **dice**
        # twice" (a confirmed severe one, three times); the damage modifier
        # is added once, with the first roll (#824 — the severe case's
        # "triple damage" read the same way: coordinator's ruling under the
        # standing rule, Spencer may overrule). The wielder's STR or finesse
        # bonus is folded into that modifier (tarmar-rules#4), so it too
        # counts once.
        damage_expression = combat_math.blow_damage_expression(attacker, weapon)
        count, sides, modifier = parse_dice_expression(damage_expression)
        dice_only = damage_expression if modifier == 0 else f"{count}d{sides}"
        for repetition in range(rolls_due):
            outcome = None
            if rolls_due > 1:
                outcome = f"critical damage roll {repetition + 1} of {rolls_due}"
                if repetition and modifier:
                    outcome += ", dice only: the modifier counts once"
            damage_record, damage_sequence = self.roll(
                damage_expression if repetition == 0 else dice_only,
                purpose="damage",
                actor=attacker.name,
                outcome=outcome,
            )
            damage_total += damage_record.total
            damage_sequences.append(damage_sequence)
        # Floored once, matching tarmar-studio's characters/attack.py damage handling.
        damage_total = max(0, damage_total)
        net = combat.damage_after_armour(
            damage_total,
            combat_math.stops_counted(defender),
            weapon.weapon_class,
            defender.armour_tier,
        )
        if net > 0:
            # #813: a physical hit is a weapon or bare-handed blow that gets
            # damage past the armour (derived-pools.md "normal hits reduce
            # Fatigue"; turn-sequence.md "dealt damage"). A blow the armour
            # stops entirely is not one, and neither is a spell.
            # Coordinator's ruling under the standing rule; Spencer may
            # overrule.
            attacker.dealt_physical_hit_this_turn = True
            defender.took_physical_hit_this_turn = True
        self.apply_damage(
            attacker,
            defender,
            net,
            raw=damage_total,
            reaches_body=result["severe"],
            chain=[attack_sequence, *damage_sequences],
        )
        if result["severe"]:
            self.emit(
                "status",
                f"{defender.name} is bleeding (severe critical; "
                f"{BLEEDING_ADJUDICATION})",
                actor=defender.name,
                payload={"bleeding": True},
            )

    def apply_fumble(
        self,
        attacker: CombatantState,
        detail: dict | None,
        *,
        weapon: WeaponState | None = None,
    ) -> None:
        if detail is None:
            return
        key = detail["key"]
        acting_weapon = weapon or attacker.weapon
        if (attacker.is_beast or acting_weapon.item_id == "") and key != "off_balance":
            # A beast's natural weapons, and a bare-handed HTH action alike,
            # can neither drop nor break: the §7 drop/stress fumbles degrade
            # to a stumble (off-balance) instead. attack-rolls.md's own
            # Naturals note for unarmed strikes: "no weapon to break."
            attacker.off_balance = True
            reason = (
                "natural weapons cannot drop or break"
                if attacker.is_beast
                else "no weapon to drop or break bare-handed"
            )
            self.emit(
                "status",
                f"{attacker.name} stumbles and is off-balance ({reason})",
                actor=attacker.name,
                payload={"fumble": "off_balance"},
            )
            return
        in_hand = attacker.weapon
        if acting_weapon.stressed and acting_weapon is attacker.weapon:
            # attack-rolls.md: "weapon takes stress (breaks on a second
            # fumble)" — any second fumble, whatever its own roll (#814).
            # The roll's own result still lands where there is anything left
            # for it to act on: an off-balance roll leaves the fumbler
            # off-balance as well.
            message = f"{attacker.name}'s {attacker.weapon.name} breaks (second fumble)"
            self._weapon_leaves_hand(attacker, lands_at=None)
            if key == "off_balance":
                attacker.off_balance = True
                message += f" and they are off-balance ({detail['effect']})"
        elif key == "off_balance":
            attacker.off_balance = True
            message = f"{attacker.name} is off-balance ({detail['effect']})"
        elif key == "drop_weapon":
            message = (
                f"{attacker.name} drops their {attacker.weapon.name} "
                "and fights bare-handed"
            )
            # It lies in the fumbler's hex, to be picked up again (#780).
            self._weapon_leaves_hand(attacker, lands_at=attacker.position)
        else:  # weapon_stress
            # A new value, never an in-place edit: a caller may seat one
            # WeaponState object in several hands.
            attacker.weapon = replace(attacker.weapon, stressed=True)
            message = (
                f"{attacker.name}'s {attacker.weapon.name} takes stress "
                f"({detail['effect']})"
            )
        self.emit(
            "status",
            message,
            actor=attacker.name,
            payload={"fumble": key},
        )
        self._tell_of_the_shield(attacker, in_hand)

    # ------------------------------------------------------------- weapons
    def _weapon_leaves_hand(
        self, combatant: CombatantState, *, lands_at: tuple[int, int] | None
    ) -> None:
        """The readied weapon leaves the hand: onto a hex, or gone (broken).

        Its skill level is remembered, so readying it again restores it.
        """
        weapon = combatant.weapon
        if weapon.item_id:
            combatant.weapon_skills[weapon.item_id] = combatant.weapon_skill_level
            if lands_at is not None:
                self.state.ground_weapons.append(
                    GroundWeapon(q=lands_at[0], r=lands_at[1], weapon=weapon)
                )
        combatant.weapon = weapons.bare_hands(combatant)
        combatant.weapon_skill_level = 0

    def _free_hands_to_close(self, combatant: CombatantState) -> None:
        """Drop the weapon in hand, free, to fight in close.

        Spencer's rulings of 2026-12-08 (tarmar-engine #116): hand-to-hand
        needs free hands or a dagger in hand, and a figure holding another
        weapon (:func:`.weapons.holds_weapon_unusable_in_close`) may drop
        it, free, the same turn, then fight in close. It falls to the
        figure's hex, as a fumbled weapon does, to be picked up again
        (#780); the line's payload says so (:data:`DROPPED_TO_CLOSE`). With
        bare hands or a dagger in hand, nothing is dropped.
        """
        if weapons.holds_weapon_unusable_in_close(combatant):
            self._drop_weapon_free(
                combatant, purpose="fight in close", payload_key=DROPPED_TO_CLOSE
            )

    def _drop_weapon_free(
        self, combatant: CombatantState, *, purpose: str, payload_key: str
    ) -> None:
        """The weapon in hand falls to the figure's hex, a free drop, and the
        log says so.

        Args:
            combatant: The figure dropping it.
            purpose: What it drops it to do, ending the line: "fight in
                close".
            payload_key: The payload key that marks the drop
                (:data:`DROPPED_TO_CLOSE`, :data:`DROPPED_TO_CRAFT`); the
                payload names the weapon and the hex it lies in.
        """
        weapon = combatant.weapon
        self._weapon_leaves_hand(combatant, lands_at=combatant.position)
        self.emit(
            "status",
            f"{combatant.name} drops the {weapon.name} to {purpose}",
            actor=combatant.name,
            payload={
                payload_key: True,
                "weapon": weapon.name,
                "lands_at": list(combatant.position),
            },
        )
        self._tell_of_the_shield(combatant, weapon)

    @staticmethod
    def _take_up(combatant: CombatantState, weapon: WeaponState) -> None:
        """Ready ``weapon`` at the figure's skill with it."""
        combatant.weapon = weapon
        combatant.weapon_skill_level = combatant.weapon_skills.get(weapon.item_id, 0)

    def _tell_of_the_shield(
        self, combatant: CombatantState, previous: WeaponState
    ) -> None:
        """Say when a change of what is in hand has put the figure's shield
        out of use or back in (tarmar-engine #128); nothing otherwise.

        Called after the line that tells of the change, by everything that
        takes a weapon up or lets one go.

        Args:
            combatant: The figure, with what it has in hand now.
            previous: What it had in hand before.
        """
        change = combat_math.shield_change_text(combatant, previous, combatant.weapon)
        if change:
            self.emit(
                "status",
                f"{combatant.name}'s {change}",
                actor=combatant.name,
                payload={SHIELD_COUNTS: combatant.shield_counts},
            )

    def ready_weapon(self, combatant: CombatantState) -> None:
        """READY WEAPON (e): "Re-sling current, ready new weapon" (#780).

        The weapon readied is :func:`policy.best_weapon` among those carried;
        the one in hand goes back on the figure. Shields are not modelled as
        readied items: one carried ready counts again as soon as the weapon
        in hand leaves it a hand (:meth:`_tell_of_the_shield`).
        """
        choice = policy.best_weapon(combatant, weapons.carried_weapons(combatant))
        if choice is None:
            self.emit(
                "info",
                f"{combatant.name} has no other weapon to ready",
                actor=combatant.name,
            )
            return
        combatant.spare_weapons.remove(choice)
        previous = combatant.weapon
        if previous.item_id:
            combatant.weapon_skills[previous.item_id] = combatant.weapon_skill_level
            combatant.spare_weapons.append(previous)
        self._take_up(combatant, choice)
        self.emit(
            "action",
            f"{combatant.name} readies their {choice.name}"
            + (f", slinging the {previous.name}" if previous.item_id else ""),
            actor=combatant.name,
            payload={"letter": "e", "weapon": choice.name},
        )
        self._tell_of_the_shield(combatant, previous)

    def change_weapon(self, combatant: CombatantState) -> None:
        """CHANGE WEAPON (m): "Drop current, ready new non-missile" (#780)."""
        choice = policy.best_weapon(combatant, weapons.carried_hand_weapons(combatant))
        if choice is None:
            self.emit(
                "info",
                f"{combatant.name} carries no other hand weapon to change to",
                actor=combatant.name,
            )
            return
        combatant.spare_weapons.remove(choice)
        previous = combatant.weapon
        self._weapon_leaves_hand(combatant, lands_at=combatant.position)
        self._take_up(combatant, choice)
        self.emit(
            "action",
            f"{combatant.name} changes to their {choice.name}"
            + (f", dropping the {previous.name}" if previous.item_id else ""),
            actor=combatant.name,
            payload={"letter": "m", "weapon": choice.name},
        )
        self._tell_of_the_shield(combatant, previous)

    def weapons_in_reach(self, combatant: CombatantState) -> list[GroundWeapon]:
        """Weapons lying in the figure's hex or an adjacent one
        (:func:`.weapons.ground_weapons_in_reach`)."""
        return weapons.ground_weapons_in_reach(self.state, combatant)

    def pick_up_weapon(self, combatant: CombatantState) -> None:
        """PICK UP WEAPON (q): "Drop yours, grab from hex/adjacent" (#780)."""
        in_reach = self.weapons_in_reach(combatant)
        choice = policy.best_weapon(combatant, [lying.weapon for lying in in_reach])
        if choice is None:
            self.emit(
                "info",
                f"{combatant.name} finds no weapon within reach",
                actor=combatant.name,
            )
            return
        lying = next(entry for entry in in_reach if entry.weapon is choice)
        self.state.ground_weapons.remove(lying)
        previous = combatant.weapon
        self._weapon_leaves_hand(combatant, lands_at=combatant.position)
        self._take_up(combatant, choice)
        self.emit(
            "action",
            f"{combatant.name} picks up the {choice.name}"
            + (f", dropping the {previous.name}" if previous.item_id else ""),
            actor=combatant.name,
            payload={
                "letter": "q",
                "weapon": choice.name,
                "from": list(lying.position),
            },
        )
        self._tell_of_the_shield(combatant, previous)

    def sheathe_weapon(self, combatant: CombatantState) -> None:
        """SHEATHE WEAPON (w engaged, x in hand-to-hand): "Sling weapon in
        hand; hands free (takes turn)" (Spencer's ruling of 2026-12-08,
        tarmar-engine #116).

        The weapon in hand goes onto the figure, still carried, at the skill
        it has with it, as READY WEAPON slings one, and its hands are free;
        nothing is readied. A w chosen engaged sheathes as well when an
        enemy has since come into hand-to-hand with the figure; a held
        figure's choice is refused first (#122).
        """
        weapon = combatant.weapon
        if not weapon.item_id or combatant.is_beast:
            self.emit(
                "info",
                f"{combatant.name} has nothing in hand to sheathe",
                actor=combatant.name,
            )
            return
        combatant.weapon_skills[weapon.item_id] = combatant.weapon_skill_level
        combatant.spare_weapons.append(weapon)
        combatant.weapon = weapons.bare_hands(combatant)
        combatant.weapon_skill_level = 0
        self.emit(
            "action",
            f"{combatant.name} sheathes the {weapon.name}",
            actor=combatant.name,
            payload={
                "letter": actions.base_option(combatant.chosen_letter),
                "weapon": weapon.name,
                SHEATHED: True,
            },
        )
        self._tell_of_the_shield(combatant, weapon)

    def drop_prone(self, combatant: CombatantState) -> None:
        """DROP (d): "Go prone or kneeling". Kneeling is not a state the
        engine keeps, so the figure goes prone."""
        combatant.prone = True
        self.emit(
            "action",
            f"{combatant.name} drops prone",
            actor=combatant.name,
            payload={"letter": "d", "prone": True},
        )

    def _step_destination(
        self, combatant: CombatantState, threat: CombatantState
    ) -> tuple[int, int] | None:
        """Where a DISENGAGE (n) or a v steps: the chosen hex while it is
        still next to the figure and clear, else straight back from
        ``threat``, then either flank (:func:`movement.step_away_hex`)."""
        chosen = self._placed_destination(combatant)
        if chosen is not None:
            return chosen
        return movement.step_away_hex(self.state, combatant, threat)

    def disengage_step(self, combatant: CombatantState) -> None:
        """Option n: move one hex instead of attacking.

        "Move 1 hex any direction instead of attack": to the chosen hex, or
        with none, away from the first adjacent enemy (tarmar-engine #20).

        One chosen while engaged, before an enemy came into hand-to-hand with
        the figure, is made as the hand-to-hand DISENGAGE, v: 4d6 ≤ DEX,
        stepping clear on a success and staying in close on a failure
        (:meth:`hth_disengage`; Spencer's ruling 17 of 2026-12-09,
        tarmar-engine #116). One ``info`` event says so first, its payload
        ``{"letter": "n", "stale_choice_became": "v"}``.
        """
        if self.profile.grapple.locks_movement(
            combatant.grappled_by, combatant.grappling
        ):
            # "Escaping": Struggle Free (4d6 <= effective DEX) is the way out
            # of a hold. A plain Disengage must not walk a locked figure out
            # of its place with the hold still standing (#11).
            self.emit(
                "info",
                f"{combatant.name} is locked in a grapple and must "
                "struggle free rather than disengage",
                actor=combatant.name,
            )
            return
        if movement.in_hand_to_hand(self.state, combatant):
            self.emit(
                "info",
                f"{combatant.name} is in hand-to-hand and must break away "
                "to step clear",
                actor=combatant.name,
                payload={
                    "letter": actions.base_option(combatant.chosen_letter),
                    STALE_CHOICE_BECAME: actions.HTH_DISENGAGE_OPTION,
                },
            )
            # The choice is the v from here on, so a hex chosen with it is
            # checked as v's (movement.placement).
            combatant.chosen_letter = actions.HTH_DISENGAGE_OPTION
            self.hth_disengage(combatant)
            return
        adjacent = movement.left_behind(self.state, combatant, actions.DISENGAGE_OPTION)
        if not adjacent:
            return
        threat = adjacent[0]
        destination = self._step_destination(combatant, threat)
        if destination is None:
            self.emit(
                "info",
                f"{combatant.name} has nowhere to disengage to",
                actor=combatant.name,
            )
            return
        start = combatant.position
        # A slower enemy it leaves behind may still strike it (#777).
        combatant.disengaged_from = [enemy.combatant_id for enemy in adjacent]
        combatant.position = destination
        combatant.moved_this_turn = True
        self.emit(
            "movement",
            f"{combatant.name} disengages one hex from {threat.name}",
            actor=combatant.name,
            payload={"from": list(start), "to": list(destination), "gait": "shift"},
        )
        self._part_those_left_behind(combatant)

    # --------------------------------------------------------------- grapple
    def attempt_grapple(self, attacker: CombatantState) -> None:
        """Option o, implemented as "Initiating a Grapple"
        (hand-to-hand-and-grappling.md): the same attack roll as an unarmed
        strike, checked against the Flexible/Snare row instead of Striking,
        with the HTH +4 to the attacker and no weapon skill. A hit holds the
        target in place (:func:`hexes.figure_locked_by_grapple`) rather than
        dealing damage. A natural 20 grapples automatically and stuns the
        target off-balance (no confirm roll — there is no damage to double);
        a natural 1 fumbles onto the grapple-specific table
        (:meth:`apply_grapple_fumble`). A figure holding a weapon that is no
        dagger drops it to its hex first, free, once the attempt is not
        refused (:meth:`_free_hands_to_close`, tarmar-engine #116)."""
        # Options are chosen in Phase 3 and enacted in Phase 5, with
        # everyone's movement in between, so a declared attempt can arrive at
        # a target that stepped away, was felled, or was grabbed by somebody
        # else first. Each refusal says so, the way melee_attack's "charge
        # fell short" line already did, rather than leaving the player a
        # Forecast line and an otherwise empty turn (#14).
        target_id = attacker.chosen_target
        if target_id is None:
            self.emit(
                "info",
                f"{attacker.name} has no one to close on and the grapple "
                "attempt comes to nothing",
                actor=attacker.name,
                payload={"grapple_refused": "no_target"},
            )
            return
        defender = self.state.by_id(target_id)
        if not defender.active or not combat_math.figures_adjacent(attacker, defender):
            self.emit(
                "info",
                f"{attacker.name} could not close on {defender.name} to grapple",
                actor=attacker.name,
                payload={
                    "grapple_refused": "out_of_reach",
                    "target": defender.combatant_id,
                },
            )
            return
        if hexes.figure_locked_by_grapple(attacker.grappled_by, attacker.grappling):
            self.emit(
                "info",
                f"{attacker.name} is already in a hold and cannot grapple "
                f"{defender.name}",
                actor=attacker.name,
                payload={
                    "grapple_refused": "attacker_held",
                    "target": defender.combatant_id,
                },
            )
            return
        if hexes.figure_locked_by_grapple(defender.grappled_by, defender.grappling):
            self.emit(
                "info",
                f"{defender.name} is already held and {attacker.name} "
                "cannot take a grip",
                actor=attacker.name,
                payload={
                    "grapple_refused": "target_held",
                    "target": defender.combatant_id,
                },
            )
            return
        if combat_math.hth_entry_reason(self.state, attacker, defender) is None:
            # "Entering Hand-to-Hand": only against an enemy with its back to
            # a wall, down, slower, attacked from the rear, or agreeing (#823).
            self.emit(
                "info",
                f"{attacker.name} finds no way in to grapple {defender.name}",
                actor=attacker.name,
                payload={
                    "grapple_refused": "no_entry",
                    "target": defender.combatant_id,
                },
            )
            return
        self._free_hands_to_close(attacker)
        self._enter_hth(attacker, defender)
        numbers = combat_math.attack_numbers(
            attacker,
            defender,
            ranged=False,
            weapon_class="Flexible / Snare",
            extra_situational=self.profile.grapple.to_hit_bonus,
            ignore_attacker_skill=True,
            defender_close=movement.in_hand_to_hand(self.state, defender),
        )
        bonus = numbers.bonus - self._action_roll_penalty(attacker)
        record, attack_sequence = self.roll(
            "1d20",
            purpose="grapple attempt",
            actor=attacker.name,
            modifier=bonus,
            target_number=numbers.target_number,
            judge=lambda grab: (
                "natural 20, the hold takes"
                if grab.faces[0] == combat.DIE_FACES
                else "natural 1, fumbled"
                if grab.faces[0] == 1
                else "held"
                if grab.total >= numbers.target_number
                else "slips free"
            ),
        )
        die = record.faces[0]
        if die == combat.DIE_FACES:
            # The hold is reported before it is established, so whatever
            # taking hold brings about (a craft lost, tarmar-engine #77) is
            # logged after the hold that caused it.
            self.emit(
                "action",
                f"{attacker.name} grapples {defender.name} with a natural 20 "
                f"— {defender.name} is briefly stunned off-balance",
                actor=attacker.name,
                payload={
                    "target": defender.combatant_id,
                    "outcome": "critical grapple",
                    "attack_roll": attack_sequence,
                },
            )
            self._establish_grapple(attacker, defender)
            defender.off_balance = True
            return
        if die == 1:
            fumble_record, _sequence = self.roll(
                "1d6", purpose="fumble", actor=attacker.name
            )
            self.emit(
                "action",
                f"{attacker.name} fumbles the grapple attempt on {defender.name}",
                actor=attacker.name,
                payload={
                    "target": defender.combatant_id,
                    "outcome": "fumble",
                    "attack_roll": attack_sequence,
                },
            )
            self.apply_grapple_fumble(
                attacker, combat.fumble_result(fumble_record.faces[0])
            )
            return
        hit = die + bonus >= numbers.target_number
        if hit:
            # Reported before it is established, as the natural 20 is.
            self.emit(
                "action",
                f"{attacker.name} grapples and holds {defender.name}",
                actor=attacker.name,
                payload={
                    "target": defender.combatant_id,
                    "outcome": ATTACK_HIT,
                    "attack_roll": attack_sequence,
                },
            )
            self._establish_grapple(attacker, defender)
        else:
            self.emit(
                "action",
                f"{attacker.name} fails to grapple {defender.name}",
                actor=attacker.name,
                payload={
                    "target": defender.combatant_id,
                    "outcome": ATTACK_MISS,
                    "attack_roll": attack_sequence,
                },
            )

    def apply_grapple_fumble(self, attacker: CombatantState, detail: dict) -> None:
        """The §7 fumble subtable, reworded by "Initiating a Grapple" for a
        bare-handed grapple attempt: off-balance is unchanged, "drop weapon"
        becomes ending up prone, and "weapon takes stress" becomes
        off-balance instead — there is no weapon to lose or break."""
        key = detail["key"]
        if key == "drop_weapon":
            attacker.prone = True
            message = f"{attacker.name} overextends and ends up prone"
        else:  # off_balance or weapon_stress -> off-balance
            attacker.off_balance = True
            message = f"{attacker.name} overextends and is off-balance"
        self.emit(
            "status",
            message,
            actor=attacker.name,
            payload={"fumble": key},
        )

    @staticmethod
    def _enter_hth(first: CombatantState, second: CombatantState) -> None:
        """The pair is in hand-to-hand from now until they part (#867)."""
        if second.combatant_id not in first.hth_with:
            first.hth_with.append(second.combatant_id)
        if first.combatant_id not in second.hth_with:
            second.hth_with.append(first.combatant_id)

    def _leave_hand_to_hand(self, combatant: CombatantState) -> None:
        """The figure and every partner part: a v DISENGAGE or a Struggle
        Free that succeeds (special-combat-situations.md, "From HTH")."""
        for other_id in combatant.hth_with:
            other = self.state.by_id(other_id)
            if combatant.combatant_id in other.hth_with:
                other.hth_with.remove(combatant.combatant_id)
        combatant.hth_with = []

    def _establish_grapple(
        self, attacker: CombatantState, defender: CombatantState
    ) -> None:
        """A grapple takes hold: the attacker holds the defender from now
        until the grapple ends.

        A craft standing on the figure held ends here, with no roll (house
        reading ``what_else_breaks_a_craft``): the working is lost
        (:meth:`_lose_working`, :attr:`~.magic.CastingEnding.GRAPPLED`).
        """
        attacker.grappling = defender.combatant_id
        defender.grappled_by = attacker.combatant_id
        if defender.crafting is not None:
            self._lose_working(defender, CastingEnding.GRAPPLED)

    def _end_grapple(
        self,
        grappler: CombatantState,
        grapplee: CombatantState,
        *,
        message: str,
        actor_name: str,
        told: Mapping[str, object] | None = None,
    ) -> None:
        """End a hold and say so: the one way it ends, whatever ended it.
        ``told`` is the roll that did (:func:`told_by`), or ``None`` where
        none did.

        Neither figure forces a retreat, or is forced into one, for the rest
        of the turn (``CombatantState.hold_ended_this_turn``, tarmar-studio
        #372).
        """
        grappler.grappling = None
        grapplee.grappled_by = None
        grappler.hold_ended_this_turn = grapplee.hold_ended_this_turn = True
        self.emit(
            "status",
            message,
            actor=actor_name,
            payload={
                "grapple_ended": True,
                "grappler": grappler.combatant_id,
                "grapplee": grapplee.combatant_id,
                **(told or {}),
            },
        )

    def _release_grapples_involving(self, combatant: CombatantState) -> None:
        """End every hold ``combatant`` is part of, as captor or as captive.

        hand-to-hand-and-grappling.md locks both sides "in place, side by
        side, until the grapple ends" and publishes no case in which a figure that
        has left the fight keeps holding, or keeps being held. Called
        wherever a combatant stops being ``active`` — unconsciousness and
        death — so a hold never outlives one of its two parties (#11).
        """
        held_id = combatant.grappling
        if held_id is not None:
            held = self.state.by_id(held_id)
            self._end_grapple(
                combatant,
                held,
                message=f"{combatant.name} can hold {held.name} no longer; "
                "the grapple ends",
                actor_name=combatant.name,
            )
        captor_id = combatant.grappled_by
        if captor_id is not None:
            captor = self.state.by_id(captor_id)
            self._end_grapple(
                captor,
                combatant,
                message=f"{captor.name} no longer holds {combatant.name}; "
                "the grapple ends",
                actor_name=captor.name,
            )

    def _escape_roll(
        self, combatant: CombatantState, *, made: str, failed: str
    ) -> tuple[bool, dict[str, object]]:
        """The HTH DISENGAGE roll, "Roll 4d6 ≤ DEX": whether it was made,
        and the roll for the line that says so (:func:`told_by`).

        Struggle Free uses "the same roll as a plain HTH Disengage". The DEX
        is effective: injury-thresholds-death.md's -1/-2 band (#296) and an
        off-balance figure's −2 on this action (#811) come off it.
        """
        effective_dex = combatant.adjusted_dexterity - self._action_roll_penalty(
            combatant
        )
        record, _sequence = self.roll(
            "4d6",
            purpose="escape",
            actor=combatant.name,
            target_number=effective_dex,
            versus="DEX",
            roll_under=True,
            judge=lambda attempt: failed if attempt.total > effective_dex else made,
        )
        escaped = record.total <= effective_dex
        return escaped, told_by(record, made if escaped else failed)

    def grapple_struggle_free(self, combatant: CombatantState) -> None:
        """Struggle Free (letter v): "the same roll as a plain HTH
        Disengage" — 4d6 <= effective DEX. Success stands the figure up and
        moves it to an adjacent empty hex (the chosen one, tarmar-engine #20);
        failure leaves it held."""
        grappler_id = combatant.grappled_by
        if grappler_id is None:
            return
        grappler = self.state.by_id(grappler_id)
        escaped, told = self._escape_roll(
            combatant, made="struggles free", failed="still held"
        )
        if not escaped:
            self.emit(
                "info",
                f"{combatant.name} fails to struggle free and remains held",
                actor=combatant.name,
                payload=told,
            )
            return
        destination = self._step_destination(combatant, grappler)
        if destination is not None:
            combatant.position = destination
            combatant.moved_this_turn = True
        combatant.prone = False
        # "the same roll as a plain HTH Disengage", and the same outcome: out
        # of hand-to-hand with every partner, stepped clear or not (#19).
        self._leave_hand_to_hand(combatant)
        self._end_grapple(
            grappler,
            combatant,
            message=f"{combatant.name} struggles free of {grappler.name}"
            + ("" if destination is not None else " but has nowhere to step to"),
            actor_name=combatant.name,
            told=told,
        )

    def hth_disengage(self, combatant: CombatantState) -> None:
        """DISENGAGE (v) from hand-to-hand outside a grapple (tarmar-engine #19).

        special-combat-situations.md, "From HTH (option v)": "Roll 4d6 ≤
        DEX", "Success: stand up and move to adjacent empty hex", "Failure:
        remain in HTH". The hex is the chosen one, else straight back from
        the first partner. A success leaves hand-to-hand with every partner,
        even with no clear hex to step to (coordinator's ruling under the
        standing rule; Spencer may overrule).
        """
        partners = movement.left_behind(
            self.state, combatant, actions.HTH_DISENGAGE_OPTION
        )
        if not partners:
            self.emit(
                "info",
                f"{combatant.name} is no longer in hand-to-hand and has "
                "nothing to disengage from",
                actor=combatant.name,
            )
            return
        escaped, told = self._escape_roll(
            combatant, made="breaks away", failed="still in"
        )
        if not escaped:
            self.emit(
                "info",
                f"{combatant.name} fails to disengage and remains in hand-to-hand",
                actor=combatant.name,
                payload=told,
            )
            return
        start = combatant.position
        destination = self._step_destination(combatant, partners[0])
        if destination is not None:
            combatant.position = destination
            combatant.moved_this_turn = True
        combatant.prone = False
        self._leave_hand_to_hand(combatant)
        names = combat_math.listed_text(partner.name for partner in partners)
        self.emit(
            "movement" if destination is not None else "status",
            f"{combatant.name} disengages from hand-to-hand with {names}"
            + (
                f" and steps {hexes.step_text(start, destination)}"
                if destination is not None
                else " but has nowhere to step to"
            ),
            actor=combatant.name,
            payload={
                "from": list(start),
                "to": list(combatant.position),
                "gait": "shift",
                HTH_ENDED: [partner.combatant_id for partner in partners],
                **told,
            },
        )

    def grapple_strike_back(self, combatant: CombatantState) -> None:
        """Strike Back (letter t): "a normal unarmed strike (or dagger, if
        already drawn) against your captor, at the same HTH +4 both of you
        already have." Full crit/fumble resolution via :meth:`resolve_attack`
        — with the drawn dagger and its own Weapon skill when one is in hand
        (#822), bare-handed otherwise. A held figure holding any other weapon
        drops it to its hex, free, first, and strikes bare-handed
        (:meth:`_free_hands_to_close`; Spencer's ruling of 2026-12-08,
        tarmar-engine #116)."""
        grappler_id = combatant.grappled_by
        if grappler_id is None:
            return
        grappler = self.state.by_id(grappler_id)
        if not grappler.active:
            # A captor who was felled earlier in this phase is holding
            # nobody; end the stale hold rather than swinging at a body (#11).
            self._release_grapples_involving(grappler)
            return
        self._free_hands_to_close(combatant)
        self.resolve_attack(
            combatant,
            grappler,
            ranged=False,
            weapon_override=(
                None
                if weapons.has_short_weapon(combatant)
                else weapons.bare_hands(combatant)
            ),
            extra_situational=self.profile.grapple.to_hit_bonus,
            verb="strikes back at",
        )

    def hth_strike(self, combatant: CombatantState) -> None:
        """HTH ATTACK (t) outside a grapple (#815).

        hand-to-hand-and-grappling.md: bare-handed fighting happens "only
        ... once you and an enemy share the tight, in-close range HTH
        requires", entered only under one of "Entering Hand-to-Hand"'s
        conditions (#823). The strike takes the HTH +4, no Weapon skill
        bare-handed ("there is no bare-hands entry in the skill catalog"),
        and a dagger's own skill if one is in hand. A figure holding any
        other weapon drops it to its hex, free, once an entry condition
        admits the strike (:meth:`_free_hands_to_close`; Spencer's rulings
        of 2026-12-08, tarmar-engine #116, which replace #19's punch beside
        the weapon).
        """
        target = None
        if combatant.chosen_target is not None:
            candidate = self.state.by_id(combatant.chosen_target)
            if candidate.active:
                target = candidate
        if target is None:
            self.emit(
                "info",
                f"{combatant.name} has no one in reach to close with",
                actor=combatant.name,
            )
            return
        if combat_math.hth_entry_reason(self.state, combatant, target) is None:
            self.emit(
                "info",
                f"{combatant.name} finds no way in close to {target.name}",
                actor=combatant.name,
                payload={"hth_refused": True, "target": target.combatant_id},
            )
            return
        # Hand-to-hand needs free hands or a dagger in hand: another weapon
        # is dropped first, free (Spencer's rulings of 2026-12-08,
        # tarmar-engine #116).
        self._free_hands_to_close(combatant)
        self._enter_hth(combatant, target)
        self.face_towards(combatant, target.position)
        # Inside hand-to-hand "both combatants get +4": the struck figure's
        # own HTH strike (t) back takes it too, with no entry condition
        # needed, made as this one is, its weapon dropped first; or it swings
        # the weapon it keeps at range zero, −4 (ATTACK, j).
        self.resolve_attack(
            combatant,
            target,
            ranged=False,
            weapon_override=(
                None
                if weapons.has_short_weapon(combatant)
                else weapons.bare_hands(combatant)
            ),
            extra_situational=self.profile.grapple.to_hit_bonus,
            verb="closes and strikes",
        )

    def step_inside(self, combatant: CombatantState) -> None:
        """STEP INSIDE (y): get inside the longer weapon of an enemy beside
        the figure, into hand-to-hand, with no attack of its own.

        special-combat-situations.md, "Stepping Inside" (Spencer's direction
        of 2026-12-15, tarmar-studio #369): the enemy makes one free melee
        attack first, at weapon's length, and keeps its own action; a blow
        that does damage stops the figure there, and otherwise the two are in
        hand-to-hand. :func:`.movement.why_no_free_strike` says when there is
        no such attack, and the figure is simply inside.

        The choice was made in Phase 3, so it is checked again here: the
        enemy may have died or moved off, changed its weapon, or come into
        hand-to-hand first. Each refusal is an ``info`` event whose payload
        carries ``step_inside_refused`` (``"no_target"``, ``"out_of_reach"``,
        ``"already_inside"`` or ``"not_longer"``). The outcome is an
        ``action`` event whose payload's ``stepped_inside`` is true or false,
        with ``no_free_strike``, the reason, when none was made.
        """
        if combatant.chosen_target is None:
            self._refuse_step_inside(
                combatant, "no_target", "has no one to step inside of"
            )
            return
        target = self.state.by_id(combatant.chosen_target)
        refusal = self._step_inside_refusal(combatant, target)
        if refusal is not None:
            self._refuse_step_inside(combatant, *refusal)
            return
        # It comes in facing the enemy, unless turning would swing a body more
        # than a hex long out of its reach.
        turned = hexes.footprint(
            combatant.position,
            hexes.direction_towards(combatant.position, target.position),
            combatant.size_hexes,
        )
        if hexes.figures_adjacent(turned, target.footprint):
            self.face_towards(combatant, target.position)
        # Named before the free attack, whose fumble may drop or break it.
        reach = f"{target.name}'s {target.weapon.name}"
        unopposed = movement.why_no_free_strike(self.state, target, combatant)
        stopped = unopposed is None and self._free_strike(target, combatant)
        if not combatant.active:
            return  # the blow's own events say what became of it
        payload: dict[str, object] = {
            "letter": actions.STEP_INSIDE_OPTION,
            "target": target.combatant_id,
            "stepped_inside": not stopped,
        }
        if stopped:
            message = f"{combatant.name} is stopped by the blow, outside {reach}"
        else:
            self._enter_hth(combatant, target)
            message = f"{combatant.name} steps inside {reach}, into hand-to-hand"
        if unopposed is not None:
            payload["no_free_strike"] = unopposed
            message += f": no free attack, for {target.name} {unopposed}"
        self.emit("action", message, actor=combatant.name, payload=payload)

    def _refuse_step_inside(
        self, combatant: CombatantState, code: str, words: str
    ) -> None:
        """Say in the log that a STEP INSIDE came to nothing, and why."""
        self.emit(
            "info",
            f"{combatant.name} {words}",
            actor=combatant.name,
            payload={
                "letter": actions.STEP_INSIDE_OPTION,
                "step_inside_refused": code,
                "target": combatant.chosen_target,
            },
        )

    @staticmethod
    def _step_inside_refusal(
        combatant: CombatantState, target: CombatantState
    ) -> tuple[str, str] | None:
        """Why the figure's STEP INSIDE at ``target`` comes to nothing as the
        board stands, as the ``step_inside_refused`` code and the words that
        follow its name; ``None`` when it may be made."""
        if not target.alive:
            return "no_target", f"has no one to step inside of: {target.name} is dead"
        if not combat_math.figures_adjacent(combatant, target):
            return "out_of_reach", f"is too far from {target.name} to step inside"
        if target.combatant_id in combatant.hth_with:
            return "already_inside", f"is in hand-to-hand with {target.name} already"
        if not weapons.is_longer(target, combatant):
            if weapons.length_in_hand(target) is None:
                why = f"{target.name} has no melee weapon to step inside of"
            elif weapons.length_in_hand(combatant) is None:
                why = f"the {combatant.weapon.name} is no melee weapon"
            else:
                why = f"{target.name} does not have the longer weapon"
            return "not_longer", f"cannot step inside: {why}"
        return None

    def _free_strike(self, striker: CombatantState, stepper: CombatantState) -> bool:
        """The one free melee attack of the turn at a figure stepping inside
        the striker's longer weapon, and whether it did damage.

        An ordinary blow at weapon's length that takes nothing from the
        striker's own turn: its action is still to come or already taken, an
        off-balance −2 it owes waits for that action, and its chosen target
        stays. The damage counts for Forced Retreat as any blow's does.
        """
        striker.free_strike_made_this_turn = True
        hits_before = stepper.hits_this_turn
        wielded = striker.weapon
        self.emit(
            "info",
            f"{striker.name} gets a free attack as {stepper.name} steps in",
            actor=striker.name,
            payload={"free_strike": True, "target": stepper.combatant_id},
        )
        self.resolve_attack(striker, stepper, ranged=False)
        if not weapons.has_melee_weapon(striker):
            striker.weapon_lost_this_turn = wielded.name
        return stepper.hits_this_turn > hits_before

    def draw_dagger(self, combatant: CombatantState) -> None:
        """DRAW DAGGER (u): "Roll 3d6 ≤ DEX to ready dagger" (#822), for a
        figure in hand-to-hand; whatever it held falls to its hex.

        A held figure draws nothing: hand-to-hand-and-grappling.md says it
        cannot "ready a new weapon", and strikes back with a dagger only "if
        already drawn" (tarmar-engine #102). Its menu does not offer the
        draw, and :meth:`_refused_in_a_grapple` refuses it in the log, as
        it refuses every option outside a held figure's menu. Which dagger,
        and whether there is one to draw, is
        :func:`.weapons.dagger_to_draw`'s reading, the menu's own. A failed
        roll leaves the dagger where it is carried and the hand as it was.
        """
        dagger = weapons.dagger_to_draw(combatant)
        if dagger is None:
            self.emit(
                "info",
                f"{combatant.name} has no dagger to draw",
                actor=combatant.name,
            )
            return
        effective_dex = combatant.adjusted_dexterity - self._action_roll_penalty(
            combatant
        )
        fumbled = "fumbles the draw"
        drawn = "draws it"
        record, _sequence = self.roll(
            "3d6",
            purpose="draw dagger",
            actor=combatant.name,
            target_number=effective_dex,
            versus="DEX",
            roll_under=True,
            judge=lambda draw: fumbled if draw.total > effective_dex else drawn,
        )
        if record.total > effective_dex:
            self.emit(
                "info",
                f"{combatant.name} fails to draw the {dagger.name}",
                actor=combatant.name,
                payload=told_by(record, fumbled),
            )
            return
        combatant.spare_weapons.remove(dagger)
        previous = combatant.weapon
        self._weapon_leaves_hand(combatant, lands_at=combatant.position)
        self._take_up(combatant, dagger)
        self.emit(
            "action",
            f"{combatant.name} draws the {dagger.name}",
            actor=combatant.name,
            payload={
                "letter": "u",
                "weapon": dagger.name,
                **told_by(record, drawn),
            },
        )
        self._tell_of_the_shield(combatant, previous)

    def grapple_squeeze(self, combatant: CombatantState) -> None:
        """Squeeze: the grappler's bare-handed strike on the held target,
        "using the same Bare-Handed Damage table and armour stops as any
        unarmed strike. The target gets no Dodge/Defend bonus against it —
        they're already held.\""""
        target_id = combatant.grappling
        if target_id is None:
            return
        target = self.state.by_id(target_id)
        if not target.active:
            # A target felled earlier in this phase is out of the fight; end
            # the stale hold rather than squeezing a body every turn (#11).
            self._release_grapples_involving(target)
            return
        # Spencer ruled that Squeeze ignores every defence: Dodge and Defend,
        # as the page says, and the DEX dodge, the shield, the Shield spell
        # and Blur (tarmar-studio #372, D17).
        self.resolve_attack(
            combatant,
            target,
            ranged=False,
            weapon_override=weapons.bare_hands(combatant),
            extra_situational=self.profile.grapple.to_hit_bonus,
            ignore_defender_bonuses=True,
            verb="squeezes",
        )

    def cast_spell(self, combatant: CombatantState) -> None:
        """Phase 5's CAST SPELL: the casting roll, then the spell's effect.

        With the profile's injected :class:`~.magic.MagicRules` two more
        hooks run, in this order, between the casting roll and the effect:
        the casting success tier (:meth:`_casting_success_tier`) and a pushed
        cast's Control Roll (:meth:`_push_control_roll`). Their bonuses add
        to the spell's rolled effect. With injected Channel rules the mana
        the casting puts against Channel (its whole mana, or for a kind of
        magic that leaves the cost out the mana past the cost,
        :meth:`.magic.ChannelRules.counted_mana`) must lie within the
        caster's Channel for the spell (:meth:`.magic.MagicRules.
        cast_within_channel`), and the cast names the Channel it used. With
        injected Borrowing rules a cast the caster chose to borrow for, and
        cannot afford, empties the pool and adds the shortfall to its debt
        when the cast pays; after the spell has resolved, whatever became of
        it, the caster makes the debt roll (:meth:`_debt_roll`). A Game Master may
        have lifted Channel or Push's own cap for the caster
        (``CombatantState.lifted_magic_bounds``): the cast may then go past
        it, still names the Channel, and lists each lifted bound it went past
        under :data:`~.magic.LIFTED_BOUNDS_KEY`. With injected
        Counterspell rules, a cast the caster can pay for first meets every
        counter declared against it (:meth:`_oppose_cast`), before the
        casting roll: countered, the spell makes no casting roll, its whole
        mana is paid (borrowing included, and the debt roll follows), and the
        caster may press it again on a later turn. With no ``MagicRules``
        none of these runs and a cast logs exactly what it always has.

        With injected True Magic rules the caster's choice may mark the cast
        a True cast (``CombatantState.chosen_true_cast``): of a spell it
        knows or the same rung of another element's ladder
        (:meth:`.magic.MagicRules.true_castable`), instant as any cast is,
        deriving its Channel by the True kind, and making the spell's
        ordinary casting roll (house reading
        ``true_cast_rolls_the_spells_own_roll``). Casting it deeper is a
        push, with Push's Control Roll and bonus, and each point pushed
        drains its caster once the casting is done (:meth:`_take_drain`).

        A player may aim the cast at a hex in place of a figure
        (``CombatantState.chosen_target_hex``, tarmar-studio #365). One the
        spell may not name is refused in the log (:meth:`_aim_refused`): no
        cast is made, and nothing is spent. So is a Heal named for a figure
        it may not be put on (:meth:`_recipient_refused`).

        The checks are made here. The guard on where a figure may cast
        (:meth:`_cast_blocked`) and the casting itself, from the counter to
        the debt roll (:meth:`_roll_and_resolve`), are the pieces a working
        shares.

        Raises:
            KeyError: for a spell the catalog does not hold, the cast's or,
                with a familiarity bonus injected, one a countering defender
                knows (:meth:`_oppose_cast`).
            ValueError: for a working, which is crafted and never cast, a
                generic counter, which is learned and never
                cast (house reading
                ``generic_counter_is_learned_never_cast``; the menu offers
                none), a push or a borrowing the profile's rules do not
                allow, a casting past the caster's Channel for the spell or a
                push past the cap where neither is lifted for the caster, a
                push below 0, a borrowing past the injected debt cap, or a True cast the
                caster may not make (:meth:`_check_true_cast`).
        """
        magic = self.profile.magic
        spell = spell_for(combatant.chosen_spell, magic)
        if is_working_key(spell.key):
            raise ValueError(
                f"{combatant.name} casts {spell.name}, a working, which is "
                "crafted and never cast"
            )
        if spell.generic_counter:
            raise ValueError(
                f"{combatant.name} casts {spell.name}, a generic counter, which "
                "is learned and never cast"
            )
        true_cast = combatant.chosen_true_cast
        if true_cast:
            self._check_true_cast(combatant, spell)
        self._check_borrow(combatant, spell, combatant.chosen_borrow)
        push_mana = combatant.chosen_push_mana
        self._check_push(combatant, spell, push_mana)
        cost = casting_mana(spell, push_mana)
        # The kind of magic the cast names for its Channel: none for a recipe
        # cast, which derives by the spell's own.
        kind = None if magic is None else magic.cast_kind(spell, true_cast=true_cast)
        channel_used = self._channel_used(combatant, spell, kind)
        # What the cast would borrow: the shortfall, when the caster chose to.
        shortfall = max(0, cost - combatant.mana) if combatant.chosen_borrow else 0
        self._check_within_channel(
            combatant, spell, push_mana, kind=kind, borrows=shortfall > 0, deed="casts"
        )
        # The bounds a Game Master lifted that this cast goes past
        # (tarmar-studio #37), for the payload.
        lifted_past = (
            ()
            if magic is None
            else magic.lifted_bounds_passed(combatant, spell, push_mana, kind=kind)
        )
        if self._aim_refused(combatant) or self._recipient_refused(combatant, spell):
            return
        if self._cast_blocked(combatant, spell):
            return
        if combatant.mana < cost and not shortfall:
            self._log_lacks_mana(combatant, spell, push_mana)
            return
        self._check_debt_cap(combatant, spell, shortfall)
        self._free_hands_to_cast(
            combatant, spell, purpose="cast", payload_key=DROPPED_TO_CAST
        )
        self._roll_and_resolve(
            combatant,
            spell,
            push_mana=push_mana,
            target_id=combatant.chosen_target,
            target_hex=self._aimed_hex(combatant),
            true_cast=true_cast,
            roll_target=attribute_score(combatant, spell.attribute),
            versus=spell.attribute,
            shortfall=shortfall,
            craft=None,
            channel_used=channel_used,
            lifted_past=lifted_past,
        )

    def _aim_refused(self, caster: CombatantState) -> bool:
        """Is the chosen option aimed at a hex it may not name: a cast or a
        craft at one :func:`.policy.aim_refusal` refuses, or any other option
        at any hex? The refusal is logged here, and the caller takes no
        action. A cast the log refused falls back on no other target, nor an
        attack on the nearest enemy: the player named this hex and no
        figure."""
        named = caster.chosen_target_hex
        if named is None:
            return False
        target_hex = self._aimed_hex(caster)
        if actions.base_option(caster.chosen_letter) in policy.AIMING_OPTIONS:
            reason = policy.aim_refusal(self.state, caster, caster.chosen_spell, named)
        else:
            reason = policy.ONLY_SPELLS_AIM
        if reason is None:
            return False
        payload: dict[str, object] = {
            "spell": caster.chosen_spell,
            "target_hex_refused": None,
            "reason": reason,
        }
        where = "at that"
        if target_hex is not None:
            where = hexes.aimed_hex_text(caster.position, target_hex, preposition="at")
            payload["target_hex_refused"] = list(target_hex)
            payload["bearing"] = hexes.bearing(caster.position, target_hex).payload()
        self.emit(
            "info",
            f"{caster.name} cannot aim {where}: {reason}",
            actor=caster.name,
            payload=payload,
        )
        return True

    def _check_true_cast(self, caster: CombatantState, spell: Spell) -> None:
        """Refuse a True cast its caster may not make. The menu offers none
        of these, so each is a caller's error.

        Raises:
            ValueError: with no True Magic rules injected, for a caster with
                no level in the True skill, or for a spell that is neither
                one the caster knows nor the same rung of another element's
                ladder (:meth:`.magic.MagicRules.true_castable`).
        """
        magic = self._rules_of_true_mage(caster, f"True casts {spell.name}")
        if spell not in magic.true_castable(caster):
            raise ValueError(
                f"{caster.name} True casts {spell.name}, which is neither a "
                "spell they know nor the same rung of another element's ladder"
            )

    def _rules_of_true_mage(self, caster: CombatantState, deed: str) -> MagicRules:
        """The injected magic rules, for a caster doing what only a figure
        with a level in the True skill may.

        Args:
            caster: The caster.
            deed: What it does, as the refusal says it ("True casts Fire
                Missile").

        Raises:
            ValueError: with no True Magic rules injected, or for a caster
                with no level in the True skill.
        """
        magic = self.profile.magic
        true_magic = self._true_magic_rules(caster)
        if magic is None or magic.true_level(caster) <= 0:
            raise ValueError(
                f"{caster.name} {deed} with no level in {true_magic.skill_label}"
            )
        return magic

    def _check_borrow(self, caster: CombatantState, spell: Spell, borrow: bool) -> None:
        """Refuse a borrowing the profile has no rules for: the one check,
        for a cast and for a craft.

        Raises:
            ValueError: for a casting that would borrow with no Borrowing
                rules injected.
        """
        magic = self.profile.magic
        if borrow and (magic is None or magic.borrowing is None):
            raise ValueError(
                f"{caster.name} borrows mana for {spell.name} "
                f"but the {self.profile.name!r} profile has no Borrowing rules"
            )

    def _check_push(self, caster: CombatantState, spell: Spell, push_mana: int) -> None:
        """Refuse a push the injected rules do not allow: the one check, for
        a cast and for a craft.

        Raises:
            ValueError: for a push below 0, which no rule allows and no Game
                Master's lifting reaches (a push of -1 would cast a 1-mana
                spell for nothing, tarmar-engine #78); for a push with no
                Push rules injected, of a spell they give no push effect, or
                past Push's own cap where a Game Master has not lifted it for
                the caster.
        """
        if push_mana < 0:
            raise ValueError(
                f"{caster.name} cannot push {push_mana} mana into {spell.name}; "
                "a push is never less than 0"
            )
        if not push_mana:
            return
        magic = self.profile.magic
        if magic is None or magic.push is None:
            raise ValueError(
                f"{caster.name} pushes {push_mana} mana into {spell.name} "
                f"but the {self.profile.name!r} profile has no Push rules"
            )
        if not magic.push.can_push(spell):
            raise ValueError(
                f"{caster.name} pushes {spell.name}, which the injected "
                f"rules give no push effect"
            )
        cap_lifted = bound_lifted(caster, PUSH_CAP)
        if not magic.push.within_cap(push_mana, cap_lifted=cap_lifted):
            raise ValueError(
                f"{caster.name} pushes {push_mana} mana into "
                f"{spell.name}; the cap is {magic.push.max_push_mana}"
            )

    def _channel_used(
        self, caster: CombatantState, spell: Spell, kind: str | None
    ) -> tuple[int, str] | None:
        """The caster's Channel for a casting and the kind of magic it is
        derived by, as the casting's events name them; ``None`` with no
        Channel rules injected.

        Args:
            caster: The caster.
            spell: The spell cast.
            kind: The kind the casting names
                (:meth:`.magic.MagicRules.cast_kind`), or ``None`` for the
                spell's own.
        """
        magic = self.profile.magic
        if magic is None or magic.channel is None:
            return None
        return (
            magic.channel.channel_for(caster, spell, kind),
            magic.channel.kind_for(spell, kind),
        )

    def _check_within_channel(
        self,
        caster: CombatantState,
        spell: Spell,
        push_mana: int,
        *,
        kind: str | None,
        borrows: bool,
        deed: str,
    ) -> None:
        """Refuse a casting past the caster's Channel for it
        (:meth:`.magic.MagicRules.cast_within_channel`): the one check, for a
        cast and for a craft.

        The refusal names the mana the casting puts against Channel
        (:meth:`.magic.ChannelRules.counted_mana`): its whole mana, or the
        mana past its cost for a kind of magic that leaves the cost out. A
        borrowing refused with Channel lifted names its whole mana and the
        lifted bound it is past.

        Args:
            caster: The caster.
            spell: The spell cast.
            push_mana: The mana pushed past the spell's cost.
            kind: The kind the casting names, or ``None`` for the spell's
                own.
            borrows: Does the casting borrow (its mana past the purse)?
            deed: What the caster does, as the refusal says it ("casts").

        Raises:
            ValueError: for a casting past Channel where a Game Master has
                not lifted it for the caster.
        """
        magic = self.profile.magic
        # With no Channel rules every casting is within Channel.
        if (
            magic is None
            or magic.channel is None
            or magic.cast_within_channel(
                caster, spell, push_mana, borrowing=borrows, kind=kind
            )
        ):
            return
        channel = magic.channel_for(caster, spell, kind)
        whole_mana = casting_mana(spell, push_mana)
        if bound_lifted(caster, CHANNEL):
            # Lifted, only a borrowing with no debt cap is refused. A bound
            # that is the Channel itself (no mana, a kind counting the cost)
            # is named as the Channel alone, as before v0.9.24.
            bound = magic.channel_bound(caster, spell, borrowing=borrows, kind=kind)
            spent = f"{whole_mana} mana"
            borrowing_note = (
                "" if bound == channel else f", which lets them borrow to {bound}"
            )
        else:
            counted = magic.channel.counted_mana(spell, push_mana, kind)
            spent = (
                f"{counted} mana"
                if counted == whole_mana
                else f"{counted} mana past its cost"
            )
            borrowing_note = ""
        raise ValueError(
            f"{caster.name} {deed} {spell.name} with {spent}; "
            f"their Channel for it is {channel}{borrowing_note}"
        )

    def _check_debt_cap(
        self, caster: CombatantState, spell: Spell, shortfall: int
    ) -> None:
        """Refuse a borrowing that would take the caster's debt past the
        injected cap: the one check, for a cast and for a craft.

        Args:
            caster: The caster.
            spell: The spell cast.
            shortfall: What the casting would borrow.

        Raises:
            ValueError: for a debt past the cap.
        """
        magic = self.profile.magic
        if not shortfall or magic is None or magic.borrowing is None:
            return
        cap = magic.borrowing.max_debt
        if cap is not None and caster.debt + shortfall > cap:
            raise ValueError(
                f"{caster.name} borrows {shortfall} mana for {spell.name} "
                f"owing {caster.debt}; the debt cap is {cap}"
            )

    def _log_lacks_mana(
        self, caster: CombatantState, spell: Spell, push_mana: int
    ) -> None:
        """Log a casting its caster cannot pay for and did not choose to
        borrow for: no error, and nothing is cast or begun."""
        pushed_note = f" pushed with {push_mana} more" if push_mana else ""
        self.emit(
            "info",
            f"{caster.name} lacks the mana for {spell.name}{pushed_note}",
            actor=caster.name,
        )

    def _names_of(self, combatant_ids: Iterable[int]) -> str:
        """The named combatants as a log line lists them, in the order given."""
        return combat_math.listed_text(
            self.state.by_id(combatant_id).name for combatant_id in combatant_ids
        )

    def _free_hands_to_cast(
        self, caster: CombatantState, spell: Spell, *, purpose: str, payload_key: str
    ) -> None:
        """Drop the weapon in hand, free, to cast in hand-to-hand.

        The HTH table: "CAST SPELL — Hands free (a weapon in hand drops,
        free) or no-gesture spell" (tarmar-engine #19). Spencer's ruling of
        2026-12-08 (tarmar-engine #116): a caster in hand-to-hand with a
        weapon in hand (a dagger too) casting a spell it needs its hands for
        (:func:`.policy.casting_drops_the_weapon`) drops the weapon to its
        hex, free, and casts; the same for a working begun or crafted on.
        The one place a cast, a new craft and a craft's continuation free
        their hands; a cast that is refused or not paid for drops nothing.

        Args:
            caster: The caster.
            spell: The spell or working.
            purpose: What it drops the weapon to do, ending the line: "cast".
            payload_key: :data:`DROPPED_TO_CAST` or :data:`DROPPED_TO_CRAFT`.
        """
        if policy.drops_its_weapon_to_cast(self.state, caster, spell.key):
            self._drop_weapon_free(caster, purpose=purpose, payload_key=payload_key)

    def _cast_blocked(self, caster: CombatantState, spell: Spell) -> bool:
        """Is the caster where it may not cast this spell? The refusal is
        logged here.

        The one guard on a grapple, for a cast and for a working alike. A
        spell the caster has no mastery of reads at level 1 and is refused
        in a grapple. Hand-to-hand refuses nothing: a weapon in hand is
        dropped, free (:meth:`_free_hands_to_cast`; Spencer's ruling of
        2026-12-08, tarmar-engine #116).

        Returns:
            Whether the casting is refused.
        """
        if self.profile.grapple.locks_movement(
            caster.grappled_by, caster.grappling
        ) and not policy.grapple_allows_casting(caster, spell.key):
            # hand-to-hand-and-grappling.md: in a grapple, "Spellcasting is
            # limited to a spell you can cast with no hand gestures and no
            # verbal component — Spell Mastery level 2 and 3 respectively"
            # (#821; both, so level 3 — coordinator's ruling, Spencer may
            # overrule).
            self.emit(
                "info",
                f"{caster.name} is locked in a grapple and cannot cast "
                f"{spell.name} without gestures and words",
                actor=caster.name,
            )
            return True
        return False

    def _roll_and_resolve(
        self,
        caster: CombatantState,
        spell: Spell,
        *,
        push_mana: int,
        target_id: int | None,
        true_cast: bool,
        roll_target: int,
        versus: str,
        shortfall: int,
        craft: CraftState | None,
        channel_used: tuple[int, str] | None,
        lifted_past: tuple[str, ...],
        target_hex: hexes.Hex | None = None,
    ) -> None:
        """A casting from the counter to the drain: the one copy of the
        sequence, for a cast and for a working.

        In order: every counter declared against the caster
        (:meth:`_oppose_cast`); the casting roll; the payment, on a success
        or on a failing total that loses the mana; the ``action`` event; the
        effect of a success (:meth:`_resolve_cast`) or the Runaway a failing
        total starts; the debt roll of a casting that paid and borrowed,
        unless its own effect felled its caster (house reading
        ``felled_by_their_own_spell``); and
        the drain of a True cast that paid (:meth:`_take_drain`): for a
        casting that went off, for one whose roll failed
        (:attr:`~.magic.CastingEnding.FAILED`) or for one a Control band
        stopped (:attr:`~.magic.CastingEnding.STOPPED`). Countered, an
        instant cast makes no roll: it pays, says so, makes its debt roll
        and, a True cast, takes its drain
        (:attr:`~.magic.CastingEnding.COUNTERED`).

        A working differs where its mana does. Its craft gathered the mana
        in shares, so nothing is paid here: a casting that pays keeps what
        the shares took, and one that does not (a roll that fails on a total
        that keeps the mana) hands every share back
        (:meth:`_return_shares`; house reading
        ``failed_working_keeps_its_mana``). What it borrowed is what its
        shares borrowed: each craft action has already reported its own
        share of that, so this event's ``borrowed`` is 0, and the craft's
        whole borrowing serves only the tier's refund cap and the one debt
        roll, made here unless the shares went back (house reading
        ``craft_borrows_share_by_share``).
        Its drain counts its whole mana, borrowed mana included, where a
        catalog spell's counts the mana pushed (house reading
        ``drain_counts_the_whole_working``). Countered, it is lost
        (:meth:`_lose_working`, :attr:`~.magic.CastingEnding.COUNTERED`) and
        leaves no contest to press. Its ``action`` event carries
        ``working`` and ``tier``, and on a hand-back ``mana_returned`` and,
        with Borrowing rules injected, ``debt_returned``.

        Args:
            caster: The caster.
            spell: The spell cast.
            push_mana: The mana pushed past the spell's cost.
            target_id: The figure the casting names, or ``None``.
            target_hex: The hex the casting is aimed at in place of a
                figure, or ``None``.
            true_cast: Is this a True cast?
            roll_target: The casting roll's target before the caster's own
                penalties: the injury band and the off-balance penalty come
                off here, at the roll, after any counter has been met.
            versus: The roll's attribute, as its event names it.
            shortfall: What an instant cast borrows if it pays; 0 for a
                working.
            craft: A completing working's craft, already taken off the
                caster, its mana gathered; or ``None`` for an instant cast,
                which is paid here.
            channel_used: The caster's Channel for the casting and its kind
                of magic, with Channel rules injected.
            lifted_past: The lifted bounds the casting went past.

        Raises:
            ValueError: for a working with no True Magic rules injected.
            KeyError: for a craft whose key is not a working the injected
                rules build; or, with a familiarity bonus injected, for a
                spell a countering defender knows that the catalog does not
                hold (:meth:`_oppose_cast`).
        """
        # A True cast says so in each of its own events.
        true_cast_keys: dict[str, bool] = {"true_cast": True} if true_cast else {}
        magic = self.profile.magic
        borrowing = None if magic is None else magic.borrowing
        cost = casting_mana(spell, push_mana)
        channel_note = "" if channel_used is None else f"; Channel {channel_used[0]}"
        contest = self._oppose_cast(
            caster,
            spell,
            cost,
            target_id=target_id,
            target_hex=target_hex,
            true_cast=true_cast,
            stands=craft is None,
        )
        if contest is not None and craft is not None:
            self._lose_working(
                caster,
                CastingEnding.COUNTERED,
                craft=craft,
                defenders=tuple(contest.defender_ids),
            )
            return
        if contest is not None:
            cost_note = self._pay_cast(caster, spell, push_mana, shortfall)
            defenders = self._names_of(contest.defender_ids)
            self.emit(
                "status",
                f"{caster.name}'s {spell.name} is countered by {defenders}: "
                f"no casting roll ({cost_note}{channel_note}); it may be pressed "
                "again on a later turn",
                actor=caster.name,
                payload={
                    "spell_countered": True,
                    "spell": spell.key,
                    "defenders": list(contest.defender_ids),
                    "contest_turns": contest.turns,
                    "mana_left": caster.mana,
                    **self._cast_cost_keys(
                        caster, push_mana, channel_used, shortfall, lifted_past
                    ),
                    **true_cast_keys,
                },
            )
            if shortfall and borrowing is not None:
                self._debt_roll(
                    caster, spell, borrowing, cost=cost, target_id=target_id
                )
            if true_cast:
                # No casting roll was made: the drain cites none.
                self._take_drain(
                    caster,
                    self._true_magic_rules(caster).drained_mana(spell, push_mana),
                    CastingEnding.COUNTERED,
                    None,
                )
            return
        # injury-thresholds-death.md's -1/-2 band (#296) applies to the
        # effective attribute the roll checks against, and so does an
        # off-balance figure's −2 on this action (#811).
        attribute = roll_target - self._action_roll_penalty(caster)
        # How a casting roll fails on its natural total is injected
        # (tarmar-engine #46); with none, the attribute alone judges it.
        casting_failure = None if magic is None else magic.casting_failure
        record, cast_sequence = self.roll(
            CASTING_DICE,
            purpose="casting",
            actor=caster.name,
            target_number=attribute,
            versus=versus,
            roll_under=True,
            judge=lambda cast: (
                "success"
                if self._casting_roll_succeeds(cast.total, attribute, casting_failure)
                else "failure"
            ),
        )
        succeeded = self._casting_roll_succeeds(
            record.total, attribute, casting_failure
        )
        # casting-spells.md: "Spells cost mana equal to the spell's level";
        # a failure spends it only on the failing totals the injected casting
        # failure rules name (#816, tarmar-engine #46).
        # A pushed cast pays its pushed mana with the spell's cost
        # (tarmar-engine #27).
        # A borrowing cast borrows only when it pays (tarmar-engine #28).
        pays = succeeded or (
            casting_failure is not None
            and record.total in casting_failure.mana_lost_totals
        )
        # A working's own keys: what it is, and what a hand-back returned.
        working_keys: dict[str, int | bool] = {}
        # What this event borrows: an instant cast's shortfall when it pays,
        # and nothing for a working, whose shares borrowed as they fell due.
        borrowed_here = 0
        if craft is None:
            deed = "casts"
            borrowed = borrowed_here = shortfall if pays else 0
            if pays:
                cost_note = self._pay_cast(caster, spell, push_mana, borrowed)
            else:
                cost_note = f"no mana spent, {caster.mana} left"
        else:
            deed = "completes"
            working_keys = {"working": True, "tier": spell.level}
            borrowed = craft.borrowed if pays else 0
            if pays:
                cost_note = f"{cost} mana gathered, {caster.mana} left"
            else:
                mana_returned, debt_returned = self._return_shares(caster, craft)
                working_keys["mana_returned"] = mana_returned
                cost_note = f"{mana_returned} mana back, {caster.mana} left"
                if borrowing is not None:
                    working_keys["debt_returned"] = debt_returned
                if debt_returned:
                    cost_note += f", {debt_returned} off the debt, debt {caster.debt}"
        payload: dict[str, str | int | bool | list[str]] = {
            "spell": spell.key,
            "success": succeeded,
            "mana_left": caster.mana,
            "casting_roll": cast_sequence,
            **self._cast_cost_keys(
                caster, push_mana, channel_used, borrowed_here, lifted_past
            ),
            **true_cast_keys,
            **working_keys,
        }
        self.emit(
            "action",
            f"{caster.name} {deed} {spell.name} "
            f"({CASTING_DICE} ≤ {versus} {attribute}): "
            f"{'success' if succeeded else 'failure'} "
            f"({cost_note}{channel_note})",
            actor=caster.name,
            payload=payload,
        )
        # A refund the pool keeps is capped at what the pool paid, so it never
        # leaves the pool above where it started; one that pays the debt
        # first may run to the whole cost (tarmar-engine #28).
        refund_cap = cost
        if borrowing is not None and not borrowing.refunds_pay_debt_first:
            refund_cap = cost - borrowed
        # How a casting that paid ended without going off, for its drain.
        ending: CastingEnding | None = None
        if succeeded:
            went_off = self._resolve_cast(
                caster,
                spell,
                magic,
                sum(record.faces),
                cast_sequence,
                refund_cap,
                push_mana=push_mana,
                target_id=target_id,
                target_hex=target_hex,
            )
            if not went_off:
                ending = CastingEnding.STOPPED
        else:
            ending = CastingEnding.FAILED
            if (
                casting_failure is not None
                and sum(record.faces) == casting_failure.runaway_total
            ):
                self._begin_runaway(caster, spell, cost, target_id=target_id)
        # Only their own spell can have felled the caster since the roll.
        if borrowed and borrowing is not None and caster.active:
            self._debt_roll(caster, spell, borrowing, cost=cost, target_id=target_id)
        if true_cast and pays:
            # A working is drained for its whole mana, a catalog spell for
            # the mana pushed past its cost.
            drained_mana = self._true_magic_rules(caster).drained_mana(spell, push_mana)
            self._take_drain(caster, drained_mana, ending, [cast_sequence])

    def _true_magic_rules(self, combatant: CombatantState) -> TrueMagicRules:
        """The profile's injected True Magic rules.

        Raises:
            ValueError: when the profile has none, for an action that needs
                them.
        """
        magic = self.profile.magic
        if magic is None or magic.true_magic is None:
            raise ValueError(
                f"{combatant.name}'s action needs True Magic rules and the "
                f"{self.profile.name!r} profile has none"
            )
        return magic.true_magic

    def _take_drain(
        self,
        caster: CombatantState,
        drained_mana: int,
        ending: CastingEnding | None,
        chain: list[int] | None,
    ) -> None:
        """Take what a True cast or a working drains from its caster: the
        one way a drain is taken.

        The amount is the injected rules' for that much mana and that ending
        (:meth:`.magic.TrueMagicRules.drain`), taken from their drain pool by
        :meth:`apply_pool_cost`, so unconsciousness and death apply as for
        any other loss. Nothing is taken, and no event is logged, when the
        amount is 0.

        Args:
            caster: Who is drained.
            drained_mana: The mana the drain counts.
            ending: How the casting ended without going off, or ``None``: it
                went off.
            chain: The roll sequence numbers behind the drain, for a fall
                into unconsciousness or a death to cite; ``None`` for none,
                which leaves the caster's fatal chain as it was.

        Raises:
            ValueError: with no True Magic rules injected.
        """
        true_magic = self._true_magic_rules(caster)
        amount = true_magic.drain(drained_mana, ending)
        if amount > 0:
            self.apply_pool_cost(
                caster, true_magic.drain_pool, amount, DRAIN_REASON, chain=chain
            )

    # ------------------------------------------------------------------- craft
    def craft_working(self, combatant: CombatantState) -> None:
        """Phase 5's CRAFT WORKING: one turn of gathering a working's mana.

        A working is crafted over the turns the injected True Magic rules
        give its tier (:meth:`.magic.TrueMagicRules.turns_for`), each craft
        action gathering one share of its whole mana (house reading
        ``craft_gathers_even_shares``). The action is one of three things.

        * **Nothing**, for a combatant whose craft was lost earlier this turn
          (``_crafts_ended``): the loss took their action, which is logged,
          and no new craft begins.
        * **The beginning of a craft**, for a combatant with none standing
          (:meth:`_begin_craft`): the working, its pushed mana and whether
          it may borrow are the combatant's choice for the turn, and are
          fixed from here on (house reading
          ``craft_fixes_push_and_borrow_at_the_start``).
        * **The continuation** of the craft that stands, which Initial
          Movement has already held the choice to
          (:meth:`_settle_craft_choice`). A combatant in hand-to-hand with
          a weapon in hand drops it to its hex, free, and crafts on, as one
          beginning a craft there does (:meth:`_free_hands_to_cast`,
          :data:`DROPPED_TO_CRAFT`; Spencer's rulings of 2026-12-08,
          tarmar-engine #116). One where no cast may be made
          (:meth:`_cast_blocked`) loses the working
          (:attr:`~.magic.CastingEnding.BLOCKED`).

        Then the share falls due: what the craft will have gathered after
        this turn, less what it has gathered. The pool pays it. A pool that
        falls short pays what it holds and the rest is borrowed, added to
        the combatant's debt and to the craft's own count of it, when the
        craft may borrow; when it may not, nothing is taken, the turn is not
        counted and the working is lost
        (:attr:`~.magic.CastingEnding.UNPAID`). A turn that is counted names
        the craft's target anew (house reading
        ``working_aimed_by_its_last_craft_action``) and logs the ``action``
        event: :data:`CRAFT_BEGUN` or :data:`CRAFT_CONTINUED`, the working
        and its tier, the turn out of the turns it takes, the share, the mana
        gathered out of the whole, and a cast's own cost keys
        (:meth:`_cast_cost_keys`), whose ``borrowed`` is what this share
        borrowed. A turn whose share is 0 is logged as any other and says no
        mana was due.

        Nothing here makes the working go off. The craft action that brings
        ``turns_done`` to the turns the working takes leaves the craft
        standing on its caster, its whole mana gathered and spent, for the
        end of the Actions phase to complete (:meth:`_complete_workings`). A
        further craft action on a craft so gathered is refused, having no
        share left to gather (:meth:`.magic.TrueMagicRules.share_due`); any
        other choice ends it, abandoned or blocked, as it would any craft
        (:meth:`_settle_craft_choice`).

        A working is aimed at a figure, never at a hex: an action that names
        a hex is refused in the log (:meth:`_aim_refused`), beginning and
        gathering nothing, and a craft that stands goes on standing with that
        turn not counted.

        Raises:
            ValueError: with no True Magic rules injected, for a craft the
                combatant may not begin (:meth:`_begin_craft`), or for a
                craft action on a craft whose every turn is taken.
            KeyError: for a standing craft whose key is not a working the
                injected rules build.
        """
        if combatant.combatant_id in self._crafts_ended:
            self.emit(
                "info",
                f"{combatant.name} lost their craft this turn, which took their action",
                actor=combatant.name,
            )
            return
        if self._aim_refused(combatant):
            return
        true_magic = self._true_magic_rules(combatant)
        standing = combatant.crafting
        craft = self._begin_craft(combatant) if standing is None else standing
        if craft is None:
            return
        working = true_magic.working_from_key(craft.spell_key)
        if standing is not None and self._cast_blocked(combatant, working):
            self._lose_working(combatant, CastingEnding.BLOCKED)
            return
        if standing is not None:
            # In hand-to-hand a caster holding a weapon drops it, free, and
            # crafts on (Spencer's rulings of 2026-12-08, tarmar-engine #116;
            # house reading what_else_breaks_a_craft).
            self._free_hands_to_cast(
                combatant, working, purpose="craft on", payload_key=DROPPED_TO_CRAFT
            )
        mana_total = casting_mana(working, craft.push_mana)
        turns = true_magic.turns_for(working.level)
        share = true_magic.share_due(craft)
        gathered = true_magic.gathered(craft) + share
        borrowed = max(0, share - combatant.mana)
        if not true_magic.share_payable(craft, combatant.mana):
            self._lose_working(combatant, CastingEnding.UNPAID)
            return
        # A share of nothing is no payment, and the log names none.
        cost_note = (
            self._pay_mana(combatant, share, borrowed)
            if share
            else f"no mana due, {combatant.mana} left"
        )
        craft.borrowed += borrowed
        craft.turns_done += 1
        craft.target_id = combatant.chosen_target
        channel_used, lifted_past = self._working_channel(
            combatant, working, craft.push_mana
        )
        channel_note = "" if channel_used is None else f"; Channel {channel_used[0]}"
        stage = CRAFT_BEGUN if standing is None else CRAFT_CONTINUED
        deed = "begins crafting" if standing is None else "goes on crafting"
        self.emit(
            "action",
            f"{combatant.name} {deed} {working.name}, turn {craft.turns_done} "
            f"of {turns} ({cost_note}; {gathered} of {mana_total} gathered"
            f"{channel_note})",
            actor=combatant.name,
            payload={
                "craft": stage,
                "spell": working.key,
                "tier": working.level,
                "turn": craft.turns_done,
                "turns": turns,
                "share": share,
                "gathered": gathered,
                "mana_total": mana_total,
                "mana_left": combatant.mana,
                **self._cast_cost_keys(
                    combatant, craft.push_mana, channel_used, borrowed, lifted_past
                ),
            },
        )

    def _working_channel(
        self, caster: CombatantState, working: Spell, push_mana: int
    ) -> tuple[tuple[int, str] | None, tuple[str, ...]]:
        """What a working's events say of Channel, for a craft action and
        for the completed working alike: the caster's Channel for it and
        the kind of magic that is derived by (:meth:`_channel_used`), and
        the bounds a Game Master lifted that it goes past
        (:meth:`.magic.MagicRules.lifted_bounds_passed`). A working names
        the True kind (:meth:`.magic.MagicRules.cast_kind`).
        """
        magic = self.profile.magic
        kind = None if magic is None else magic.cast_kind(working)
        channel_used = self._channel_used(caster, working, kind)
        lifted_past = (
            ()
            if magic is None
            else magic.lifted_bounds_passed(caster, working, push_mana, kind=kind)
        )
        return channel_used, lifted_past

    def _begin_craft(self, caster: CombatantState) -> CraftState | None:
        """Begin the craft the caster chose for the turn, where it may.

        The working is ``chosen_spell``, with ``chosen_push_mana`` pushed
        past its tier, and ``chosen_borrow`` says whether a share the pool
        cannot pay may be borrowed. A craft is begun where a cast may be
        made and nowhere else (house reading
        ``craft_begins_where_a_cast_may``): the one guard a cast answers to
        (:meth:`_cast_blocked`) refuses it in the log, as does a pool that
        cannot cover the whole working when the caster did not choose to
        borrow. A craft that begins ends each spell its caster keeps up,
        with a ``status`` event apiece (house reading
        ``crafting_ends_continuing_spells``), and stands on the caster with
        no turn yet counted. A Game Master's grant of the working is read
        and left as it was (house reading ``grant_stands_until_withdrawn``).

        Returns:
            The craft now standing on the caster, or ``None`` when the log
            refused it and nothing was begun.

        Raises:
            ValueError: for each craft the menu never offers. With no True
                Magic rules injected, or for a caster with no level in the
                True skill; for a key that is not a working the rules build;
                for an effect that needs a Game Master's grant, at a key the
                caster's ``granted_workings`` does not hold; for a tier past
                the caster's cap (:meth:`.magic.MagicRules.tier_cap`); for a
                push with no Push rules, of a working with no rolled effect,
                past Push's own cap or below 0; for whole mana past the
                caster's Channel by the True kind; and for a borrowing with
                no Borrowing rules, or whose projected shortfall would take
                the debt past its cap.
        """
        magic = self._rules_of_true_mage(caster, "crafts a working")
        true_magic = self._true_magic_rules(caster)
        key = caster.chosen_spell
        try:
            effect, _tier = true_magic.effect_and_tier(key)
        except KeyError as not_built:
            raise ValueError(
                f"{caster.name} crafts {key!r}, which is not a working the "
                "injected True Magic rules build"
            ) from not_built
        working = true_magic.working_from_key(key)
        if effect.needs_grant and not magic.granted(caster, key):
            raise ValueError(
                f"{caster.name} crafts {working.name}, which only a figure a "
                "Game Master has named it for may craft"
            )
        tier_cap = magic.tier_cap(caster)
        if tier_cap is not None and working.level > tier_cap:
            raise ValueError(
                f"{caster.name} crafts {working.name}; the highest tier they "
                f"may craft is {tier_cap}"
            )
        push_mana = caster.chosen_push_mana
        self._check_push(caster, working, push_mana)
        borrow = caster.chosen_borrow
        mana_total = casting_mana(working, push_mana)
        # What the craft expects to borrow over all its turns: its whole
        # mana past the purse as it begins.
        shortfall = max(0, mana_total - caster.mana) if borrow else 0
        self._check_within_channel(
            caster,
            working,
            push_mana,
            kind=magic.cast_kind(working),
            borrows=shortfall > 0,
            deed="crafts",
        )
        self._check_borrow(caster, working, borrow)
        self._check_debt_cap(caster, working, shortfall)
        craft = CraftState(
            spell_key=key,
            push_mana=push_mana,
            borrow=borrow,
            turns_done=0,
            borrowed=0,
            target_id=caster.chosen_target,
        )
        if self._cast_blocked(caster, working):
            return None
        if caster.mana < mana_total and not borrow:
            self._log_lacks_mana(caster, working, push_mana)
            return None
        self._free_hands_to_cast(
            caster, working, purpose="craft", payload_key=DROPPED_TO_CRAFT
        )
        caster.crafting = craft
        for active_key, figure in self.state.spells_kept_by(caster):
            self._end_active_spell(caster, active_key, figure)
            let_go = spell_for(active_key, magic).name
            ended: dict[str, str | int | bool] = {"spell": active_key}
            if figure is not caster:
                let_go += f" on {figure.name}"
                ended["target"] = figure.combatant_id
            self.emit(
                "status",
                f"{caster.name} turns to their craft and lets {let_go} go; it ends",
                actor=caster.name,
                payload={**ended, "ended": True, "crafting": True},
            )
        return craft

    def _interruption_roll(self, combatant: CombatantState, chain: list[int]) -> None:
        """The roll a crafting combatant makes to keep their working when
        damage lands on them.

        Roll-under, with the injected interruption rules' dice, against
        their attribute, less their penalty per point of mana the craft has
        gathered, and less the injury band as it stands after the hit
        (house reading ``interruption_takes_the_injury_band``;
        :meth:`_action_roll_penalty`). A natural total on the injected
        automatic list is a Runaway whatever the target; any other failure's
        margin picks its band (:func:`~.magic.failed_band`). The roll is
        logged, then a ``status`` event names it (``craft_interrupted``, the
        working, the mana gathered, the roll's target, natural total and
        margin, whether it held, the band, and whether the working runs
        away).
        A roll that holds leaves the craft standing. Every band loses the
        working (:meth:`_lose_working`,
        :attr:`~.magic.CastingEnding.INTERRUPTED`), and a Runaway band
        starts a Runaway of it as well, unless the craft has gathered
        nothing: such a working is lost and no more, and its event says it
        does not run away (house reading
        ``working_runaway_costs_the_mana_gathered``).

        Args:
            combatant: The crafting combatant the damage landed on.
            chain: The roll sequence numbers of the hit. With this roll's
                own after them, they are what the lost working's drain is
                cited against.

        Raises:
            ValueError: with no True Magic rules injected, or for a
                combatant with no craft standing.
            KeyError: for a craft whose key is not a working the injected
                rules build.
        """
        true_magic = self._true_magic_rules(combatant)
        craft = combatant.crafting
        if craft is None:
            raise ValueError(f"{combatant.name} has no craft to be interrupted")
        interruption = true_magic.interruption
        working = true_magic.working_from_key(craft.spell_key)
        gathered = true_magic.gathered(craft)
        target = (
            attribute_score(combatant, interruption.roll.attribute)
            - interruption.penalty_per_mana * gathered
            - self._action_roll_penalty(combatant)
        )
        concentration = self._roll_under(
            interruption.roll.dice,
            purpose="concentration",
            target=target,
            automatic_totals=interruption.automatic_runaway_totals,
        )
        band = failed_band(
            interruption.failure_bands,
            concentration.margin,
            automatic=concentration.automatic,
            automatic_band=runaway_band(interruption.failure_bands),
        )
        held = band is None
        # A working with nothing gathered has nothing to run away with: it
        # is lost, and starts no Runaway, whatever its band (house reading
        # ``working_runaway_costs_the_mana_gathered``).
        runaway = band is not None and band.is_runaway and gathered > 0
        outcome = ROLL_HELD if band is None else band.label
        concentration_sequence = self.emit_roll(
            concentration.record,
            actor=combatant.name,
            versus=interruption.roll.attribute,
            roll_under=True,
            outcome=outcome,
        )
        if band is None:
            message = (
                f"{combatant.name} keeps their craft of {working.name} through the hit"
            )
        else:
            message = (
                f"{combatant.name}'s craft of {working.name} is broken by "
                f"the hit: {band.label}"
            )
        self.emit(
            "status",
            message,
            actor=combatant.name,
            payload={
                "craft_interrupted": True,
                "spell": working.key,
                "gathered": gathered,
                "target": target,
                "natural": concentration.natural_total,
                "margin": concentration.margin,
                "held": held,
                "band": None if band is None else band.key,
                "runaway": runaway,
                **told_by(concentration.record, outcome),
            },
        )
        if band is not None:
            self._lose_working(
                combatant,
                CastingEnding.INTERRUPTED,
                chain=[*chain, concentration_sequence],
                runaway=runaway,
            )

    def _lose_working(
        self,
        combatant: CombatantState,
        ending: CastingEnding,
        *,
        craft: CraftState | None = None,
        chain: list[int] | None = None,
        runaway: bool = False,
        defenders: tuple[int, ...] = (),
    ) -> None:
        """A craft ends before its working goes off: the one way it does.

        In order: the working, the mana gathered and the mana borrowed are
        read off the craft, the craft is taken off the combatant and the
        combatant joins ``_crafts_ended``, so whatever follows runs with no
        craft standing and cannot lose the working twice; the ``status``
        event says so (``craft_lost``, how it ended, the mana spent, which
        is what the craft had gathered, the drain it owes, and the
        defenders who countered it when it was countered); a working that
        runs away starts its Runaway (:meth:`_begin_runaway`), whose
        original cost is the mana gathered (house reading
        ``working_runaway_costs_the_mana_gathered``); a craft that borrowed
        makes its one debt roll (:meth:`_debt_roll`, the mana gathered as
        the cost of a Runaway a band starts), unless the combatant is no
        longer active, whose debt stands unrolled; and the drain the
        injected rules give that ending is taken (:meth:`_take_drain`),
        counting the mana gathered.

        Args:
            combatant: Whose craft is lost.
            ending: How it ended, one of the keys of
                :data:`CRAFT_LOSS_REASONS`.
            craft: The craft lost, when it has already been taken off the
                combatant; ``None`` for the craft standing on it.
            chain: The roll sequence numbers behind the loss, for a fall
                into unconsciousness or a death the drain brings to cite;
                ``None`` for an ending no roll of its own brought, which
                leaves the combatant's fatal chain as it was.
            runaway: Does the working run away as it is lost?
            defenders: The combatants who countered it, for a working lost
                :attr:`~.magic.CastingEnding.COUNTERED`.

        Raises:
            ValueError: with no True Magic rules injected; for a combatant
                with no craft standing and none given; or for defenders
                named on any ending but
                :attr:`~.magic.CastingEnding.COUNTERED`, or none named on
                that one.
            KeyError: for an ending nothing loses a craft by
                (:data:`CRAFT_LOSS_REASONS`), or a craft whose key is not a
                working the injected rules build.
        """
        true_magic = self._true_magic_rules(combatant)
        lost = combatant.crafting if craft is None else craft
        if lost is None:
            raise ValueError(f"{combatant.name} has no craft to lose")
        reason = CRAFT_LOSS_REASONS[ending]
        countered = ending is CastingEnding.COUNTERED
        if countered != bool(defenders):
            raise ValueError(
                f"{combatant.name}'s craft is lost {ending.value} with "
                f"{len(defenders)} defenders named; a countered working "
                "names who countered it, and no other does"
            )
        working = true_magic.working_from_key(lost.spell_key)
        gathered = true_magic.gathered(lost)
        borrowed = lost.borrowed
        combatant.crafting = None
        self._crafts_ended.add(combatant.combatant_id)
        payload: dict[str, str | int | bool | list[int]] = {
            "craft_lost": True,
            "ending": ending.value,
            "spell": working.key,
            "mana_spent": gathered,
            "drain": true_magic.drain(gathered, ending),
        }
        if countered:
            reason += f" by {self._names_of(defenders)}"
            payload["defenders"] = list(defenders)
        self.emit(
            "status",
            f"{combatant.name}'s craft of {working.name} is lost, {reason}: "
            f"{gathered} mana spent",
            actor=combatant.name,
            payload=payload,
        )
        if runaway:
            self._begin_runaway(combatant, working, gathered)
        magic = self.profile.magic
        borrowing = None if magic is None else magic.borrowing
        if borrowed and borrowing is not None and combatant.active:
            self._debt_roll(combatant, working, borrowing, cost=gathered)
        self._take_drain(combatant, gathered, ending, chain)

    def _complete_workings(self) -> None:
        """At the end of the Actions phase, after the last action and before
        the unmet counters lapse, every working whose last craft turn is
        taken goes off (house reading
        ``working_goes_off_after_the_actions``).

        The active combatants are taken in the phase's own order
        (:meth:`_in_action_order`), and each whose craft has had every turn
        the working takes (:meth:`.magic.TrueMagicRules.turns_for`)
        completes it (:meth:`_complete_working`). A craft is looked at when
        its caster's turn in that order comes, so a working an earlier one
        broke (its damage forcing the roll to keep it, or felling the
        caster, whose craft the fall has by then lost) is not completed.

        Raises:
            ValueError: for a craft standing with no True Magic rules
                injected.
            KeyError: for a craft whose key is not a working the injected
                rules build; or, with a familiarity bonus injected, for a
                spell a countering defender knows that the catalog does not
                hold (:meth:`_oppose_cast`).
        """
        for combatant in self._in_action_order():
            craft = combatant.crafting
            if craft is None:
                continue
            true_magic = self._true_magic_rules(combatant)
            if true_magic.turns_left(craft) == 0:
                self._complete_working(combatant)

    def _complete_working(self, caster: CombatantState) -> None:
        """A working whose craft is whole goes off: its roll, and all that
        follows a casting roll (:meth:`_roll_and_resolve`).

        The roll is the casting dice under the injected attribute plus the
        injected bonus per level of the True skill; the caster's injury band
        comes off it at the roll, as it does a cast's (house reading
        ``interruption_takes_the_injury_band``). The craft is taken off the
        caster before anything is rolled. The working's own drain may fell
        its caster, and a debt band's cost may: with no craft standing the
        fall has none to lose, so no ``craft_lost`` event and no second
        drain follow, and the caster is not among ``_crafts_ended``. The
        working lands on the figure its craft's latest action named (house
        reading ``working_aimed_by_its_last_craft_action``), is a True cast
        in its events, and borrows nothing here: its shares are paid.

        Args:
            caster: The caster whose craft has had every turn it takes.

        Raises:
            ValueError: with no True Magic rules injected, or for a caster
                with no craft standing.
            KeyError: for a craft whose key is not a working the injected
                rules build; or, with a familiarity bonus injected, for a
                spell a countering defender knows that the catalog does not
                hold (:meth:`_oppose_cast`).
        """
        magic = self.profile.magic
        true_magic = self._true_magic_rules(caster)
        craft = caster.crafting
        if craft is None:
            raise ValueError(f"{caster.name} has no craft to complete")
        working = true_magic.working_from_key(craft.spell_key)
        true_level = 0 if magic is None else magic.true_level(caster)
        roll_target = true_magic.roll_target(caster, true_level)
        channel_used, lifted_past = self._working_channel(
            caster, working, craft.push_mana
        )
        caster.crafting = None
        self._roll_and_resolve(
            caster,
            working,
            push_mana=craft.push_mana,
            target_id=craft.target_id,
            true_cast=True,
            roll_target=roll_target,
            versus=true_magic.versus,
            shortfall=0,
            craft=craft,
            channel_used=channel_used,
            lifted_past=lifted_past,
        )

    def _return_shares(
        self, caster: CombatantState, craft: CraftState
    ) -> tuple[int, int]:
        """Hand a craft's gathered mana back to its caster: the pool gets
        back what it paid and the debt loses what the craft borrowed.

        For a working whose roll failed on a total that keeps the mana
        (house reading ``failed_working_keeps_its_mana``). The craft has
        already been taken off the caster.

        Args:
            caster: The caster.
            craft: The craft whose shares go back.

        Returns:
            The mana returned to the pool, and the debt taken off.

        Raises:
            ValueError: with no True Magic rules injected.
            KeyError: for a craft whose key is not a working the injected
                rules build.
        """
        gathered = self._true_magic_rules(caster).gathered(craft)
        mana_returned = gathered - craft.borrowed
        caster.mana += mana_returned
        caster.debt -= craft.borrowed
        return mana_returned, craft.borrowed

    @staticmethod
    def _anchored_growth(
        combatant: CombatantState, spell: Spell, magic: MagicRules
    ) -> int:
        """The growth a Runaway the caster anchored earned, added to its next
        cast of that spell's rolled effect and consumed by it
        (``anchored_turns_running``). 0, and nothing consumed, for a spell
        with no rolled effect (a continuing spell keeps its entry until it
        leaves ``active_spells``) or with no Runaway rules injected."""
        if magic.runaway is None or spell_effect_kind(spell) is None:
            return 0
        turns = combatant.anchored_turns_running.pop(spell.key, None)
        if turns is None:
            return 0
        return magic.runaway.effect_bonus(turns)

    @staticmethod
    def _casting_roll_succeeds(
        natural_total: int,
        attribute: int,
        casting_failure: CastingFailureRules | None,
    ) -> bool:
        """Does a casting roll succeed? At or under the attribute, and under
        the injected fumble floor where one is injected (tarmar-engine #46).

        Args:
            natural_total: The casting roll's total.
            attribute: The effective attribute it is rolled under.
            casting_failure: The injected casting failure rules, or ``None``:
                the attribute alone judges the roll.
        """
        return natural_total <= casting_success_ceiling(attribute, casting_failure)

    def _pay_cast(
        self, caster: CombatantState, spell: Spell, push_mana: int, borrowed: int
    ) -> str:
        """Pay a casting's whole mana, ``borrowed`` of it added to the debt
        (tarmar-engine #28); the payment as the log prints it."""
        cost = casting_mana(spell, push_mana)
        paid_text = f"{spell.level} + {push_mana} pushed" if push_mana else None
        return self._pay_mana(caster, cost, borrowed, paid_text)

    @staticmethod
    def _pay_mana(
        caster: CombatantState,
        amount: int,
        borrowed: int,
        paid_text: str | None = None,
    ) -> str:
        """Take mana a casting spends from its caster: the one place the
        pool and the debt move for it, a cast's whole mana and a craft's
        share alike.

        Args:
            caster: Who pays.
            amount: The mana spent.
            borrowed: How much of it the pool cannot pay, added to the
                caster's debt; the pool pays the rest.
            paid_text: The amount as the log prints it, where it has parts
                to show ("2 + 1 pushed"); ``None`` for the plain figure.

        Returns:
            The payment as the log prints it.
        """
        caster.mana -= amount - borrowed
        caster.debt += borrowed
        shown = str(amount) if paid_text is None else paid_text
        cost_note = f"{shown} mana, {caster.mana} left"
        if borrowed:
            cost_note += f", borrows {borrowed}, debt {caster.debt}"
        return cost_note

    def _cast_cost_keys(
        self,
        caster: CombatantState,
        push_mana: int,
        channel_used: tuple[int, str] | None,
        borrowed: int,
        lifted_past: tuple[str, ...],
    ) -> dict[str, str | int | list[str]]:
        """The payload keys a cast's mana adds, each only with the rules that
        bring it injected, so a profile without them logs the payload it
        always has: ``push_mana`` with Push, ``channel`` and ``channel_kind``
        with Channel, ``borrowed`` and ``debt`` with Borrowing, and
        :data:`~.magic.LIFTED_BOUNDS_KEY` only when the cast went past a
        bound a Game Master lifted for the caster (``lifted_past``)."""
        magic = self.profile.magic
        keys: dict[str, str | int | list[str]] = {}
        if magic is not None and magic.push is not None:
            keys["push_mana"] = push_mana
        if channel_used is not None:
            keys["channel"], keys["channel_kind"] = channel_used
        if magic is not None and magic.borrowing is not None:
            keys["borrowed"] = borrowed
            keys["debt"] = caster.debt
        if lifted_past:
            keys[LIFTED_BOUNDS_KEY] = list(lifted_past)
        return keys

    def _resolve_cast(
        self,
        combatant: CombatantState,
        spell: Spell,
        magic: MagicRules | None,
        natural_total: int,
        cast_sequence: int,
        refund_cap: int,
        *,
        push_mana: int,
        target_id: int | None,
        target_hex: hexes.Hex | None = None,
    ) -> bool:
        """A successful cast's tier, Control Roll, aim and effect, in order.

        The effect is the spell's own: a continuing spell begins, a healing
        one restores the pool it names to the figure it heals
        (:meth:`_spell_recipient`), and a damaging one is aimed and lands
        (:meth:`_land_spell`). A working with a narrated effect applies
        nothing and reports what it rolled (:meth:`_narrate_working`).

        Args:
            combatant: The caster.
            spell: The spell cast.
            magic: The profile's injected magic rules, or ``None``.
            natural_total: The casting roll's natural total.
            cast_sequence: The casting roll's event sequence number.
            refund_cap: The most a tier's refund may hand back.
            push_mana: The mana pushed past the spell's cost.
            target_id: The figure the casting names, or ``None``.
            target_hex: The hex the casting is aimed at in place of a
                figure, or ``None``.

        Returns:
            Whether the spell went off. Only a Control band whose spell does
            not take effect stops it: a missed aim, no living target, an
            empty hex, damage the armour stops, a narrated effect and a
            continuing spell all went off.
        """
        effect_bonus = 0
        bonus_sources: list[str] = []
        strong = False
        if magic is not None:
            tier = self._casting_success_tier(
                combatant, spell, magic, natural_total, refund_cap
            )
            # Only a spell with a rolled effect can take a tier's bonus.
            if (
                tier is not None
                and tier.effect_bonus
                and spell_effect_kind(spell) is not None
            ):
                strong = True
                effect_bonus += tier.effect_bonus
                bonus_sources.append(f"{tier.effect_bonus:+d} {tier.label}")
        if push_mana and magic is not None and magic.push is not None:
            takes_effect, push_bonus = self._push_control_roll(
                combatant, spell, magic.push, push_mana
            )
            if not takes_effect:
                return False
            if push_bonus:
                effect_bonus += push_bonus
                bonus_sources.append(f"{push_bonus:+d} pushed mana")
        # An anchored Runaway's growth is used up only once the spell is sure
        # to take effect, past any Control Roll.
        growth = 0 if magic is None else self._anchored_growth(combatant, spell, magic)
        if growth:
            effect_bonus += growth
            bonus_sources.append(f"{growth:+d} anchored Runaway")
        if effect_bonus:
            self.emit(
                "status",
                f"{combatant.name}'s {spell.name} gains {effect_bonus:+d} "
                f"to its effect ({', '.join(bonus_sources)})",
                actor=combatant.name,
                payload={"spell": spell.key, "effect_bonus": effect_bonus},
            )
        narrated = self._narrated_effect(combatant, spell)
        if narrated is not None:
            self._narrate_working(combatant, spell, narrated, target_id)
            return True
        if spell.continuing:
            figure = self._spell_recipient(combatant, spell, target_id)
            self._put_spell(combatant, spell.key, figure)
            put_up: dict[str, str | int | bool] = {"spell": spell.key, "active": True}
            if figure is not combatant:
                put_up["target"] = figure.combatant_id
            self.emit(
                "status",
                f"{spell.name} shimmers around {figure.name}",
                actor=combatant.name,
                payload=put_up,
            )
            return True
        if spell.heals:
            heal_record, _sequence = self.roll(
                spell.damage or "1d6", purpose="healing", actor=combatant.name
            )
            figure = self._spell_recipient(combatant, spell, target_id)
            pool = spell.damage_pool
            reactions = self.profile.reactions
            was_down = not figure.conscious
            cause_is_known = reactions.cause_is_known(figure)
            healed = self._restore(figure, pool, heal_record.total + effect_bonus)
            pool_now = getattr(figure, pool)
            heal_payload: dict[str, int] = {"healed": healed, pool: pool_now}
            body_note = ""
            body_healed = (
                self._restore(figure, BODY_POOL, spell.body_when_strong)
                if strong
                else 0
            )
            if body_healed:
                heal_payload |= {"body_healed": body_healed, BODY_POOL: figure.body}
                body_note = (
                    f" and {body_healed} {BODY_POOL} ({figure.body}/{figure.max_body})"
                )
            # The caster heals itself unless the event names another figure.
            whom = ""
            if figure is not combatant:
                heal_payload["target"] = figure.combatant_id
                whom = f" for {figure.name}"
            self.emit(
                "status",
                f"{combatant.name} heals {healed} {pool}{whom} "
                f"({pool_now}/{getattr(figure, CASTER_POOLS[pool])}){body_note}",
                actor=combatant.name,
                payload=heal_payload,
            )
            if was_down:
                kept_down_by = reactions.what_keeps_down(figure)
                if cause_is_known and not kept_down_by:
                    self._wake(figure, combatant)
                else:
                    self._say_why_still_down(figure, combatant, kept_down_by)
            return True
        self._land_spell(
            combatant,
            spell,
            effect_bonus,
            cast_sequence,
            target_id=target_id,
            target_hex=target_hex,
        )
        return True

    def _land_spell(
        self,
        caster: CombatantState,
        spell: Spell,
        effect_bonus: int,
        cast_sequence: int,
        *,
        target_id: int | None,
        target_hex: hexes.Hex | None,
    ) -> None:
        """Aim a damaging spell that went off and deal its damage.

        It is aimed, where it is targeted, at the figure the casting names
        (:meth:`_living_target`) or at the hex, and strikes that figure, or
        whoever is in that hex, or nobody (house reading
        ``spell_aimed_at_a_hex``). One with an area
        (:attr:`.spells.Spell.burst`) bursts there instead, and a miss
        carries it wide, where it bursts the same way
        (:meth:`_burst_strikes`); any other that misses strikes nobody.

        Everyone struck is settled before the damage is rolled, once for all
        of them, so a figure one share fells, the caster included, saves
        nobody after it (house reading ``ball_strikes_at_once``).

        Args:
            caster: The caster.
            spell: The spell.
            effect_bonus: What the casting adds to the damage rolled.
            cast_sequence: The casting roll's event sequence number.
            target_id: The figure the casting names, or ``None``.
            target_hex: The hex the casting is aimed at in place of a
                figure, or ``None``.
        """
        if target_hex is None:
            named = self._living_target(caster, target_id)
            if named is None:
                return
            missed = named.name
            center = burst.center_on(caster, named)
        else:
            # Whoever is there now, which is when it lands, or nobody.
            named = next(iter(self.state.figures_in([target_hex])), None)
            at_the_hex = hexes.aimed_hex_text(
                caster.position, target_hex, preposition="at"
            )
            missed = f"its mark, aimed {at_the_hex}"
            center = target_hex
        missed_by = (
            self._aim_misses_by(caster, named, target_hex) if spell.targeted else 0
        )
        if missed_by > 0:
            self.emit(
                "info",
                f"{caster.name}'s {spell.name} misses {missed}",
                actor=caster.name,
                payload=aim_told(missed_by),
            )
        if spell.burst is not None:
            struck = self._burst_strikes(caster, spell, spell.burst, center, missed_by)
        elif missed_by > 0:
            return
        elif named is None:
            landed = hexes.aimed_hex_text(caster.position, center, preposition="in")
            self.emit(
                "info",
                f"{caster.name}'s {spell.name} lands {landed} and strikes nobody",
                actor=caster.name,
                payload={"spell": spell.key, "struck": [], **aim_told(missed_by)},
            )
            return
        else:
            struck = (burst.StruckFigure(named, 1),)
        if not struck:
            return
        damage_record, damage_sequence = self.roll(
            spell.damage or "1d6", purpose="spell damage", actor=caster.name
        )
        rolled = max(0, damage_record.total + effect_bonus)
        for strike in struck:
            share = rolled // strike.divisor
            stops = combat_math.stops_against_spell(spell, strike.figure)
            self.apply_damage(
                caster,
                strike.figure,
                max(0, share - stops),
                raw=share,
                reaches_body=spell.damage_pool == BODY_POOL,
                chain=[cast_sequence, damage_sequence],
                body_only=spell.damage_pool == BODY_POOL,
                share_of=None if strike.divisor == 1 else (rolled, strike.divisor),
                armour_helps=not spell.ignores_armour,
            )

    def _burst_strikes(
        self,
        caster: CombatantState,
        spell: Spell,
        rules: BurstRules,
        aimed_at: hexes.Hex,
        missed_by: int,
    ) -> tuple[burst.StruckFigure, ...]:
        """Burst a spell where it lands, say so, and return whom it strikes.

        Aimed true it bursts in ``aimed_at``. An aim that missed rolls the
        direction it goes wide in, 1 the first hex direction (east) and so
        round, and goes as far as its miss takes it
        (:meth:`.spells.BurstRules.scatter_distance`), off the board or not
        (house reading ``ball_scatter_directions``).

        Args:
            caster: The caster.
            spell: The spell, for its events.
            rules: Its area.
            aimed_at: The hex it was aimed at.
            missed_by: What the aim missed by; 0 or under for a hit.
        """
        center = aimed_at
        scattered = 0
        wide_note = ""
        if missed_by > 0:
            scattered = rules.scatter_distance(missed_by)
            direction_record, _sequence = self.roll(
                rules.scatter_dice,
                purpose="spell scatter",
                actor=caster.name,
                judge=lambda roll: hexes.DIRECTION_NAMES[roll.total - 1],
            )
            center = burst.scattered_center(
                aimed_at, direction_record.total - 1, scattered
            )
            wide_note = (
                f", {hexes.hexes_text(scattered)} "
                f"{hexes.DIRECTION_NAMES[direction_record.total - 1]} of its mark"
            )
            if not hexes.in_arena(center, self.state.arena_radius):
                wide_note += " and off the board"
            wide_note += ","
        landed = burst.burst_at(self.state, rules, center)
        where = hexes.aimed_hex_text(caster.position, center, preposition="in")
        struck_ids = [strike.figure.combatant_id for strike in landed.struck]
        self.emit(
            "status",
            f"{caster.name}'s {spell.name} bursts {where}{wide_note} and "
            f"strikes {self._names_of(struck_ids) if struck_ids else 'nobody'}",
            actor=caster.name,
            payload={
                "spell": spell.key,
                "burst": True,
                "center": list(center),
                "hexes": [list(cell) for cell in landed.cells],
                "struck": struck_ids,
                "scattered": scattered,
                # A miss was told by the line before this one.
                **({} if scattered else aim_told(missed_by)),
            },
        )
        return landed.struck

    def _aim_misses_by(
        self,
        caster: CombatantState,
        target: CombatantState | None,
        target_hex: hexes.Hex | None,
    ) -> int:
        """A targeted spell's aim roll, at a figure or at a hex, and how far
        it missed by: its total less the DEX it was rolled against, 0 or
        under for a hit.

        casting-spells.md: magic requiring hitting a target needs an
        additional DEX roll, 3d6 ≤ DEX. A dodging target's +4-TN is
        re-mapped onto the caster's effective DEX for this check, and so is
        the injury-thresholds-death.md -1/-2 band (#296). A Shield on the
        target comes off it too (tarmar-studio #372).

        Args:
            caster: The caster.
            target: The figure the spell would strike: the one named, or the
                one in the hex named, whose dodge and Shield count the same
                (house
                reading ``spell_aimed_at_a_hex``); ``None`` for an empty
                hex. A figure that has fallen since it dodged dodges
                nothing.
            target_hex: The hex the cast named in place of a figure, for the
                roll's payload, or ``None``.
        """
        # A figure the cast names is always active here (_living_target).
        effective_dex = (
            caster.adjusted_dexterity
            - self._action_roll_penalty(caster)
            - combat_math.dodge_against_spell(target)
            - combat_math.spell_aim_penalty(target)
        )
        aim_record, _sequence = self.roll(
            AIM_DICE,
            purpose="spell aim",
            actor=caster.name,
            target_number=effective_dex,
            versus="DEX",
            roll_under=True,
            judge=lambda aim: "misses" if aim.total > effective_dex else "on target",
            extra_payload=(
                None if target_hex is None else {"target_hex": list(target_hex)}
            ),
        )
        return aim_record.total - effective_dex

    def _spell_recipient(
        self, caster: CombatantState, spell: Spell, target_id: int | None
    ) -> CombatantState:
        """The figure a healing spell heals or a continuing one goes up on:
        the one its casting names, when the spell reaches that figure, and
        the caster otherwise.

        A catalog spell reaches a friend beside the caster
        (:func:`.policy.spell_recipients`), and a cast of it that named any
        other figure was refused before its roll (:meth:`_recipient_refused`).
        A working reaches any of the caster's living teammates, conscious or
        not and however far away (:meth:`.state.BattleState.teammates_of`),
        and heals the caster when its craft named an enemy, a figure that is
        dead, or none (house reading ``healing_working_names_its_figure``).
        Neither falls back to the nearest enemy, as an attack's target does.

        Args:
            caster: The caster.
            spell: The spell.
            target_id: The figure the casting names, or ``None``.
        """
        reached = (
            self.state.teammates_of(caster)
            if is_working_key(spell.key)
            else policy.spell_recipients(self.state, caster, spell)
        )
        for figure in reached:
            if figure.combatant_id == target_id:
                return figure
        return caster

    @staticmethod
    def _restore(figure: CombatantState, pool: str, amount: int) -> int:
        """Put up to ``amount`` back in a figure's pool, never past its full
        value, and return what went back."""
        current = getattr(figure, pool)
        restored = max(0, min(amount, getattr(figure, CASTER_POOLS[pool]) - current))
        setattr(figure, pool, current + restored)
        return restored

    def _narrated_effect(
        self, caster: CombatantState, spell: Spell
    ) -> WorkingEffect | None:
        """The effect of a working the engine does not apply, or ``None``
        for a catalog spell and for a working with a rolled effect.

        Raises:
            ValueError: for a working with no True Magic rules injected.
            KeyError: for a working's key the injected rules do not build.
        """
        if not is_working_key(spell.key):
            return None
        effect, _tier = self._true_magic_rules(caster).effect_and_tier(spell.key)
        return effect if effect.kind is None else None

    def _narrate_working(
        self,
        caster: CombatantState,
        working: Spell,
        effect: WorkingEffect,
        target_id: int | None,
    ) -> None:
        """A working with a narrated effect goes off: the engine reports it
        and applies nothing (house reading ``narrated_working_rolls_its_tier``).

        Where the effect carries dice, the working's at its tier are rolled
        (:meth:`.magic.WorkingEffect.dice_at`) and the total is its
        magnitude, for the Game Master to read. No aim roll is made. The
        ``status`` event names the effect, the tier, the magnitude (``None``
        with no dice) and the figure the craft's latest action named,
        passed through as given: any figure, or none, with no check on it
        and no other chosen in its place.

        Args:
            caster: The caster.
            working: The working that went off.
            effect: Its narrated effect.
            target_id: The figure the craft named, or ``None``.
        """
        tier = working.level
        dice = effect.dice_at(tier)
        magnitude: int | None = None
        magnitude_note = ""
        if dice is not None:
            record, _sequence = self.roll(
                dice, purpose="working magnitude", actor=caster.name
            )
            magnitude = record.total
            magnitude_note = f", magnitude {magnitude}"
        target_note = (
            "" if target_id is None else f" at {self.state.by_id(target_id).name}"
        )
        self.emit(
            "status",
            f"{caster.name}'s {working.name} goes off{target_note}"
            f"{magnitude_note}: its effect is the Game Master's to describe",
            actor=caster.name,
            payload={
                "working_effect": effect.key,
                "tier": tier,
                "narrated": True,
                "target": target_id,
                "magnitude": magnitude,
            },
        )

    def _casting_success_tier(
        self,
        combatant: CombatantState,
        spell: Spell,
        magic: MagicRules,
        natural_total: int,
        refund_cap: int,
    ) -> CastingSuccessTier | None:
        """Narrate a successful casting roll's tier and pay its refund
        (tarmar-engine #26).

        The tier comes from the injected table by the roll's natural total;
        its effect bonus is returned to :meth:`cast_spell` to add to the
        spell's rolled effect, and the payload reports it only for a spell
        with one. The refund is paid here, before any Control Roll, so a
        Runaway does not take it back, and is capped at ``refund_cap``: what
        the cast cost, pushed mana included, or, where Borrowing's refund
        refills the pool and leaves the debt, only what the pool paid. With
        injected Borrowing rules that say so, it pays the debt before it
        refills the pool (:meth:`_regain_mana`).
        """
        tier = magic.success_tier(natural_total)
        if tier is None:
            return None
        refund = min(tier.mana_refund, refund_cap)
        applied_bonus = tier.effect_bonus if spell_effect_kind(spell) is not None else 0
        debt_paid = self._regain_mana(combatant, refund)
        refund_note = ""
        if refund:
            debt_note = (
                f", {debt_paid} of it to the debt, {combatant.debt} owed"
                if debt_paid
                else ""
            )
            refund_note = f"; {refund} mana back{debt_note}, {combatant.mana} left"
        tier_payload: dict[str, str | int] = {
            "spell": spell.key,
            "success_tier": tier.key,
            "natural_total": natural_total,
            "effect_bonus": applied_bonus,
            "mana_refund": refund,
            "mana_left": combatant.mana,
        }
        # Only with Borrowing rules injected, as the cast's own keys.
        if magic.borrowing is not None:
            tier_payload["debt_paid"] = debt_paid
            tier_payload["debt"] = combatant.debt
        self.emit(
            "status",
            f"{combatant.name}'s casting of {spell.name} is "
            f"{combat_math.with_article(tier.label)} "
            f"(natural {natural_total}){refund_note}",
            actor=combatant.name,
            payload=tier_payload,
        )
        return tier

    def _regain_mana(self, combatant: CombatantState, amount: int) -> int:
        """Hand mana back to a caster; returns how much of it paid the debt.

        With injected Borrowing rules whose ``refunds_pay_debt_first`` is
        set, the debt takes the mana first and the pool the rest; otherwise
        the pool takes it all and the debt stands.
        """
        magic = self.profile.magic
        borrowing = None if magic is None else magic.borrowing
        debt_paid = 0
        if borrowing is not None and borrowing.refunds_pay_debt_first:
            debt_paid = min(amount, combatant.debt)
            combatant.debt -= debt_paid
        combatant.mana += amount - debt_paid
        return debt_paid

    def _roll_under(
        self, dice: str, *, purpose: str, target: int, automatic_totals: frozenset[int]
    ) -> RollUnder:
        """Throw a roll-under magic roll without logging it.

        The caller logs it with :meth:`emit_roll`, once it knows the outcome
        to name.
        """
        record = self.roll_unlogged(dice, purpose=purpose, target_number=target)
        natural_total = sum(record.faces)
        return RollUnder(
            record=record,
            natural_total=natural_total,
            margin=record.total - target,
            automatic=natural_total in automatic_totals,
        )

    def _push_control_roll(
        self,
        combatant: CombatantState,
        spell: Spell,
        push: PushRules,
        push_mana: int,
    ) -> tuple[bool, int]:
        """Roll a pushed spell's Control Roll and narrate its outcome
        (tarmar-engine #27).

        Roll-under against the injected attribute, less the injected penalty
        per mana invested, and the same injury and off-balance penalties the
        casting roll took. A natural total on the injected automatic-Runaway
        list is a Runaway whatever the target; otherwise a failure's margin
        picks its band. A Runaway is flagged in the payload and, with injected
        Runaway rules, begins (:meth:`_begin_runaway`).

        Returns:
            Whether the spell takes effect, and the push's effect bonus.
        """
        invested = push.mana_invested(spell, push_mana)
        target = (
            attribute_score(combatant, push.control_attribute)
            - push.penalty_per_mana * invested
            - self._action_roll_penalty(combatant)
        )
        control = self._roll_under(
            push.control_dice,
            purpose="control",
            target=target,
            automatic_totals=push.automatic_runaway_totals,
        )
        margin = control.margin
        band = failed_band(
            push.failure_bands,
            margin,
            automatic=control.automatic,
            automatic_band=push.runaway_band(),
        )
        held = band is None
        runaway = band is not None and band.is_runaway
        outcome = ROLL_HELD if band is None else band.label
        control_sequence = self.emit_roll(
            control.record,
            actor=combatant.name,
            versus=push.control_attribute,
            roll_under=True,
            outcome=outcome,
        )
        takes_effect = band is None or band.spell_takes_effect
        bonus_applies = band is None or band.push_bonus_applies
        push_bonus = push.effect_bonus(spell, push_mana) if bonus_applies else 0
        if runaway:
            message = f"{spell.name} runs away from {combatant.name}"
        elif band is None:
            message = f"{combatant.name} holds the pushed {spell.name}"
        else:
            message = f"{combatant.name}'s pushed {spell.name}: {band.label}"
        if not takes_effect:
            message += "; the spell does not take effect"
        self.emit(
            "status",
            message,
            actor=combatant.name,
            payload={
                "spell": spell.key,
                "push_mana": push_mana,
                "mana_invested": invested,
                "held": held,
                "control_band": None if band is None else band.key,
                "control_margin": margin,
                "control_roll": control_sequence,
                "takes_effect": takes_effect,
                "push_bonus": push_bonus,
                "runaway": runaway,
                **told_by(control.record, outcome),
            },
        )
        if runaway:
            self._begin_runaway(combatant, spell, casting_mana(spell, push_mana))
        return takes_effect, push_bonus

    def _debt_roll(
        self,
        combatant: CombatantState,
        spell: Spell,
        borrowing: BorrowingRules,
        *,
        cost: int,
        target_id: int | None = None,
    ) -> None:
        """Roll a borrowing cast's debt roll and narrate its outcome
        (tarmar-engine #28).

        Made after the spell has resolved, whatever became of it: a failed
        casting roll that paid, a Control Roll that stopped the spell and an
        aim that missed all still owe. Roll-under against the injected
        attributes summed, less the injected penalty per point of debt owed
        now (any refund already applied) and the casting roll's injury band
        and off-balance penalty, as the Control Roll takes them. It is made
        even when a refund has paid the whole debt back: the caster borrowed
        on this cast. A failure's margin picks its injected band; a natural
        total on the injected automatic list fails whatever the target and
        lands in the last, open-ended band whatever the margin. The failure
        is narrated by its band's label, in a second event; the band's cost,
        its cost per point of debt times the debt owed at the roll, is taken
        from its pool by :meth:`apply_pool_cost`,
        so unconsciousness and death apply as for any other loss; and a
        Runaway band, with injected Runaway rules, begins one
        (:meth:`_begin_runaway`). The spell has already resolved and stands.

        Args:
            combatant: The caster who borrowed.
            spell: The spell the casting was of.
            borrowing: The injected Borrowing rules.
            cost: The casting's whole mana, pushed mana included: the
                original cost of a Runaway a band starts.
        """
        target = borrowing.debt_target(
            combatant, combatant.debt
        ) - self._action_roll_penalty(combatant)
        debt = self._roll_under(
            borrowing.debt_dice,
            purpose="debt",
            target=target,
            automatic_totals=borrowing.automatic_failure_totals,
        )
        band = failed_band(
            borrowing.failure_bands,
            debt.margin,
            automatic=debt.automatic,
            automatic_band=borrowing.automatic_band(),
        )
        held = band is None
        outcome = ROLL_HELD if held else ROLL_FAILED
        debt_sequence = self.emit_roll(
            debt.record,
            actor=combatant.name,
            versus=borrowing.versus,
            roll_under=True,
            outcome=outcome,
        )
        verdict = "holds" if held else "fails"
        self.emit(
            "status",
            f"{combatant.name} {verdict} the debt roll for {spell.name} "
            f"({combatant.debt} owed)",
            actor=combatant.name,
            payload={
                "spell": spell.key,
                "debt_roll": debt_sequence,
                "dice": borrowing.debt_dice,
                "natural": debt.natural_total,
                "target": target,
                "debt": combatant.debt,
                "held": held,
                "automatic": debt.automatic,
                **told_by(debt.record, outcome),
            },
        )
        if band is None:
            return
        band_cost = band.cost(combatant.debt)
        cost_pool = band.cost_pool if band_cost else None
        message = f"{combatant.name}'s failed debt for {spell.name}: {band.label}"
        if cost_pool is not None:
            message += f", costing {band_cost} {cost_pool}"
        self.emit(
            "status",
            message,
            actor=combatant.name,
            payload={
                "spell": spell.key,
                "debt_failure": band.key,
                "label": band.label,
                "runaway": band.is_runaway,
                "cost_pool": cost_pool,
                "cost": band_cost,
            },
        )
        if cost_pool is not None:
            self.apply_pool_cost(
                combatant,
                cost_pool,
                band_cost,
                f"on the failed debt for {spell.name}",
                chain=[debt_sequence],
            )
        if band.is_runaway:
            self._begin_runaway(combatant, spell, cost, target_id=target_id)

    # ----------------------------------------------------------------- runaway
    def _runaway_rules(self, combatant: CombatantState) -> RunawayRules:
        """The profile's injected Runaway rules.

        Raises:
            ValueError: when the profile has none, for an action that needs
                them.
        """
        magic = self.profile.magic
        if magic is None or magic.runaway is None:
            raise ValueError(
                f"{combatant.name} anchors a Runaway but the "
                f"{self.profile.name!r} profile has no Runaway rules"
            )
        return magic.runaway

    def _begin_runaway(
        self,
        combatant: CombatantState,
        spell: Spell,
        original_cost: int,
        caught_from: int | None = None,
        *,
        target_id: int | None = None,
    ) -> None:
        """Start a Runaway on a combatant, with injected Runaway rules.

        Without them nothing happens: the payload flag that called it is the
        whole of a Runaway, as before tarmar-engine #30. A combatant already
        feeding a Runaway keeps that one (house reading
        ``one_runaway_at_a_time``), and the log says so.

        Args:
            combatant: The combatant the spell runs away from.
            spell: The spell.
            original_cost: The mana its casting cost, pushed mana included.
            caught_from: The combatant a failed helper's anchor caught it
                from, or ``None``.
            target_id: The figure its casting named, or ``None``. Kept for a
                spell a friend was to be under, whom an anchor leaves it on
                (house reading ``anchored_spell_stays_on_the_friend``).
        """
        magic = self.profile.magic
        if magic is None or magic.runaway is None:
            return
        if combatant.runaway is not None:
            kept = spell_for(combatant.runaway.spell_key, magic)
            self.emit(
                "info",
                f"{combatant.name} already feeds a runaway {kept.name}; "
                f"{spell.name} starts no second Runaway",
                actor=combatant.name,
                payload={"spell": spell.key, "runaway_kept": kept.key},
            )
            return
        combatant.runaway = RunawayState(
            spell_key=spell.key,
            original_cost=original_cost,
            turns_running=0,
            caught_from=caught_from,
            target_id=(
                target_id
                if spell.continuing
                and spell.friend_beside
                and target_id != combatant.combatant_id
                else None
            ),
        )
        payload: dict[str, str | int | bool] = {
            "runaway_begins": True,
            "spell": spell.key,
            "original_cost": original_cost,
        }
        caught_note = ""
        if caught_from is not None:
            payload["caught_from"] = caught_from
            caught_note = f", caught from {self.state.by_id(caught_from).name}"
        self.emit(
            "status",
            f"{spell.name} runs away and will feed on {combatant.name} each turn "
            f"({original_cost} mana cast{caught_note})",
            actor=combatant.name,
            payload=payload,
        )

    def _feed_runaway(self, caster: CombatantState, rules: RunawayRules) -> None:
        """One later turn of a caster's Runaway, in phase 2 (house reading
        ``runaway_drain_in_renew_phase``).

        The drain comes off the caster's mana first. When the mana is gone a
        conscious caster falls unconscious by the engine's one path
        (:meth:`_fall_unconscious`), and the rest of the drain, and every
        later turn's, comes off the injected overflow pool. Past the injected
        death line the caster dies (:meth:`_die`) and the Runaway ends with
        them. The spell's effect is not applied again: the turns it has run
        and the injected growth per turn are carried in the payload for the
        caller to narrate (house reading
        ``runaway_effect_is_narrated_not_reapplied``).
        """
        running = caster.runaway
        if running is None:
            return
        spell = spell_for(running.spell_key, self.profile.magic)
        running.turns_running += 1
        drain = rules.drain(running.original_cost)
        drained_mana = min(drain, max(0, caster.mana))
        caster.mana -= drained_mana
        drained_pool = drain - drained_mana
        pool = rules.overflow_pool
        setattr(caster, pool, getattr(caster, pool) - drained_pool)
        pool_left = getattr(caster, pool)
        falls = caster.conscious and caster.mana <= 0
        drained = f"{drained_mana} mana ({caster.mana} left)"
        if drained_pool:
            drained += f" and {drained_pool} {pool} ({pool_left} left)"
        message = (
            f"{spell.name} feeds on {caster.name}, turn {running.turns_running}: "
            f"it drains {drained}"
        )
        if falls:
            message += f"; {caster.name} falls unconscious"
        drain_sequence = self.emit(
            "status",
            message,
            actor=caster.name,
            payload={
                "runaway_drain": True,
                "spell": spell.key,
                "turn": running.turns_running,
                "drained_mana": drained_mana,
                "drained_pool": drained_pool,
                "pool": pool,
                "pool_left": pool_left,
                "mana": caster.mana,
                "unconscious": falls or not caster.conscious,
                "effect_bonus_per_turn": rules.effect_bonus_per_turn,
            },
        )
        if falls:
            self._fall_unconscious(caster, [])
        if caster.mana <= 0:
            caster.emptied_by_runaway = True
        death_line = rules.death_line(caster)
        if not drained_pool or death_line is None:
            return
        if not rules.past_death_line(caster):
            return
        self.emit(
            "status",
            f"{spell.name} has drained {caster.name}'s {pool} to {pool_left}, "
            f"at or past the line at {death_line}; {caster.name} dies",
            actor=caster.name,
            payload={
                "runaway_death": True,
                "spell": spell.key,
                "pool": pool,
                "pool_left": pool_left,
                "death_line": death_line,
            },
        )
        caster.fatal_chain.append(drain_sequence)
        self._die(caster)

    def anchor_runaway(self, anchorer: CombatantState) -> None:
        """Phase 5's anchor: take a Runaway back under control.

        A combatant anchoring its own Runaway rolls the injected self-anchor
        roll; one anchoring another's pays the injected helper cost first,
        whatever comes of it, and rolls the helper roll. Either roll is
        roll-under against the injected attribute less the casting roll's
        injury band and off-balance penalty (house reading
        ``anchor_takes_casting_penalties``). Held: the Runaway ends; a
        continuing spell becomes an ordinary active spell of the anchorer, to
        renew or let lapse, and any other spell, its effect already had,
        simply stops (house reading ``anchored_spell_becomes_the_anchorers``).
        Either way the turns it ran are recorded for its growth
        (:meth:`_anchored_growth`). One cast on a friend stays on that friend,
        the anchorer's to renew, and with the friend dead or gone it stops and
        nothing is recorded (house reading
        ``anchored_spell_stays_on_the_friend``).
        Failed: the Runaway runs on, and a failed helper is caught by one of
        its own when the rules say so.

        Raises:
            ValueError: with no Runaway rules injected, or no anchor chosen.
        """
        rules = self._runaway_rules(anchorer)
        if anchorer.chosen_anchor is None:
            raise ValueError(f"{anchorer.name} anchors no one's Runaway")
        owner = self.state.by_id(anchorer.chosen_anchor)
        running = owner.runaway
        if running is None or not owner.alive:
            self.emit(
                "info",
                f"{anchorer.name} finds no Runaway on {owner.name} to anchor",
                actor=anchorer.name,
                payload={"anchor_target": owner.combatant_id},
            )
            return
        spell = spell_for(running.spell_key, self.profile.magic)
        helping = owner is not anchorer
        rule = rules.helper_anchor if helping else rules.self_anchor
        cost = rules.helper_cost(running.original_cost) if helping else 0
        if anchorer.mana < cost:
            self.emit(
                "info",
                f"{anchorer.name} lacks the {cost} mana to anchor "
                f"{owner.name}'s {spell.name}",
                actor=anchorer.name,
                payload={"anchor_target": owner.combatant_id},
            )
            return
        anchorer.mana -= cost
        target = attribute_score(anchorer, rule.attribute) - self._action_roll_penalty(
            anchorer
        )
        anchor = self._roll_under(
            rule.dice, purpose="anchor", target=target, automatic_totals=frozenset()
        )
        held = anchor.margin <= 0
        outcome = ROLL_HELD if held else ROLL_FAILED
        anchor_sequence = self.emit_roll(
            anchor.record,
            actor=anchorer.name,
            versus=rule.attribute,
            roll_under=True,
            outcome=outcome,
        )
        caught = not held and helping and rules.helper_failure_catches_helper
        payload: dict[str, object] = {
            "spell": spell.key,
            "anchor_target": owner.combatant_id,
            "helper": anchorer.combatant_id if helping else None,
            "held": held,
            "anchor_roll": anchor_sequence,
            "target": target,
            "paid": cost,
            "mana_left": anchorer.mana,
            "caught": caught,
            **told_by(anchor.record, outcome),
        }
        whose = f"{owner.name}'s {spell.name}" if helping else spell.name
        paid_note = f" ({cost} mana paid, {anchorer.mana} left)" if helping else ""
        if held:
            owner.runaway = None
            # Whom a continuing spell was on and whom it is on now: one on a
            # friend stays where it is, if they live.
            was_on: CombatantState | None = owner
            now_on: CombatantState | None = anchorer
            stays = ""
            if running.target_id is not None:
                # "target" is the anchor roll's number here.
                payload["friend"] = running.target_id
                was_on = now_on = next(
                    (
                        figure
                        for figure in self.state.combatants
                        if figure.alive and figure.combatant_id == running.target_id
                    ),
                    None,
                )
                stays = "" if now_on is None else f" on {now_on.name}"
            for key, figure in self.state.spells_kept_by(owner):
                if key == spell.key and figure is was_on:
                    self._end_active_spell(owner, key, figure)
            control = "it stops"
            if now_on is not None:
                anchorer.anchored_turns_running[spell.key] = running.turns_running
                if spell.continuing:
                    self._put_spell(anchorer, spell.key, now_on)
                    control = f"it is {anchorer.name}'s to renew or let lapse{stays}"
            payload["runaway_turns_running"] = running.turns_running
            self.emit(
                "status",
                f"{anchorer.name} anchors {whose} after {running.turns_running} "
                f"turn(s){paid_note}; {control}",
                actor=anchorer.name,
                payload=payload,
            )
            return
        caught_note = f"; {anchorer.name} is caught by it" if caught else ""
        self.emit(
            "status",
            f"{anchorer.name} fails to anchor {whose}{paid_note}; it runs on"
            f"{caught_note}",
            actor=anchorer.name,
            payload=payload,
        )
        if caught:
            self._begin_runaway(
                anchorer,
                spell,
                running.original_cost,
                caught_from=owner.combatant_id,
                target_id=running.target_id,
            )

    # ------------------------------------------------------------ counterspell
    @staticmethod
    def _counter_choice(candidate: policy.Candidate) -> tuple[int, int] | None:
        """The ``(caster id, mana)`` a chosen counter declares, or ``None``.

        Raises:
            ValueError: for a counter that names its caster by no id.
        """
        if candidate.counter_mana is None:
            return None
        if not isinstance(candidate.target_id, int):
            raise ValueError(f"{candidate.name} names no caster to counter")
        return candidate.target_id, candidate.counter_mana

    @staticmethod
    def _escalates(caster: CombatantState) -> bool:
        """Does the caster's chosen action press its countered spell again:
        a cast of the contest's spell at the contest's target, the same
        figure or the same hex?"""
        contest = caster.contest
        return (
            contest is not None
            and actions.base_option(caster.chosen_letter) in actions.CAST_OPTIONS
            and caster.chosen_spell == contest.spell_key
            and policy.same_recipient(caster, caster.chosen_target, contest.target_id)
            and TurnRunner._aimed_hex(caster) == contest.target_hex
        )

    def _end_contest(self, caster: CombatantState, reason: str) -> None:
        """End the caster's contest and say why (a key of
        :data:`CONTEST_END_REASONS`)."""
        contest = caster.contest
        if contest is None:
            return
        caster.contest = None
        spell = spell_for(contest.spell_key, self.profile.magic)
        self.emit(
            "status",
            f"{caster.name} {CONTEST_END_REASONS[reason]}: the contest over "
            f"{spell.name} ends after {contest.turns} counter(s)",
            actor=caster.name,
            payload={
                "contest_ended": True,
                "spell": spell.key,
                "reason": reason,
                "turns": contest.turns,
            },
        )

    def _counterspell_rules(self, combatant: CombatantState) -> CounterspellRules:
        """The profile's injected Counterspell rules.

        Raises:
            ValueError: when the profile has none, for a counter chosen.
        """
        magic = self.profile.magic
        if magic is None or magic.counterspell is None:
            raise ValueError(
                f"{combatant.name} counters a spell but the "
                f"{self.profile.name!r} profile has no Counterspell rules"
            )
        return magic.counterspell

    def declare_counter(self, defender: CombatantState) -> None:
        """Phase 5's counter: pay the commitment and stand against the caster.

        Taken at the defender's own action, or at its caster's cast when the
        caster acts first (:meth:`_oppose_cast`), whichever comes first; the
        other is then a logged no-op. A defender short of the mana declares
        nothing. A declared counter meets the caster's next cast this turn,
        or lapses at the end of the Actions phase with its mana spent
        (:meth:`_lapse_counters`).

        A Game Master may have lifted the commitment bounds for the defender
        (:data:`~.magic.COUNTER_BOUNDS`): any commitment from
        :data:`~.magic.LIFTED_COUNTER_MINIMUM` up is then allowed, and one
        outside the injected bounds is flagged in the payload under
        :data:`~.magic.LIFTED_BOUNDS_KEY`.

        Raises:
            ValueError: with no Counterspell rules injected, no counter
                chosen, or a commitment outside the injected bounds (with
                them lifted, below the lifted minimum).
        """
        rules = self._counterspell_rules(defender)
        if defender.chosen_counter is None:
            raise ValueError(f"{defender.name} counters no one's spell")
        caster_id, mana = defender.chosen_counter
        caster = self.state.by_id(caster_id)
        if defender.combatant_id in self._counters_taken:
            self.emit(
                "info",
                f"{defender.name}'s counter was declared at {caster.name}'s cast",
                actor=defender.name,
                payload={"counter_taken_at_cast": True, "caster": caster_id},
            )
            return
        self._counters_taken.add(defender.combatant_id)
        lifted = bound_lifted(defender, COUNTER_BOUNDS)
        if not rules.allows(mana, bounds_lifted=lifted):
            least, most = rules.bounds(bounds_lifted=lifted)
            raise ValueError(
                f"{defender.name} commits {mana} mana to a counter; the rules "
                f"allow {least} to {'the purse' if most is None else most}"
            )
        if defender.mana < mana:
            self.emit(
                "info",
                f"{defender.name} lacks the {mana} mana to counter {caster.name}",
                actor=defender.name,
                payload={"caster": caster_id},
            )
            return
        defender.mana -= mana
        defender.counter = CounterState(
            caster_id=caster_id, mana_committed=mana, declared_turn=self.state.turn
        )
        payload: dict[str, bool | int | list[str]] = {
            "counter_declared": True,
            "caster": caster_id,
            "mana": mana,
            "mana_left": defender.mana,
        }
        passed = rules.lifted_bounds_passed(mana)
        if passed:
            payload[LIFTED_BOUNDS_KEY] = list(passed)
        self.emit(
            "status",
            f"{defender.name} commits {mana} mana to counter {caster.name}'s "
            f"spell ({defender.mana} left)",
            actor=defender.name,
            payload=payload,
        )

    def _oppose_cast(
        self,
        caster: CombatantState,
        spell: Spell,
        cost: int,
        *,
        target_id: int | None,
        target_hex: hexes.Hex | None = None,
        true_cast: bool = False,
        stands: bool = True,
    ) -> ContestState | None:
        """Meet a cast with every counter against its caster (tarmar-engine
        #31); the contest of a countered cast, or ``None``.

        A defender that chose a counter against this caster and has not
        acted yet declares it now (house reading
        ``counter_resolves_at_the_cast``). With no counter declared the cast
        goes on, and a contest it was pressing ends. Otherwise each side rolls
        the injected dice plus its score in the injected attribute plus the
        bonus its mana buys: the caster's whole casting cost, pushed mana
        included, less the casting roll's injury band and off-balance
        penalty; each defender's commitment, less its own injury band. The
        caster must beat the highest defender, ties by the injected rule.
        Every declared counter is spent either way. Through, the contest
        ends; countered, it stands on the caster for a later turn.

        With a familiarity bonus injected
        (:attr:`~.magic.CounterspellRules.familiarity_per_level`), each side
        adds it once per level of its familiarity with the spell cast: the
        caster by :meth:`~.magic.CounterspellRules.caster_familiarity`, each
        defender by :meth:`~.magic.CounterspellRules.defender_familiarity`.
        The result then names the caster's level (``caster_familiarity``)
        and, for each defender, its level and what that rests on
        (``familiarity`` and ``familiarity_source``). With none injected no
        familiarity is read, and the rolls and the result are as they were
        before there was any.

        Args:
            caster: The caster.
            spell: The spell cast.
            cost: The casting's whole mana, pushed mana included.
            target_id: The figure the casting names, which a contest keeps.
            target_hex: The hex it is aimed at in place of a figure, which a
                contest keeps too.
            true_cast: Is this a True cast? The caster's familiarity turns
                on it (house reading ``true_cast_familiarity``).
            stands: Does a countered casting leave its contest standing on
                the caster, to be pressed again? ``False`` returns the
                contest without keeping it.

        Raises:
            KeyError: with a familiarity bonus injected, for a spell a
                defender knows that the catalog does not hold.
        """
        magic = self.profile.magic
        rules = None if magic is None else magic.counterspell
        if magic is None or rules is None:
            return None
        for defender in self.state.active_combatants():
            choice = defender.chosen_counter
            if (
                defender.may_act
                and choice is not None
                and choice[0] == caster.combatant_id
                and defender.combatant_id not in self._counters_taken
            ):
                self.declare_counter(defender)
        opposing = [
            (defender, counter)
            for defender in sorted(
                self.state.active_combatants(),
                key=lambda combatant: combatant.combatant_id,
            )
            if defender.may_act
            and (counter := defender.counter) is not None
            and counter.caster_id == caster.combatant_id
        ]
        if not opposing:
            self._end_contest(caster, "unopposed")
            return None
        attribute = rules.opposed_attribute
        caster_bonus = rules.bonus_for(cost)
        # Familiarity is read only where it counts for something, so rules
        # that inject none roll and report exactly as they always have.
        counts_familiarity = rules.counts_familiarity
        caster_familiarity = (
            rules.caster_familiarity(
                caster, spell, magic.true_level(caster), true_cast=true_cast
            )
            if counts_familiarity
            else 0
        )
        unread: tuple[int, FamiliaritySource | None] = (0, None)
        defender_familiarity = {
            defender.combatant_id: (
                rules.defender_familiarity(defender, spell, magic.true_level(defender))
                if counts_familiarity
                else unread
            )
            for defender, _ in opposing
        }
        caster_record = self.roll_unlogged(
            rules.opposed_dice,
            purpose="counter",
            modifier=attribute_score(caster, attribute)
            + caster_bonus
            + rules.familiarity_bonus(caster_familiarity)
            - self._action_roll_penalty(caster),
        )
        defender_records = [
            (
                defender,
                counter,
                self.roll_unlogged(
                    rules.opposed_dice,
                    purpose="counter",
                    modifier=attribute_score(defender, attribute)
                    + rules.bonus_for(counter.mana_committed)
                    + rules.familiarity_bonus(
                        defender_familiarity[defender.combatant_id][0]
                    )
                    - self.profile.reactions.injury_penalty(defender),
                ),
            )
            for defender, counter in opposing
        ]
        highest = max(record.total for _, _, record in defender_records)
        through = rules.caster_gets_through(caster_record.total, highest)
        outcome = "gets through" if through else "countered"
        caster_sequence = self.emit_roll(
            caster_record,
            actor=caster.name,
            versus=attribute,
            outcome=outcome,
        )
        defender_totals: list[dict[str, int | str | None]] = []
        for defender, counter, record in defender_records:
            sequence = self.emit_roll(
                record,
                actor=defender.name,
                versus=attribute,
                outcome="overcome" if through else "counters",
            )
            entry: dict[str, int | str | None] = {
                "defender": defender.combatant_id,
                "total": record.total,
                "mana": counter.mana_committed,
                "bonus": rules.bonus_for(counter.mana_committed),
                "roll": sequence,
            }
            if counts_familiarity:
                level, source = defender_familiarity[defender.combatant_id]
                entry["familiarity"] = level
                entry["familiarity_source"] = None if source is None else source.value
            defender_totals.append(entry)
            defender.counter = None
        defender_ids = [defender.combatant_id for defender, _ in opposing]
        familiarity_keys: dict[str, int] = (
            {"caster_familiarity": caster_familiarity} if counts_familiarity else {}
        )
        self.emit(
            "status",
            f"{caster.name}'s {spell.name} "
            f"{'gets through' if through else 'is countered'}: "
            f"{caster_record.total} against "
            f"{', '.join(str(entry['total']) for entry in defender_totals)}",
            actor=caster.name,
            payload={
                "counter_result": True,
                "spell": spell.key,
                "caster_total": caster_record.total,
                "caster_bonus": caster_bonus,
                **familiarity_keys,
                "caster_roll": caster_sequence,
                "defender_totals": defender_totals,
                "countered": not through,
                **told_by(caster_record, outcome),
            },
        )
        if through:
            self._end_contest(caster, "through")
            return None
        turns = 1 if caster.contest is None else caster.contest.turns + 1
        contest = ContestState(
            spell_key=spell.key,
            target_id=target_id,
            defender_ids=defender_ids,
            turns=turns,
            target_hex=target_hex,
        )
        if stands:
            caster.contest = contest
        return contest

    def _lapse_counters(self) -> None:
        """At the end of the Actions phase, every counter no cast met lapses,
        its mana spent (house reading ``committed_mana_is_spent``)."""
        for defender in self.state.combatants:
            counter = defender.counter
            if counter is None:
                continue
            defender.counter = None
            caster = self.state.by_id(counter.caster_id)
            self.emit(
                "status",
                f"{defender.name}'s counter against {caster.name} meets no "
                f"spell; its {counter.mana_committed} mana is spent",
                actor=defender.name,
                payload={
                    "counter_lapsed": True,
                    "caster": counter.caster_id,
                    "mana": counter.mana_committed,
                },
            )

    # ------------------------------------------------------------------ damage
    def apply_damage(
        self,
        attacker: CombatantState,
        defender: CombatantState,
        net: int,
        *,
        raw: int,
        reaches_body: bool,
        chain: list[int],
        body_only: bool = False,
        share_of: tuple[int, int] | None = None,
        armour_helps: bool = True,
    ) -> None:
        """Apply post-armour damage and record the roll chain that caused it.

        attack-rolls.md: damage applies to Fatigue first; a severe critical
        reaches Body as well. The ``chain`` (to-hit and damage roll sequence
        numbers) is remembered on the defender so a later death event can
        cite the exact rolls that killed them.

        Damage that lands on a defender with a craft standing, and leaves
        them active, forces their interruption roll
        (:meth:`_interruption_roll`; house reading
        ``craft_hit_is_damage_that_lands``). A blow the armour stops
        entirely lands nothing and forces none.

        ``share_of`` is the damage rolled and what it was divided by, for a
        figure that takes a share of a burst: ``raw`` is then that share, and
        the line shows the division ("half of 9 is 4") so that it agrees with
        the roll beside it.

        ``armour_helps`` is ``False`` for a spell that ignores armour, whose
        line says so in place of how much was stopped.
        """
        share_keys: dict[str, int] = {}
        share_text = ""
        if share_of is not None:
            rolled, divisor = share_of
            share_keys = {"rolled": rolled, "divisor": divisor}
            share_text = f"{_share_name(divisor)} of {rolled} is {raw}"
        dealt_text = share_text or f"{raw} rolled"
        if net <= 0:
            if not armour_helps or (share_text and raw == 0):
                stopped_text = f"{defender.name} takes no damage ({dealt_text})"
            else:
                stopped_text = (
                    f"{defender.name}'s armour stops the blow "
                    f"({dealt_text}, all of it stopped)"
                )
            self.emit(
                "damage",
                stopped_text,
                actor=attacker.name,
                payload={
                    "target": defender.combatant_id,
                    "net": 0,
                    "raw": raw,
                    "stopped": raw,
                    **share_keys,
                },
            )
            return
        if body_only:
            defender.body -= net
        else:
            defender.fatigue -= net
            if reaches_body:
                defender.body -= net
        defender.took_damage_this_turn = True
        defender.hits_this_turn += net
        attacker.dealt_damage_this_turn = True
        defender.fatal_chain = list(chain)
        pools = f"fatigue {defender.fatigue}/{defender.max_fatigue}"
        if reaches_body or body_only:
            pools += f", body {defender.body}/{defender.max_body}"
        # The subtraction is shown, not just its answer: "takes 5 damage"
        # beside a damage roll of 7 previously left the missing 2 unexplained
        # (#301).
        stopped = raw - net
        if not armour_helps:
            armour_text = f", {combat_math.ARMOUR_NO_HELP}"
        else:
            comma = "," if share_text else ""
            armour_text = f"{comma} less {stopped} stopped by armour"
        self.emit(
            "damage",
            f"{defender.name} takes {net} damage ({dealt_text}{armour_text}; {pools})",
            actor=attacker.name,
            payload={
                "target": defender.combatant_id,
                "net": net,
                "raw": raw,
                "stopped": stopped,
                FATIGUE_POOL: defender.fatigue,
                BODY_POOL: defender.body,
                "chain": list(chain),
                **share_keys,
            },
        )
        self.check_unconsciousness(defender, chain)
        if defender.crafting is not None and defender.active:
            self._interruption_roll(defender, chain)

    def check_unconsciousness(
        self, combatant: CombatantState, chain: list[int]
    ) -> None:
        """Pool at or below 0 → unconscious — the reactions seam's verdict
        (injury-thresholds semantics under the Tarmar profile)."""
        if not combatant.conscious:
            return
        if not self.profile.reactions.unconscious(combatant):
            return
        self._fall_unconscious(combatant, chain)

    def _fall_unconscious(self, combatant: CombatantState, chain: list[int]) -> None:
        """The engine's one fall into unconsciousness: the figure drops,
        the event is logged, a craft standing on it is lost
        (:meth:`_lose_working`, :attr:`~.magic.CastingEnding.UNCONSCIOUS`),
        the spells it keeps up on friends end (:meth:`_end_cut_off_spells`),
        any contest over a countered spell of its ends (:meth:`_end_contest`),
        and its grapples end.

        The craft is lost after the figure is down, so a craft that borrowed
        makes no debt roll, and what the lost working drains names no rolls
        of its own: the figure's fatal chain stands as the fall left it.
        """
        # One from before this fall is over: the figure was up again since.
        combatant.emptied_by_runaway = False
        combatant.conscious = False
        combatant.prone = True
        if chain:
            combatant.fatal_chain = list(chain)
        self.emit(
            "status",
            f"{combatant.name} collapses unconscious",
            actor=combatant.name,
            payload={"unconscious": True, "chain": list(chain)},
        )
        if combatant.crafting is not None:
            self._lose_working(combatant, CastingEnding.UNCONSCIOUS)
        self._end_cut_off_spells()
        self._end_contest(combatant, "unconscious")
        # A figure that has stopped fighting neither holds nor is held (#11).
        self._release_grapples_involving(combatant)

    def _wake(self, figure: CombatantState, healer: CombatantState) -> None:
        """The engine's one waking: a healing spell has put right all that
        kept the figure unconscious (Spencer's ruling of 2026-12-15,
        tarmar-studio #372; house rulings ``healing_wakes`` and
        ``woken_figure_acts_next_turn``).

        It lies where it fell, facing as it faced, and what the fall ended
        stays ended: a hold, a craft, a contest over a countered spell and the
        spells it kept up on friends ended then (a contest still standing on
        one the engine did not fell ends here), and its Dodge or Defend and any
        hand-to-hand, which the next turn's start would have cleared, end
        here. The rolls that felled it are no longer the ones a later death
        would cite.
        """
        self._end_contest(figure, "unconscious")
        figure.conscious = True
        figure.prone = True
        figure.woke_this_turn = True
        figure.emptied_by_runaway = False
        figure.defending = figure.dodging = False
        figure.fatal_chain = []
        self._leave_hand_to_hand(figure)
        self.emit(
            "status",
            f"{figure.name} wakes, lying where they fell, and can act from the "
            "next turn",
            actor=figure.name,
            payload={"woken": True, "healer": healer.combatant_id},
        )

    def _say_why_still_down(
        self,
        figure: CombatantState,
        healer: CombatantState,
        kept_down_by: tuple[KeptDownBy, ...],
    ) -> None:
        """Log what keeps a figure unconscious that a healing spell has just
        healed (tarmar-studio #372): all that the rules still find, or, where
        they find nothing, that it is the Game Master's to wake."""
        causes = kept_down_by or (KeptDownBy.GAME_MASTER,)
        reasons = " and ".join(KEPT_DOWN_WORDS[cause] for cause in causes)
        self.emit(
            "status",
            f"{figure.name} stays unconscious: {reasons}",
            actor=figure.name,
            payload={
                "kept_down_by": [cause.value for cause in causes],
                "healer": healer.combatant_id,
            },
        )


def run_turn(
    state: BattleState,
    roller,
    sink: EventSink,
    choose_option,
    profile: RulesProfile | None = None,
    choose_retreat: RetreatChooser | None = None,
) -> None:
    """Run exactly one full turn of the battle. Mutates ``state``.

    ``profile`` selects the rules profile; omitted, the Tarmar profile runs.
    ``choose_retreat`` picks each forced retreat's hex and whether the pusher
    advances (#779); omitted, the AI's :func:`policy.choose_retreat` does.
    """
    TurnRunner(state, roller, sink, profile=profile, choose_retreat=choose_retreat).run(
        choose_option
    )
