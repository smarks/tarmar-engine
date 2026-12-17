"""Utility-based AI: score the legal action options, pick the best, show work.

The policy is deliberately shallow — no search, no learning, one turn of
lookahead (but for breaking away from hand-to-hand, forecast over the fight
it opens: :func:`_hth_disengage_candidate`). For the actor's situation it
enumerates the legal letters from
``action-options.md`` (via ``tarmar_engine.actions``), scores each with the
same arithmetic the engine resolves attacks with
(``tarmar_engine.combat_math`` + ``tarmar_rules.hit_probability``), and
returns every candidate with its score and a one-line rationale so the
decision event can log exactly what was considered.

Pure and dice-free: scoring uses probabilities and expectations only, so the
policy never consumes the battle's seeded Roller and cannot perturb replays.

**Grapple AI (issue #231) is deliberately dumb.** Attempting a grapple
(option "o") is always scored :data:`GRAPPLE_ATTEMPT_SCORE` — 0 — so the AI
never initiates one; full grapple tactics (weighing a hold against straight
damage, judging when to Release, etc.) are out of scope. Once a grapple is
live, :func:`_grappled_decision`/:func:`_grappler_decision` replace the
normal scoring entirely with a fixed default: a held figure always attempts
Struggle Free, and a grappler always Squeezes. Neither weighs Hold
Still/Strike Back or Maintain/Release against anything — they are only
listed as zero-score candidates so the decision log still shows what else
was on the table. A held figure's list also carries a cast for each spell
known at Spell Mastery 3, at zero, for a player to choose; never DRAW DAGGER,
since a held figure may not ready a new weapon (tarmar-engine #102).
Beasts never attempt a grapple at all (no hands to hold with); this is
consistent with the rest of their melee-only subset.

**The menu is the legal menu.** A game that lets a person choose (tarmar-
studio's manual control) offers exactly these candidates, so every option
the rules allow appears here even when the AI would never take it: Sprint,
DROP, the yielded variants of the movement options, and a weapon option
with nothing to rearm score 0 and sit after the options the AI scores.

**Inside hand-to-hand the menu is the HTH table** (tarmar-engine #19): t,
u, v and the casts its condition allows, from :func:`actions.legal_actions`
with ``in_hth``. The AI scores t, u and v and the casts: DRAW DAGGER by
the fight in close it opens (:func:`_draw_dagger_candidate`, tarmar-engine
#86), as v is scored by the fight breaking away opens. In a grapple it stays
a player's option.

**A candidate may carry a hex** (``Candidate.destination``, tarmar-engine
#20; :mod:`.movement`). The AI names none: its engaged options stand still,
its DROP drops in place, its MOVE, CHARGE and DODGE close on their target,
and its DISENGAGE (n, v) and Struggle Free leave the step to the engine when
the figure acts (straight back, then either flank), the forecast printing
the step it expects. A player may give any option
:func:`movement.legal_destinations` allows a hex, and the engine checks it.

**A cast may be aimed at a hex** (``Candidate.target_hex``, tarmar-studio
#365). The menu lists a damaging cast at figures and the AI aims at enemies; a
player may aim any such cast, its pushed, borrowing and True variants
included, at any hex :func:`legal_aim_hexes` lists, through
:func:`aimed_at_hex`, and the engine refuses any other.

**True Magic** (tarmar-engine #77). With True Magic rules among the injected
magic rules, a figure with a level in the True skill is offered, wherever a
cast is, a True cast of each spell it may True cast and each working it may
begin to craft (:func:`_cast_candidates`), and a figure with a craft standing
is offered that craft's continuation (:func:`_score_options`). The AI True
casts nothing. It crafts: a damaging working is weighed turn for turn against
its other options, never pushed and never borrowing (:func:`_crafts_of`).
With no True Magic rules, or for a figure with no level in the True skill,
none of it is on the menu.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
from itertools import count
from typing import TypeVar

from . import actions, burst, combat_math, hexes, movement, step_back, weapons
from . import resolution as combat
from .dice import parse_dice_expression, sum_ways
from .magic import (
    CHANNEL,
    COUNTER_BOUNDS,
    LIFTED_BOUNDS_KEY,
    PUSH_CAP,
    BorrowingRules,
    CastingFailureRules,
    ChannelUnclassifiedSpell,
    FamiliaritySource,
    MagicRules,
    PushRules,
    RollUnderRule,
    TrueMagicRules,
    WorkingEffect,
    attribute_score,
    bound_lifted,
    casting_mana,
    casting_success_ceiling,
    is_working_key,
    spell_for,
)
from .reactions import TarmarReactions
from .spells import (
    AIM_DICE,
    SPELLS,
    BurstRules,
    Spell,
    get_spell,
)
from .state import (
    CASTER_POOLS,
    BattleState,
    CombatantState,
    ContestState,
    CraftState,
    WeaponState,
)

#: Whatever an option is aimed with (tarmar-engine #21): its targets, or its
#: candidates at them.
Aimed = TypeVar("Aimed")

#: The key a candidate's forecast is carried under in its payload
#: (:class:`Forecast`, tarmar-engine #22).
FORECAST_KEY = "forecast"

# Utility knobs. Centralized so tuning the AI is a data change.
MOVE_BASE_SCORE = 1.0
DODGE_BASE_SCORE = 0.3
DEFEND_BASE_SCORE = 0.3
DISENGAGE_BASE_SCORE = 0.1
# The expected damage a turn at which guarding against it, or stepping out of
# it, counts in full; under it the option counts by the share of it there
# is. DEFEND and DISENGAGE read the blows of the enemies beside a figure,
# DODGE the shots of each enemy that may loose at it.
FULL_THREAT = 2.0
STAND_UP_SCORE = 5.0
HURT_THRESHOLD = 0.5  # fraction of the hurt gauge below which caution kicks in
BUFF_SCORE = 1.2  # flat value of a defensive continuing spell
HEAL_SCORE_PER_POINT = 0.45
# What waking a friend is worth beside the Fatigue it takes: a figure back in
# the fight, about a good blow a turn. Any friend a Heal may wake is so worth
# more than the same Fatigue on one still up.
WAKE_SCORE = 3.0
# A wounded beast guards itself: flat Defend bonus once its body gauge is
# below HURT_THRESHOLD (beasts read the hurt gauge from body, not fatigue —
# an animal presses on through exhaustion but shields a bleeding flank).
WOUNDED_BEAST_DEFEND_BONUS = 0.8
# Grapple valued at 0: full grapple tactics are out of scope (module
# docstring). The AI never spends its turn attempting one.
GRAPPLE_ATTEMPT_SCORE = 0.0
GRAPPLE_TACTICS_RATIONALE = "grapple tactics out of scope"
# How much room a fight a figure trades worse blows in must be won with to
# count as won, breaking away from hand-to-hand (tarmar-engine #64): the turns
# the figure would stand over the turns it takes to fell its partner. The
# forecast is in expectations, and a fight it shows narrowly won is lost
# about as often as not.
BREAK_AWAY_WIN_MARGIN = 2.0
# How long a fight in close may be forecast to last before a figure with a
# weapon worth getting free for breaks away whatever the forecast makes of
# the fight free (tarmar-engine #64). An armed figure trading bare-handed
# blows for dozens of turns is the defect that issue names, and the forecast
# of the fight free is the cautious half of the choice: it credits a figure
# only with what the menu's flat scores would have it play, so it can read a
# sword as worthless and leave its holder punching plate. Past this many
# turns the fight in close is not one to stay for. A round number, set once
# against whole seeded fights on a grid of 384 matchups with the AI on both
# sides: at 30, 40 and 50 the armed bare-handed strikes, the runs of a dozen
# and the unfinished fights are all under what they were before #64.
BREAK_AWAY_STALL_TURNS = 40
# How many times the figure's strike in close a weapon's blows must forecast
# a turn, at the partner it is held by, for the weapon to be worth leaving
# such a fight for: a swing, or a missile weapon's shots at the rate it keeps
# them up. A sword is several times a fist, and so is a crossbow against
# plate that fists scarcely touch; a bow scarcely better than a fist is not,
# nor a crossbow whose one shot in three turns is no more than its holder's
# fists do in that time, and their holders are left to the forecast, which
# has the shots of an archer an armed partner closes on right (archers sent
# rolling by the bound lost 16 fights in 100 more). The factor draws that
# line by what the weapon does, not by its kind.
BREAK_AWAY_BETTER_WEAPON_FACTOR = 2.0
# What a break away from a fight in close past that bound scores above the
# figure's strike there: enough to be chosen over it, and no claim that the
# roll is worth more than that.
BREAK_AWAY_STALL_EDGE = 0.05
# The die each figure rolls for its place in a turn's movement order
# (turn-sequence.md: "1d6 + adjDEX modifier").
INITIATIVE_DIE_SIDES = 6
# Getting a weapon back into an empty (or wrong) hand: flat, above any
# bare-handed or bow-in-melee alternative the menu leaves such a figure.
REARM_SCORE = 1.5
# The least of it, for a weapon that takes both hands and so costs the figure
# its shield (tarmar-engine #128): still above MOVE, DEFEND and a step away,
# or a figure with nothing else to take up would stand unarmed behind its
# shield for the rest of the fight.
REARM_LEAST_SCORE = 1.1
# The HTH table's "no-gesture spell" (tarmar-engine #19): the Spell Mastery
# level at which a spell needs no gestures (spell-mastery.md). A grapple's
# renewal asks the same (#821: "a spell that needs no gestures").
HTH_NO_GESTURE_MASTERY = 2
#: What begins the rationale of a cast or craft in hand-to-hand that drops
#: the weapon in hand (:func:`_note_the_weapon_dropped_to_cast`).
WEAPON_DROPPED_TO_CAST_NOTE = "The {weapon} dropped first, free: "
#: The options that cast with the caster's hands: CAST SPELL and CRAFT
#: WORKING, beginning or crafting on.
_CASTS_THAT_NEED_HANDS: frozenset[str] = frozenset(
    {*actions.CAST_OPTIONS, actions.CRAFT_OPTION}
)
# A grapple's casting (hand-to-hand-and-grappling.md, #821): "a spell you can
# cast with no hand gestures and no verbal component -- Spell Mastery level 2
# and 3 respectively"; both, so level 3 (coordinator's ruling, Spencer may
# overrule).
GRAPPLE_CAST_MASTERY = 3
# Options offered for a player to choose that the AI does not take: Sprint's
# Fatigue a turn (movement.SPRINT_FATIGUE_COST), going prone, drawing a
# dagger mid-hold.
PLAYER_ONLY_SCORE = 0.0
#: The options that are aimed, which alone may name a hex: a cast, and a craft
#: so that its own refusal can say a working takes none (tarmar-studio #365).
AIMING_OPTIONS: frozenset[str] = actions.CAST_OPTIONS | {actions.CRAFT_OPTION}
#: Why any other option may not, in the words :func:`aim_refusal` would use.
ONLY_SPELLS_AIM = "only a spell is aimed at a hex"
# Anchoring one's own Runaway is the only way to stop it feeding (tarmar-
# engine #30): flat, above every flat score here, and the AI's choice
# whatever else scores (house reading ``ai_anchors_only_itself``).
OWN_RUNAWAY_ANCHOR_SCORE = 10.0
#: The menu key of the anchor option (tarmar-engine #30), kept here for the
#: callers that read it from the policy: :data:`.actions.ANCHOR_OPTION`.
ANCHOR_OPTION = actions.ANCHOR_OPTION
#: What the name of a cast offered as a True cast adds to the cast's own
#: (tarmar-engine #77).
TRUE_CAST_MARK = "TRUE CAST"
#: What a forecast's expected damage says when every hit it counts is a
#: natural 20: no ordinary hit gets through the armour, or the blow hits on
#: that one face of the d20 alone (tarmar-engine #119). The studio's turn
#: menu says the same of the same blow.
NATURAL_TWENTY_ONLY = f"only on a natural {combat.DIE_FACES}"

#: The options that deal a non-ranged blow, which DEFEND's TN bonus is
#: against: ATTACK, CHARGE ATTACK (either ending) and HTH ATTACK.
MELEE_BLOW_OPTIONS: frozenset[str] = frozenset(
    {"j", "b", "t", actions.CHARGE_HTH_OPTION}
)
#: The two of them that strike in close and put the pair in hand-to-hand:
#: HTH ATTACK, and CHARGE ATTACK into hand-to-hand, the same strike after a
#: jog (tarmar-engine #116).
HTH_STRIKE_OPTIONS: frozenset[str] = frozenset({"t", actions.CHARGE_HTH_OPTION})
#: The two of them made with a hand weapon's swing, priced alike: ATTACK,
#: and CHARGE ATTACK, the same swing after a jog.
SWING_OPTIONS: frozenset[str] = actions.SWING_OPTIONS
#: The options that loose a shot, which DODGE's TN bonus is against:
#: MISSILE ATTACK and ONE LAST SHOT (:data:`.actions.SHOT_OPTIONS`).
SHOT_OPTIONS: frozenset[str] = actions.SHOT_OPTIONS

#: Decimal places every score and every factor behind it is printed to.
#: Scores are *built* from factors already rounded to this precision (see
#: :func:`product_of`), so a reader who multiplies the printed factors gets
#: the printed score back exactly — the tarmar-studio #301 complaint was a
#: rationale reading "60% x 4.7" beside a score of 2.835.
SCORE_PRECISION = 3


def round_score(value: float) -> float:
    """A score or factor at the precision the log prints it to."""
    return round(value, SCORE_PRECISION)


def product_of(*factors: float) -> float:
    """The product of the factors *as printed*, not as computed.

    Rounding each factor before multiplying is what makes the log
    checkable: the score stored on the candidate is exactly what a reader
    gets by multiplying the numbers in front of them. The lost precision is
    below any threshold the ranking cares about — candidates that differ by
    less than a thousandth were already a coin flip broken by letter order.
    """
    product = 1.0
    for factor in factors:
        product *= round_score(factor)
    return round_score(product)


def score_text(value: float) -> str:
    """A score or factor rendered for the log, at :data:`SCORE_PRECISION`."""
    return f"{value:.{SCORE_PRECISION}f}"


@dataclass(frozen=True)
class Forecast:
    """What an option expects to do to its target, as the figures its score
    and rationale are built from (tarmar-engine #22).

    Filled for an attack (ATTACK, a CHARGE that reaches, MISSILE, ONE LAST
    SHOT, a hand-to-hand strike), for a damaging cast and for a craft action
    on a damaging working; ``None`` on every
    other option. Each figure is held at :data:`SCORE_PRECISION`, as the
    rationale prints it: the rationale's working is :meth:`working`, and the
    forecast's own score, :attr:`score`, is the product of the two factors it
    prints. A caller reads the figures here rather than out of the prose.

    The forecast is what one attempt would do. The option's score may be
    adjusted after it, as its rationale then says: a wounded beast's caution
    scales it, a spell that bursts is scored by everyone its burst would
    strike and not its target alone (:func:`_burst_score`), and a throw of
    the only hand weapon carried, a borrowing cast,
    a True cast and a cast pressing a countered spell again
    (:func:`_mark_escalations`)
    are scored :data:`PLAYER_ONLY_SCORE` with their forecasts kept. A craft
    action's score is its forecast over the craft turns left, and nothing for
    a working whose drain would fell its caster (:func:`_crafts_of`).
    """

    #: The chance the option lands: P(hit) for a d20 attack; P(land) for a
    #: cast, its casting roll times, for a targeted spell, its aim roll.
    hit_chance: float
    #: The dice one landed hit rolls, e.g. ``"2d6-1"``.
    damage_expression: str
    #: The armour stops that come off a landed hit's damage.
    armour_stops: int
    #: The expected damage of one landed hit, after the armour stops.
    expected_damage: float
    #: A d20 attack's Target Number, the bonus its d20 gets, and how many of
    #: the die's faces (``resolution.DIE_FACES``) hit. ``None`` for a cast,
    #: whose chance comes from 3d6 roll-unders the rationale names.
    target_number: int | None = None
    bonus: int | None = None
    winning_faces: int | None = None

    @property
    def score(self) -> float:
        """P(land) times the expected damage, as :func:`product_of` takes it."""
        return product_of(self.hit_chance, self.expected_damage)

    @property
    def natural_twenty_only(self) -> bool:
        """Is every hit this forecast's expected damage counts a natural 20?

        So for a d20 attack that deals damage and either hits on one face
        alone, or whose ordinary hit's dice get nothing through the armour
        stops (:func:`.combat_math.expected_damage`): the damage is a
        critical's, which only a natural 20 rolls (tarmar-engine #119). A
        dagger through plate, 1d6 less 6 stops, forecasts 1.706 a hit, every
        point of it from a 20. Never so for a cast, which rolls no d20.
        """
        if self.winning_faces is None or self.expected_damage == 0:
            return False
        return (
            self.winning_faces == 1
            or combat_math.expected_damage(self.damage_expression, self.armour_stops)
            == 0
        )

    def working(self, aimed_at: str = "", *, armour_helps: bool = True) -> str:
        """The forecast as the rationale prints it, ending in its score.

        A d20 attack: "d20 +3 vs TN 15 — P(hit) 0.450 (9 of 20 faces) x
        6.350 expected damage (2d6-1 less 0 armour stops) = 2.857". A cast:
        "P(land) 0.375 x 3.500 expected damage on Foe (1d6 less 0 armour
        stops) = 1.312", ``aimed_at`` naming whom (" on Foe"). An attack
        whose every hit is a natural 20 says so after its expected damage
        (:func:`natural_twenty_note`): "x 1.706 expected damage, only on a
        natural 20 (1d6 less 6 armour stops)". ``armour_helps`` is ``False``
        for a spell that ignores armour: "(2d6, armour no help)".
        """
        armour = (
            f" less {self.armour_stops} armour stops"
            if armour_helps
            else f", {combat_math.ARMOUR_NO_HELP}"
        )
        damage = (
            f"x {score_text(self.expected_damage)} expected damage{aimed_at}"
            f"{natural_twenty_note((self,))} "
            f"({self.damage_expression}{armour}) "
            f"= {score_text(self.score)}"
        )
        if (
            self.target_number is None
            or self.bonus is None
            or self.winning_faces is None
        ):
            return f"P(land) {score_text(self.hit_chance)} {damage}"
        return (
            f"d20 {self.bonus:+d} vs TN {self.target_number} "
            f"— P(hit) {score_text(self.hit_chance)} "
            f"({self.winning_faces} of {combat.DIE_FACES} faces) {damage}"
        )

    def to_payload(self) -> dict:
        """The forecast's figures by field name, ``None`` where they do not
        apply (a cast's d20 figures)."""
        return asdict(self)


def natural_twenty_note(forecasts: Sequence[Forecast]) -> str:
    """What a rationale adds after an expected damage built from
    ``forecasts``: ", only on a natural 20" when there are some and every
    one of them lands its damage on natural 20s alone
    (:attr:`Forecast.natural_twenty_only`), and nothing otherwise. A sum
    with one ordinary hit in it is not all natural 20s, and says nothing
    (tarmar-engine #119)."""
    if forecasts and all(forecast.natural_twenty_only for forecast in forecasts):
        return f", {NATURAL_TWENTY_ONLY}"
    return ""


def _figure_note(figure: float, forecasts: Sequence[Forecast]) -> str:
    """:func:`natural_twenty_note` for a printed figure made of
    ``forecasts``' blows (a play's damage, a strike a turn, a fight's rate):
    nothing for a figure of 0, which no blow lands (tarmar-engine #119)."""
    return natural_twenty_note(forecasts) if figure else ""


def _mid_sentence(note: str) -> str:
    """A note as it reads where the sentence goes on after it, closed by a
    comma: ", only on a natural 20,"; nothing for no note."""
    return f"{note}," if note else ""


def _pair_note(
    first: float,
    first_note: str,
    second: float,
    second_note: str,
    *,
    in_brackets: bool,
) -> str:
    """What a rationale adds after a clause that prints two figures, each
    with its own note (:func:`_figure_note`), so the words say which figure
    they are about, or nothing (tarmar-engine #119). A note after the clause
    alone, "0.282 dealt and 0.098 taken a turn, only on a natural 20", read
    as if it were about both.

    A clause standing in the sentence takes the words in brackets: "0.282
    dealt and 0.098 taken a turn (the 0.098 only on a natural 20)". One
    already in brackets, ``in_brackets``, takes them after a comma: "(0.100
    for 0.068, both only on a natural 20)".
    """
    if first_note and second_note:
        words = f"both {NATURAL_TWENTY_ONLY}"
    elif first_note or second_note:
        figure = first if first_note else second
        words = f"the {score_text(figure)} {NATURAL_TWENTY_ONLY}"
    else:
        return ""
    return f", {words}" if in_brackets else f" ({words})"


def _threat_text(
    scale: float, damage: float, forecasts: Sequence[Forecast], source: str = ""
) -> str:
    """A threat scale as DEFEND, DISENGAGE and DODGE print it, with the
    expected incoming damage it came from and ``source`` naming whose
    (" from Archer"): "0.853 threat scale (1.706 expected incoming damage
    / 2, capped at 1.000)". Damage from natural 20s alone says so after the
    arithmetic (:func:`natural_twenty_note`): "(0.100 expected incoming
    damage / 2, capped at 1.000, that damage only on a natural 20)"."""
    tail = (
        f", that damage {NATURAL_TWENTY_ONLY}" if natural_twenty_note(forecasts) else ""
    )
    return (
        f"{score_text(scale)} threat scale ({score_text(damage)} "
        f"expected incoming damage{source} / {FULL_THREAT:g}, "
        f"capped at 1.000{tail})"
    )


def _d20_forecast(
    numbers: combat_math.AttackNumbers,
    damage_expression: str,
    armour_stops: int,
) -> Forecast:
    """The forecast of a d20 attack made with ``numbers``.

    Args:
        numbers: The attack's Target Number and bonus, as
            :func:`.combat_math.attack_numbers` gives them.
        damage_expression: The dice a hit rolls.
        armour_stops: The stops a hit's damage loses.

    Returns:
        The forecast, the winning faces counted from the exact P(hit) and
        the expected damage of a hit from the same chance
        (:func:`.combat_math.expected_landed_damage`).
    """
    return _d20_forecast_at(
        numbers.target_number, numbers.bonus, damage_expression, armour_stops
    )


def _d20_forecast_at(
    target_number: int, bonus: int, damage_expression: str, armour_stops: int
) -> Forecast:
    """The forecast of a d20 attack at ``target_number`` with ``bonus``: the
    arithmetic of :func:`_d20_forecast`, for a caller that has the two
    numbers and no :class:`.combat_math.AttackNumbers`."""
    probability = combat.hit_probability(target_number, bonus)
    expected_damage = combat_math.expected_landed_damage(
        damage_expression, armour_stops, probability
    )
    return Forecast(
        hit_chance=round_score(probability),
        damage_expression=damage_expression,
        armour_stops=armour_stops,
        expected_damage=round_score(expected_damage),
        target_number=target_number,
        bonus=bonus,
        winning_faces=round(probability * combat.DIE_FACES),
    )


@dataclass
class Candidate:
    """One scored action option."""

    letter: str
    name: str
    score: float
    rationale: str
    #: Who the option is aimed at, in the identifier its own profile uses:
    #: the Tarmar profile numbers its combatants, the classic profile gives
    #: each figure a string ``uid``. The field admits both so one candidate
    #: shape serves both menus — a consumer that stores it must not assume int.
    target_id: int | str | None = None
    spell_key: str = ""
    #: Extra mana a cast pushes into its spell (tarmar-engine #27); 0 is an
    #: ordinary cast.
    push_mana: int = 0
    #: Does the cast borrow the mana the actor lacks (tarmar-engine #28)?
    borrow: bool = False
    #: The hex the option places the figure at, axial ``(q, r)``, or ``None``
    #: for the move it derives itself (tarmar-engine #20). Which options may
    #: take one, and where, is :func:`movement.legal_destinations`; the engine
    #: refuses any other in its log.
    destination: tuple[int, int] | None = None
    #: The combatant whose Runaway the option anchors, the actor's own id for
    #: its own (tarmar-engine #30), or ``None`` for any other option.
    anchor_target: int | None = None
    #: The mana a counter commits against the caster in ``target_id``
    #: (tarmar-engine #31), or ``None`` for any other option.
    counter_mana: int | None = None
    #: Does the cast press a countered spell again (tarmar-engine #31)?
    escalate: bool = False
    #: The bounds a Game Master lifted for the actor that this cast or
    #: counter goes past (tarmar-studio #37), as
    #: :meth:`.magic.MagicRules.lifted_bounds_passed` and
    #: :meth:`.magic.CounterspellRules.lifted_bounds_passed` answer it: the
    #: same answer the engine's event payload gives when it runs, so a caller
    #: reads it here rather than recomputing it. Empty for every other option.
    lifted_bounds: tuple[str, ...] = ()
    #: What the option expects to do to its target (tarmar-engine #22), the
    #: figures its rationale prints, or ``None`` for an option with no
    #: forecast (DEFEND, DODGE, a move, a grapple, a buff or a heal, a pushed
    #: cast).
    forecast: Forecast | None = None
    #: Is the cast a True cast (tarmar-engine #77)? The engine copies it to
    #: ``CombatantState.chosen_true_cast`` when the choice is recorded.
    true_cast: bool = False
    #: Does the option come after its equals when the AI chooses
    #: (:func:`_first_of_the_best`)? A MOVE that scores nothing with an enemy
    #: standing does: another option on the menu does its work (a charge or
    #: a shot strikes from here, tarmar-engine #88), it has nowhere to go,
    #: or its run would fell the figure (tarmar-engine #115). It says how
    #: the AI breaks a tie and nothing a menu shows, so it is no part of the
    #: payload.
    yields_ties: bool = False
    #: The hex an aimed cast names in place of a figure, axial ``(q, r)``, or
    #: ``None`` (tarmar-studio #365). The menu and the AI name none; a player
    #: may aim any cast of a damaging, targeted spell at one of
    #: :func:`legal_aim_hexes` (:func:`aimed_at_hex`), with ``target_id``
    #: left ``None``, and the engine refuses any other hex in its log. A pair
    #: given as a list is made a tuple.
    target_hex: hexes.Hex | None = None

    def __post_init__(self) -> None:
        """Take the hex as a tuple (:func:`.hexes.as_hex`), and refuse an
        option aimed at a figure and at a hex both.

        Raises:
            ValueError: ``target_hex`` is not a pair of whole numbers, or
                ``target_id`` and ``target_hex`` are both set.
        """
        if self.target_hex is None:
            return
        try:
            self.target_hex = hexes.as_hex(self.target_hex)
        except ValueError as error:
            raise ValueError(
                f"{self.name} cannot aim at {self.target_hex!r}: {error}"
            ) from error
        if self.target_id is not None:
            raise ValueError(
                f"{self.name} is aimed at figure {self.target_id} and at hex "
                f"{self.target_hex}; an aimed cast names one or the other"
            )

    def to_payload(self) -> dict:
        payload = {
            "letter": self.letter,
            "name": self.name,
            "score": round_score(self.score),
            # The score as the log should print it. A bare float renders at
            # whatever width repr chooses (0.5, 2.94, 4.41), which stops the
            # rationale's "… = 0.500" from matching the score beside it.
            "score_text": score_text(self.score),
            "rationale": self.rationale,
            "target_id": self.target_id,
            "spell_key": self.spell_key,
        }
        # Only a pushed cast carries the key, so a battle with no Push rules
        # injected logs the decision payloads it always has.
        if self.push_mana:
            payload["push_mana"] = self.push_mana
        # Likewise only a borrowing cast carries its key.
        if self.borrow:
            payload["borrow"] = True
        # And only a True cast its own.
        if self.true_cast:
            payload["true_cast"] = True
        # The same for a hex, the one aimed at or the one moved to: a
        # candidate that names none logs as it did.
        if self.target_hex is not None:
            payload["target_hex"] = list(self.target_hex)
        if self.destination is not None:
            payload["destination"] = list(self.destination)
        # And for an anchor, only on the anchor option.
        if self.anchor_target is not None:
            payload["anchor_target"] = self.anchor_target
        # And for a counter and an escalation, only on those options.
        if self.counter_mana is not None:
            payload["counter_mana"] = self.counter_mana
        if self.escalate:
            payload["escalate"] = True
        # And for the bounds passed by ruling, only where there are some.
        if self.lifted_bounds:
            payload[LIFTED_BOUNDS_KEY] = list(self.lifted_bounds)
        # And for a forecast, only on an option that has one.
        if self.forecast is not None:
            payload[FORECAST_KEY] = self.forecast.to_payload()
        return payload


@dataclass
class Decision:
    """The chosen candidate plus everything that was considered."""

    chosen: Candidate
    candidates: list[Candidate] = field(default_factory=list)
    #: Why casts were withheld from the menu, one line per spell: past the
    #: actor's Channel, or a spell the Channel rules give no kind of magic
    #: (tarmar-engine #29). Empty with no Channel rules injected.
    withheld: list[str] = field(default_factory=list)


def _first_of_the_best(candidates: list[Candidate]) -> Candidate:
    """The option the AI takes from scored candidates: the best score, the
    first listed of equals.

    One exception, the same wherever the AI chooses or chooses again: a
    MOVE that scores nothing with an enemy standing
    (:attr:`Candidate.yields_ties`) comes after every other option that
    scores what it does. MOVE is first on the menu,
    so left to the order it won every tie at 0.000: a figure with nothing
    better to do ran at its enemy for a Fatigue (tarmar-engine #88), and one
    with nowhere to go was logged as choosing a MOVE it then stood through
    (tarmar-engine #115). No other tie is touched.

    Raises:
        ValueError: with no candidates.
    """
    return max(
        candidates,
        key=lambda candidate: (candidate.score, not candidate.yields_ties),
    )


def three_d6_at_most(target: int) -> float:
    """Exact P(3d6 <= target) — the rules' attribute-check success chance."""
    outcomes = 0
    for first in range(1, 7):
        for second in range(1, 7):
            for third in range(1, 7):
                if first + second + third <= target:
                    outcomes += 1
    return outcomes / 216


def cast_success_chance(
    attribute: int, casting_failure: CastingFailureRules | None
) -> float:
    """Exact chance a casting roll succeeds, as the engine judges it.

    3d6 at or under the attribute and, with casting failure rules injected,
    under their fumble floor (:func:`.magic.casting_success_ceiling`). The
    AI's spell choice is scored by it, and a caller showing a spell's odds
    calls it with the same rules to show the same number (tarmar-engine #47).

    Args:
        attribute: The effective attribute the roll is made under: the
            engine rolls under the attribute less the injury band and any
            owed off-balance penalty (:func:`action_roll_penalties`), and
            the policy's own menu passes the same (tarmar-engine #56).
        casting_failure: The injected casting failure rules
            (``MagicRules.casting_failure``), or ``None``: the attribute alone.
    """
    return three_d6_at_most(casting_success_ceiling(attribute, casting_failure))


def four_d6_at_most(target: int) -> float:
    """Exact P(4d6 <= target): the HTH DISENGAGE and Struggle Free roll."""
    outcomes = 0
    for first in range(1, 7):
        for second in range(1, 7):
            for third in range(1, 7):
                for fourth in range(1, 7):
                    if first + second + third + fourth <= target:
                        outcomes += 1
    return outcomes / 1296


def _incoming_melee_blows(state: BattleState, actor: CombatantState) -> list[Forecast]:
    """The blows the enemies beside ``actor`` would aim at it, one for each
    enemy whose menu holds one, in the enemies' order: the blow its own menu
    would aim at the actor (:func:`_melee_blow_at`), whose score is P(hit)
    times expected damage with the enemy's penalties off the roll.

    Their scores added (:func:`_threat_damage`) are the expected melee
    damage a turn DEFEND and DISENGAGE are priced by. A blow's score is the
    one the enemy's menu prints for the option, but for a wounded beast's,
    which prints the score its caution has scaled down
    (:func:`_beast_caution`); the threat is what the blow would do if made.
    An enemy whose menu holds no such blow adds nothing: a bow or crossbow in
    hand "is no club" (tarmar-studio #815), and a figure that defended
    against one guarded against a blow that could not come (tarmar-engine
    #90). The blows are kept, not only their sum, so the rationale can say
    where the damage comes from (tarmar-engine #119)."""
    blows: list[Forecast] = []
    for enemy in state.enemies_of(actor):
        if not combat_math.figures_adjacent(actor, enemy):
            continue
        blow = _melee_blow_at(state, enemy, actor)
        if blow is not None:
            blows.append(blow)
    return blows


def _threat_damage(blows: Sequence[Forecast]) -> float:
    """The blows' scores added one by one, in their order, as the threat
    always was: not :func:`sum`, which adds floats differently from Python
    3.12 on (tarmar-engine #65)."""
    threat = 0.0
    for blow in blows:
        threat += blow.score
    return threat


def _hurt_fraction(combatant: CombatantState) -> float:
    """Remaining fraction of the pool that gates caution.

    Characters watch fatigue (it drains first and drops them unconscious);
    beasts watch body — their flee/defend thresholds run off wounds taken,
    per the beast-AI design for #181.
    """
    if combatant.is_beast:
        if combatant.max_body <= 0:
            return 0.0
        return max(0.0, combatant.body / combatant.max_body)
    if combatant.max_fatigue <= 0:
        return 0.0
    return max(0.0, combatant.fatigue / combatant.max_fatigue)


def _beast_caution(
    actor: CombatantState, hurt: bool, score: float, rationale: str
) -> tuple[float, str]:
    """A badly wounded beast loses its appetite for attacking.

    Attack scores scale by the remaining body fraction once the beast's body
    gauge drops below :data:`HURT_THRESHOLD`, so Defend and Disengage win
    the comparison — the flee/defend thresholds run off remaining body.
    Characters (and healthy beasts) are untouched.
    """
    if not actor.is_beast or not hurt:
        return score, rationale
    fraction = _hurt_fraction(actor)
    scaled = product_of(score, fraction)
    # The caution factor joins the printed chain rather than silently
    # re-scaling a score the rationale has already shown its working for.
    return scaled, (
        f"{rationale}, x {score_text(fraction)} body left "
        f"(wounded and wary) = {score_text(scaled)}"
    )


def enemies_by_distance(
    state: BattleState, actor: CombatantState
) -> list[CombatantState]:
    """Active enemies, closest first; ties broken by lowest fatigue, then id."""
    return sorted(
        state.enemies_of(actor),
        key=lambda enemy: (
            combat_math.figure_distance(actor, enemy),
            enemy.fatigue,
            enemy.combatant_id,
        ),
    )


def nearest_enemy(state: BattleState, actor: CombatantState) -> CombatantState | None:
    """Closest active enemy, the first of :func:`enemies_by_distance`."""
    ranked = enemies_by_distance(state, actor)
    return ranked[0] if ranked else None


def _approaches(
    state: BattleState, actor: CombatantState, option_key: str
) -> Iterator[tuple[CombatantState, int, movement.Approach]]:
    """Each enemy, closest first, with its distance now and where the
    engine's own move for ``option_key`` would leave the actor
    (:func:`movement.default_approach`), worked out only as far as asked.

    MOVE and CHARGE read past a nearest enemy no clear path gets nearer to,
    so a blocked figure goes for one it can reach rather than standing
    (tarmar-engine #37).
    """
    for enemy in enemies_by_distance(state, actor):
        yield (
            enemy,
            combat_math.figure_distance(actor, enemy),
            movement.default_approach(state, actor, option_key, enemy),
        )


def _nearable_enemy(
    state: BattleState, actor: CombatantState, option_key: str
) -> tuple[CombatantState, int] | None:
    """The nearest enemy the engine's own move for ``option_key`` gets the
    actor nearer to, with its distance now, or ``None`` when no path gets
    nearer to any.

    MOVE and SPRINT close on this enemy rather than on a nearer one the
    engine's own approach could not near, where the figure would stand
    (tarmar-engine #37, #51).
    """
    return next(
        (
            (other, now)
            for other, now, approach in _approaches(state, actor, option_key)
            if approach.distance < now
        ),
        None,
    )


def _passed_over_note(
    nearest: CombatantState, distance: int, target: CombatantState
) -> str:
    """How a MOVE or SPRINT names the nearer enemy it reads past for
    ``target`` (:func:`_nearable_enemy`), or nothing when it goes for the
    nearest."""
    if target is nearest:
        return ""
    return f" ({nearest.name}, {distance} hexes off, cannot be neared)"


def _attack_forecast(
    actor: CombatantState,
    defender: CombatantState,
    *,
    ranged: bool,
    next_turn: bool = False,
) -> tuple[Forecast, str]:
    """Forecast one prospective swing or shot, showing every input it used.

    The rationale names the four numbers a reader would need to check the
    forecast by hand and could not previously see (tarmar-studio #301): the
    weapon in hand, the distance to the target, the to-hit bonus the d20
    gets, and the armour stops that come off the damage. P(hit) is given
    both as a probability and as the count of winning d20 faces it came
    from, because that count is what the bonus and the Target Number
    actually decide.

    Melee and missile share this one function: they differed only in which
    numbers they printed, which is exactly how melee came to hide the
    distance that missile showed. The figures are the :class:`Forecast`
    returned beside the rationale, which prints them (tarmar-engine #22).

    The bonus is the one the engine rolls with, less the actor's injury band
    and owed off-balance penalty, which the rationale names (tarmar-engine
    #56); ``next_turn`` forecasts a swing on the figure's next turn, after
    this turn's action has spent the off-balance (:func:`_rolled_numbers`).
    """
    numbers, penalties = _rolled_numbers(
        actor,
        combat_math.attack_numbers(actor, defender, ranged=ranged),
        next_turn=next_turn,
    )
    stops = combat.applied_armour_stops(
        combat_math.stops_counted(defender),
        actor.weapon.weapon_class,
        defender.armour_tier,
    )
    forecast = _d20_forecast(
        numbers, combat_math.blow_damage_expression(actor, actor.weapon), stops
    )
    range_note = f" (range {numbers.range_penalty:+d})" if ranged else ""
    reach = combat_math.reach_text(numbers)
    return forecast, (
        f"{actor.weapon.name} at {reach}{range_note}{_to_hit_less(penalties)}, "
        f"{forecast.working()}"
    )


def _aimed_at(targets: list[Aimed], every_target: bool) -> list[Aimed]:
    """The first of ``targets``, the AI's, or with ``every_target`` all of
    them, the AI's first (tarmar-engine #21)."""
    return targets if every_target else targets[:1]


def _best_first(aimed: list[Candidate], every_target: bool) -> list[Candidate]:
    """The best-scoring of one option's candidates at its targets (the first
    on a tie), the AI's pick, then with ``every_target`` the rest in their
    order (tarmar-engine #21)."""
    best = max(aimed, key=lambda candidate: candidate.score)
    if not every_target:
        return [best]
    return [best, *(candidate for candidate in aimed if candidate is not best)]


def _charge_candidate(
    actor: CombatantState,
    target: CombatantState,
    passed_over: str,
    hurt: bool,
    letter: str,
) -> Candidate:
    """A CHARGE (b) at an enemy its jog ends beside, priced as the swing it
    ends in; ``passed_over`` says why a nearer enemy is not charged instead,
    or is empty when there is none."""
    forecast, rationale = _attack_forecast(actor, target, ranged=False)
    if passed_over:
        rationale = f"{passed_over}; {rationale}"
    score, rationale = _beast_caution(actor, hurt, forecast.score, rationale)
    return _charge(letter, target, score, rationale, forecast)


def _charge(
    letter: str,
    target: CombatantState,
    score: float,
    rationale: str,
    forecast: Forecast | None = None,
) -> Candidate:
    """A CHARGE (b) candidate at ``target``, reaching it or not."""
    return Candidate(
        letter,
        actions.option_name(letter),
        score,
        f"Charge {target.name}: {rationale}",
        target_id=target.combatant_id,
        forecast=forecast,
    )


def _charge_target(
    state: BattleState,
    actor: CombatantState,
    nearest: CombatantState,
    steps_back: _StepsBackAhead,
) -> tuple[CombatantState | None, int]:
    """The enemy the AI's CHARGE ATTACK (b) strikes, and how far from
    ``nearest``, the nearest enemy, a jog at it would end.

    The charge's reach is where the engine's own approach ends, so a figure
    blocked short of the nearest enemy is not sent at it turn after turn to
    fall short; it charges the nearest enemy it can reach (tarmar-engine
    #37), and ``None`` is returned with every enemy out of reach. One it can
    reach and not strike, who will step back before the blow, is passed over
    the same way for one it can (tarmar-engine #140); with none to strike it
    is the nearest reached, whose charge says why it is worth nothing.
    """
    distance = combat_math.figure_distance(actor, nearest)
    arrival = distance
    reached: list[CombatantState] = []
    if distance <= movement.CHARGE_REACH:
        if steps_back.lands(nearest, "b"):
            return nearest, distance
        reached.append(nearest)
    for index, (other, now, approach) in enumerate(_approaches(state, actor, "b")):
        if index == 0 and not reached:
            arrival = approach.distance
        if now <= movement.CHARGE_REACH or movement.charge_reaches(approach):
            if steps_back.lands(other, "b"):
                return other, arrival
            reached.append(other)
    return (reached[0] if reached else None), arrival


def _steps_back_this_turn(state: BattleState) -> list[CombatantState]:
    """The figures that have chosen, this turn, an option that steps them back
    in Final Movement (:func:`.step_back.is_owed`): an archer who shoots, a
    caster who casts out of an engagement."""
    return [figure for figure in state.combatants if step_back.is_owed(figure)]


def _board_after_the_steps_back(state: BattleState) -> BattleState:
    """A copy of the board once every step back owed is taken.

    They are stepped in roster order, since the board does not hold the
    turn's order; it matters only where one steps into another's way. Nor
    does it hold what a figure that yielded another option will do in the
    same phase, which is left out."""
    board = copy.deepcopy(state)
    for figure in _steps_back_this_turn(board):
        step_back.take(board, figure)
    return board


def _charge_arrival(
    state: BattleState, actor: CombatantState, target: CombatantState, letter: str
) -> CombatantState | None:
    """``actor`` as it stands when the jog of a CHARGE ATTACK (either ending)
    at ``target`` ends beside it, turned to face it as the engine turns it: a
    copy, or ``None`` for a jog that ends short, as one does too when the
    charger's body of two or three hexes is not beside the target once
    turned."""
    if combat_math.figure_distance(actor, target) <= movement.CHARGE_REACH:
        arrival = replace(actor)
    else:
        approach = movement.default_approach(state, actor, letter, target)
        if not approach.route or not movement.charge_reaches(approach):
            return None
        arrival = _at_route_end(actor, approach)
    movement.turn_towards(state, arrival, target.position)
    if not combat_math.figures_adjacent(arrival, target):
        return None
    return arrival


def _enters(
    board: BattleState, mover: CombatantState, target: CombatantState, letter: str
) -> bool:
    """Has a CHARGE ATTACK that ends in hand-to-hand its way in close on
    ``board``? Always so for one that ends in a swing."""
    return (
        letter != actions.CHARGE_HTH_OPTION
        or combat_math.hth_entry_reason(board, mover, target) is not None
    )


def _who_moves(target: CombatantState, there: CombatantState) -> str:
    """Who has moved by the time of the blow, for a rationale: the target,
    stepped or only turned, or else the others who owed a step.

    Args:
        target: The target as it stands now.
        there: The same figure once every step back owed is taken.
    """
    if there.position != target.position:
        return f"{target.name} steps back"
    if there.facing != target.facing:
        return f"{target.name} turns"
    return "the archers and casters step back or turn"


class _StepsBackAhead:
    """What the steps back owed this turn do to a figure's charges.

    An enemy that has chosen to shoot or cast steps back in Final Movement,
    after a plain charge has jogged to it and before one held for Final
    Movement jogs (tarmar-engine #140). Before this the two copies scored the
    same, the plain one was listed first, and the AI charged an archer turn
    after turn and fell short each time. Both are judged by the board as it
    stands when the blow comes, with every step owed taken on it and not the
    target's alone: one behind the target may step first and leave it room,
    or step into the charge's way.

    An enemy that has not chosen yet is priced alike either way, and the plain
    charge, first on the menu, is taken: it engages the enemy, who may then
    not step away.
    """

    def __init__(self, state: BattleState, actor: CombatantState) -> None:
        self._state = state
        self._actor = actor
        self.any = bool(_steps_back_this_turn(state))
        self._later = _board_after_the_steps_back(state) if self.any else state

    def lands(self, target: CombatantState, letter: str) -> bool:
        """Does a charge at ``target``, whom its jog comes up beside as the
        board stands, strike it, made now or held for Final Movement?"""
        return not self.any or not (
            self.why_not_now(target, letter) and self.why_not_held(target, letter)
        )

    def steps(self, enemy: CombatantState) -> bool:
        """Does ``enemy`` take a step back this turn, as the board stands?"""
        return self._later.by_id(enemy.combatant_id).position != enemy.position

    def why_not_now(self, target: CombatantState, letter: str) -> str:
        """Why a charge made in Initial Movement would not strike ``target``,
        or ``""`` when it would."""
        arrival = _charge_arrival(self._state, self._actor, target, letter)
        if arrival is None:
            return f"the jog ends short of {target.name}"
        board = copy.deepcopy(self._state)
        mover = board.by_id(self._actor.combatant_id)
        mover.position, mover.facing = arrival.position, arrival.facing
        for figure in _steps_back_this_turn(board):
            step_back.take(board, figure)
        there = board.by_id(target.combatant_id)
        who = _who_moves(target, there)
        if not combat_math.figures_adjacent(mover, there):
            away = combat_math.hexes_text(combat_math.figure_distance(mover, there))
            return (
                f"{who} in Final Movement, {away} from where the jog ends, so the "
                "charge falls short"
            )
        if not _enters(board, mover, there, letter):
            return f"{who} in Final Movement, and there is then no way in close"
        return ""

    def why_not_held(self, target: CombatantState, letter: str) -> str:
        """Why a charge held for Final Movement would not strike ``target``,
        or ``""`` when it would."""
        there = self._later.by_id(target.combatant_id)
        mover = self._later.by_id(self._actor.combatant_id)
        arrival = _charge_arrival(self._later, mover, there, letter)
        if arrival is None:
            if there.position != target.position:
                return (
                    f"{target.name} steps back first, out of reach of the jog in "
                    "Final Movement"
                )
            if _charge_arrival(self._state, self._actor, target, letter) is None:
                return f"the jog ends short of {target.name}"
            return (
                "the archers and casters step back or turn first, and the jog in "
                f"Final Movement then ends short of {target.name}"
            )
        if not _enters(self._later, arrival, there, letter):
            who = _who_moves(target, there)
            return (
                f"{who} first, and there is then no way in close from where the "
                "jog ends"
            )
        return ""

    def priced(self, charges: list[Candidate]) -> _ChargesPriced:
        """One option's charges, each scored as the blow it ends in, priced
        by whether the enemy is still there to strike.

        A charge that scores nothing, or is a player's alone, keeps its
        score.
        """
        if not self.any:
            return _ChargesPriced(now=charges, held=charges)
        now: list[Candidate] = []
        held: list[Candidate] = []
        for charge in charges:
            if charge.score <= 0 or not isinstance(charge.target_id, int):
                now.append(charge)
                held.append(charge)
                continue
            target = self._state.by_id(charge.target_id)
            now.append(_struck_out(charge, self.why_not_now(target, charge.letter)))
            held.append(_struck_out(charge, self.why_not_held(target, charge.letter)))
        return _ChargesPriced(now=now, held=held)


@dataclass(frozen=True)
class _ChargesPriced:
    """One CHARGE ATTACK option's candidates, each as it is worth made in
    Initial Movement and as it is worth held for Final Movement."""

    now: list[Candidate]
    held: list[Candidate]


def _struck_out(charge: Candidate, why: str) -> Candidate:
    """``charge`` worth nothing, its rationale saying ``why``, and no forecast:
    there is no blow to give the odds of. Unchanged when ``why`` is empty."""
    if not why:
        return charge
    return replace(
        charge,
        score=0.0,
        forecast=None,
        rationale=f"{charge.rationale}; but {why} = {score_text(0.0)}",
    )


@dataclass(frozen=True)
class _ChargeInClose:
    """A CHARGE ATTACK into hand-to-hand (``actions.CHARGE_HTH_OPTION``) the
    figure may make, read by :func:`_charges_into_hand_to_hand`.

    Attributes:
        target: The enemy it jogs at and strikes.
        arrival: The figure as it would stand when the jog ends: itself when
            the enemy is already beside it, else a copy in the hex the
            engine's own jog ends in, facing the way it went.
    """

    target: CombatantState
    arrival: CombatantState


def _charges_into_hand_to_hand(
    state: BattleState, actor: CombatantState
) -> list[_ChargeInClose]:
    """Every CHARGE ATTACK into hand-to-hand the figure may make, closest
    enemy first (tarmar-engine #116).

    action-options.md's row b, CHARGE ATTACK, is "Jog or less" ending in a
    "Melee attack, or CHARGE ATTACK (HTH): strike with bare hands or
    dagger". Spencer's rulings
    of 2026-12-08: the HTH is a strike with bare hands or a dagger under the
    entry conditions an HTH ATTACK (t) needs, a weapon in hand that is no
    dagger dropped first, free (:func:`.weapons.holds_weapon_unusable_in_close`).
    So the charge is offered at an enemy the jog ends beside
    (:func:`movement.charge_reaches` of :func:`movement.default_approach`, as
    for b) when a condition holds
    from the hex it ends in: the side the figure comes up on decides the
    rear and its back to the wall. The engine checks the condition again
    when the figure acts, after every other figure's move.

    The caller asks only for a figure out of an engagement, standing and out
    of hand-to-hand, whose menu is the disengaged one.
    """
    if actor.is_beast:
        return []
    charges: list[_ChargeInClose] = []
    for enemy, now, approach in _approaches(state, actor, actions.CHARGE_HTH_OPTION):
        if now <= movement.CHARGE_REACH:
            arrival = actor
        elif approach.route and movement.charge_reaches(approach):
            arrival = _at_route_end(actor, approach)
        else:
            continue
        if combat_math.hth_entry_reason(state, arrival, enemy) is not None:
            charges.append(_ChargeInClose(enemy, arrival))
    return charges


def _weapon_to_take_up(
    state: BattleState,
    actor: CombatantState,
    rearm_choices: dict[str, WeaponState | None],
    dodge_jog: _Jog | None,
) -> WeaponState | None:
    """The weapon a figure with no weapon in hand has to take up this turn
    or by its jog, or ``None``: the one READY WEAPON (e) or PICK UP WEAPON
    (q) would take up, else one lying where its jog goes (:func:`_disarmed_jog`,
    ``dodge_jog`` when the DODGE's jog was read already).

    A CHARGE ATTACK into hand-to-hand (tarmar-engine #116) prices nothing
    for a figure that has one: in hand-to-hand its menu is the HTH table,
    which takes up no weapon but a dagger it carries (tarmar-engine #19), and
    tarmar-engine #115 has a weapon to take up come first.
    """
    ready, _change, pick_up = actions.REARM_OPTIONS
    for letter in (ready, pick_up):
        choice = rearm_choices[letter]
        if choice is not None:
            return choice
    jog = dodge_jog if dodge_jog is not None else _disarmed_jog(state, actor, "c")
    if jog is None or jog.weapon_at is None:
        return None
    return next(
        lying.weapon
        for lying in state.ground_weapons
        if lying.position == jog.weapon_at
    )


def _why_closing_gains_a_shooter_nothing(
    actor: CombatantState,
    target: CombatantState,
    spare: WeaponState | None,
) -> str | None:
    """Why a MOVE at ``target`` gains a figure with a fired missile weapon in
    hand nothing, or ``None`` when it gains something or the figure holds no
    such weapon (tarmar-engine #88).

    MOVE's flat score stands for the blow a move sets up. A bow, a sling or
    a crossbow strikes from where its holder stands, and a move at the enemy
    ends beside it, where the weapon is good for one last shot. So the move
    sets up no blow of the weapon in hand, loaded or still being loaded: the
    engine loads the weapon in hand at the start of each turn whatever its
    holder does, and a turn spent running is a Fatigue spent on nothing. An
    archer eight hexes from a swordsman in plate ran to stand beside it and
    then guarded until it fell.

    Two figures keep the move. One whose shot at ``target`` forecasts
    nothing from here has nothing to stand for; the engine bounds a shot by
    no range and no line of sight, only by its range penalty, so this is its
    one "out of range". And one that carries a hand weapon whose swing at
    ``target`` forecasts more than the shots the weapon in hand keeps up a
    turn (:func:`_missile_damage`) closes to change to it: CHANGE WEAPON is
    offered once it is engaged.

    Args:
        actor: The figure whose MOVE is priced.
        target: The enemy the MOVE would close on.
        spare: The hand weapon CHANGE WEAPON would take up
            (:func:`best_weapon`), or ``None`` with none carried.

    Returns:
        The words the MOVE's rationale gives for scoring nothing, or ``None``.
    """
    weapon = actor.weapon
    if not weapons.is_fired_missile(weapon):
        return None
    shot = _attack_forecast(actor, target, ranged=True)[0].score
    if shot <= 0:
        return None
    if spare is not None:
        _volley, shots_kept_up = _missile_damage(weapon, actor.adjusted_dexterity, shot)
        swing = _attack_forecast(
            _holding(actor, spare), target, ranged=False, next_turn=True
        )[0].score
        if swing > shots_kept_up:
            return None
    if weapons.can_shoot(actor):
        return (
            f"a MISSILE ATTACK shoots {target.name} from here, and closing sets "
            "up no better blow, so moving gains nothing over it"
        )
    turns = weapon.reload_turns_left
    return (
        f"the {weapon.name} shoots {target.name} from here once it is loaded, "
        f"in {turns} turn{'' if turns == 1 else 's'}, and closing sets up no "
        "better blow, so moving gains nothing"
    )


def _run_would_fell(actor: CombatantState) -> str | None:
    """Why the run of a MOVE (a) would fell ``actor``, as the MOVE's
    rationale says it, or ``None`` when it would not (tarmar-engine #115).

    A turn's run costs Fatigue (:data:`movement.GAIT_FATIGUE_COSTS`), paid
    as the figure moves, and a pool at nothing fells it
    (:meth:`.reactions.TarmarReactions.unconscious`). A MOVE priced without
    that cost sent a figure on its last Fatigue running at its enemy, and
    it fell where it ran to.
    """
    cost = movement.GAIT_FATIGUE_COSTS[movement.option_gait("a")]
    if not TarmarReactions().unconscious(replace(actor, fatigue=actor.fatigue - cost)):
        return None
    return (
        f"they have {actor.fatigue} Fatigue left and the run costs {cost}, which "
        "would fell them, so moving gains nothing"
    )


@dataclass(frozen=True)
class _Jog:
    """Where a move takes a figure with no weapon in hand: to a weapon lying
    on the ground, or at an enemy it may fight in close (:func:`_disarmed_jog`).

    Attributes:
        destination: The hex it moves to, for a weapon; ``None`` when it
            closes on an enemy.
        target_id: The enemy it closes on; ``None`` when it makes for a
            weapon.
        weapon_at: The hex the weapon lies in; ``None`` when it closes on
            an enemy.
        left: How far short of it the move ends: hexes from the weapon,
            counted no nearer than it can be picked up from, or from the
            enemy.
        goal_words: How far it goes and what for, as a rationale says it
            after the gait: "2 hexes toward the Dagger lying 3 hexes off",
            "toward Partner to fight in close (both bare-handed)". The hex
            itself is the candidate's ``destination``.
    """

    destination: hexes.Hex | None
    target_id: int | None
    weapon_at: hexes.Hex | None
    left: int
    goal_words: str

    def gets_as_near_as(self, other: _Jog) -> bool:
        """Does this move make for what ``other`` makes for, and end as near
        to it?"""
        return (
            self.target_id == other.target_id
            and self.weapon_at == other.weapon_at
            and self.left <= other.left
        )


def _arriving_beside(
    state: BattleState, actor: CombatantState, target: CombatantState
) -> CombatantState | None:
    """A copy of ``actor`` standing where the engine's own walk at ``target``
    brings it up beside it, or ``None`` when that walk ends short of it.

    The hex is read off :func:`movement.approach_route`, the route every
    move at a target walks, given the whole distance to cover: the side the
    figure comes up on decides which entry condition holds there
    (``combat_math.hth_entry_reason``: the rear, a back to the wall), so the
    AI asks about the hex the engine will put it in and not one of its own
    guessing. ``actor`` is not touched.
    """
    approach = movement.approach_route(
        state, actor, target, combat_math.figure_distance(actor, target)
    )
    if not approach.route or approach.distance > movement.CHARGE_REACH:
        return None
    return _at_route_end(actor, approach)


def _at_route_end(actor: CombatantState, approach: movement.Approach) -> CombatantState:
    """A copy of ``actor`` standing at the end of ``approach``'s route, a
    route of at least one step, facing the way its last step went."""
    (q, r), facing = approach.route[-1]
    return replace(actor, q=q, r=r, facing=facing)


def _disarmed_jog(
    state: BattleState, actor: CombatantState, option_key: str
) -> _Jog | None:
    """Where the move of ``option_key`` (DODGE's "Jog or less", MOVE's run)
    takes a figure with no weapon in hand, or ``None`` when it brings the
    figure no nearer to anything it can fight with (tarmar-engine #115).

    A figure that may not run has no MOVE (action-options.md: "a | MOVE |
    Run/Sprint"), and bare hands make no CHARGE ATTACK. Its DODGE and DROP
    still move at "Jog or less", but the AI's DODGE jogged only at a missile
    threat, so two figures whose weapons had broken stood two and three
    hexes apart and dodged nothing for the rest of the fight.

    A weapon lying on the ground comes first: the nearest one a clear jog
    gets nearer to, as far as the hex it can be picked up from ("q | PICK UP
    WEAPON | Still | Drop yours, grab from hex/adjacent"). With none, the
    nearest enemy it may fight in close once beside it, by the entry
    condition that holds in the hex its walk comes up beside it in
    (:func:`combat_math.hth_entry_reason` of :func:`_arriving_beside`). An
    armed enemy that no condition admits is left to come to it.

    Args:
        state: The board.
        actor: The figure, bare-handed.
        option_key: The option the move is made with, DODGE or MOVE.
    """
    here = actor.position
    lying = sorted(
        state.ground_weapons,
        key=lambda weapon: hexes.distance(weapon.position, here),
    )
    if lying and hexes.distance(lying[0].position, here) <= weapons.PICK_UP_REACH:
        # PICK UP WEAPON is on the menu, and takes it up from here.
        return None
    reachable = movement.legal_destinations(state, actor, option_key) if lying else ()
    for weapon in lying:
        off = hexes.distance(weapon.position, here)
        # The first hex the weapon can be picked up from, else the hex nearest
        # it; of equals the shortest jog, then the lowest hex.
        cell = min(
            reachable,
            key=lambda cell, at=weapon.position: (
                max(hexes.distance(cell, at), weapons.PICK_UP_REACH),
                hexes.distance(cell, here),
                cell,
            ),
            default=None,
        )
        if cell is not None and hexes.distance(cell, weapon.position) < off:
            path = movement.path_to(state, actor, option_key, cell)
            # The hex is one of the option's legal destinations, so the walk
            # to it exists; a rationale that counted no hexes would hide it
            # if that ever stopped being so.
            assert path is not None, (
                f"{actor.name} has no {actions.option_name(option_key)} path "
                f"to go {hexes.bearing(here, cell).text}, to {cell}, though the "
                "option may end there"
            )
            return _Jog(
                destination=cell,
                target_id=None,
                weapon_at=weapon.position,
                left=max(hexes.distance(cell, weapon.position), weapons.PICK_UP_REACH),
                goal_words=(
                    f"{combat_math.hexes_text(len(path))} toward the "
                    f"{weapon.weapon.name} lying {combat_math.hexes_text(off)} off"
                ),
            )
    for enemy, now, approach in _approaches(state, actor, option_key):
        if approach.distance >= now:
            continue
        beside = _arriving_beside(state, actor, enemy)
        if beside is None:
            continue
        reason = combat_math.hth_entry_reason(state, beside, enemy)
        if reason is not None:
            return _Jog(
                destination=None,
                target_id=enemy.combatant_id,
                weapon_at=None,
                left=approach.distance,
                goal_words=f"toward {enemy.name} to fight in close ({reason})",
            )
    return None


def _disarmed_move(
    state: BattleState,
    actor: CombatantState,
    letter: str,
    dodge_jog: _Jog | None,
    dodge_closes_on: int | None,
    charged_in_close: frozenset[int] = frozenset(),
) -> Candidate:
    """MOVE (a) for a figure with no weapon in hand, priced by what the run
    carries it to (tarmar-engine #115).

    MOVE's flat score stands for the blow a move sets up, and it closed on
    the nearest enemy whatever the figure could do there. An archer whose
    bow had broken ran at a swordsman in plate, stepped away from its sword
    and ran back, a Fatigue a run, until it fell.

    The run now goes where the figure's jog goes (:func:`_disarmed_jog`): to
    a weapon lying on the ground, or with none at an enemy it may fight in
    close. A weapon is worth a run's Fatigue to have a turn sooner: the run
    keeps the flat score unless the jog of the figure's DODGE gets as near
    to it. A fight with bare hands is not: where that jog is closing on the
    enemy at all, as it does on an archer it is dodging, the run gains
    nothing over it, and where it is not (the jog is dodging another
    enemy's shot) the run keeps the flat score only if the strike in close
    can hurt. A run that gains nothing over the jog comes after its equals,
    and with nothing to run to it scores nothing.

    Args:
        state: The board.
        actor: The figure, bare-handed.
        letter: The MOVE's key.
        dodge_jog: Where the figure's DODGE jogs for a weapon or an enemy
            this turn, or ``None`` when it does not (a missile threat names
            its jog, or there is nothing to jog to).
        dodge_closes_on: The enemy the DODGE's jog gets nearer to, the
            missile threat it dodges or the one ``dodge_jog`` names, or
            ``None``.
        charged_in_close: The enemies a CHARGE ATTACK into hand-to-hand on
            the menu strikes this turn (:func:`_charges_into_hand_to_hand`).
            A run at one of them gains nothing over the charge, which jogs
            there for no Fatigue and strikes (tarmar-engine #116), as a
            MOVE gains nothing over a CHARGE ATTACK that reaches its target
            (#88).
    """
    name = actions.option_name(letter)
    run = _disarmed_jog(state, actor, letter)
    if run is None:
        return Candidate(
            letter,
            name,
            0.0,
            "No weapon in hand: no run gets nearer to a weapon lying on the "
            "ground or to an enemy they may fight in close, so moving gains "
            f"nothing = {score_text(0.0)}",
            yields_ties=True,
        )
    score = round_score(MOVE_BASE_SCORE)
    band = f"no jog gets as near, so the full {score_text(MOVE_BASE_SCORE)}"
    if run.target_id is None:
        if dodge_jog is not None and dodge_jog.gets_as_near_as(run):
            score = 0.0
            band = (
                "a DODGE jogs as near for no Fatigue, so moving gains nothing over it"
            )
    elif run.target_id in charged_in_close:
        score = 0.0
        band = (
            f"a {actions.option_name(actions.CHARGE_HTH_OPTION)} jogs to "
            f"{state.by_id(run.target_id).name} and strikes this turn, so "
            "moving gains nothing over it"
        )
    elif dodge_closes_on == run.target_id:
        score = 0.0
        band = "a DODGE jogs at them for no Fatigue, so moving gains nothing over it"
    else:
        enemy = state.by_id(run.target_id)
        # The run was offered at an enemy its walk comes up beside, so the
        # walk does; a figure it did not reach strikes nothing.
        beside = _arriving_beside(state, actor, enemy)
        strike = (
            0.0
            if beside is None
            else _hth_strike_forecast(state, beside, enemy, next_turn=True)[0].score
        )
        band = f"no jog closes on them, so the full {score_text(MOVE_BASE_SCORE)}"
        if strike <= 0:
            score = 0.0
            band = (
                f"their strike in close does nothing through {enemy.name}'s "
                "armour, so moving gains nothing"
            )
    fells = _run_would_fell(actor)
    if score > 0 and fells is not None:
        score = 0.0
        band = fells
    return Candidate(
        letter,
        name,
        score,
        f"No weapon in hand: run {run.goal_words}: {band} = {score_text(score)}",
        target_id=run.target_id,
        destination=run.destination,
        yields_ties=score <= 0,
    )


def _one_casting_failure(
    magic: MagicRules | None, casting_failure: CastingFailureRules | None
) -> CastingFailureRules | None:
    """The casting failure rules a menu is priced under, from their one
    source (tarmar-engine #77).

    With no ``magic`` passed they are the ``casting_failure`` argument, as
    they always were. With ``magic`` passed they are its own
    (``MagicRules.casting_failure``), and the argument may only be left out
    or name that same object.

    Raises:
        ValueError: for a ``casting_failure`` argument beside ``magic`` that
            is neither ``None`` nor the rules ``magic`` carries.
    """
    if magic is None:
        return casting_failure
    if casting_failure is not None and casting_failure is not magic.casting_failure:
        raise ValueError(
            "the casting failure rules passed are not the ones the magic rules "
            "carry; pass the magic rules alone"
        )
    return magic.casting_failure


@dataclass(frozen=True)
class _CastingRoll:
    """A casting roll's chance of success and how a rationale prints it."""

    probability: float
    #: "3d6 ≤ INT 14 — P(cast) 0.907"
    note: str


def _casting_roll(
    roll: _RollUnder, casting_failure: CastingFailureRules | None
) -> _CastingRoll:
    """The casting roll under ``roll``, judged as the engine judges it
    (:func:`cast_success_chance`), naming the fumble floor where it bounds
    the chance."""
    probability = cast_success_chance(roll.target, casting_failure)
    floor_note = ""
    if (
        casting_failure is not None
        and casting_success_ceiling(roll.target, casting_failure) < roll.target
    ):
        floor_note = f", under the fumble floor {casting_failure.fumble_floor}"
    return _CastingRoll(
        probability,
        f"3d6 ≤ {roll.text}{floor_note} — P(cast) {score_text(probability)}",
    )


def aim_refusal(
    state: BattleState, actor: CombatantState, spell_key: str, target_hex: object
) -> str | None:
    """Why a cast of this spell may not be aimed at ``target_hex``, in words
    a player can read, or ``None`` for a hex it may name.

    A cast aimed at a hex is aimed as one at a figure is, and a spell has no
    range (:func:`_cast_candidates`), so any hex on the board will do, the
    caster's own and an empty one included. Only a damaging spell that makes
    an aim roll takes one. A working of True Magic does not: it is aimed at
    a figure (house reading ``workings_are_aimed_at_figures``). Anything but
    a pair of whole numbers is no hex (:func:`.hexes.as_hex`).

    The words follow "cannot aim at [the hex]: ", so they say "it" for the
    hex. ``actor`` is taken for the limits a range would set; none does.
    """
    if is_working_key(spell_key):
        return "a working is aimed at a figure, never at a hex"
    spell = get_spell(spell_key)
    if not spell.targeted or spell.damage is None:
        return f"{spell.name} is not a spell that is aimed at a hex"
    try:
        cell = hexes.as_hex(target_hex)
    except ValueError as error:
        return str(error)
    if not hexes.in_arena(cell, state.arena_radius):
        return "it is off the board"
    return None


def legal_aim_hexes(
    state: BattleState, actor: CombatantState, spell_key: str
) -> tuple[hexes.Hex, ...]:
    """Every hex a cast of this spell may be aimed at, from the board's
    centre out: the hexes a player's :attr:`Candidate.target_hex` may name
    (tarmar-studio #365). The engine refuses any other
    (:func:`aim_refusal`). None for a spell that takes no hex.

    Raises:
        KeyError: for a key that is neither a working's nor in the catalog.
    """
    return tuple(
        cell
        for cell in hexes.arena_hexes(state.arena_radius)
        if aim_refusal(state, actor, spell_key, cell) is None
    )


def aimed_at_hex(
    state: BattleState, actor: CombatantState, candidate: Candidate, target_hex: object
) -> Candidate:
    """A cast off the menu, aimed at a hex in place of the figure it names:
    the one way to make one (tarmar-studio #365).

    It stays the cast it was, pushed, borrowing or True, with the bounds it
    goes past. What the menu worked out for the figure goes: the target, the
    forecast, the score (:data:`PLAYER_ONLY_SCORE`) and the rationale, which
    names the hex as the log will. It is marked ``escalate`` when the actor's
    contest is over this spell at this hex, whatever the cast it was made
    from pressed.

    A Shift chosen with the cast is made before it, and the decision is
    logged before both. A caller that has put ``actor`` in the hex of that
    Shift, ``candidate.destination``, gets a rationale that counts from where
    they will stand.

    Args:
        state: The battle, on the board the cast is made on.
        actor: Who casts.
        candidate: The cast, as the menu offers it.
        target_hex: The hex, a pair of whole numbers.

    Returns:
        The new candidate; ``candidate`` is left as it was.

    Raises:
        ValueError: ``candidate`` is not a cast, or may not be aimed at that
            hex (:func:`aim_refusal`, whose words it gives).
        KeyError: its spell is neither a working nor in the catalog.
    """
    if actions.base_option(candidate.letter) not in AIMING_OPTIONS:
        raise ValueError(f"{candidate.name} cannot aim at a hex: {ONLY_SPELLS_AIM}")
    refusal = aim_refusal(state, actor, candidate.spell_key, target_hex)
    if refusal is not None:
        raise ValueError(f"{candidate.name} cannot aim at {target_hex!r}: {refusal}")
    cell = hexes.as_hex(target_hex)
    contest = actor.contest
    escalate = (
        contest is not None
        and contest.spell_key == candidate.spell_key
        and contest.target_hex == cell
    )
    pressing = ""
    if contest is not None and escalate:
        pressing = f"{_press_note(contest, get_spell(contest.spell_key))}; "
    aimed_at = hexes.aimed_hex_text(
        actor.position,
        cell,
        preposition="at",
        before_the_move=candidate.destination == actor.position,
    )
    return replace(
        candidate,
        target_id=None,
        target_hex=cell,
        forecast=None,
        score=PLAYER_ONLY_SCORE,
        rationale=(
            f"{pressing}Aimed {aimed_at} and "
            "at no figure, so no damage is forecast; the AI aims at no hex = "
            f"{score_text(PLAYER_ONLY_SCORE)}"
        ),
        escalate=escalate,
    )


def _aim_roll(
    actor: CombatantState, enemy: CombatantState, deductions: list[_Deduction]
) -> _RollUnder:
    """The aim roll a targeted spell makes at an enemy, as the engine makes
    it: DEX less the penalties, at a dodging target the dodge's re-mapped +4
    TN (#56), and at a shielded one its Shield's (tarmar-studio #372)."""
    return _roll_under(
        "DEX",
        actor.adjusted_dexterity,
        [
            *deductions,
            (combat_math.dodge_against_spell(enemy), "for the target's dodge"),
            (combat_math.spell_aim_penalty(enemy), "for the target's Shield"),
        ],
    )


def _aimed_casting(
    actor: CombatantState,
    enemy: CombatantState,
    spell: Spell,
    casting: _CastingRoll,
    deductions: list[_Deduction],
) -> tuple[Forecast, str]:
    """A damaging spell's forecast at one enemy, and the rationale that
    prints it: the casting roll, the aim roll where the spell is targeted,
    and the expected damage, less any armour that counts against the spell.

    ``deductions`` are what the caster's own rolls take off
    (:func:`_action_roll_deductions`): the casting roll's are already in
    ``casting``, and the aim roll takes the same.

    Raises:
        ValueError: for a spell that rolls no damage.
    """
    if spell.damage is None:
        raise ValueError(f"{spell.name} rolls no damage to forecast")
    aim_note = ""
    probability = casting.probability
    if spell.targeted:
        aim_roll = _aim_roll(actor, enemy, deductions)
        aim_probability = three_d6_at_most(aim_roll.target)
        probability = probability * aim_probability
        aim_note = f" x P(aim) {score_text(aim_probability)} (3d6 ≤ {aim_roll.text})"
    stops = combat_math.stops_against_spell(spell, enemy)
    forecast = Forecast(
        hit_chance=round_score(probability),
        damage_expression=spell.damage,
        armour_stops=stops,
        expected_damage=round_score(combat_math.expected_damage(spell.damage, stops)),
    )
    working = forecast.working(
        f" on {enemy.name}", armour_helps=not spell.ignores_armour
    )
    return forecast, f"{casting.note}{aim_note} — {working}"


@dataclass
class _BurstWorths:
    """What the bursts one menu weighs are worth to the actor, each worked
    out once.

    A menu comes back to the same hexes again and again: for every element's
    Ball, for the cast as the AI, a player, a True cast and a borrowing make
    it, and for the misses of Balls aimed at figures near each other. The
    board does not move while a menu is made, so whom a burst in one hex
    strikes is found once, and its worth once for each spell. Made by
    :func:`choose_option` for the one menu and never kept past it.
    """

    state: BattleState
    actor: CombatantState
    _struck: dict[tuple[BurstRules, hexes.Hex], tuple[burst.StruckFigure, ...]] = field(
        default_factory=dict
    )
    _worths: dict[tuple[str, hexes.Hex], tuple[Fraction, list[str]]] = field(
        default_factory=dict
    )

    def of(
        self, spell: Spell, rules: BurstRules, center: hexes.Hex
    ) -> tuple[Fraction, list[str]]:
        """What a spell's burst in ``center`` is worth to its caster (house
        reading ``ball_priced_by_everyone_struck``): the damage it expects to
        deal everyone it would strike (:func:`.burst.burst_at`), an active
        enemy's counted for it, and the caster's own and its living
        teammates', conscious or not, against it. An enemy already down
        counts for nothing.

        Returns:
            The worth, exact, and each figure counted as a rationale names it
            ("Foe 7.000", "less Friend 3.250").
        """
        key = (spell.key, center)
        if key not in self._worths:
            self._worths[key] = self._reckoned(spell, rules, center)
        return self._worths[key]

    def _reckoned(
        self, spell: Spell, rules: BurstRules, center: hexes.Hex
    ) -> tuple[Fraction, list[str]]:
        """:meth:`of`, worked out."""
        place = (rules, center)
        if place not in self._struck:
            self._struck[place] = burst.burst_at(self.state, rules, center).struck
        own_side = {
            figure.combatant_id
            for figure in (self.actor, *self.state.teammates_of(self.actor))
        }
        worth = Fraction(0)
        counted: list[str] = []
        for strike in self._struck[place]:
            figure = strike.figure
            against = figure.combatant_id in own_side
            if not against and not figure.active:
                continue
            if figure is self.actor:
                figure = _as_it_casts(self.state, figure, spell.key)
            share = combat_math.expected_share(
                spell.damage or "",
                combat_math.stops_against_spell(spell, figure),
                strike.divisor,
            )
            worth += -share if against else share
            counted.append(
                f"{'less ' if against else ''}{figure.name} {score_text(float(share))}"
            )
        return worth, counted


def _burst_score(
    bursts: _BurstWorths,
    actor: CombatantState,
    enemy: CombatantState,
    spell: Spell,
    rules: BurstRules,
    casting: _CastingRoll,
    aim_target: int,
    landing_chance: float,
) -> tuple[float, str]:
    """A bursting spell's score aimed at one enemy, and the working a
    rationale prints after the enemy's own forecast.

    The worth of the burst where it is aimed, times the chance it lands
    there, and the worth of a miss, times the chance the spell is cast and
    misses: each failing total's own distance, in each of the six directions
    alike (:meth:`.spells.BurstRules.scatter_distance`). The board is read as
    it stands when the cast is chosen. Below 0 for one that expects to hurt
    the caster's own side more than its enemies.

    Args:
        bursts: The menu's bursts.
        actor: The caster.
        enemy: The enemy aimed at.
        spell: The spell.
        rules: Its area.
        casting: The casting roll's chance.
        aim_target: What the aim roll is rolled against.
        landing_chance: The chance the spell is cast and hits, as printed.
    """
    center = burst.center_on(actor, enemy)
    on_target, counted = bursts.of(spell, rules, center)
    score = product_of(float(on_target), landing_chance)
    note = (
        f"its burst there {score_text(float(on_target))} "
        f"({', '.join(counted)}) x P(land) {score_text(landing_chance)}"
    )
    dice, sides, _modifier = parse_dice_expression(AIM_DICE)
    rolls = sum_ways(dice, sides)
    misses = {
        total - aim_target: ways for total, ways in rolls.items() if total > aim_target
    }
    ways_to_miss = sum(misses.values())
    if ways_to_miss:
        directions = range(len(hexes.DIRECTION_NAMES))
        worth_wide = {
            distance: sum(
                (
                    bursts.of(
                        spell,
                        rules,
                        burst.scattered_center(center, direction, distance),
                    )[0]
                    for direction in directions
                ),
                Fraction(0),
            )
            / len(directions)
            for distance in {rules.scatter_distance(margin) for margin in misses}
        }
        wide = (
            sum(
                (
                    worth_wide[rules.scatter_distance(margin)] * ways
                    for margin, ways in misses.items()
                ),
                Fraction(0),
            )
            / ways_to_miss
        )
        miss_chance = round_score(
            casting.probability * ways_to_miss / sum(rolls.values())
        )
        score += product_of(float(wide), miss_chance)
        note += (
            f" + {score_text(float(wide))} averaged over where a miss bursts "
            f"x P(cast and miss) {score_text(miss_chance)}"
        )
    # Adding 0.0 turns a product that rounded to -0.0 into 0.0.
    score = round_score(score) + 0.0
    return score, f"{note} = {score_text(score)}"


#: Why a spell may not be put on a figure it names, as a player reads it. The
#: words follow "cannot cast [the spell] on [the figure]: ".
RECIPIENT_DEAD = "they are dead"
RECIPIENT_NO_FRIEND = "they are no friend of the caster"
RECIPIENT_NOT_BESIDE = "they are not beside the caster"


def recipient_refusal(
    state: BattleState, caster: CombatantState, figure: CombatantState
) -> str | None:
    """Why a spell for the caster or a friend beside them
    (:attr:`.spells.Spell.friend_beside`) may not be put on ``figure`` as the
    board stands, in words a player can read, or ``None`` for one it may.

    A friend is a living teammate, conscious or not
    (:meth:`.state.BattleState.teammates_of`), and beside means in a hex next
    to the caster's (house reading ``spell_on_a_friend_beside``).
    """
    if figure is caster:
        return None
    if not figure.alive:
        return RECIPIENT_DEAD
    if figure not in state.teammates_of(caster):
        return RECIPIENT_NO_FRIEND
    if not combat_math.figures_adjacent(caster, figure):
        return RECIPIENT_NOT_BESIDE
    return None


def spell_recipients(
    state: BattleState, caster: CombatantState, spell: Spell
) -> list[CombatantState]:
    """The figures the caster may put a catalog spell that is aimed at no one
    on: itself first, then, for one that may go on a friend, each it may
    (:func:`recipient_refusal`), in the battle's order. The one list for the
    menu and the engine."""
    if not spell.friend_beside:
        return [caster]
    others = [
        figure
        for figure in state.combatants
        if figure is not caster and recipient_refusal(state, caster, figure) is None
    ]
    return [caster, *others]


def same_recipient(caster: CombatantState, first: object, second: object) -> bool:
    """Do two castings of one spell name the same figure? No figure named is
    the caster, as their own id is: a cast saved before the menu named whom a
    Heal goes to names none."""
    own = caster.combatant_id
    return (own if first is None else first) == (own if second is None else second)


def _chance_to_wake(figure: CombatantState, spell: Spell) -> float | None:
    """The chance that the dice of a healing spell that goes off wake an
    unconscious figure, read as the engine reads it
    (:meth:`.reactions.InjuryReactions.what_keeps_down`), or ``None`` for one that
    no amount of them would: it is down for more than that spell restores, or
    for no reason the rules know."""
    reactions = TarmarReactions()
    pool = spell.damage_pool

    def wakes_with(restored: int) -> bool:
        most = getattr(figure, CASTER_POOLS[pool])
        now = min(most, getattr(figure, pool) + restored)
        return not reactions.what_keeps_down(replace(figure, **{pool: now}))

    needed = getattr(figure, CASTER_POOLS[pool]) - getattr(figure, pool)
    if not reactions.cause_is_known(figure) or not wakes_with(needed):
        return None
    dice, sides, modifier = parse_dice_expression(spell.damage or "1d6")
    ways = sum_ways(dice, sides)
    waking = sum(count for total, count in ways.items() if wakes_with(total + modifier))
    return waking / sum(ways.values())


def _healing_cast(
    actor: CombatantState,
    figure: CombatantState,
    letter: str,
    spell: Spell,
    casting: _CastingRoll,
) -> Candidate:
    """A healing spell's cast on one figure, weighed the same for a friend as
    for the actor: by the Fatigue it is expected to restore, and for one that
    is down by the chance that it wakes too (:func:`_chance_to_wake`). One
    that something besides Fatigue keeps down is left to a player, and the
    Body a strong casting roll restores is not priced (house reading
    ``ai_weighs_a_friend_as_itself``)."""
    whom = "" if figure is actor else f" to {figure.name}"
    missing = figure.max_fatigue - figure.fatigue
    healed = min(missing, 3.5)
    chance = None if figure.active else _chance_to_wake(figure, spell)
    if figure.active:
        value = product_of(casting.probability, healed, HEAL_SCORE_PER_POINT)
        worth = f"x {score_text(HEAL_SCORE_PER_POINT)} per point"
    elif chance is None:
        value = PLAYER_ONLY_SCORE
        worth = "and more than lost Fatigue keeps them unconscious"
    else:
        # What the Fatigue is worth on anyone, and the waking on top of it.
        each = product_of(healed, HEAL_SCORE_PER_POINT)
        waking = product_of(chance, WAKE_SCORE)
        value = product_of(casting.probability, each + waking)
        worth = (
            f"x {score_text(HEAL_SCORE_PER_POINT)} per point, plus P(wakes) "
            f"{score_text(chance)} x {score_text(WAKE_SCORE)}"
        )
    return Candidate(
        letter,
        f"CAST SPELL {spell.name}",
        value,
        f"{casting.note} x {score_text(healed)} fatigue restored{whom} "
        f"({missing} fatigue missing, capped at 3.500 per cast) "
        f"{worth} = {score_text(value)}",
        target_id=figure.combatant_id if spell.friend_beside else None,
        spell_key=spell.key,
    )


def _buff_cast(
    actor: CombatantState,
    figure: CombatantState,
    letter: str,
    spell: Spell,
    casting: _CastingRoll,
) -> Candidate:
    """A continuing spell's cast on one figure, worth the same flat value on a
    friend as on the actor. One on a figure already under that spell, kept up
    by someone else, adds nothing (house reading ``two_shields_count_once``),
    and one on a friend who is down is left to a player (house reading
    ``ai_weighs_a_friend_as_itself``)."""
    value = PLAYER_ONLY_SCORE
    if spell.key in combat_math.spells_on(figure):
        reason = f"and {figure.name} is under {spell.name} already"
    elif not figure.active:
        reason = "and the AI shields no one who is unconscious"
    else:
        value = product_of(casting.probability, BUFF_SCORE)
        whom = "" if figure is actor else f" on {figure.name}"
        reason = f"x {score_text(BUFF_SCORE)} flat value of a defensive buff{whom}"
    return Candidate(
        letter,
        f"CAST SPELL {spell.name}",
        value,
        f"{casting.note} {reason} = {score_text(value)}",
        target_id=figure.combatant_id if spell.friend_beside else None,
        spell_key=spell.key,
    )


def _casts_of(
    bursts: _BurstWorths,
    actor: CombatantState,
    letter: str,
    spell: Spell,
    aimed_at: list[CombatantState],
    beyond_purse: bool,
    casting_failure: CastingFailureRules | None,
) -> list[Candidate]:
    """The casts of one catalog spell under a cast letter: none for a spell
    not open to the actor (:func:`_open_to`), one on each figure a healing
    spell or a buff may go on, and one at each of ``aimed_at`` for a damaging
    spell, whose score is its forecast there or, for a spell that bursts,
    what the whole burst is worth (:func:`_burst_score`)."""
    recipients = _open_to(bursts.state, actor, spell, beyond_purse)
    if not recipients:
        return []
    deductions = _action_roll_deductions(actor)
    casting = _casting_roll(
        _roll_under(
            spell.attribute, attribute_score(actor, spell.attribute), deductions
        ),
        casting_failure,
    )
    name = f"CAST SPELL {spell.name}"
    if spell.heals:
        return [
            _healing_cast(actor, figure, letter, spell, casting)
            for figure in recipients
        ]
    if spell.damage is None:
        return [
            _buff_cast(actor, figure, letter, spell, casting) for figure in recipients
        ]
    candidates = []
    caster = _as_it_casts(bursts.state, actor, spell.key)
    for enemy in aimed_at:
        forecast, rationale = _aimed_casting(caster, enemy, spell, casting, deductions)
        score = forecast.score
        if spell.burst is not None:
            score, burst_note = _burst_score(
                bursts,
                actor,
                enemy,
                spell,
                spell.burst,
                casting,
                _aim_roll(caster, enemy, deductions).target,
                forecast.hit_chance,
            )
            rationale = f"{rationale}; {burst_note}"
        candidates.append(
            Candidate(
                letter,
                name,
                score,
                rationale,
                target_id=enemy.combatant_id,
                spell_key=spell.key,
                forecast=forecast,
            )
        )
    return candidates


def _open_to(
    state: BattleState, actor: CombatantState, spell: Spell, beyond_purse: bool
) -> list[CombatantState]:
    """The figures a cast letter may offer this spell's cast on, before it is
    priced, or none where it is not open at all: those it may be put on
    (:func:`spell_recipients`), less, for a continuing spell, any the actor
    already keeps it up on, whose renewal happens in phase 2; and none past
    the purse, without ``beyond_purse``. A damaging spell that is open names
    the actor here and is aimed elsewhere. The one test for the menu
    (:func:`_casts_of`) and the counter gate (:func:`_castings_open`)."""
    if spell.level > actor.mana and not beyond_purse:
        return []
    recipients = spell_recipients(state, actor, spell)
    if not spell.continuing:
        return recipients
    kept = state.spells_kept_by(actor)
    return [figure for figure in recipients if (spell.key, figure) not in kept]


def _true_magic_for(
    actor: CombatantState, magic: MagicRules | None
) -> TrueMagicRules | None:
    """The True Magic rules the actor casts under: ``None`` with none
    injected, or for an actor with no level in the True skill
    (:meth:`.magic.MagicRules.true_level`)."""
    if magic is None or magic.true_magic is None or magic.true_level(actor) <= 0:
        return None
    return magic.true_magic


def _spells_cast(
    actor: CombatantState, magic: MagicRules | None
) -> Iterator[tuple[Spell, TrueMagicRules | None]]:
    """The catalog spells a cast letter may cast for the actor, in the
    menu's order, each with the True Magic rules it is True cast under, or
    ``None`` for a recipe cast: each spell it knows but a generic counter,
    which is learned and never cast (house reading
    ``generic_counter_is_learned_never_cast``), then, for an actor with a
    level in the True skill, each it may True cast
    (:meth:`.magic.MagicRules.true_castable`). The one enumeration for the
    menu (:func:`_cast_candidates`) and the counter gate
    (:func:`_castings_open`); whether the purse allows each is
    :func:`_open_to`'s.
    """
    for key in actor.spells:
        spell = get_spell(key)
        if not spell.generic_counter:
            yield spell, None
    true_magic = _true_magic_for(actor, magic)
    if magic is None or true_magic is None:
        return
    for spell in magic.true_castable(actor):
        yield spell, true_magic


def _as_true_cast(candidate: Candidate, true_magic: TrueMagicRules) -> Candidate:
    """A cast as the True cast of its spell (tarmar-engine #77): marked
    ``true_cast``, named as one, and scored :data:`PLAYER_ONLY_SCORE`, for a
    player. It makes the spell's own casting roll (house reading
    ``true_cast_rolls_the_spells_own_roll``), so the cast's forecast stands
    and is kept."""
    return replace(
        candidate,
        name=f"{candidate.name} ({TRUE_CAST_MARK})",
        score=PLAYER_ONLY_SCORE,
        rationale=(
            f"True cast, its Channel by {true_magic.skill_label}: "
            f"{candidate.rationale}; the AI does not True cast = "
            f"{score_text(PLAYER_ONLY_SCORE)}"
        ),
        true_cast=True,
    )


def _cast_candidates(
    state: BattleState,
    actor: CombatantState,
    letter: str,
    beyond_purse: bool = False,
    casting_failure: CastingFailureRules | None = None,
    every_target: bool = False,
    *,
    magic: MagicRules | None = None,
    bursts: _BurstWorths | None = None,
) -> list[Candidate]:
    """A candidate per castable spell the actor can afford.

    A generic counter is learned and never cast, so it gives none (house
    reading ``generic_counter_is_learned_never_cast``).

    ``beyond_purse`` lists the spells the actor cannot afford too, for the
    borrowing variants to be built from (:func:`_borrow_candidates`).
    ``casting_failure`` is the injected casting failure rules, whose fumble
    floor bounds the chance of a cast (:func:`cast_success_chance`).

    The AI aims a damaging spell at the nearest enemy. ``every_target``
    offers it at every active enemy as well, the nearest first, each priced
    against its own target (tarmar-engine #21): a spell has no range, and the
    engine lands a cast on whichever active enemy it names.

    ``magic`` is the injected magic rules (tarmar-engine #77); with none the
    list is the recipe casts above and nothing else. With them, and for an
    actor with a level in the True skill
    (:meth:`.magic.MagicRules.true_level`), the recipe casts are followed by
    two more kinds of casting, each on the menu exactly where this function
    is called, which is where a cast is legal:

    * the True casts, under the same letter: one per spell of
      :meth:`.magic.MagicRules.true_castable`, priced as the cast of that
      spell is and left to a player (:func:`_as_true_cast`);
    * the workings the actor may begin to craft, under
      :data:`.actions.CRAFT_OPTION` (:func:`_craft_candidates`), unless a
      craft already stands: its continuation is :func:`_score_options`'s to
      offer, and no second craft is begun beside it.

    The casting failure rules are then ``magic``'s own
    (:func:`_one_casting_failure`).

    Raises:
        ValueError: for a ``casting_failure`` that is not ``magic``'s own;
            for a figure granted a working the rules do not build; and for
            ``beyond_purse`` crafts with no Borrowing rules to bound them.
    """
    casting_failure = _one_casting_failure(magic, casting_failure)
    if bursts is None:
        bursts = _BurstWorths(state, actor)
    aimed_at = _aimed_at(enemies_by_distance(state, actor), every_target)
    candidates: list[Candidate] = []
    for spell, as_true in _spells_cast(actor, magic):
        casts = _casts_of(
            bursts, actor, letter, spell, aimed_at, beyond_purse, casting_failure
        )
        if as_true is not None:
            casts = [_as_true_cast(candidate, as_true) for candidate in casts]
        candidates += casts
    true_magic = _true_magic_for(actor, magic)
    if magic is None or true_magic is None:
        return candidates
    candidates += _craft_candidates(
        state, actor, magic, true_magic, beyond_purse, casting_failure, every_target
    )
    return candidates


def _craft_mana_bound(
    actor: CombatantState, magic: MagicRules, working: Spell, beyond_purse: bool
) -> int:
    """The most mana a working the actor begins to craft may take: its tier
    is at most this.

    On the menu the actor pays from, the purse. On the menu the borrowing
    variants are built from (``beyond_purse``), the most a borrowing casting
    of the working may take
    (:meth:`.magic.BorrowingRules.borrowing_ceiling`, within
    :meth:`.magic.MagicRules.channel_bound` by the True kind), which is
    finite whether or not Channel is lifted for the actor.

    Raises:
        ValueError: for ``beyond_purse`` with no Borrowing rules injected,
            which leaves nothing to bound the list.
    """
    if not beyond_purse:
        return actor.mana
    if magic.borrowing is None:
        raise ValueError(
            "the crafts past the purse are listed for the borrowing variants, "
            "and no Borrowing rules are injected to bound them"
        )
    _bound, ceiling = _borrowing_bounds(
        actor, magic, magic.borrowing, working, magic.cast_kind(working)
    )
    return ceiling


def _borrowing_bounds(
    actor: CombatantState,
    magic: MagicRules,
    borrowing: BorrowingRules,
    spell: Spell,
    kind: str | None,
) -> tuple[int | None, int]:
    """What the actor's Channel of ``kind`` lets a borrowing casting of
    ``spell`` take (:meth:`.magic.MagicRules.channel_bound`, ``None`` where
    Channel bounds nothing), and the borrowing ceiling within it: the most
    mana that casting may take, cost and pushed mana together
    (:meth:`.magic.BorrowingRules.borrowing_ceiling`). The one reading for the
    crafts a borrowing menu lists (:func:`_craft_mana_bound`), the borrowing
    variants and their pushes (:func:`_borrow_candidates`) and the casts a
    counter may meet (:func:`_affordable`).
    """
    bound = magic.channel_bound(actor, spell, borrowing=True, kind=kind)
    return bound, borrowing.borrowing_ceiling(actor.mana, actor.debt, bound)


def _craft_tiers(
    actor: CombatantState,
    magic: MagicRules,
    true_magic: TrueMagicRules,
    effect: WorkingEffect,
    beyond_purse: bool,
) -> Iterator[int]:
    """The tiers of one effect the actor may begin a craft at, from 1 up.

    The list ends at the first tier past any of three bounds: the actor's
    tier cap (:meth:`.magic.MagicRules.tier_cap`, none with Channel lifted
    for the actor), the mana the working may take
    (:func:`_craft_mana_bound`), and the highest tier the effect can be built
    at (:meth:`.magic.WorkingEffect.highest_buildable_tier`). The mana bound
    is always finite, so the list always ends.
    """
    tier_cap = magic.tier_cap(actor)
    buildable = effect.highest_buildable_tier()
    for tier in count(1):
        if tier_cap is not None and tier > tier_cap:
            return
        if buildable is not None and tier > buildable:
            return
        working = true_magic.working(effect.key, tier)
        if tier > _craft_mana_bound(actor, magic, working, beyond_purse):
            return
        yield tier


def _craft_candidates(
    state: BattleState,
    actor: CombatantState,
    magic: MagicRules,
    true_magic: TrueMagicRules,
    beyond_purse: bool,
    casting_failure: CastingFailureRules | None,
    every_target: bool,
) -> list[Candidate]:
    """The workings the actor may begin to craft (tarmar-engine #77): one
    per injected effect and tier (:func:`_craft_tiers`), in the effects'
    order and then by tier, each at the targets :func:`_crafts_of` gives it.

    An effect that needs a Game Master's grant appears only at the keys the
    actor's ``granted_workings`` holds (:meth:`.magic.MagicRules.granted`).
    The AI may begin any of them it can pay for, at any tier up to its cap,
    never pushed and never borrowing (house reading
    ``ai_crafts_up_to_its_cap``): the pushed and borrowing variants are
    :func:`_push_candidates`' and :func:`_borrow_candidates`', for a player.

    Raises:
        ValueError: for a figure granted a working the rules do not build,
            and for ``beyond_purse`` with no Borrowing rules injected.
    """
    candidates: list[Candidate] = []
    for key in _craft_keys(actor, magic, true_magic, beyond_purse):
        begun = CraftState(
            spell_key=key,
            push_mana=0,
            borrow=False,
            turns_done=0,
            borrowed=0,
            target_id=None,
        )
        candidates += _crafts_of(
            state,
            actor,
            magic,
            true_magic,
            begun,
            casting_failure,
            every_target,
            standing=False,
        )
    return candidates


def _craft_keys(
    actor: CombatantState,
    magic: MagicRules,
    true_magic: TrueMagicRules,
    beyond_purse: bool,
) -> Iterator[str]:
    """The keys of the workings the actor may begin to craft, in the
    effects' order and then by tier (:func:`_craft_tiers`), an effect that
    needs a grant only at the keys granted; none while a craft stands, whose
    continuation is :func:`_score_options`' to offer, and beside which no
    second craft is begun. The one enumeration for the menu
    (:func:`_craft_candidates`) and the counter gate (:func:`_castings_open`).

    Raises:
        ValueError: for a figure granted a working the rules do not build,
            and for ``beyond_purse`` with no Borrowing rules injected.
    """
    if actor.crafting is not None:
        return
    for effect in true_magic.effects:
        for tier in _craft_tiers(actor, magic, true_magic, effect, beyond_purse):
            key = true_magic.working_key(effect.key, tier)
            if effect.needs_grant and not magic.granted(actor, key):
                continue
            yield key


@dataclass(frozen=True)
class _Drain:
    """What a casting drains from its caster when it goes off, and what that
    leaves in the pool it is taken from. A casting that drains nothing
    drains 0 from no pool."""

    amount: int
    pool: str
    left: int

    @property
    def survivable(self) -> bool:
        """Does the caster stay up: nothing drained, or the pool left above
        0?"""
        return not self.amount or self.left > 0

    @property
    def note(self) -> str:
        """The drain as a rationale adds it: "; drains 6 body when it goes
        off, leaving 4", or "" for a casting that drains nothing."""
        if not self.amount:
            return ""
        return (
            f"; drains {self.amount} {self.pool} when it goes off, leaving {self.left}"
        )


def _drain_of(
    actor: CombatantState,
    magic: MagicRules,
    spell: Spell,
    push_mana: int,
    *,
    true_cast: bool,
) -> _Drain:
    """The drain of a casting that goes off, as the engine counts it
    (:meth:`.magic.TrueMagicRules.drained_mana`): a working's whole mana
    (house reading ``drain_counts_the_whole_working``), the mana a True cast
    of a catalog spell pushes past its cost, and nothing for any other
    casting."""
    true_magic = magic.true_magic
    if true_magic is None or not (true_cast or is_working_key(spell.key)):
        return _Drain(0, "", 0)
    amount = true_magic.drain(true_magic.drained_mana(spell, push_mana), None)
    pool = true_magic.drain_pool
    return _Drain(amount, pool, getattr(actor, pool) - amount)


def _left_to_a_player(*, push: bool, borrow: bool) -> str:
    """Why a pushed or borrowing casting scores :data:`PLAYER_ONLY_SCORE`,
    as its rationale ends: "the AI does not push or borrow = 0.000".

    Raises:
        ValueError: for a casting that neither pushes nor borrows, which is
            not left to a player on that account.
    """
    deeds = " or ".join(
        deed for deed, varied in (("push", push), ("borrow", borrow)) if varied
    )
    if not deeds:
        raise ValueError("a casting that neither pushes nor borrows is the AI's too")
    return f"the AI does not {deeds} = {score_text(PLAYER_ONLY_SCORE)}"


def _crafts_of(
    state: BattleState,
    actor: CombatantState,
    magic: MagicRules,
    true_magic: TrueMagicRules,
    craft: CraftState,
    casting_failure: CastingFailureRules | None,
    every_target: bool,
    *,
    standing: bool,
) -> list[Candidate]:
    """The craft action that takes a craft's next turn, at each figure it
    may name (tarmar-engine #77): the beginning of a craft, and with
    ``standing`` the continuation of the craft the actor has standing.

    Each candidate carries the working, its pushed mana and whether it
    borrows, which are fixed when the craft begins; a continuation's name
    says what its craft carries, as a pushed or borrowing variant's does.
    Each craft action names the working's target anew (house reading
    ``working_aimed_by_its_last_craft_action``):

    * a damaging working is aimed as a damaging cast is, at the nearest
      enemy, and with ``every_target`` at each. With no enemy active a new
      craft of one is not offered, as a damaging cast is not; the
      continuation of one that stands is, naming no figure;
    * a healing working is offered at the actor, and with ``every_target``
      at each of its teammates (:meth:`.state.BattleState.teammates_of`);
    * a narrated working names no figure, and with ``every_target`` is also
      offered at each living figure, conscious or not, for the Game Master
      to read.

    The working's roll is the casting dice under the target the rules give
    (:meth:`.magic.TrueMagicRules.roll_target`), less the injury band alone:
    the craft action spends an owed off-balance penalty, and the roll comes
    after it.

    The score is the AI's (house reading ``ai_crafts_what_it_can_survive``).
    A damaging working scores its forecast divided by the craft turns left,
    this one included, so it is weighed turn for turn against the AI's other
    options and rises as the craft nears its end. One whose drain would take
    the pool it is taken from to 0 or below scores
    :data:`PLAYER_ONLY_SCORE`, as a healing and a narrated working do, and a
    damaging one with no enemy to aim at. So does the continuation of a
    craft that was begun pushed or borrowing, which carries no forecast, as
    a pushed cast carries none: the AI begins no such craft, so only a
    player's is ever carried on.

    Raises:
        KeyError: for a craft whose key is not a working the rules build.
        ValueError: for a craft with every turn already taken.
    """
    working = true_magic.working_from_key(craft.spell_key)
    turns = true_magic.turns_for(working.level)
    turns_left = true_magic.turns_left(craft)
    mana_total = casting_mana(working, craft.push_mana)
    # The roll comes at the end of the Actions phase, after the craft action
    # has spent any off-balance penalty owed: only the injury band is left.
    deductions = _action_roll_deductions(actor, next_turn=True)
    casting = _casting_roll(
        _roll_under(
            true_magic.versus,
            true_magic.roll_target(actor, magic.true_level(actor)),
            deductions,
        ),
        casting_failure,
    )
    drain = _drain_of(actor, magic, working, craft.push_mana, true_cast=True)
    turn_note = (
        f"Craft turn {craft.turns_done + 1} of {turns}, gathering "
        f"{true_magic.share_due(craft)} of its {mana_total} mana"
    )
    carried = [
        *([f"PUSH {craft.push_mana} MANA"] if craft.push_mana else []),
        *(["BORROWING"] if craft.borrow else []),
    ]
    option = Candidate(
        actions.CRAFT_OPTION,
        f"{actions.option_name(actions.CRAFT_OPTION)} {working.name}"
        + (f" ({', '.join(carried)})" if carried else ""),
        PLAYER_ONLY_SCORE,
        "",
        spell_key=working.key,
        push_mana=craft.push_mana,
        borrow=craft.borrow,
    )
    not_the_ais = (
        _left_to_a_player(push=craft.push_mana > 0, borrow=craft.borrow)
        if carried
        else f"the AI crafts only a damaging working = {score_text(PLAYER_ONLY_SCORE)}"
    )
    if working.heals:
        return [
            replace(
                option,
                rationale=(
                    f"{turn_note}: {casting.note} — restores {working.damage} "
                    f"{working.damage_pool} to {healed.name}{drain.note}; "
                    f"{not_the_ais}"
                ),
                target_id=healed.combatant_id,
            )
            for healed in _aimed_at([actor, *state.teammates_of(actor)], every_target)
        ]
    if working.damage is None:
        effect, tier = true_magic.effect_and_tier(working.key)
        magnitude = effect.dice_at(tier)
        magnitude_note = "" if magnitude is None else f", magnitude {magnitude}"
        narrated = (
            f"{turn_note}: {casting.note} — the Game Master describes the "
            f"effect{magnitude_note}"
        )
        living = [figure for figure in state.combatants if figure.alive]
        return [
            replace(option, rationale=f"{narrated}{drain.note}; {not_the_ais}"),
            *(
                replace(
                    option,
                    rationale=(
                        f"{narrated}, named for {figure.name}{drain.note}; "
                        f"{not_the_ais}"
                    ),
                    target_id=figure.combatant_id,
                )
                for figure in (living if every_target else [])
            ),
        ]
    enemies = _aimed_at(enemies_by_distance(state, actor), every_target)
    if standing and not enemies:
        return [
            replace(
                option,
                rationale=(
                    f"{turn_note}: {casting.note} — no enemy is left to aim it "
                    f"at{drain.note}; nothing for it to land on = "
                    f"{score_text(PLAYER_ONLY_SCORE)}"
                ),
            )
        ]
    candidates = []
    caster = _as_it_casts(state, actor, working.key)
    for enemy in enemies:
        if carried:
            # Begun pushed or borrowing, by a player: no forecast is made of
            # it, as none is of a pushed cast.
            candidates.append(
                replace(
                    option,
                    rationale=(
                        f"{turn_note}: {casting.note} — aimed at {enemy.name}"
                        f"{drain.note}; {not_the_ais}"
                    ),
                    target_id=enemy.combatant_id,
                )
            )
            continue
        forecast, forecast_note = _aimed_casting(
            caster, enemy, working, casting, deductions
        )
        if drain.survivable:
            score = round_score(forecast.score / turns_left)
            verdict = (
                f"{score_text(forecast.score)} / {turns_left} craft turn(s) "
                f"left = {score_text(score)}"
            )
        else:
            score = PLAYER_ONLY_SCORE
            verdict = (
                "the AI crafts no working whose drain would fell them = "
                f"{score_text(score)}"
            )
        candidates.append(
            replace(
                option,
                score=score,
                rationale=f"{turn_note}: {forecast_note}{drain.note}; {verdict}",
                target_id=enemy.combatant_id,
                forecast=forecast,
            )
        )
    return candidates


def _step_words(actor: CombatantState, step: hexes.Hex | None) -> str:
    """Where a one-hex step away goes, as the forecast prints it: " to the
    west" (:func:`hexes.step_text`), or nothing when there is no clear hex
    to step to."""
    if step is None:
        return ""
    return f" {hexes.step_text(actor.position, step)}"


def _grappled_decision(
    state: BattleState,
    actor: CombatantState,
    beyond_purse: bool = False,
    casting_failure: CastingFailureRules | None = None,
    every_target: bool = False,
    *,
    magic: MagicRules | None = None,
    bursts: _BurstWorths | None = None,
) -> Decision:
    """A held figure's fixed turn choice: always Struggle Free.

    hand-to-hand-and-grappling.md's "Being Grappled" options — Struggle
    Free, Strike Back, Hold Still — replace the whole normal candidate set,
    with the casts the same page allows beside them. No DRAW DAGGER: the page
    says a held figure cannot "ready a new weapon", and Strike Back takes a
    dagger only "if already drawn" (tarmar-engine #102). No weighing:
    escaping always outscores fighting back or waiting, by construction
    (module docstring's "deliberately dumb" grapple AI). ``magic`` is passed
    on to the casts (:func:`_mastery_three_casts`).
    """
    grappler_id = actor.grappled_by
    # The step the engine expects to take, for the forecast; the engine works
    # it out when the figure acts, so the candidate names no hex (#20).
    where = _step_words(
        actor, movement.step_away(state, actor, actions.HTH_DISENGAGE_OPTION)
    )
    candidates = [
        Candidate(
            actions.HTH_DISENGAGE_OPTION,
            actions.GRAPPLED_ACTIONS[actions.HTH_DISENGAGE_OPTION],
            1.0,
            f"Always attempts to escape{where} ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=grappler_id,
        ),
        Candidate(
            "t",
            actions.GRAPPLED_ACTIONS["t"],
            0.0,
            "Not attempted by default"
            + (
                f"; the {actor.weapon.name} would be dropped first, free"
                if weapons.holds_weapon_unusable_in_close(actor)
                else ""
            )
            + f" ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=grappler_id,
        ),
        Candidate(
            "hold_still",
            actions.GRAPPLED_ACTIONS["hold_still"],
            0.0,
            f"Not chosen by default ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=grappler_id,
        ),
    ]
    # The same page's spell cast with neither gestures nor words (Spell
    # Mastery 3, #821). Listed for a player to choose; the fixed default
    # above stands.
    candidates += _mastery_three_casts(
        state,
        actor,
        beyond_purse,
        casting_failure,
        every_target,
        magic=magic,
        bursts=bursts,
    )
    return Decision(chosen=candidates[0], candidates=candidates)


def _mastery_three_casts(
    state: BattleState,
    actor: CombatantState,
    beyond_purse: bool = False,
    casting_failure: CastingFailureRules | None = None,
    every_target: bool = False,
    *,
    magic: MagicRules | None = None,
    bursts: _BurstWorths | None = None,
) -> list[Candidate]:
    """Casts open to either side of a grapple: Spell Mastery 3 spells only.

    With ``magic`` passed, a True cast of a spell known at that mastery is
    among them. A working, and a True cast of a spell the actor never
    studied, have no mastery level and read at level 1: neither is offered
    in a grapple.
    """
    return [
        replace(
            candidate,
            score=PLAYER_ONLY_SCORE,
            rationale=(
                f"Spell Mastery 3: cast without gestures or words "
                f"({GRAPPLE_TACTICS_RATIONALE}; {candidate.rationale})"
            ),
        )
        for candidate in _cast_candidates(
            state,
            actor,
            "r",
            beyond_purse,
            casting_failure,
            every_target,
            magic=magic,
            bursts=bursts,
        )
        if grapple_allows_casting(actor, candidate.spell_key)
    ]


def grapple_allows_casting(actor: CombatantState, spell_key: str) -> bool:
    """May a figure on either side of a grapple cast this spell: is it known
    at :data:`GRAPPLE_CAST_MASTERY`, with no gestures and no words? A
    working, and a spell the actor never studied, have no mastery level and
    read at level 1."""
    return actor.spell_mastery.get(spell_key, 1) >= GRAPPLE_CAST_MASTERY


def _grappler_decision(
    state: BattleState,
    actor: CombatantState,
    beyond_purse: bool = False,
    casting_failure: CastingFailureRules | None = None,
    every_target: bool = False,
    *,
    magic: MagicRules | None = None,
    bursts: _BurstWorths | None = None,
) -> Decision:
    """A grappler's fixed turn choice: always Squeeze.

    hand-to-hand-and-grappling.md's grappler options — Maintain, Squeeze,
    Release — replace the whole normal candidate set. No weighing between
    them (module docstring's "deliberately dumb" grapple AI): the point of
    grappling is landing Squeeze, so that is what the AI always does once
    it holds someone (even though it never chooses to start holding one).
    ``magic`` is passed on to the casts (:func:`_mastery_three_casts`).
    """
    target_id = actor.grappling
    candidates = [
        Candidate(
            "squeeze",
            actions.GRAPPLER_ACTIONS["squeeze"],
            1.0,
            f"Always squeezes the held target ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=target_id,
        ),
        Candidate(
            "maintain",
            actions.GRAPPLER_ACTIONS["maintain"],
            0.0,
            f"Not chosen by default ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=target_id,
        ),
        Candidate(
            "release",
            actions.GRAPPLER_ACTIONS["release"],
            0.0,
            f"Not chosen by default ({GRAPPLE_TACTICS_RATIONALE})",
            target_id=target_id,
        ),
    ]
    # The grappler's hands are full too ("holding on or being held"): a
    # spell known at Spell Mastery 3 is on its list, for a player (#821).
    candidates += _mastery_three_casts(
        state,
        actor,
        beyond_purse,
        casting_failure,
        every_target,
        magic=magic,
        bursts=bursts,
    )
    return Decision(chosen=candidates[0], candidates=candidates)


@dataclass(frozen=True)
class RetreatChoice:
    """What a figure that may force a retreat does with it.

    Attributes:
        destination: The hex the enemy is pushed into: one of those offered,
            or ``None`` where none was, or with no push.
        advance: Does the pusher follow into the hex the enemy left?
        push: ``False`` lets the enemy stay where it is (tarmar-studio #385).
    """

    destination: tuple[int, int] | None
    advance: bool
    push: bool = True


def choose_retreat(
    state: BattleState,
    pusher: CombatantState,
    victim: CombatantState,
    destinations: list[tuple[int, int]],
    may_follow: list[tuple[int, int]],
) -> RetreatChoice:
    """The AI's forced-retreat choice (special-combat-situations.md, #779).

    The rules let the pusher push "in any direction" and "Choose to advance
    ... or stand still". The AI takes the first hex offered — straight back
    whenever that is clear, as the engine always pushed — and follows the
    victim in unless it fights with a missile weapon, which wants the room.

    A push ends hand-to-hand, so a figure with a dagger in hand lets an enemy
    it is in close with be, where a push would give that enemy the room for a
    longer weapon (:func:`_stays_in_close`). Every other push is made, the one
    at an enemy with nowhere to go among them: it parts nobody, and they save
    or fall.
    """
    if destinations and _stays_in_close(state, pusher, victim):
        return RetreatChoice(destination=None, advance=False, push=False)
    straight_back = destinations[0] if destinations else None
    return RetreatChoice(
        destination=straight_back,
        advance=straight_back in may_follow and not pusher.weapon.is_missile,
    )


def _stays_in_close(
    state: BattleState, pusher: CombatantState, victim: CombatantState
) -> bool:
    """Is ``pusher`` better off in hand-to-hand with ``victim`` than pushing?

    It is with a short weapon in hand against an enemy with a longer one in
    hand, slung, or lying where the enemy stands or beside it. Over 1000
    seeded fights each (tarmar-studio #385, 2026-12-16) a nimbler figure with
    a dagger won 767 this way and 592 by always pushing against a pike, both
    at Fatigue 14, and 842 and 614 at Fatigue 30. Against a Broadsword it won
    910 and 902, within chance.

    Against an enemy with nothing longer, pushing won more. Bare hands push:
    staying won them a little more against a pike (323 to 295) but less
    against plate (179 to 219) and a bow (971 to 1000). A bow has no length,
    and a beast takes up no weapon, so neither is stayed in close with.
    """
    if (
        victim.is_beast
        or victim.combatant_id not in pusher.hth_with
        or not weapons.has_short_weapon(pusher)
    ):
        return False
    to_hand = [victim.weapon, *victim.spare_weapons]
    to_hand += [
        lying.weapon for lying in weapons.ground_weapons_in_reach(state, victim)
    ]
    return any(
        not weapon.is_missile and not weapons.fits_in_close(weapon)
        for weapon in to_hand
    )


def _mean_damage(actor: CombatantState, weapon: WeaponState) -> float:
    """The mean of one blow with ``weapon`` in ``actor``'s hand, its STR or
    finesse bonus included (:func:`.combat_math.blow_damage_expression`)."""
    count, sides, modifier = parse_dice_expression(
        combat_math.blow_damage_expression(actor, weapon)
    )
    return count * (sides + 1) / 2 + modifier


def best_weapon(
    actor: CombatantState, choices: list[WeaponState]
) -> WeaponState | None:
    """The weapon the engine readies when an option leaves the pick to it.

    READY WEAPON, CHANGE WEAPON and PICK UP WEAPON carry no weapon on the
    menu, so the figure takes the one it is best with: highest Weapon-skill
    level, then highest mean damage in its own hand (the STR or finesse
    bonus included, so a quick, weak figure may rank a dagger above a
    heavier blade), then catalog order.

    Never the twin of the weapon in hand (equal field for field): trading a
    Broadsword for a second Broadsword changes nothing, so the menu would
    offer a no-op and the engine would play one (tarmar-engine #69). A twin
    that differs, such as a loaded crossbow for the unloaded one in hand, is a
    real change and stays. ``None`` means the option has nothing to take up,
    and the menu leaves it out.
    """
    usable = [choice for choice in choices if choice.item_id and choice != actor.weapon]
    if not usable:
        return None
    return max(
        usable,
        key=lambda weapon: (
            actor.weapon_skills.get(weapon.item_id, 0),
            _mean_damage(actor, weapon),
        ),
    )


def _rearm_choices(
    state: BattleState, actor: CombatantState
) -> dict[str, WeaponState | None]:
    """What each rearming option would take up, by its letter: READY WEAPON
    (e) the best weapon carried, CHANGE WEAPON (m) the best hand weapon
    carried, PICK UP WEAPON (q) the best in reach on the ground
    (:func:`best_weapon`), the same pick the engine makes when it plays the
    option. ``None`` leaves the option off the menu (tarmar-engine #69)."""
    ready, change, pick_up = actions.REARM_OPTIONS
    return {
        ready: best_weapon(actor, weapons.carried_weapons(actor)),
        change: best_weapon(actor, weapons.carried_hand_weapons(actor)),
        pick_up: best_weapon(actor, weapons_in_reach(state, actor)),
    }


def weapons_in_reach(state: BattleState, actor: CombatantState) -> list[WeaponState]:
    """Weapons lying in the actor's hex or next to it
    (:func:`.weapons.ground_weapons_in_reach`)."""
    return [lying.weapon for lying in weapons.ground_weapons_in_reach(state, actor)]


def _ai_keeps_its_weapon(actor: CombatantState, *, in_hth: bool) -> bool:
    """Does the AI decline a strike in close that would drop the weapon in
    hand? Out of hand-to-hand it does: the AI never drops a weapon that is
    no dagger to start hand-to-hand (Spencer's ruling of 2026-12-08 on
    tarmar-engine #116, house reading ``ai_keeps_its_weapon_out_of_close``).

    Hand-to-hand needs free hands or a dagger in hand, and a figure holding
    another weapon drops it, free, to make ATTEMPT HTH (o), an HTH ATTACK
    (t) or a CHARGE ATTACK into hand-to-hand (Spencer's rulings of
    2026-12-08, tarmar-engine #116). A strike's score is one blow; the
    weapon left on the ground is the cost of every blow after, which it
    does not price. Out of close the weapon swings at no penalty, so the AI
    keeps it and a player may still drop it. In close the swing is at range
    zero, −4, and strike and swing are weighed blow for blow
    (:func:`_blow_in_close`).
    """
    return not in_hth and weapons.holds_weapon_unusable_in_close(actor)


#: Why the AI scores SHEATHE WEAPON 0 (Spencer's ruling 15 of 2026-12-08,
#: house reading ``ai_does_not_sheathe``): what keeping the weapon is worth on
#: later turns is a price its scoring does not make.
AI_DOES_NOT_SHEATHE_NOTE = "the AI does not, pricing no turn after this one"
#: What a strike in close the AI declines for its weapon's sake adds to its
#: rationale, after the weapon's name.
AI_KEEPS_ITS_WEAPON_NOTE = "and out of hand-to-hand the AI keeps it"
#: Why the AI scores STEP INSIDE 0 at an enemy it may strike in close already,
#: after whose weapon it is: the strike gets it inside too.
AI_STRIKES_ITS_WAY_IN_NOTE = (
    "an HTH ATTACK does that too, with a blow of its own and no free attack, "
    "so the AI does not step in"
)


def _hth_targets(state: BattleState, actor: CombatantState) -> list[CombatantState]:
    """Adjacent enemies an HTH entry condition admits (#823), lowest id first."""
    return sorted(
        (
            enemy
            for enemy in state.enemies_of(actor)
            if combat_math.hth_entry_reason(state, actor, enemy) is not None
        ),
        key=lambda enemy: enemy.combatant_id,
    )


def _grapple_targets(hth_targets: list[CombatantState]) -> list[CombatantState]:
    """The HTH targets an ATTEMPT HTH (o) may take a grip on, in their order.

    An enemy already in a hold, as captive or captor, is left out: the
    engine's grapple refuses it (``target_held``), reading the same
    :func:`hexes.figure_locked_by_grapple`, so the menu never offers an
    attempt the engine will turn down (tarmar-engine #60). It stays an HTH
    strike (t) target, which the engine allows.
    """
    return [
        target
        for target in hth_targets
        if not hexes.figure_locked_by_grapple(target.grappled_by, target.grappling)
    ]


def casting_drops_the_weapon(actor: CombatantState, spell_key: str) -> bool:
    """Would a cast or a craft in hand-to-hand drop the weapon in hand?

    The HTH table's condition on a casting is "Hands free (a weapon in hand
    drops, free) or no-gesture spell". Hands are free with no weapon in
    hand (a dagger is a weapon; a shield is no weapon in hand); a no-gesture
    spell is one known at :data:`HTH_NO_GESTURE_MASTERY` (spell-mastery.md;
    tarmar-engine #19).
    Spencer's ruling of 2026-12-08 (tarmar-engine #116): a figure with a
    weapon in hand that casts, begins a working or crafts on in
    hand-to-hand drops the weapon, free, and casts. A working, and a spell
    the actor never studied, have no mastery level and read at level 1.
    Whether the figure is in hand-to-hand is the caller's to say.
    """
    return bool(
        actor.weapon.item_id
        and actor.spell_mastery.get(spell_key, 1) < HTH_NO_GESTURE_MASTERY
    )


def drops_its_weapon_to_cast(
    state: BattleState, caster: CombatantState, spell_key: str
) -> bool:
    """Does a cast or a craft here drop the weapon in hand first? In
    hand-to-hand, where it needs the hands (:func:`casting_drops_the_weapon`)."""
    return movement.in_hand_to_hand(state, caster) and casting_drops_the_weapon(
        caster, spell_key
    )


def _as_it_casts(
    state: BattleState, caster: CombatantState, spell_key: str
) -> CombatantState:
    """``caster`` as it makes the rolls of a cast or a craft: a copy with bare
    hands where its weapon is dropped first (:func:`drops_its_weapon_to_cast`),
    and so with its shield counting again beside one that took both hands
    (tarmar-engine #128); else itself."""
    if drops_its_weapon_to_cast(state, caster, spell_key):
        return _holding(caster, weapons.bare_hands(caster))
    return caster


def _note_the_weapon_dropped_to_cast(
    actor: CombatantState, candidates: list[Candidate]
) -> None:
    """Begin the rationale of every cast and craft on a menu in
    hand-to-hand that needs the actor's hands
    (:func:`casting_drops_the_weapon`) by saying the weapon in hand is
    dropped first, free (Spencer's ruling of 2026-12-08, tarmar-engine
    #116): pushed and borrowing copies too, so the menu is noted once, after
    it is whole."""
    for candidate in candidates:
        if candidate.letter in _CASTS_THAT_NEED_HANDS and casting_drops_the_weapon(
            actor, candidate.spell_key
        ):
            candidate.rationale = (
                f"{WEAPON_DROPPED_TO_CAST_NOTE.format(weapon=actor.weapon.name)}"
                f"{candidate.rationale}"
            )


def _turns_text(turns: float) -> str:
    """A count of turns as a rationale prints it: "never" when infinite."""
    return "never" if math.isinf(turns) else score_text(turns)


def _amount_text(damage: float) -> str:
    """An amount of damage as a rationale prints it: "40", "3.845"."""
    return f"{round_score(damage):g}"


#: A share of a whole, as a rationale names it in words: one over the key.
#: A divisor with no entry is printed as a percentage (:func:`_share_text`).
SHARE_WORDS: dict[float, str] = {
    1: "all",
    2: "half",
    3: "a third of",
    4: "a quarter of",
}
#: A multiple of a thing, as a rationale names it in words: the key times it.
#: A factor with no entry is printed as a number (:func:`_multiple_text`).
MULTIPLE_WORDS: dict[float, str] = {1: "as much as", 2: "twice", 3: "three times"}


def _share_text(divisor: float, whole: str) -> str:
    """The share :data:`BREAK_AWAY_WIN_MARGIN` names, one ``divisor``-th of
    ``whole``, in words: "all the turns Figure stands" for 1, "half
    the turns Figure stands" for 2, "a third of the turns Figure stands" for 3, or
    "12.5% of the turns Figure stands" for a divisor :data:`SHARE_WORDS` does not name.

    Raises:
        ValueError: for a divisor of 0 or less, which names no share.
    """
    if divisor <= 0:
        raise ValueError(
            f"BREAK_AWAY_WIN_MARGIN must be above 0 to name a share of the "
            f"turns a figure stands, not {divisor:g}"
        )
    words = SHARE_WORDS.get(divisor, f"{100 / divisor:.3g}% of")
    return f"{words} {whole}"


def _multiple_text(factor: float, thing: str) -> str:
    """``factor`` times ``thing`` in words: "twice its strike" for 2, "three
    times its strike" for 3, or "2.5 times its strike" for a factor
    :data:`MULTIPLE_WORDS` does not name."""
    words = MULTIPLE_WORDS.get(factor, f"{factor:g} times")
    return f"{words} {thing}"


def _falls_text(name: str, fatigue: int, turns: float) -> str:
    """When a figure falls, as a rationale prints it: "Archer (40 Fatigue)
    falls in 31.211 turns", or "never falls"."""
    if math.isinf(turns):
        return f"{name} ({fatigue} Fatigue) never falls"
    return f"{name} ({fatigue} Fatigue) falls in {score_text(turns)} turns"


def _damage_to_fell(combatant: CombatantState) -> int:
    """The damage that fells the figure: a blow drains Fatigue first
    (attack-rolls.md) and a pool at or below 0 fells it
    (:meth:`.reactions.TarmarReactions.unconscious`), so its Fatigue left, at
    least 1 for a figure still standing. Body falls only to a severe
    critical, which the forecasts leave out."""
    return max(1, combatant.fatigue)


def _expected_turns_to_succeed(first_chance: float, later_chance: float) -> float:
    """Expected turns a figure making a roll each turn until it succeeds
    takes, the turn of the roll that succeeds included: ``first_chance``
    this turn, ``later_chance`` on each turn after; infinite if it never
    can. A break away from hand-to-hand (:class:`_BreakAwayForecast`) and a
    dagger's draw (:class:`_DrawDaggerForecast`) are both rolled so."""
    held_after_first = 1 - first_chance
    if held_after_first == 0:
        return 1.0
    if later_chance == 0:
        return math.inf
    return round_score(1 + held_after_first / later_chance)


def _blow_in_close(
    state: BattleState,
    striker: CombatantState,
    target: CombatantState,
    *,
    next_turn: bool = True,
) -> Forecast:
    """The blow ``striker`` deals ``target`` a turn while the pair is in
    hand-to-hand, its score the expected damage: its strike in close (t),
    or for a beast, which keeps its own menu there
    (:func:`.movement.in_hand_to_hand`), its attack. Next turn's, as the
    blows of a fight still to come, unless ``next_turn`` is False.

    A striker with a medium weapon in hand (no bow or crossbow, which make no
    melee attack, and no long one, which strikes no one in close,
    tarmar-studio #369) has two blows on its menu there
    (Spencer's rulings of 2026-12-08, tarmar-engine #116): the strike, its
    weapon dropped first, and the weapon's swing at range zero,
    −4 to hit (ATTACK, j). Its blow is the one forecasting more, as the AI
    chooses; the strike on a tie, as its menu offers it first. Dropped, the
    weapon swings no more, so the strike is the blow of every turn after."""
    if striker.is_beast:
        return _attack_forecast(striker, target, ranged=False, next_turn=next_turn)[0]
    strike = _hth_strike_forecast(state, striker, target, next_turn=next_turn)[0]
    swing = _swing_in_close(striker, target, next_turn=next_turn)
    if swing is None or swing.score <= strike.score:
        return strike
    return swing


def _swing_in_close(
    striker: CombatantState,
    target: CombatantState,
    *,
    next_turn: bool = True,
) -> Forecast | None:
    """The swing at range zero, -4 to hit, that ``striker`` makes at
    ``target`` in hand-to-hand with the medium weapon in its hand (ATTACK, j;
    Spencer's rulings of 2026-12-08, tarmar-engine #116), or None for a
    striker with none to swing there (:func:`.weapons.swings_in_close`): bare
    hands, a short weapon, a long one, a bow or crossbow, a beast."""
    if not weapons.swings_in_close(striker):
        return None
    in_close = striker
    if target.combatant_id not in striker.hth_with:
        in_close = replace(striker, hth_with=[*striker.hth_with, target.combatant_id])
    return _attack_forecast(in_close, target, ranged=False, next_turn=next_turn)[0]


@dataclass(frozen=True)
class _Play:
    """What a figure's own menu plays at its foes on a board where they are
    out of hand-to-hand (tarmar-engine #64): the AI's own choice there, read
    off :func:`choose_option`, so the forecast credits a figure with what it
    would do and nothing it would not."""

    #: The option the menu chooses, by its name: "CHARGE ATTACK".
    option: str
    #: The expected damage the option deals a foe the turn it is played: 0
    #: for one aimed elsewhere, or that forecasts none (a MOVE, a DEFEND).
    damage: float
    #: The expected damage a turn the option keeps up, played turn after turn.
    rate: float
    #: Does the option move the figure onto a foe?
    closes: bool
    #: Does the option step the figure back from its foes once they have
    #: moved (:data:`.movement.WALK_SLOW_OPTIONS`)? A foe that closes on it
    #: then strikes only if it moved before the figure chose.
    kites: bool
    #: Is the option a hand-to-hand strike (:data:`HTH_STRIKE_OPTIONS`),
    #: which puts the pair back in close?
    strikes_in_close: bool
    #: The hand-to-hand strike the menu offers at a foe, chosen or not, or
    #: ``None``: an entry condition admits it, so the figure may put the pair
    #: back in close whenever it likes, and this is its blow. Apart, the
    #: strike is a CHARGE ATTACK into hand-to-hand (tarmar-engine #116).
    strike_offered: float | None
    #: The expected damage the option deals the turn a foe that acts before
    #: the figure puts the pair back in hand-to-hand: a swing
    #: (:data:`SWING_OPTIONS`) at that foe is then made at range zero, −4 to
    #: hit, or with a short weapon at the HTH +4, and a shot
    #: (:data:`SHOT_OPTIONS`) or a long weapon's swing is refused and deals
    #: nothing (Spencer's rulings of 2026-12-08, tarmar-engine #116, and of
    #: 2026-12-15, tarmar-studio #369); any other option deals :attr:`damage`.
    damage_in_close: float
    #: What is refused with the pair put back in close, as a rationale says
    #: it: "a shot", or "a swing of the Pike" with a long weapon. Empty where
    #: the option is made there, and for one that deals nothing apart either.
    refused_in_close: str = field(default="", kw_only=True)
    #: The blows :attr:`damage` and :attr:`rate` are made of: the chosen
    #: option's forecast or, for a rearming option, the forecast of the
    #: weapon it takes up; and the forecast of :attr:`strike_offered`. What a
    #: rationale reads to say a figure comes from natural 20s alone
    #: (tarmar-engine #119).
    blows: tuple[Forecast, ...] = field(default=(), kw_only=True)
    strike_blows: tuple[Forecast, ...] = field(default=(), kw_only=True)
    #: The forecast of STEP INSIDE (y), where that is the option: it deals a
    #: foe nothing itself and puts the pair back in close once it gets past
    #: the free attack (tarmar-studio #369). ``None`` for any other.
    step_inside: _StepInsideForecast | None = field(default=None, kw_only=True)

    @property
    def damage_note(self) -> str:
        """What the rationale adds after :attr:`damage` (:func:`_figure_note`)."""
        return _figure_note(self.damage, self.blows)

    @property
    def deals_otherwise_in_close(self) -> bool:
        """Does the option deal another amount with the pair put back in
        close?"""
        return self.damage_in_close != self.damage

    @property
    def swings_at_range_zero(self) -> bool:
        """Is the option a swing made at range zero with the pair put back
        in close?"""
        return self.damage_in_close < self.damage and not self.refused_in_close

    @property
    def strikes_short_in_close(self) -> bool:
        """Is the option a short weapon's swing, made at the HTH +4 with the
        pair put back in close?"""
        return self.damage_in_close > self.damage

    @property
    def rate_note(self) -> str:
        """What the rationale adds after :attr:`rate`."""
        return _figure_note(self.rate, self.blows)


def _kept_up_text(play: _Play) -> str:
    """A play made turn after turn, as a rationale prints it: "ATTACK (1.605
    a turn)", or for one whose first turn differs "ONE LAST SHOT (0.403, then
    0.000 a turn)". A figure made of natural 20s alone says so: "ATTACK
    (0.085 a turn, only on a natural 20)"."""
    if play.rate == play.damage:
        return f"{play.option} ({score_text(play.rate)} a turn{play.rate_note})"
    return (
        f"{play.option} ({score_text(play.damage)}{play.damage_note}, then "
        f"{score_text(play.rate)} a turn{play.rate_note})"
    )


def _missile_damage(
    weapon: WeaponState, dexterity: int, one_shot: float
) -> tuple[float, float]:
    """What a missile weapon's shots deal, from the forecast of one: the
    damage of a turn's loosing (:func:`.weapons.shots_per_turn` shots), and
    the damage a turn it keeps up, loosing every
    :func:`.weapons.reload_cycle` turns; a thrown missile leaves the hand
    with its one throw and keeps up none."""
    volley = round_score(one_shot * weapons.shots_per_turn(weapon, dexterity))
    if weapon.is_thrown:
        return volley, 0.0
    return volley, round_score(volley / weapons.reload_cycle(weapon, dexterity))


def _menu_play(
    board: BattleState,
    figure: CombatantState,
    foes: list[CombatantState],
    magic: MagicRules | None,
) -> _Play:
    """The play ``figure``'s own menu makes at ``foes`` on ``board``.

    The damage is the score the menu gives its choice when that choice is
    aimed at one of the foes and forecasts damage, or a cast's forecast at
    that foe alone. MISSILE (f) looses as often as the
    hands allow (:func:`.weapons.shots_per_turn` shots, every
    :func:`.weapons.reload_cycle` turns), and a thrown missile leaves the hand
    with its one throw; ONE LAST SHOT (l) is taken once an engagement, so
    neither keeps up a rate.
    """
    decision = choose_option(board, figure, magic)
    chosen = decision.chosen
    option = actions.base_option(chosen.letter)
    foe_ids = {foe.combatant_id for foe in foes}
    aimed = chosen.target_id in foe_ids
    blows: tuple[Forecast, ...] = ()
    if aimed and chosen.forecast is not None:
        blows = (chosen.forecast,)
    damage = chosen.score if blows else 0.0
    if blows and option in actions.CAST_OPTIONS:
        # A burst's score counts others than the foe; its forecast does not.
        damage = blows[0].score
    rate = damage
    if option == "l":
        rate = 0.0
    elif option == "f":
        damage, rate = _missile_damage(figure.weapon, figure.adjusted_dexterity, damage)
    elif option in actions.REARM_OPTIONS and foes:
        rate, blows = _rearmed_rate(board, figure, option, foes[0])
    # A strike the AI declines for its weapon's sake is none it would make.
    strike = next(
        (
            candidate
            for candidate in decision.candidates
            if actions.base_option(candidate.letter) in HTH_STRIKE_OPTIONS
            and candidate.target_id in foe_ids
            and not _ai_keeps_its_weapon(figure, in_hth=False)
        ),
        None,
    )
    refused_in_close = ""
    if option in SHOT_OPTIONS:
        refused_in_close = "a shot"
    elif option in SWING_OPTIONS and weapons.too_long_in_close(figure):
        refused_in_close = f"a swing of the {figure.weapon.name}"
    damage_in_close = damage
    if refused_in_close:
        damage_in_close = 0.0
    elif option in SWING_OPTIONS and blows:
        damage_in_close = _made_in_close(blows[0], figure).score
    step_inside = None
    if option == actions.STEP_INSIDE_OPTION:
        step_inside = next(
            (
                _forecast_step_inside(
                    board, figure, foe, _attack_facts(board, figure).adjacent_enemies
                )
                for foe in foes
                if foe.combatant_id == chosen.target_id
            ),
            None,
        )
    return _Play(
        option=chosen.name,
        damage=damage,
        rate=rate,
        closes=aimed and option in movement.MOVEMENT_GAITS,
        kites=option in movement.WALK_SLOW_OPTIONS,
        strikes_in_close=aimed and option in HTH_STRIKE_OPTIONS,
        strike_offered=None if strike is None else strike.score,
        damage_in_close=damage_in_close,
        # One that deals nothing apart either is not worth a word.
        refused_in_close=refused_in_close if damage > 0 else "",
        blows=blows,
        strike_blows=()
        if strike is None or strike.forecast is None
        else (strike.forecast,),
        step_inside=step_inside,
    )


def _made_in_close(forecast: Forecast, figure: CombatantState) -> Forecast:
    """``forecast``, ``figure``'s melee attack made out of hand-to-hand, made
    in it instead: the same Target Number and damage, and the d20 bonus
    :data:`.hexes.RANGE_ZERO_TO_HIT` less with a medium weapon, or
    :data:`.hexes.HTH_TO_HIT_BONUS` more with a short one (Spencer's rulings
    of 2026-12-08, tarmar-engine #116; :func:`.combat_math.
    swings_at_range_zero`, :func:`.combat_math.strikes_short_in_close`).

    Raises:
        ValueError: for a forecast that is no d20 attack's, and for a long
            weapon's, which makes no attack in close (tarmar-studio #369).
    """
    if weapons.too_long_in_close(figure):
        raise ValueError(f"the {figure.weapon.name} makes no attack in close")
    if forecast.target_number is None or forecast.bonus is None:
        raise ValueError("only a d20 attack's forecast is made in close")
    shift = 0
    if combat_math.swings_at_range_zero(figure, close=True):
        shift = hexes.RANGE_ZERO_TO_HIT
    elif combat_math.strikes_short_in_close(figure, close=True):
        shift = hexes.HTH_TO_HIT_BONUS
    return _d20_forecast_at(
        forecast.target_number,
        forecast.bonus + shift,
        forecast.damage_expression,
        forecast.armour_stops,
    )


def _rearmed_rate(
    board: BattleState, figure: CombatantState, option: str, foe: CombatantState
) -> tuple[float, tuple[Forecast, ...]]:
    """The damage a turn ``figure`` keeps up at ``foe`` once a rearming
    ``option`` has put its weapon in hand: the blow of the weapon the option
    takes up (:func:`best_weapon` of what it may take), a missile weapon's
    at the rate it keeps it up (:func:`_missile_damage`). The turn it rearms
    it deals nothing, and the forecast once took that for every turn after,
    so a bow changed for a sword was never credited the sword. With it, the
    blow's forecast, none where no weapon is taken up (tarmar-engine #119)."""
    taken_up = _rearm_choices(board, figure).get(option)
    if taken_up is None:
        return 0.0, ()
    rate, forecast = _kept_up_at(_holding(figure, taken_up), foe)
    return rate, (forecast,)


def _kept_up_at(holder: CombatantState, foe: CombatantState) -> tuple[float, Forecast]:
    """The damage a turn the weapon in ``holder``'s hand keeps up at ``foe``
    from next turn on, and the forecast of one blow of it: a missile weapon's
    at the rate it looses (:func:`_missile_damage`), any other's every turn."""
    ranged = holder.weapon.is_missile
    forecast = _attack_forecast(holder, foe, ranged=ranged, next_turn=True)[0]
    if not ranged:
        return forecast.score, forecast
    _volley, rate = _missile_damage(
        holder.weapon, holder.adjusted_dexterity, forecast.score
    )
    return rate, forecast


def _holding(actor: CombatantState, weapon: WeaponState) -> CombatantState:
    """A copy of ``actor`` with ``weapon`` in hand, at the skill it has with
    it (``CombatantState.weapon_skills``), as the engine sets it when the
    weapon is taken up: what a forecast of a weapon not yet in hand strikes
    with. ``actor`` is not touched."""
    return replace(
        actor,
        weapon=weapon,
        weapon_skill_level=actor.weapon_skills.get(weapon.item_id, 0),
    )


def _incoming_damage(state: BattleState, actor: CombatantState) -> float:
    """The damage a turn the enemies' own menus would deal ``actor`` where
    everyone stands: of each the blow (:func:`_melee_blow_at`) or the shots
    (:func:`_shots_at`) that forecast more, as DEFEND, DISENGAGE and DODGE
    count them.

    ``actor`` may be a copy of the figure on the board, with another weapon in
    hand. Only the copy holds it: the enemies choose on ``state``, where the
    figure still holds what it did, so for one with bare hands the damage can
    come out higher than it would with the weapon in its hand there. That is
    meant. :func:`_rearm_candidate` compares this with the same figure's as it
    stands, and with the board left alone the difference is what the shield
    does, not what the enemies would do about the weapon."""
    damage = 0.0
    for enemy in state.enemies_of(actor):
        blow = _melee_blow_at(state, enemy, actor)
        shots = _shots_at(state, enemy, actor)
        damage += max(
            0.0 if blow is None else blow.score, 0.0 if shots is None else shots[0]
        )
    return round_score(damage)


def _shield_note(actor: CombatantState, weapon: WeaponState) -> str:
    """What a rationale adds where taking up ``weapon`` puts the figure's
    shield out of use or back in (tarmar-engine #128); else nothing."""
    change = combat_math.shield_change_text(actor, actor.weapon, weapon)
    return f", and the {change}" if change else ""


def _rearm_candidate(
    state: BattleState,
    actor: CombatantState,
    enemy: CombatantState | None,
    letter: str,
    weapon: WeaponState,
    *,
    needs_weapon: bool,
) -> Candidate:
    """READY WEAPON, CHANGE WEAPON or PICK UP WEAPON, taking up ``weapon``.

    A figure that needs one scores it :data:`REARM_SCORE`, any other nothing:
    the AI does not trade one hand weapon for another by their blows. Where
    the change puts its shield out of use or back in (tarmar-engine #128,
    house reading ``ai_counts_the_shield_a_weapon_costs``) the score takes in
    the damage a turn that lets through or keeps off (:func:`_incoming_damage`),
    down to :data:`REARM_LEAST_SCORE` for a figure that needs a weapon. One
    that has a weapon gets its shield back for what that keeps off less what
    its blows lose, each read from where it stands, and never below nothing.

    Args:
        state: The board as it stands.
        actor: The figure whose menu this is.
        enemy: The nearest enemy, whom its blows are read at.
        letter: The option.
        weapon: What the option takes up (:func:`best_weapon`).
        needs_weapon: Is the hand empty, or holding a bow once engaged?
    """
    score = REARM_SCORE if needs_weapon else PLAYER_ONLY_SCORE
    working = (
        f"rearm with the {weapon.name}"
        if needs_weapon
        else f"the {weapon.name} is on offer but the hand is not empty"
    )
    shield_note = _shield_note(actor, weapon)
    if shield_note:
        holder = _holding(actor, weapon)
        now, then = _incoming_damage(state, actor), _incoming_damage(state, holder)
        working += (
            f"{shield_note}: {score_text(score)} + {score_text(now)} expected "
            f"incoming damage a turn now - {score_text(then)} with it"
        )
        least, lost = REARM_LEAST_SCORE, 0.0
        if not needs_weapon:
            least, lost = PLAYER_ONLY_SCORE, _blow_given_up(actor, holder, enemy)
            working += f" - {score_text(lost)} their own blows lose"
        score = round_score(score + now - then - lost)
        if score < least:
            working += f", but at least {score_text(least)}"
            score = least
    return Candidate(
        letter,
        actions.option_name(letter),
        score,
        f"{working} = {score_text(score)}",
    )


def _blow_given_up(
    actor: CombatantState, holder: CombatantState, foe: CombatantState | None
) -> float:
    """How much less ``holder``, the figure with another weapon in hand, would
    deal ``foe`` a turn than ``actor`` does now, each from where it stands: a
    hand weapon reaches only an enemy beside it. Nothing where it would deal
    more."""
    if foe is None:
        return 0.0
    beside = combat_math.figures_adjacent(actor, foe)
    now, then = (
        _kept_up_at(figure, foe)[0] if beside or figure.weapon.is_missile else 0.0
        for figure in (actor, holder)
    )
    return round_score(max(0.0, now - then))


def _roll_dexterities(actor: CombatantState) -> tuple[int, int]:
    """The DEX a roll made each turn as the figure's action is made under:
    this turn's, less its injury band and an owed off-balance, and later
    turns', less the band alone (the off-balance is spent by this turn's
    action), as the engine's ``_action_roll_penalty`` takes them."""
    injury, off_balance = action_roll_penalties(actor)
    dexterity = actor.adjusted_dexterity
    return dexterity - injury - off_balance, dexterity - injury


def _has_a_better_weapon_to_free(
    state: BattleState,
    actor: CombatantState,
    partner: CombatantState,
    strike_in_close: float,
    *,
    shots_kept_up: float,
) -> bool:
    """Has the figure a weapon worth getting out of hand-to-hand for: one
    whose blows at ``partner`` forecast, a turn, at least
    :data:`BREAK_AWAY_BETTER_WEAPON_FACTOR` times ``strike_in_close``, and
    something at all? A hand weapon swings every turn. A missile weapon in
    hand is taken at ``shots_kept_up``, the rate the break-away forecast's
    own plays keep up with it (:attr:`_BreakAwayForecast.shots_kept_up`): a
    crossbow loaded every third turn counts a third of its shot, and an
    archer its menu would leave engaged, or that its partner takes back into
    hand-to-hand, gets only the shots that menu looses, not a shot every
    turn. One not in hand is taken at the rate it would keep up
    (:func:`_missile_damage`), which no menu play prices.

    The weapon in hand counts unless it is the dagger the figure strikes
    with in close. One carried, or lying in reach (:func:`weapons_in_reach`),
    counts only for a hand that is empty or holds a missile weapon: those
    are the hands the menu rearms once free, and a figure with a dagger in
    hand keeps it, so a sword slung behind it is no reason to roll. A weapon
    not in hand is forecast at the skill the figure has with it
    (``CombatantState.weapon_skills``), as the engine sets it when the
    weapon is taken up.
    """
    in_hand = actor.weapon
    rearms = in_hand.item_id == "" or in_hand.is_missile
    within_grasp = (
        (*actor.spare_weapons, *weapons_in_reach(state, actor)) if rearms else ()
    )
    # Each blow is the one it would strike once free, not the swing at range
    # zero the weapon makes while the pair are still in close (#116).
    free = replace(actor, hth_with=[])
    for weapon in (in_hand, *within_grasp):
        if weapons.fits_in_close(weapon):
            continue
        if weapon is in_hand and weapon.is_missile:
            blow = shots_kept_up
        else:
            holder = free if weapon is in_hand else _holding(free, weapon)
            blow, _one = _kept_up_at(holder, partner)
        if blow > 0 and blow >= BREAK_AWAY_BETTER_WEAPON_FACTOR * strike_in_close:
            return True
    return False


def _either_chance(first: float, second: float) -> float:
    """The chance that one or both of two independent rolls succeed."""
    return round_score(1 - (1 - first) * (1 - second))


def _moves_before_chance(first: CombatantState, second: CombatantState) -> float:
    """The chance ``first`` comes before ``second`` in a turn's movement
    order, as the engine draws it up (turn-sequence.md): each rolls 1d6 and
    adds its DEX step less its injury band, the higher total first, a tie to
    the higher DEX and then to the lower id."""
    faces = range(1, INITIATIVE_DIE_SIDES + 1)
    modifiers = [
        figure.dex_bonus - action_roll_penalties(figure)[0]
        for figure in (first, second)
    ]
    tie_to_first = (first.adjusted_dexterity, -first.combatant_id) > (
        second.adjusted_dexterity,
        -second.combatant_id,
    )
    ahead = 0
    for face in faces:
        for other_face in faces:
            total, other_total = face + modifiers[0], other_face + modifiers[1]
            ahead += total > other_total or (total == other_total and tie_to_first)
    return round_score(ahead / INITIATIVE_DIE_SIDES**2)


def _board_once_parted(
    state: BattleState, actor: CombatantState, partners: list[CombatantState]
) -> BattleState:
    """A copy of the board as a turn begins after ``actor`` has broken away.

    The actor is out of hand-to-hand with each of ``partners``, the pair
    parted on both records; any other partner either side has is kept, as
    the engine's break-away keeps it. The actor is on its feet, and this
    turn's choices and the off-balance this turn's actions spend are
    cleared. Each has its One Last Shot again, as a figure does
    that starts a turn disengaged, and a crossbow in hand is loaded: it is
    reloaded turn by turn while the actor rolls, and the forecast prices its
    shots at its reload cycle. Every figure stands where it does now; the
    caller places the actor. ``state`` is not touched.
    """
    board = copy.deepcopy(state)
    for combatant in board.combatants:
        combatant.reset_for_turn()
    freed = board.by_id(actor.combatant_id)
    left = [board.by_id(other.combatant_id) for other in partners]
    for partner in left:
        if partner.combatant_id in freed.hth_with:
            freed.hth_with.remove(partner.combatant_id)
        if freed.combatant_id in partner.hth_with:
            partner.hth_with.remove(freed.combatant_id)
    for figure in (freed, *left):
        figure.off_balance = False
        figure.last_shot_spent = False
        figure.weapon = replace(figure.weapon, reload_turns_left=0)
    freed.prone = False
    return board


@dataclass(frozen=True)
class _Stretch:
    """A run of turns of a forecast fight at steady expected damage."""

    #: How many turns it lasts; infinite for the last.
    turns: float
    #: The damage the figure deals its partner, a turn.
    dealt: float
    #: The damage the figure takes from its partners, a turn.
    taken: float


def _turns_to_reach(
    stretches: tuple[_Stretch, ...], amount: float, taken: bool
) -> float:
    """The turns into ``stretches`` at which the damage dealt (or, with
    ``taken``, taken) first reaches ``amount``: infinite if it never does."""
    elapsed = 0.0
    for stretch in stretches:
        per_turn = stretch.taken if taken else stretch.dealt
        if per_turn > 0 and per_turn * stretch.turns >= amount:
            return round_score(elapsed + amount / per_turn)
        if math.isinf(stretch.turns):
            return math.inf
        amount -= per_turn * stretch.turns
        elapsed += stretch.turns
    return math.inf


def _dealt_within(stretches: tuple[_Stretch, ...], turns: float) -> float:
    """The damage the figure deals in the first ``turns`` of ``stretches``."""
    dealt = 0.0
    for stretch in stretches:
        spent = min(turns, stretch.turns)
        if stretch.dealt > 0:
            dealt += stretch.dealt * spent
        turns -= spent
        if turns <= 0:
            break
    return round_score(dealt)


@dataclass(frozen=True)
class _FightForecast:
    """A fight in close forecast in expectations against striking there, turn
    for turn (tarmar-engine #64, #86): the arithmetic a course that spends
    turns before it pays is read by. A subclass gives the course's
    :attr:`stretches`; this reads off them when each side falls, the damage
    the figure deals and the rate and share its score is made of, against
    the same figure striking in close (t) every turn instead. Every figure
    is held as the rationale prints it."""

    #: The figure taking the course, and the partner it fights (its first).
    figure: str
    partner: str
    #: The damage that fells each (:func:`_damage_to_fell`).
    figure_fatigue: int
    partner_fatigue: int
    #: The forecast of the figure's blow in close at its partner, one turn's:
    #: its strike (t), or with a weapon in hand that is no dagger the better
    #: of that and the weapon's swing at range zero (:func:`_blow_in_close`).
    strike: Forecast | None
    #: The forecast of each partner's blow in close at the figure, one turn's
    #: blow (:func:`_blow_in_close`).
    partner_blows: tuple[Forecast, ...]

    @property
    def strike_in_close(self) -> float:
        """The figure's strike in close at its partner, a turn."""
        return 0.0 if self.strike is None else self.strike.score

    @property
    def partner_blows_in_close(self) -> tuple[float, ...]:
        """Each partner's blow in close at the figure, a turn."""
        return tuple(blow.score for blow in self.partner_blows)

    @property
    def stretches(self) -> tuple[_Stretch, ...]:
        """The fight from this turn on the course forecast."""
        raise NotImplementedError(
            f"{type(self).__name__} names no stretches of its fight"
        )

    @property
    def dealt_blows(self) -> tuple[Forecast, ...]:
        """The blows the damage the figure deals on the course forecast is
        made of (tarmar-engine #119)."""
        raise NotImplementedError(f"{type(self).__name__} names no blows it deals")

    @property
    def strike_note(self) -> str:
        """What the rationale adds after :attr:`strike_in_close`
        (:func:`_figure_note`)."""
        blows = () if self.strike is None else (self.strike,)
        return _figure_note(self.strike_in_close, blows)

    @property
    def taken_in_close_note(self) -> str:
        """What the rationale adds after :attr:`blows_taken_in_close`."""
        return _figure_note(self.blows_taken_in_close, self.partner_blows)

    @property
    def rate_note(self) -> str:
        """What the rationale adds after :attr:`rate`."""
        return _figure_note(self.rate, self.dealt_blows)

    @property
    def blows_taken_in_close(self) -> float:
        """Every partner's blow in close at the figure, a turn."""
        return round_score(math.fsum(self.partner_blows_in_close))

    @property
    def turns_to_fell_partner(self) -> float:
        """Turns from now until the partner falls, on the course forecast."""
        return _turns_to_reach(self.stretches, self.partner_fatigue, taken=False)

    @property
    def turns_until_felled(self) -> float:
        """Turns from now until the figure falls, on the course forecast."""
        return _turns_to_reach(self.stretches, self.figure_fatigue, taken=True)

    @property
    def fells_partner_first(self) -> bool:
        """Does the partner fall no later than the figure, on the course
        forecast?"""
        return (
            not math.isinf(self.turns_to_fell_partner)
            and self.turns_to_fell_partner <= self.turns_until_felled
        )

    @property
    def fight_turns(self) -> float:
        """Turns the fight lasts on the course forecast: until either falls, or, in a
        fight the forecast has neither fall in, until the figure's plays stop
        dealing damage (the turn of its last play that deals any)."""
        ends = min(self.turns_to_fell_partner, self.turns_until_felled)
        if not math.isinf(ends):
            return ends
        elapsed = last_dealing = 0.0
        for stretch in self.stretches[:-1]:
            elapsed += stretch.turns
            if stretch.dealt > 0:
                last_dealing = elapsed
        return round_score(last_dealing)

    @property
    def damage_dealt(self) -> float:
        """The damage the figure deals before the fight ends, on the course
        forecast."""
        if self.fells_partner_first:
            return float(self.partner_fatigue)
        return _dealt_within(self.stretches, self.fight_turns)

    @property
    def rate(self) -> float:
        """The damage dealt on the course forecast over the turns that fight
        lasts."""
        if self.damage_dealt == 0:
            return 0.0
        return round_score(self.damage_dealt / self.fight_turns)

    @property
    def turns_to_fell_partner_in_close(self) -> float:
        """Turns until the partner falls to the figure's strikes in close."""
        if self.strike_in_close == 0:
            return math.inf
        return round_score(self.partner_fatigue / self.strike_in_close)

    @property
    def turns_until_felled_in_close(self) -> float:
        """Turns until the figure falls to its partners' blows in close."""
        if self.blows_taken_in_close == 0:
            return math.inf
        return round_score(self.figure_fatigue / self.blows_taken_in_close)

    @property
    def fight_turns_in_close(self) -> float:
        """Turns the fight in close lasts: until either falls."""
        return min(
            self.turns_to_fell_partner_in_close, self.turns_until_felled_in_close
        )

    @property
    def damage_dealt_in_close(self) -> float:
        """The damage the figure deals before the fight in close ends."""
        if self.strike_in_close == 0:
            return 0.0
        if self.turns_to_fell_partner_in_close <= self.turns_until_felled_in_close:
            return float(self.partner_fatigue)
        return product_of(self.strike_in_close, self.turns_until_felled_in_close)

    @property
    def share(self) -> float:
        """The damage dealt on the course forecast over the damage dealt
        striking in close: under 1 for a course that deals less before its
        fight ends, and over 1 for one that deals more (:attr:`gets_further`).
        1 where striking in close deals nothing to set it against."""
        if self.damage_dealt_in_close == 0:
            return 1.0
        return round_score(self.damage_dealt / self.damage_dealt_in_close)

    def _in_close_text(self) -> str:
        """What striking in close deals, and in how many turns: "40 in
        126.582 turns"."""
        if math.isinf(self.fight_turns_in_close):
            return "nothing, however long it lasts"
        return (
            f"{_amount_text(self.damage_dealt_in_close)} in "
            f"{score_text(self.fight_turns_in_close)} turns"
        )

    @property
    def gets_further(self) -> bool:
        """Does the course deal more of the partner's Fatigue than striking
        in close would? Only a figure that would fall first in close can."""
        return self.share > 1

    @property
    def rated_score(self) -> float:
        """What the course is worth a turn, as the strike's score is, unless
        a subclass holds it to something else; 0 for a course that deals
        nothing.

        The fight's :attr:`rate` times its :attr:`share`: of two courses
        that fell the partner the sooner scores more, and one that deals
        less than striking in close would is scaled down by as much.

        A course that gets further (:attr:`gets_further`) is worth no less a
        turn than the strike it is set against, before the share scales it
        up: a figure that would be cut down in close, and outlasts or wins
        the fight on the course, is better off on it however long that
        takes. The rate alone had an archer a knife fighter was cutting down
        stay in close, where it won 97 fights in 200 against 143 getting
        free to shoot (tarmar-engine #89)."""
        if self.damage_dealt == 0:
            return 0.0
        return product_of(self.scored_rate, self.share)

    @property
    def scored_rate(self) -> float:
        """The rate the share scales (:attr:`rated_score`): the fight's own,
        or the strike's if that is more and the course gets further."""
        if self.gets_further:
            return max(self.rate, self.strike_in_close)
        return self.rate

    def _rate_text(self, course: str, striking: str) -> str:
        """The forecast's damage over its turns against ``striking``'s
        ("Striking in close"), ending in the rate times the share
        (:attr:`rated_score`):
        ": 40 damage over 31.211 turns = 1.282 a turn. Striking in close
        deals 40 in 126.582 turns, no more, so the rate stands: 1.282".
        ``course`` names the course in the share's words ("breaking
        away")."""
        text = (
            f": {_amount_text(self.damage_dealt)} damage over "
            f"{score_text(self.fight_turns)} turns = {score_text(self.rate)} a "
            f"turn{self.rate_note}. {striking} deals {self._in_close_text()}"
        )
        if self.gets_further:
            counted = (
                f"their strike's {score_text(self.strike_in_close)} a turn"
                f"{_mid_sentence(self.strike_note)}"
                if self.scored_rate > self.rate
                else "the rate"
            )
            return (
                f"{text}, less, so {counted} counts for as much more as "
                f"{course} deals: {score_text(self.scored_rate)} x "
                f"{score_text(self.share)} = {score_text(self.rated_score)}"
            )
        if self.share == 1:
            return (
                f"{text}, no more, so the rate stands: {score_text(self.rated_score)}"
            )
        return (
            f"{text}, more, so the rate counts for the share of that {course} "
            f"still deals: {score_text(self.rate)} x "
            f"{score_text(self.share)} = {score_text(self.rated_score)}"
        )


def _roll_text(
    roll: str,
    chance_name: str,
    done: str,
    dexterities: tuple[int, int],
    chances: tuple[float, float],
) -> str:
    """A roll made each turn until it succeeds, and the turns it takes, as a
    rationale prints it: "4d6 ≤ DEX 10 — P(escape) 0.159, free in an expected
    1 + (1 - 0.159) / 0.159 = 6.289 turns".

    Args:
        roll: The dice, "4d6".
        chance_name: What the chance is of, "escape".
        done: What the figure is once the roll succeeds, "free".
        dexterities: The DEX this turn's roll is made under, and later
            turns' (:func:`_roll_dexterities`).
        chances: The chance of each.
    """
    dexterity, later_dexterity = dexterities
    chance, later_chance = chances
    turns = _expected_turns_to_succeed(chance, later_chance)
    text = f"{roll} ≤ DEX {dexterity} — P({chance_name}) {score_text(chance)}"
    if later_chance != chance:
        text += (
            f", {score_text(later_chance)} on later turns at DEX "
            f"{later_dexterity}, the off-balance spent"
        )
    if math.isinf(turns):
        return f"{text}, so never {done}"
    if chance == 1:
        return f"{text}, {done} in {score_text(turns)} turn"
    return (
        f"{text}, {done} in an expected 1 + (1 - {score_text(chance)}) / "
        f"{score_text(later_chance)} = {score_text(turns)} turns"
    )


@dataclass(frozen=True)
class _BreakAwayForecast(_FightForecast):
    """The fight a break away from hand-to-hand opens, forecast in
    expectations, and the score and rationale read off it (tarmar-engine
    #64). Built by :func:`_forecast_break_away`; every figure is held as the
    rationale prints it."""

    #: Each partner by name.
    partners: tuple[str, ...]
    #: The DEX this turn's roll is made under, and later turns' (an owed
    #: off-balance comes off this turn's alone), with P(4d6 ≤ DEX) of each.
    escape_dexterity: int
    later_escape_dexterity: int
    escape_chance: float
    later_escape_chance: float
    #: The chance each turn, this turn's and later turns', that the partner
    #: breaks away itself: P(4d6 ≤ DEX) of a lone partner whose own menu
    #: would rather roll than strike (:func:`_rolls_to_break_away`), 0 of
    #: one that strikes. A partner that rolls strikes no blow while it does.
    partner_escape_chance: float
    later_partner_escape_chance: float
    #: What the figure's own menu plays the turn after it gets free, and on
    #: the turns after that.
    first_play: _Play
    later_play: _Play
    #: What each partner's menu plays on those turns.
    partner_first_plays: tuple[_Play, ...]
    partner_later_plays: tuple[_Play, ...]
    #: Does hand-to-hand resume, a partner taking the figure back into it?
    #: If so: the turns the figure expects to be free first, the damage it
    #: expects to deal in them, and the damage each partner expects to deal
    #: it in them (:func:`_free_before_resuming`).
    resumes: bool
    play_before_resuming: float
    free_turns_before_resuming: float
    partner_resuming_blows: tuple[float, ...]
    #: The chance, a turn, that the figure's first partner moves before it
    #: (:func:`_moves_before_chance`), which sets how long it stays free.
    partner_moves_first_chance: float
    #: Has the figure a weapon worth getting out of hand-to-hand for
    #: (:func:`_has_a_better_weapon_to_free`)?
    better_weapon_to_free: bool
    #: Is the figure's blow in close the swing of the weapon in its hand at
    #: range zero (:func:`_swing_in_close`), rather than a strike?
    swings_in_close: bool
    #: Does the first partner act before the figure with a strike that puts
    #: the pair back in close, so a swing the figure makes that turn is made
    #: at range zero (Spencer's rulings of 2026-12-08, tarmar-engine #116)?
    partner_strikes_first: bool
    #: The STEP INSIDE by which the first partner gets back into
    #: hand-to-hand (:func:`_steps_back_inside`), or ``None``.
    partner_entry: _StepInsideForecast | None

    @property
    def charges_back_in(self) -> bool:
        """Is it the figure's own first play once free, a strike in close,
        that takes the pair back into hand-to-hand, and no partner's
        (tarmar-engine #116)?"""
        return self.first_play.strikes_in_close and not any(
            play.strikes_in_close for play in self.partner_first_plays
        )

    @property
    def partner_rolls(self) -> bool:
        """Does the partner roll to break away too, striking no blow?"""
        return self.later_partner_escape_chance > 0

    @property
    def turns_to_get_free(self) -> float:
        """Expected turns until the pair part, from this turn: the figure
        rolling, and the partner too if it would rather be out."""
        return _expected_turns_to_succeed(
            _either_chance(self.escape_chance, self.partner_escape_chance),
            _either_chance(self.later_escape_chance, self.later_partner_escape_chance),
        )

    @property
    def blows_taken_rolling(self) -> float:
        """The damage the figure takes a turn while it rolls to get free
        this first time: its partners' blows in close, or nothing from a
        partner that is rolling too."""
        return 0.0 if self.partner_rolls else self.blows_taken_in_close

    @property
    def turns_to_get_free_again(self) -> float:
        """Expected turns rolling until free once hand-to-hand has resumed."""
        return _expected_turns_to_succeed(
            self.later_escape_chance, self.later_escape_chance
        )

    @property
    def cycle_turns(self) -> float:
        """With hand-to-hand resuming: the turns from one escape to the next,
        the free turns and the turns rolling to get free again."""
        return round_score(
            self.free_turns_before_resuming + self.turns_to_get_free_again
        )

    @property
    def steady_dealt(self) -> float:
        """The damage the figure deals a turn once the fight has settled: its
        later play's rate, or with hand-to-hand resuming its one play at the
        partner spread over the cycle."""
        if self.resumes:
            return round_score(self.play_before_resuming / self.cycle_turns)
        return self.later_play.rate

    @property
    def shots_kept_up(self) -> float:
        """The most damage a turn the figure's own free plays keep up: with
        hand-to-hand resuming, its one play for each stretch of rolling
        (:attr:`steady_dealt`); otherwise the larger of its first and later
        plays' rates, so a shot taken once (a last shot, a throw) keeps up
        nothing and a crossbow its shot over its reload cycle. What
        :func:`_has_a_better_weapon_to_free` credits the missile weapon in
        hand with."""
        if self.resumes:
            return self.steady_dealt
        return max(self.first_play.rate, self.later_play.rate)

    @property
    def dealt_blows(self) -> tuple[Forecast, ...]:
        """The blows of the figure's free plays, the first and the later, and
        its free attacks at a partner stepping back inside."""
        entry = self.partner_entry
        free = (
            () if entry is None or entry.free_strike is None else (entry.free_strike,)
        )
        return (*self.first_play.blows, *self.later_play.blows, *free)

    @property
    def steady_dealt_note(self) -> str:
        """What the rationale adds after :attr:`steady_dealt`: made of the
        figure's free plays with hand-to-hand resuming, else of its later
        play."""
        blows = self.dealt_blows if self.resumes else self.later_play.blows
        return _figure_note(self.steady_dealt, blows)

    @property
    def steady_taken_note(self) -> str:
        """What the rationale adds after :attr:`steady_taken`: made of the
        partners' later plays, or with hand-to-hand resuming of their blows
        in close, the strike that takes the figure back into it (or the play
        beside it) and their plays apart (:func:`_free_before_resuming`)."""
        if not self.resumes:
            blows = tuple(
                blow for play in self.partner_later_plays for blow in play.blows
            )
            return _figure_note(self.steady_taken, blows)
        resuming = tuple(
            blow
            for beside, apart in zip(
                self.partner_later_plays, self.partner_first_plays, strict=True
            )
            for blow in (
                *(
                    beside.blows
                    if beside.strike_offered is None
                    else beside.strike_blows
                ),
                *apart.blows,
            )
        )
        return _figure_note(self.steady_taken, (*self.partner_blows, *resuming))

    def _steady_pair_note(self, *, in_brackets: bool) -> str:
        """What the rationale adds after a clause printing
        :attr:`steady_dealt` and :attr:`steady_taken` (:func:`_pair_note`)."""
        return _pair_note(
            self.steady_dealt,
            self.steady_dealt_note,
            self.steady_taken,
            self.steady_taken_note,
            in_brackets=in_brackets,
        )

    def _in_close_pair_note(self) -> str:
        """What the rationale adds inside the brackets that print
        :attr:`strike_in_close` and :attr:`blows_taken_in_close`."""
        return _pair_note(
            self.strike_in_close,
            self.strike_note,
            self.blows_taken_in_close,
            self.taken_in_close_note,
            in_brackets=True,
        )

    @property
    def steady_taken(self) -> float:
        """The damage the figure takes a turn once the fight has settled: the
        partners' later plays' rates, or with hand-to-hand resuming their
        blows over the cycle."""
        if self.resumes:
            rolling = self.blows_taken_in_close * self.turns_to_get_free_again
            return round_score(
                (rolling + math.fsum(self.partner_resuming_blows)) / self.cycle_turns
            )
        return round_score(math.fsum(play.rate for play in self.partner_later_plays))

    @property
    def stretches(self) -> tuple[_Stretch, ...]:
        """The fight from this turn: rolling to get free and struck in close;
        the first free turn; the first turn of the plays that follow (a play
        made once, a last shot or a throw, deals its damage here); then the
        fight as it settles. With hand-to-hand resuming: rolling; the free
        turns; then the cycle of the two."""
        rolling = self.turns_to_get_free
        if math.isinf(rolling):
            return (_Stretch(math.inf, 0.0, self.blows_taken_in_close),)
        steady = _Stretch(math.inf, self.steady_dealt, self.steady_taken)
        if self.resumes:
            free_turns = self.free_turns_before_resuming
            return (
                _Stretch(rolling, 0.0, self.blows_taken_rolling),
                _Stretch(
                    free_turns,
                    round_score(self.play_before_resuming / free_turns),
                    round_score(math.fsum(self.partner_resuming_blows) / free_turns),
                ),
                steady,
            )
        first_taken = math.fsum(play.damage for play in self.partner_first_plays)
        later_taken = math.fsum(play.damage for play in self.partner_later_plays)
        return (
            _Stretch(rolling, 0.0, self.blows_taken_rolling),
            _Stretch(1.0, self.first_play.damage, round_score(first_taken)),
            _Stretch(1.0, self.later_play.damage, round_score(later_taken)),
            steady,
        )

    @property
    def trades_worse_free(self) -> bool:
        """Are the blows the figure trades once free (dealt for taken, a
        turn, as the fight settles) worse than those it trades in close?"""
        return product_of(self.steady_dealt, self.blows_taken_in_close) < product_of(
            self.strike_in_close, self.steady_taken
        )

    @property
    def wins_with_room(self) -> bool:
        """Does the figure fell its partner in no more than its share
        (:data:`BREAK_AWAY_WIN_MARGIN`) of the turns it would stand?"""
        return (
            not math.isinf(self.turns_to_fell_partner)
            and self.turns_to_fell_partner * BREAK_AWAY_WIN_MARGIN
            <= self.turns_until_felled
        )

    @property
    def counted_turns(self) -> float:
        """Where the figure trades worse blows free and does not win with
        room: the turns of the fight whose damage counts, the share
        (:data:`BREAK_AWAY_WIN_MARGIN`) of those it would stand."""
        return round_score(self.turns_until_felled / BREAK_AWAY_WIN_MARGIN)

    @property
    def counted_damage(self) -> float:
        """The damage the figure deals in :attr:`counted_turns`."""
        return _dealt_within(self.stretches, self.counted_turns)

    @property
    def held_to_the_fight_in_close(self) -> bool:
        """Is breaking away priced against the fight in close turn for turn,
        because it hands the partners the better of the exchange and is not
        won with room?"""
        return (
            self.damage_dealt > 0 and self.trades_worse_free and not self.wins_with_room
        )

    @property
    def forecast_score(self) -> float:
        """What the forecast fight makes breaking away worth a turn, as the
        strike's score is."""
        if self.damage_dealt == 0:
            return 0.0
        if self.held_to_the_fight_in_close:
            return round_score(self.counted_damage / self.fight_turns_in_close)
        return self.rated_score

    @property
    def lives_to_get_free(self) -> bool:
        """Is the figure forecast still standing when it gets free?"""
        return self.turns_until_felled > self.turns_to_get_free

    @property
    def stalls_in_close(self) -> bool:
        """Is the fight in close one to leave whatever the forecast makes of
        the fight free? It would last past :data:`BREAK_AWAY_STALL_TURNS`
        (or for ever), the figure has a weapon worth getting free for, and
        it lives to get free.

        Not while the figure swings its weapon in close at range zero: the
        bound guards against a weapon left idle while its holder punches
        (tarmar-engine #64), and a figure that swings it is using it, so the
        forecast alone weighs getting free (Spencer's rulings of 2026-12-08,
        tarmar-engine #116)."""
        return (
            self.better_weapon_to_free
            and not self.swings_in_close
            and self.lives_to_get_free
            and self.fight_turns_in_close > BREAK_AWAY_STALL_TURNS
        )

    @property
    def stall_score(self) -> float:
        """What breaking away from a fight that stalls in close scores: just
        above the figure's strike there (:data:`BREAK_AWAY_STALL_EDGE`)."""
        return round_score(self.strike_in_close + BREAK_AWAY_STALL_EDGE)

    @property
    def score(self) -> float:
        """What breaking away scores: the forecast's figure, and no less than
        the strike's edge for a fight that stalls in close."""
        if self.stalls_in_close:
            return max(self.forecast_score, self.stall_score)
        return self.forecast_score

    def _free_text(self) -> str:
        """What each side's menu plays once the figure is free."""
        own = (
            f"Once free, {self.figure}'s own menu plays {self.first_play.option} "
            f"({score_text(self.first_play.damage)}{self.first_play.damage_note})"
        )
        if self.resumes:
            partners = combat_math.listed_text(self.partners)
            if self.charges_back_in:
                own += (
                    f", which takes them back into hand-to-hand, or where {partners} "
                    f"moves before them, {score_text(self.partner_moves_first_chance)} "
                    f"of the time, {self.later_play.option} beside {partners}"
                )
            else:
                if self.first_play.kites:
                    own += " and steps back each turn"
                else:
                    own += f", then {self.later_play.option}"
                own += (
                    f", until {partners} takes them back into hand-to-hand, "
                    f"which moves before them "
                    f"{score_text(self.partner_moves_first_chance)} of the time"
                )
                if self.partner_entry is not None:
                    own += (
                        f" and steps inside their {self.partner_entry.longer_weapon}, "
                        "drawing a free attack for "
                        f"{score_text(self.partner_entry.free_strike_damage)} that "
                        "stops them "
                        f"{score_text(self.partner_entry.stopped_chance)} of the time"
                    )
            if self.partner_strikes_first:
                plays = (self.first_play, self.later_play)
                in_close = []
                if any(play.swings_at_range_zero for play in plays):
                    in_close.append(
                        "a swing they have chosen as the pair close again is made "
                        f"at {combat_math.RANGE_ZERO_WORDS}, "
                        f"{hexes.RANGE_ZERO_TO_HIT:+d} to hit"
                    )
                if any(play.strikes_short_in_close for play in plays):
                    in_close.append(
                        "a short weapon's swing they have chosen as the pair close "
                        f"again is a strike at {hexes.HTH_TO_HIT_BONUS:+d}"
                    )
                in_close += [
                    f"{refused} they have chosen as the pair close again is refused"
                    for refused in dict.fromkeys(
                        play.refused_in_close for play in plays
                    )
                    if refused
                ]
                if in_close:
                    own += (
                        f", and {self.partner} acts before them, so "
                        + ", and ".join(in_close)
                    )
            free_turns = self.free_turns_before_resuming
            return (
                f"{own}: "
                f"{score_text(free_turns)} free turns, "
                f"{score_text(self.play_before_resuming)} dealt and "
                f"{score_text(math.fsum(self.partner_resuming_blows))} taken in them, "
                f"in every {score_text(free_turns)} + "
                f"{_turns_text(self.turns_to_get_free_again)} = "
                f"{_turns_text(self.cycle_turns)}, so "
                f"{score_text(self.steady_dealt)} dealt and "
                f"{score_text(self.steady_taken)} taken a turn"
                f"{self._steady_pair_note(in_brackets=False)}"
            )
        theirs = "; ".join(
            f"{name} plays {first.option} ({score_text(first.damage)}"
            f"{first.damage_note}), then {_kept_up_text(later)}"
            for name, first, later in zip(
                self.partners,
                self.partner_first_plays,
                self.partner_later_plays,
                strict=True,
            )
        )
        return f"{own}, then {_kept_up_text(self.later_play)}; {theirs}"

    def rationale(self, opening: str) -> str:
        """The forecast as the candidate prints it, after ``opening`` ("Break
        away to the west"), ending in the score: the forecast's own
        working, and for a fight that stalls in close the edge over the
        strike that replaces a lower figure."""
        text = self._forecast_text(opening)
        if not self.stalls_in_close or self.forecast_score >= self.stall_score:
            return text
        lasts = (
            "would never end"
            if math.isinf(self.fight_turns_in_close)
            else f"would last {score_text(self.fight_turns_in_close)} turns"
        )
        return (
            f"{text}. But the fight in close {lasts}, past "
            f"{BREAK_AWAY_STALL_TURNS}, and {self.figure} has a weapon worth "
            f"{_multiple_text(BREAK_AWAY_BETTER_WEAPON_FACTOR, 'their strike')} or "
            "more a turn, so breaking away is put just above their strike: "
            f"{score_text(self.strike_in_close)} + "
            f"{score_text(BREAK_AWAY_STALL_EDGE)} = {score_text(self.score)}"
        )

    def _forecast_text(self, opening: str) -> str:
        """The forecast's own working after ``opening``, ending in
        :attr:`forecast_score`."""
        blows = score_text(self.blows_taken_in_close)
        roll = _roll_text(
            "4d6",
            "escape",
            "free",
            (self.escape_dexterity, self.later_escape_dexterity),
            (self.escape_chance, self.later_escape_chance),
        )
        text = f"{opening}: {roll}"
        if math.isinf(self.turns_to_get_free):
            return f"{text} = {score_text(self.forecast_score)}"
        if self.partner_rolls:
            text += (
                f"; {self.partner} rolls to break away too, P(escape) "
                f"{score_text(self.later_partner_escape_chance)}, and strikes no "
                f"blow while they do, so the pair part in an expected "
                f"{score_text(self.turns_to_get_free)} turns. "
            )
        else:
            text += (
                f", struck {blows} a turn in close"
                f"{_mid_sentence(self.taken_in_close_note)} until then. "
            )
        own_fall = _falls_text(
            self.figure, self.figure_fatigue, self.turns_until_felled
        )
        if not self.lives_to_get_free:
            return (
                f"{text}{own_fall}, before they are free = "
                f"{score_text(self.forecast_score)}"
            )
        partner_fall = _falls_text(
            self.partner, self.partner_fatigue, self.turns_to_fell_partner
        )
        text += f"{self._free_text()}. So {partner_fall} and {own_fall}"
        if self.damage_dealt == 0:
            return (
                f"{text}: {self.figure} deals nothing = "
                f"{score_text(self.forecast_score)}"
            )
        if self.held_to_the_fight_in_close:
            stands = f"the turns {self.figure} stands"
            return (
                f"{text}. Free, {self.figure} trades worse blows "
                f"({score_text(self.steady_dealt)} for "
                f"{score_text(self.steady_taken)} a turn"
                f"{self._steady_pair_note(in_brackets=True)}) than in close "
                f"({score_text(self.strike_in_close)} for {blows}"
                f"{self._in_close_pair_note()}), and does not "
                f"fell {self.partner} within "
                f"{_share_text(BREAK_AWAY_WIN_MARGIN, stands)}. "
                "So only the "
                f"{_amount_text(self.counted_damage)} {self.figure} deals in the first "
                f"{score_text(self.counted_turns)} turns counts, against "
                f"striking in close ({self._in_close_text()}): "
                f"{_amount_text(self.counted_damage)} / "
                f"{score_text(self.fight_turns_in_close)} = "
                f"{score_text(self.forecast_score)}"
            )
        return text + self._rate_text("breaking away", "Striking in close")


def _rolls_to_break_away(
    state: BattleState, figure: CombatantState, magic: MagicRules | None
) -> bool:
    """Would ``figure``, in hand-to-hand, rather roll to break away than
    strike: does its own break away, priced with its partners taken to
    strike, score more than its strike in close? A beast keeps its own menu
    there, and a figure in a hold has a different roll to make."""
    if figure.is_beast or hexes.figure_locked_by_grapple(
        figure.grappled_by, figure.grappling
    ):
        return False
    partners = movement.left_behind(state, figure, actions.HTH_DISENGAGE_OPTION)
    if not partners:
        return False
    strike = _blow_in_close(state, figure, partners[0], next_turn=False).score
    forecast = _forecast_break_away(
        state,
        figure,
        partners,
        magic,
        step=movement.step_away(state, figure, actions.HTH_DISENGAGE_OPTION),
        partners_roll=False,
    )
    return forecast.score > strike


def _free_before_resuming(
    first_play: _Play,
    beside_play: _Play,
    partner_first_play: _Play,
    partner_strike: float,
    partner_moves_first: float,
    *,
    partner_strikes_first: bool,
) -> tuple[float, float, float]:
    """A figure's time free before a partner that may take it back into
    hand-to-hand does: the turns it expects, the damage it expects to deal
    in them, and the damage that partner expects to deal it.

    The partner strikes in close when it stands beside the figure as it
    chooses, so who moves first decides how long the figure is free
    (:func:`_moves_before_chance`):

    * A figure whose play steps it back (:attr:`_Play.kites`) is caught only
      on a turn the partner moves before it. Until then it makes that play
      each turn and the partner's move finds nobody; on the turn it is
      caught it makes its play beside the partner (an archer's one last
      shot) and takes the partner's closing blow. A partner that never
      moves first never catches it.
    * Any other figure closes. If it moves first the partner strikes it in
      close that turn, its one free turn. If the partner moves first it
      plays out the turn apart, and the figure has a second free turn
      beside it. A figure whose first play is a move that deals nothing has
      its two turns either way.
    * Where either side's own play apart is any strike in close, a CHARGE
      ATTACK into hand-to-hand (tarmar-engine #116) or an HTH ATTACK (t),
      the pair are back in close the turn the figure is free: one free
      turn, the figure's play apart if it moves first and its play beside
      the partner if not, and the partner's play apart or its strike in
      close. A figure whose own first play charges back in is read so too,
      not as a figure free that then plays on apart.

    Whatever the branch, the figure's play on the turn the partner takes it
    back in close deals its damage if the figure acts first that turn
    (``partner_strikes_first`` False), and otherwise what it deals in close
    (:attr:`_Play.damage_in_close`): a swing chosen before a partner that
    acts first puts the pair in hand-to-hand is made at range zero, −4 to
    hit (Spencer's rulings of 2026-12-08, tarmar-engine #116).

    Args:
        first_play: The figure's play apart from the partner.
        beside_play: Its play beside the partner, out of hand-to-hand.
        partner_first_play: The partner's play apart from the figure.
        partner_strike: The partner's blow as hand-to-hand resumes.
        partner_moves_first: The chance, a turn, the partner moves first.
        partner_strikes_first: Does the partner act before the figure
            (:func:`.combat_math.acts_before`) with a strike that puts the
            pair back in close?
    """

    def made(play: _Play) -> float:
        """What the play deals on the turn the pair are put back in close."""
        return play.damage_in_close if partner_strikes_first else play.damage

    if first_play.kites:
        if partner_moves_first == 0:
            return math.inf, 0.0, 0.0
        free_turns = round_score(1 / partner_moves_first)
        dealt = product_of(free_turns - 1, first_play.rate) + made(beside_play)
        return free_turns, round_score(dealt), partner_first_play.damage
    if partner_first_play.strikes_in_close or first_play.strikes_in_close:
        # Either side's own play apart is a strike in close, a CHARGE ATTACK
        # into hand-to-hand (tarmar-engine #116) or an HTH ATTACK (t), so the
        # pair are back in close the turn the figure is free, whoever moves
        # first. Moving first, the figure makes its play and the partner,
        # beside it as it chooses, strikes in close; moving second, it
        # chooses beside the partner's play apart, and makes its play there.
        stays = round_score(1 - partner_moves_first)
        dealt = product_of(stays, made(first_play)) + product_of(
            partner_moves_first, made(beside_play)
        )
        taken = product_of(stays, partner_strike) + product_of(
            partner_moves_first, partner_first_play.damage
        )
        return 1.0, round_score(dealt), round_score(taken)
    taken = partner_strike + product_of(partner_moves_first, partner_first_play.damage)
    if first_play.damage == 0:
        return 2.0, made(beside_play), round_score(taken)
    # The first play is made on the turn the partner strikes in close only
    # if the figure moves first; moving second, it is made apart.
    first_dealt = first_play.damage
    if partner_strikes_first and first_play.deals_otherwise_in_close:
        first_dealt = round_score(
            product_of(partner_moves_first, first_play.damage)
            + product_of(round_score(1 - partner_moves_first), made(first_play))
        )
    dealt = first_dealt + product_of(partner_moves_first, made(beside_play))
    return round_score(1 + partner_moves_first), round_score(dealt), round_score(taken)


def _steps_back_inside(apart: _Play, beside: _Play) -> _StepInsideForecast | None:
    """The forecast of the STEP INSIDE by which a partner, given its plays
    apart from a figure that has broken away and beside it, gets back into
    hand-to-hand, or ``None`` for one that strikes its way back in or keeps
    out (tarmar-studio #369)."""
    if beside.strike_offered is not None or apart.strikes_in_close:
        return None
    return apart.step_inside or beside.step_inside


def _free_before_stepped_inside(
    first_play: _Play,
    beside_play: _Play,
    partner_first_play: _Play,
    entry: _StepInsideForecast,
    partner_moves_first: float,
    *,
    partner_acts_first: bool,
) -> tuple[float, float, float]:
    """:func:`_free_before_resuming` with a partner that gets back in by STEP
    INSIDE, ``entry``: it deals no blow on the way, and every attempt draws
    the figure's free attack and may be stopped by it.

    The partner tries from the first free turn if its play apart is to step
    inside, and otherwise from the second, beside the figure. A figure whose
    play steps it back is tried only on a turn the partner moves before it.
    The figure makes its own play on every turn it is free, the last one in
    close if the partner acts before it.
    """
    entry_chance = round_score(1 - entry.stopped_chance)
    tries_at_once = partner_first_play.step_inside is not None
    play = first_play if tries_at_once else beside_play
    last = play.damage_in_close if partner_acts_first else play.damage
    if first_play.kites:
        entry_chance = product_of(entry_chance, partner_moves_first)
        play, last = (
            first_play,
            (beside_play.damage_in_close if partner_acts_first else beside_play.damage),
        )
    if entry_chance == 0:
        return math.inf, 0.0, 0.0
    tries = entry.turns_to_get_in
    trying = _expected_turns_to_succeed(entry_chance, entry_chance)
    dealt = (
        product_of(trying - 1, play.rate)
        + last
        + product_of(tries, entry.free_strike_damage)
    )
    if tries_at_once or first_play.kites:
        return trying, round_score(dealt), 0.0
    return (
        round_score(1 + trying),
        round_score(first_play.damage + dealt),
        partner_first_play.damage,
    )


def _forecast_break_away(
    state: BattleState,
    actor: CombatantState,
    partners: list[CombatantState],
    magic: MagicRules | None,
    *,
    step: hexes.Hex | None,
    partners_roll: bool = True,
) -> _BreakAwayForecast:
    """Forecast the fight ``actor`` opens by breaking away from ``partners``.

    The blows in close are the strike forecasts (:func:`_blow_in_close`). What
    each side does once the figure is free is what its own menu chooses
    (:func:`_menu_play`) on the board as it would then stand
    (:func:`_board_once_parted`): the turn after the figure gets free, with
    the figure in ``step``, the hex its step away takes it to
    (:func:`.movement.step_away`), or where it stands with none; and on the
    turns after, where the pair
    stand now if any of them closed on the first, else still apart. Hand-to-hand
    resumes if the figure's own choice apart or beside its partner is to
    strike in close again (tarmar-engine #116), or if a partner's menu
    offers it that strike: an entry
    condition admits the partner, so it may take the figure back in close
    whenever it likes, and the forecast takes it to, once the figure has had
    one play at it (its first free turn's, or the one beside its partner
    when its first is a move that deals nothing). A partner whose menu plays
    STEP INSIDE gets back in too, past the figure's free attack
    (:func:`_free_before_stepped_inside`, tarmar-studio #369). The figure's play counts
    at whichever partner it is aimed at, against the first partner's Fatigue.

    How long the figure is free before hand-to-hand resumes is read from who
    moves first (:func:`_free_before_resuming`). And a lone partner that
    would itself rather roll than strike (:func:`_rolls_to_break_away`) is
    taken to roll: the pair part when either roll succeeds, and it strikes
    no blow meanwhile. ``partners_roll`` False leaves that out, which is how
    a partner's own preference is asked without asking the figure's again.
    """
    partner = partners[0]
    escape_dexterity, later_escape_dexterity = _roll_dexterities(actor)
    strike = _blow_in_close(state, actor, partner)
    swing = _swing_in_close(actor, partner)

    board = _board_once_parted(state, actor, partners)
    figure = board.by_id(actor.combatant_id)
    others = [board.by_id(other.combatant_id) for other in partners]

    def plays() -> tuple[_Play, tuple[_Play, ...]]:
        return (
            _menu_play(board, figure, others, magic),
            tuple(_menu_play(board, other, [figure], magic) for other in others),
        )

    beside_play, partner_beside_plays = plays()
    first_play, partner_first_plays = beside_play, partner_beside_plays
    if step is not None:
        figure.position = step
        first_play, partner_first_plays = plays()
    anyone_closes = first_play.closes or any(
        play.closes for play in partner_first_plays
    )
    entries = [
        _steps_back_inside(apart, beside)
        for apart, beside in zip(partner_first_plays, partner_beside_plays, strict=True)
    ]
    resumes = (
        first_play.strikes_in_close
        or beside_play.strikes_in_close
        or any(play.strike_offered is not None for play in partner_beside_plays)
        or any(entry is not None for entry in entries)
    )
    partner_moves_first = _moves_before_chance(partner, actor)
    free_turns, play_before_resuming = 0.0, 0.0
    partner_resuming_blows: tuple[float, ...] = ()
    strikes_first: list[bool] = []
    if resumes:
        strikes_first = [
            combat_math.acts_before(other, actor)
            and (
                apart.strikes_in_close
                or beside.strike_offered is not None
                or entry is not None
            )
            for other, apart, beside, entry in zip(
                partners,
                partner_first_plays,
                partner_beside_plays,
                entries,
                strict=True,
            )
        ]
        times = [
            _free_before_resuming(
                first_play,
                beside_play,
                apart,
                beside.damage
                if beside.strike_offered is None
                else beside.strike_offered,
                _moves_before_chance(other, actor),
                partner_strikes_first=first,
            )
            if entry is None
            else _free_before_stepped_inside(
                first_play,
                beside_play,
                apart,
                entry,
                _moves_before_chance(other, actor),
                partner_acts_first=first,
            )
            for other, apart, beside, entry, first in zip(
                partners,
                partner_first_plays,
                partner_beside_plays,
                entries,
                strikes_first,
                strict=True,
            )
        ]
        free_turns, play_before_resuming, _taken = times[0]
        partner_resuming_blows = tuple(taken for _turns, _dealt, taken in times)
        # A figure no partner ever catches is not taken back into close.
        resumes = not math.isinf(free_turns)
    partner_escape_chances = (0.0, 0.0)
    if partners_roll and len(partners) == 1:
        if _rolls_to_break_away(state, partner, magic):
            now, later = _roll_dexterities(partner)
            partner_escape_chances = (
                round_score(four_d6_at_most(now)),
                round_score(four_d6_at_most(later)),
            )
    forecast = _BreakAwayForecast(
        figure=actor.name,
        partner=partner.name,
        figure_fatigue=_damage_to_fell(actor),
        partner_fatigue=_damage_to_fell(partner),
        escape_dexterity=escape_dexterity,
        later_escape_dexterity=later_escape_dexterity,
        escape_chance=round_score(four_d6_at_most(escape_dexterity)),
        later_escape_chance=round_score(four_d6_at_most(later_escape_dexterity)),
        partner_escape_chance=partner_escape_chances[0],
        later_partner_escape_chance=partner_escape_chances[1],
        strike=strike,
        partners=tuple(other.name for other in partners),
        partner_blows=tuple(_blow_in_close(state, other, actor) for other in partners),
        first_play=first_play,
        later_play=beside_play if anyone_closes or resumes else first_play,
        partner_first_plays=partner_first_plays,
        partner_later_plays=(
            partner_beside_plays if anyone_closes or resumes else partner_first_plays
        ),
        resumes=resumes,
        play_before_resuming=play_before_resuming,
        free_turns_before_resuming=free_turns,
        partner_resuming_blows=partner_resuming_blows if resumes else (),
        partner_moves_first_chance=partner_moves_first,
        better_weapon_to_free=False,
        swings_in_close=swing is not None and strike == swing,
        partner_strikes_first=resumes and strikes_first[0],
        partner_entry=entries[0] if resumes else None,
    )
    # The bound reads the missile weapon in hand at the rate this forecast's
    # own plays keep up with it, so the two cannot price one bow differently.
    return replace(
        forecast,
        better_weapon_to_free=_has_a_better_weapon_to_free(
            state,
            actor,
            partner,
            strike.score,
            shots_kept_up=forecast.shots_kept_up,
        ),
    )


def _hth_disengage_candidate(
    state: BattleState,
    actor: CombatantState,
    partners: list[CombatantState],
    magic: MagicRules | None = None,
) -> Candidate:
    """v DISENGAGE from hand-to-hand: "Roll 4d6 ≤ DEX → stand, move to
    adjacent", scored by what breaking away buys over the rest of the fight
    (tarmar-engine #38, #64).

    The roll is priced over the whole fight it opens, not one turn of it
    (:func:`_forecast_break_away`, :class:`_BreakAwayForecast`). The figure
    rolls this turn and every turn after until it is free (this turn's roll
    takes an owed off-balance, later ones do not), dealing nothing meanwhile
    and taking every partner's blow in close. Free, each side does what its
    own menu would choose, until the figure's first partner falls or it does
    (:func:`_damage_to_fell`), or, where the forecast has neither fall, until
    the figure's plays stop dealing damage. The score is read off that fight:

    * Its **rate**, the damage the figure deals over the turns the fight
      lasts, the turns spent rolling among them. This is a figure per turn,
      as the strike's own score (t) is: when both courses fell the partner,
      breaking away scores above the strike exactly when it fells the
      partner sooner.
    * Times its **share**, when it deals less than striking in close would
      have before that fight ended: the one over the other. A figure that
      falls while it rolls deals nothing, and scores nothing.
    * Unless parting **hands the partner the better of it**: the blows the
      figure trades free are worse than those it trades in close, and it
      does not fell its partner with room to spare
      (:data:`BREAK_AWAY_WIN_MARGIN`). Then only what it deals in its share
      of the turns it would stand counts, spread over the turns the fight in
      close lasts, which never beats a strike that fells the partner.

    And whatever the forecast makes of it, a fight in close that would last
    past :data:`BREAK_AWAY_STALL_TURNS` is left by a figure that has a weapon
    worth getting free for (:func:`_has_a_better_weapon_to_free`: its blows
    forecast, a turn, :data:`BREAK_AWAY_BETTER_WEAPON_FACTOR` strikes in
    close or more, a missile weapon's shots at the rate it keeps them up)
    and lives to get free: breaking away then scores no less than
    :data:`BREAK_AWAY_STALL_EDGE` above its strike. An armed figure punching
    for dozens of turns is the defect #64 names, and where a safe win by it
    and a fight worth watching disagree, the fight worth watching governs.
    The strike there is the figure's blow in close (:func:`_blow_in_close`):
    a figure holding a weapon that is no dagger may swing it at range zero,
    −4 to hit, or drop it and strike, whichever forecasts more (Spencer's
    rulings of 2026-12-08, tarmar-engine #116).

    Because the plays are the menus' own, a weapon is credited only with
    what its holder would do with it. An archer whose partner closes again
    gets the shots its menu looses, the one last shot of an engaged archer
    among them, and no more; a swordsman whose swing its own menu ranks
    below a MOVE, a DEFEND or a hurt figure's DISENGAGE gets nothing; and a
    partner the rules let back into hand-to-hand is taken to come back, so
    the figure gets one play at it for every stretch of rolling.

    So a figure whose weapon outclasses what it strikes with in close breaks
    away, at any chance of getting free that leaves the fight shorter. One
    whose weapon is no better never does. One that would be cut down on the
    way out stays, and so does one, like an archer held by a swordsman, that
    hand-to-hand shelters from the weapon parting would free; a partner
    close to falling is struck rather than escaped.

    The fight is a forecast in expectations, not a search: the expected turns
    to get free stand for the roll, the pools drain at the forecast rates,
    each side's play is the AI's choice on one board (the turn after the
    break, and the board as it settles), whoever plays the figure, and a
    forced retreat, which also parts a pair, a fumble and a weapon lost are
    left out.
    """
    # The forecast names the step expected; the engine works it out when the
    # figure acts, so the candidate names no hex (#20).
    step = movement.step_away(state, actor, actions.HTH_DISENGAGE_OPTION)
    forecast = _forecast_break_away(state, actor, partners, magic, step=step)
    where = _step_words(actor, step)
    return Candidate(
        actions.HTH_DISENGAGE_OPTION,
        actions.option_name(actions.HTH_DISENGAGE_OPTION),
        forecast.score,
        forecast.rationale(f"Break away{where}"),
    )


@dataclass(frozen=True)
class _DrawDaggerForecast(_FightForecast):
    """The fight in close DRAW DAGGER (u) opens, forecast in expectations,
    and the score and rationale read off it (tarmar-engine #86). Built by
    :func:`_forecast_draw_dagger`."""

    #: The dagger drawn (:func:`.weapons.dagger_to_draw`), by name.
    dagger: str
    #: The short weapon the figure strikes with until then, by name, or ""
    #: for bare hands: a cestus on its fist.
    short_weapon: str
    #: The DEX this turn's roll is made under, and later turns'
    #: (:func:`_roll_dexterities`), with P(3d6 ≤ DEX) of each.
    draw_dexterity: int
    later_draw_dexterity: int
    draw_chance: float
    later_draw_chance: float
    #: The forecast of the figure's strike in close at its partner with the
    #: dagger in hand, one turn's blow.
    dagger_blow: Forecast

    @property
    def dagger_strike(self) -> float:
        """The figure's strike in close with the dagger in hand, a turn."""
        return self.dagger_blow.score

    @property
    def dealt_blows(self) -> tuple[Forecast, ...]:
        """The dagger's strike, the one blow the figure deals once drawn."""
        return (self.dagger_blow,)

    @property
    def dagger_note(self) -> str:
        """What the rationale adds after :attr:`dagger_strike`."""
        return _figure_note(self.dagger_strike, self.dealt_blows)

    @property
    def turns_to_draw(self) -> float:
        """Expected turns rolling until the dagger is in hand, from this
        turn."""
        return _expected_turns_to_succeed(self.draw_chance, self.later_draw_chance)

    @property
    def stretches(self) -> tuple[_Stretch, ...]:
        """The fight from this turn: rolling to draw, dealing nothing and
        struck in close; then striking with the dagger, struck the same."""
        taken = self.blows_taken_in_close
        rolling = self.turns_to_draw
        if math.isinf(rolling):
            return (_Stretch(math.inf, 0.0, taken),)
        return (
            _Stretch(rolling, 0.0, taken),
            _Stretch(math.inf, self.dagger_strike, taken),
        )

    @property
    def score(self) -> float:
        """What the draw is worth a turn, as the strike's score is: the rate
        of the fight it opens times the share of striking bare-handed's
        damage that fight still deals (:attr:`rated_score`)."""
        return self.rated_score

    def rationale(self, opening: str) -> str:
        """The forecast as the candidate prints it, after ``opening`` ("Draw
        the Dagger"), ending in :attr:`score`."""
        roll = _roll_text(
            "3d6",
            "draw",
            "drawn",
            (self.draw_dexterity, self.later_draw_dexterity),
            (self.draw_chance, self.later_draw_chance),
        )
        text = f"{opening}: {roll}"
        if math.isinf(self.turns_to_draw):
            return f"{text} = {score_text(self.score)}"
        partner_fall = _falls_text(
            self.partner, self.partner_fatigue, self.turns_to_fell_partner
        )
        own_fall = _falls_text(
            self.figure, self.figure_fatigue, self.turns_until_felled
        )
        text += (
            f", struck {score_text(self.blows_taken_in_close)} a turn in close"
            f"{_mid_sentence(self.taken_in_close_note)} until then. Then the "
            f"{self.dagger} strikes {self.partner} for "
            f"{score_text(self.dagger_strike)} a turn{self.dagger_note}, where "
            f"{self._now_strikes_text()} for {score_text(self.strike_in_close)}"
            f"{self.strike_note}. So {partner_fall} and {own_fall}"
        )
        if self.damage_dealt == 0:
            return f"{text}: {self.figure} deals nothing = {score_text(self.score)}"
        striking = (
            f"Striking with the {self.short_weapon}"
            if self.short_weapon
            else "Striking bare-handed"
        )
        return text + self._rate_text("drawing", striking)

    def _now_strikes_text(self) -> str:
        """What the figure strikes with until the dagger is drawn: "bare
        hands strike", "the Cestus strikes"."""
        if self.short_weapon:
            return f"the {self.short_weapon} strikes"
        return "bare hands strike"


def _forecast_draw_dagger(
    state: BattleState,
    actor: CombatantState,
    partners: list[CombatantState],
    dagger: WeaponState,
) -> _DrawDaggerForecast:
    """Forecast the fight in close ``actor`` opens by drawing ``dagger``.

    Its blows are the strike forecasts in close (:func:`_hth_strike_forecast`,
    :func:`_blow_in_close`), next turn's: bare hands now (an HTH ATTACK, t,
    whatever weapon is in hand dropped first) or the cestus on the figure's
    fist, the dagger at the
    skill the figure has with it once drawn (:func:`_holding`), each at the
    first partner, and every partner's blow at the figure. The roll is 3d6 ≤
    DEX, as the engine rolls it, under :func:`_roll_dexterities`.
    """
    partner = partners[0]
    draw_dexterity, later_draw_dexterity = _roll_dexterities(actor)
    return _DrawDaggerForecast(
        figure=actor.name,
        partner=partner.name,
        figure_fatigue=_damage_to_fell(actor),
        partner_fatigue=_damage_to_fell(partner),
        strike=_hth_strike_forecast(state, actor, partner, next_turn=True)[0],
        partner_blows=tuple(_blow_in_close(state, other, actor) for other in partners),
        dagger=dagger.name,
        short_weapon=actor.weapon.name if weapons.has_short_weapon(actor) else "",
        draw_dexterity=draw_dexterity,
        later_draw_dexterity=later_draw_dexterity,
        draw_chance=round_score(three_d6_at_most(draw_dexterity)),
        later_draw_chance=round_score(three_d6_at_most(later_draw_dexterity)),
        dagger_blow=_hth_strike_forecast(
            state, _holding(actor, dagger), partner, next_turn=True
        )[0],
    )


def _draw_dagger_candidate(
    state: BattleState,
    actor: CombatantState,
    partners: list[CombatantState],
    dagger: WeaponState,
) -> Candidate:
    """u DRAW DAGGER in hand-to-hand: "Roll 3d6 ≤ DEX to ready dagger",
    scored by what the dagger buys over the rest of the fight in close
    (tarmar-engine #86).

    Read off the same arithmetic as breaking away (:class:`_FightForecast`):
    the figure rolls this turn and each turn after until the dagger is in
    hand (this turn's roll takes an owed off-balance, later ones do not),
    dealing nothing meanwhile, then strikes with it every turn; it is struck
    by every partner's blow in close throughout. The score is that fight's
    rate, the damage the figure deals over the turns until its first partner
    falls or it does, times its share of what striking bare-handed every
    turn instead would deal in the fight that course lasts. When both courses
    fell the partner, drawing scores above the strike exactly when it fells
    the partner sooner, and above breaking away exactly when it fells the
    partner sooner than that does.

    A forecast in expectations, not a search: the expected turns to draw
    stand for the roll, and the weapon the hand holds, which falls to the
    figure's hex when the draw succeeds, is left out, as breaking away
    leaves out a weapon lost.
    """
    forecast = _forecast_draw_dagger(state, actor, partners, dagger)
    return Candidate(
        "u",
        actions.option_name("u"),
        forecast.score,
        forecast.rationale(f"Draw the {forecast.dagger}"),
    )


@dataclass(frozen=True)
class _StepInsideForecast(_FightForecast):
    """The fight STEP INSIDE (y) opens, forecast in expectations, and the
    score and rationale read off it (tarmar-studio #369). Built by
    :func:`_forecast_step_inside`. What it is set against is the fight at
    weapon's length it leaves: there :attr:`strike` and :attr:`partner_blows`
    are the blows each side has with the pair apart, and the base class's
    figures "in close" are that fight's."""

    #: The weapon stepped inside of, by name.
    longer_weapon: str
    #: The free attack each attempt draws, or ``None`` with the reason there
    #: is none (:func:`.movement.why_no_free_strike`).
    free_strike: Forecast | None
    no_free_strike: str
    #: The chance the free attack does damage, which stops the attempt.
    stopped_chance: float
    #: What the longer weapon's holder deals the figure with its own action,
    #: a turn it is kept out, and the turn it gets in.
    blow_kept_out: float
    blow_getting_in: float
    #: What every other enemy beside the figure deals it a turn, in or out.
    others_blows: float
    #: The figure's blow once inside, and the enemy's at it there
    #: (:func:`_blow_in_close`).
    blow_inside: Forecast
    partner_blow_inside: Forecast
    #: The chance a turn that the enemy breaks away, where it is taken to
    #: roll for that every turn inside and strike no blow; 0 where it is
    #: taken to strike.
    partner_escape_chance: float
    #: Does the enemy act before the figure, so the figure has no blow on the
    #: turn it breaks away?
    partner_acts_first: bool

    @property
    def turns_to_get_in(self) -> float:
        """Expected turns until the pair are in hand-to-hand, from this one."""
        chance = round_score(1 - self.stopped_chance)
        return _expected_turns_to_succeed(chance, chance)

    @property
    def free_strike_damage(self) -> float:
        """What the free attack deals an attempt."""
        return 0.0 if self.free_strike is None else self.free_strike.score

    @property
    def taken_getting_in(self) -> float:
        """The damage the figure takes a turn until it is inside: the free
        strike, the enemy's own action and everyone else's."""
        turns = self.turns_to_get_in
        own = self.blow_kept_out
        if not math.isinf(turns):
            own = (self.blow_kept_out * (turns - 1) + self.blow_getting_in) / turns
        return round_score(self.free_strike_damage + own + self.others_blows)

    @property
    def partner_leaves(self) -> bool:
        """Is the enemy taken to roll to break away, striking no blow?"""
        return self.partner_escape_chance > 0

    @property
    def taken_inside(self) -> float:
        """The damage the figure takes a turn while it is inside."""
        own = 0.0 if self.partner_leaves else self.partner_blow_inside.score
        return round_score(own + self.others_blows)

    @property
    def turns_inside(self) -> float:
        """The turns the pair stay in hand-to-hand: until the enemy breaks
        away, or for good."""
        if not self.partner_leaves:
            return math.inf
        return _expected_turns_to_succeed(
            self.partner_escape_chance, self.partner_escape_chance
        )

    @property
    def dealt_before_parting(self) -> float:
        """The damage the figure deals inside before the enemy breaks away."""
        strikes = self.turns_inside - (1 if self.partner_acts_first else 0)
        return product_of(strikes, self.blow_inside.score)

    @property
    def cycle_turns(self) -> float:
        """With the enemy breaking away: the turns from one entry to the
        next. Those inside, one at weapon's length again, and those getting
        back in."""
        return round_score(self.turns_inside + 1 + self.turns_to_get_in)

    @property
    def steady_dealt(self) -> float:
        """The damage the figure deals a turn once the fight has settled."""
        if not self.partner_leaves:
            return self.blow_inside.score
        return round_score(
            (self.dealt_before_parting + self.strike_in_close) / self.cycle_turns
        )

    @property
    def steady_taken(self) -> float:
        """The damage the figure takes a turn once the fight has settled."""
        if not self.partner_leaves:
            return self.taken_inside
        inside = self.taken_inside * self.turns_inside
        at_length = self.blow_kept_out + self.others_blows
        getting_in = self.taken_getting_in * self.turns_to_get_in
        return round_score((inside + at_length + getting_in) / self.cycle_turns)

    @property
    def dealt_blows(self) -> tuple[Forecast, ...]:
        """The figure's blow inside, and with the enemy breaking away its
        blow at weapon's length between."""
        if self.partner_leaves and self.strike is not None:
            return (self.blow_inside, self.strike)
        return (self.blow_inside,)

    @property
    def stretches(self) -> tuple[_Stretch, ...]:
        """The fight from this turn: getting in, dealing nothing; the blows
        each side has inside; and, with the enemy breaking away, the cycle
        of the two."""
        getting_in = _Stretch(self.turns_to_get_in, 0.0, self.taken_getting_in)
        if math.isinf(self.turns_to_get_in):
            return (getting_in,)
        steady = _Stretch(math.inf, self.steady_dealt, self.steady_taken)
        if not self.partner_leaves:
            return (getting_in, steady)
        dealt = round_score(self.dealt_before_parting / self.turns_inside)
        return (
            getting_in,
            _Stretch(self.turns_inside, dealt, self.taken_inside),
            steady,
        )

    @property
    def score(self) -> float:
        """What stepping inside is worth a turn, as a blow's score is
        (:attr:`rated_score`)."""
        return self.rated_score

    def rationale(self) -> str:
        """The forecast as the candidate prints it, ending in
        :attr:`score`."""
        text = f"Get inside {self.partner}'s {self.longer_weapon}: {self._entry_text()}"
        if math.isinf(self.turns_to_get_in):
            return f"{text} = {score_text(self.score)}"
        partner_fall = _falls_text(
            self.partner, self.partner_fatigue, self.turns_to_fell_partner
        )
        own_fall = _falls_text(
            self.figure, self.figure_fatigue, self.turns_until_felled
        )
        blow = self.blow_inside
        text += (
            f". Inside, {self.figure} strikes for {score_text(blow.score)} a turn"
            f"{_figure_note(blow.score, (blow,))}{self._answer_text()}. "
            f"So {partner_fall} and {own_fall}"
        )
        if self.damage_dealt == 0:
            return f"{text}: {self.figure} deals nothing = {score_text(self.score)}"
        return text + self._rate_text("stepping inside", "Fighting at weapon's length")

    def _entry_text(self) -> str:
        """The free attack, the turns it takes to get past it, and the damage
        taken meanwhile."""
        taken = f"{score_text(self.taken_getting_in)} taken"
        if self.free_strike is None:
            return (
                f"no free attack, as {self.partner} {self.no_free_strike}, so "
                f"inside this turn, {taken}"
            )
        strike = (
            f"the free attack, {self.free_strike.working()}, does damage and stops "
            f"them {score_text(self.stopped_chance)} of the time"
        )
        if math.isinf(self.turns_to_get_in):
            return f"{strike}, so never inside"
        return (
            f"{strike}, so inside in an expected 1 / "
            f"(1 - {score_text(self.stopped_chance)}) = "
            f"{score_text(self.turns_to_get_in)} turns, {taken} a turn until then"
        )

    def _answer_text(self) -> str:
        """What the enemy does about a figure inside its weapon."""
        taken = f"{score_text(self.taken_inside)} taken"
        if not self.partner_leaves:
            return f", {taken}"
        return (
            f", {taken}, until {self.partner} breaks away, P(escape) "
            f"{score_text(self.partner_escape_chance)}, in "
            f"{score_text(self.turns_inside)} turns; then one at weapon's length and "
            f"in again, so {score_text(self.steady_dealt)} dealt and "
            f"{score_text(self.steady_taken)} taken a turn over every "
            f"{score_text(self.cycle_turns)} turns"
        )


def _forecast_step_inside(
    state: BattleState,
    actor: CombatantState,
    target: CombatantState,
    adjacent: list[CombatantState],
) -> _StepInsideForecast:
    """Forecast the fight ``actor`` opens by stepping inside ``target``'s
    longer weapon (tarmar-studio #369).

    It tries each turn until it is in: every attempt draws the enemy's free
    strike, and one that does damage stops it
    (:func:`.combat_math.damaging_blow_chance`). It deals nothing meanwhile
    and takes the enemy's own action besides. Inside, each side has its blow
    in close (:func:`_blow_in_close`), where a long weapon strikes no one.
    ``adjacent`` are the enemies beside the actor, ``target`` among them; the
    others' blows are taken to land all the while.

    The enemy may break away instead of striking, and come out with its reach
    again. Which it does is taken to be whichever leaves stepping inside
    worth less, and not read off its own menu, whose break away would ask
    this forecast in turn.
    """
    no_free_strike = movement.why_no_free_strike(state, target, actor)
    free_strike, stopped_chance = None, 0.0
    if no_free_strike is None:
        numbers, _penalties = _rolled_numbers(
            target, combat_math.attack_numbers(target, actor), next_turn=True
        )
        stops = combat.applied_armour_stops(
            combat_math.stops_counted(actor),
            target.weapon.weapon_class,
            actor.armour_tier,
        )
        dice = combat_math.blow_damage_expression(target, target.weapon)
        free_strike = _d20_forecast(numbers, dice, stops)
        stopped_chance = round_score(
            combat_math.damaging_blow_chance(
                dice,
                stops,
                combat.hit_probability(numbers.target_number, numbers.bonus),
            )
        )
    blows = {
        enemy.combatant_id: _melee_blow_at(state, enemy, actor, next_turn=True)
        for enemy in adjacent
    }
    kept_out = blows[target.combatant_id]
    # An enemy yet to act when the figure gets in has its blow in close.
    getting_in = kept_out
    if kept_out is not None and not combat_math.acts_before(target, actor):
        getting_in = _swing_in_close(target, actor)
    stays = _StepInsideForecast(
        figure=actor.name,
        partner=target.name,
        figure_fatigue=_damage_to_fell(actor),
        partner_fatigue=_damage_to_fell(target),
        strike=_melee_blow_at(state, actor, target, next_turn=True),
        partner_blows=tuple(blow for blow in blows.values() if blow is not None),
        longer_weapon=target.weapon.name,
        free_strike=free_strike,
        no_free_strike=no_free_strike or "",
        stopped_chance=stopped_chance,
        blow_kept_out=0.0 if kept_out is None else kept_out.score,
        blow_getting_in=0.0 if getting_in is None else getting_in.score,
        others_blows=round_score(
            math.fsum(
                blow.score
                for enemy_id, blow in blows.items()
                if blow is not None and enemy_id != target.combatant_id
            )
        ),
        blow_inside=_blow_in_close(state, actor, target),
        partner_blow_inside=_blow_in_close(state, target, actor),
        partner_escape_chance=0.0,
        partner_acts_first=combat_math.acts_before(target, actor),
    )
    _now, escape_dexterity = _roll_dexterities(target)
    leaves = replace(
        stays, partner_escape_chance=round_score(four_d6_at_most(escape_dexterity))
    )
    # The same course for one that cannot get out.
    return min(stays, leaves, key=lambda course: course.score)


def _hth_strike_forecast(
    state: BattleState,
    actor: CombatantState,
    defender: CombatantState,
    *,
    next_turn: bool = False,
) -> tuple[Forecast, str]:
    """Forecast a standalone HTH strike (t): bare hands or a short weapon,
    +4. A figure holding another weapon drops it first, and strikes bare-handed.

    As :func:`_attack_forecast`: the bonus less the actor's penalties, the
    rationale naming them, ``next_turn`` without the off-balance this turn
    spends; and the expected damage takes a natural 20's extra damage roll,
    which the engine rolls for a strike as for a swing (tarmar-engine #56).
    """
    short = weapons.has_short_weapon(actor)
    # As it strikes, the weapon dropped: its shield may count again (#128).
    striker = (
        _holding(actor, weapons.bare_hands(actor))
        if weapons.holds_weapon_unusable_in_close(actor)
        else actor
    )
    numbers, penalties = _rolled_numbers(
        striker,
        combat_math.attack_numbers(
            striker,
            defender,
            ranged=False,
            weapon_class=None if short else "Striking",
            extra_situational=hexes.HTH_TO_HIT_BONUS,
            ignore_attacker_skill=not short,
            # The strike puts the pair in close before it is rolled, so a
            # long weapon parries none of it (tarmar-studio #369).
            defender_close=True,
        ),
        next_turn=next_turn,
    )
    damage_expression = (
        combat_math.blow_damage_expression(actor, actor.weapon)
        if short
        else combat_math.bare_handed_expression(actor)
    )
    stops = combat.applied_armour_stops(
        combat_math.stops_counted(defender),
        actor.weapon.weapon_class if short else "Striking",
        defender.armour_tier,
    )
    forecast = _d20_forecast(numbers, damage_expression, stops)
    reason = combat_math.hth_entry_reason(state, actor, defender)
    held = f"the {actor.weapon.name}" if short else "bare hands"
    if weapons.holds_weapon_unusable_in_close(actor):
        # Hand-to-hand needs free hands or a dagger in hand: the weapon is
        # dropped first, free (Spencer's rulings of 2026-12-08,
        # tarmar-engine #116).
        held += f", the {actor.weapon.name} dropped first"
    return forecast, (
        f"in close ({reason}) with {held}{_to_hit_less(penalties)}, "
        f"{forecast.working()}"
    )


@dataclass(frozen=True)
class _AttackFacts:
    """What decides which attacks a figure's menu holds, and whom each may be
    aimed at (tarmar-engine #90).

    The one reading of them. :func:`_score_options` builds the figure's own
    menu from these, and :func:`_melee_blow_at` and :func:`_shots_at` read
    an enemy's off the same, so what DEFEND and DODGE guard against is what
    the enemy's menu offers it and nothing else. Built by
    :func:`_attack_facts`.
    """

    #: In an armed enemy's front hex (:func:`.combat_math.is_engaged`).
    engaged: bool
    prone: bool
    #: In hand-to-hand, where the menu is the HTH table (tarmar-engine #19).
    in_hth: bool
    #: Held or holding: the menu is the hold's, aimed at its other figure
    #: (:func:`_grappled_decision`, :func:`_grappler_decision`).
    in_a_hold: bool
    #: Can make "Melee attack (non-missile)", options j and b
    #: (:func:`.weapons.has_melee_weapon`).
    has_melee_weapon: bool
    #: Has an enemy to charge and no missile weapon in hand.
    has_melee_target: bool
    #: Holds a missile or throwable weapon ready to loose
    #: (:func:`.weapons.can_shoot`).
    has_missile: bool
    #: Engaged with its One Last Shot to take (:func:`.weapons.has_last_shot`).
    has_last_shot: bool
    #: May make an HTH ATTACK (t) from outside hand-to-hand: an enemy an entry
    #: condition admits. A weapon in hand that is no dagger is dropped first
    #: (tarmar-engine #116).
    can_strike_hth: bool
    #: In hand-to-hand with a medium weapon in hand
    #: (:func:`.weapons.swings_in_close`), which it may swing at a
    #: partner at range zero, −4 to hit: ATTACK (j) on the HTH table's menu
    #: (Spencer's rulings of 2026-12-08, tarmar-engine #116).
    swings_in_close: bool
    #: The closest enemy, or ``None`` with none left.
    nearest: CombatantState | None
    #: The enemies beside the figure.
    adjacent_enemies: list[CombatantState]
    #: The enemies it is in hand-to-hand with, beside it
    #: (:func:`.movement.left_behind` of a v DISENGAGE); none out of it.
    hth_partners: list[CombatantState]
    #: The enemies an HTH entry condition admits (#823), whom an HTH ATTACK
    #: (t) may be aimed at; none for a beast, which has no hands.
    hth_targets: list[CombatantState]

    def letters(self, **other_facts: bool) -> list[str]:
        """The figure's legal options (:func:`.actions.legal_actions`):
        these facts, and whatever else the caller knows of the figure
        (``has_spells`` at the least)."""
        return actions.legal_actions(
            engaged=self.engaged,
            prone=self.prone,
            has_missile=self.has_missile,
            has_melee_target=self.has_melee_target,
            has_melee_weapon=self.has_melee_weapon,
            has_last_shot=self.has_last_shot,
            can_strike_hth=self.can_strike_hth,
            in_hth=self.in_hth,
            swings_in_close=self.swings_in_close,
            **other_facts,
        )

    @property
    def swing_targets(self) -> list[CombatantState]:
        """Whom an ATTACK (j) may be aimed at: in hand-to-hand its partners,
        at range zero; out of it every enemy beside it."""
        return self.hth_partners if self.in_hth else self.adjacent_enemies

    def attack_letters(self) -> frozenset[str]:
        """The attacks on the figure's menu: its melee blows
        (:data:`MELEE_BLOW_OPTIONS`) and its shots (:data:`SHOT_OPTIONS`).
        None for a figure in a hold, whose menu is the hold's."""
        if self.in_a_hold:
            return frozenset()
        return (MELEE_BLOW_OPTIONS | SHOT_OPTIONS) & frozenset(
            self.letters(has_spells=False)
        )

    def last_shot_targets(self) -> list[CombatantState]:
        """Whom ONE LAST SHOT (l) may be aimed at, lowest id first: the
        enemies beside the figure, or with none beside it the closest."""
        nearest = [] if self.nearest is None else [self.nearest]
        return sorted(
            self.adjacent_enemies or nearest,
            key=lambda other: other.combatant_id,
        )


def _attack_facts(state: BattleState, figure: CombatantState) -> _AttackFacts:
    """:class:`_AttackFacts` for ``figure`` on the board as it stands."""
    engaged = combat_math.is_engaged(state, figure)
    nearest = nearest_enemy(state, figure)
    # Beasts have no hands to grapple or strike in close with. Any HTH needs
    # one of "Entering Hand-to-Hand"'s conditions against its target (#823).
    hth_targets = [] if figure.is_beast else _hth_targets(state, figure)
    in_hth = movement.in_hand_to_hand(state, figure)
    return _AttackFacts(
        engaged=engaged,
        prone=figure.prone,
        in_hth=in_hth,
        in_a_hold=hexes.figure_locked_by_grapple(figure.grappled_by, figure.grappling),
        has_melee_weapon=weapons.has_melee_weapon(figure),
        has_melee_target=nearest is not None and not figure.weapon.is_missile,
        has_missile=weapons.can_shoot(figure),
        has_last_shot=engaged and weapons.has_last_shot(figure),
        can_strike_hth=bool(hth_targets),
        swings_in_close=in_hth and weapons.swings_in_close(figure),
        nearest=nearest,
        adjacent_enemies=[
            other
            for other in state.enemies_of(figure)
            if combat_math.figures_adjacent(figure, other)
        ],
        hth_partners=movement.left_behind(state, figure, actions.HTH_DISENGAGE_OPTION)
        if in_hth
        else [],
        hth_targets=hth_targets,
    )


def _is_among(figure: CombatantState, figures: list[CombatantState]) -> bool:
    """Is ``figure`` one of ``figures``, by its id?"""
    return any(other.combatant_id == figure.combatant_id for other in figures)


def _melee_blow_at(
    state: BattleState,
    striker: CombatantState,
    target: CombatantState,
    *,
    next_turn: bool = False,
) -> Forecast | None:
    """The non-ranged blow ``striker``'s menu would aim at ``target``, an
    enemy beside it, this turn; ``None`` when it holds none, and for a
    target not beside it (tarmar-engine #90).

    Read off the facts the striker's own menu is built from
    (:class:`_AttackFacts`), and priced as that menu prices it: an ATTACK
    (j), or for a striker not engaged a CHARGE ATTACK (b), by
    :func:`_attack_forecast`, at range zero at a partner in hand-to-hand
    (tarmar-engine #116); an HTH ATTACK (t) at an enemy an entry
    condition admits, by :func:`_hth_strike_forecast`, unless it would drop
    a weapon the AI keeps out of close (:func:`_ai_keeps_its_weapon`). A
    figure with a swing
    and a strike in close to choose between makes one of them, and the one
    forecasting more is returned.

    A CHARGE ATTACK from further off, whose jog would end beside the target,
    is on the striker's menu and is not read here: the one reader,
    :func:`_incoming_melee_blows`, counts the enemies beside a figure.

    It does not ask the striker's :func:`choose_option`, whose DEFEND would
    ask the target's in turn.

    Args:
        state: The board as it stands.
        striker: The figure whose menu is read.
        target: An enemy of the striker's.
        next_turn: Price it as a turn still to come would, an off-balance
            owed this turn spent.

    Returns:
        The blow's forecast, as the striker's menu carries it.
    """
    facts = _attack_facts(state, striker)
    letters = facts.attack_letters()
    blows: list[Forecast] = []
    if letters & SWING_OPTIONS and _is_among(target, facts.swing_targets):
        blows.append(
            _attack_forecast(striker, target, ranged=False, next_turn=next_turn)[0]
        )
    if (
        "t" in letters
        and _is_among(target, facts.hth_targets)
        and not _ai_keeps_its_weapon(striker, in_hth=facts.in_hth)
    ):
        blows.append(
            _hth_strike_forecast(state, striker, target, next_turn=next_turn)[0]
        )
    return max(blows, key=lambda blow: blow.score, default=None)


def _shots_at(
    state: BattleState, shooter: CombatantState, target: CombatantState
) -> tuple[float, Forecast] | None:
    """The damage the shots ``shooter``'s menu may aim at ``target`` this
    turn forecast, with the forecast of one shot, which DODGE's rationale
    reads where the damage comes from (tarmar-engine #119); or ``None`` when
    its menu holds no shot at it (tarmar-engine #90).

    Read off :class:`_AttackFacts` as :func:`_melee_blow_at` is: a MISSILE
    ATTACK (f), which may be aimed at any enemy, or a ONE LAST SHOT (l) at
    one of :meth:`_AttackFacts.last_shot_targets`. A weapon not loaded, a
    last shot spent, an engaged archer with none, and a figure prone, in
    hand-to-hand or in a hold have neither. The damage is the shot's own
    forecast, as the shooter's menu prints it (:func:`_attack_forecast`),
    and for a MISSILE ATTACK every shot of the turn's loosing
    (:func:`_missile_damage`).

    Only a missile weapon in hand counts. A hand weapon its holder may throw
    (a dagger, a spear) puts MISSILE ATTACK on the menu too, and is left
    out, as it was while DODGE was a flat score for each enemy counted:
    three spearmen who will never throw outscored every MOVE and CHARGE and
    a fight of teams in plate stood still. Counting a throw by its forecast
    is tarmar-engine #100.

    Args:
        state: The board as it stands.
        shooter: The figure whose menu is read.
        target: An enemy of the shooter's.
    """
    if not shooter.weapon.is_missile:
        return None
    facts = _attack_facts(state, shooter)
    letters = facts.attack_letters()
    looses = "f" in letters
    if not looses and not (
        "l" in letters and _is_among(target, facts.last_shot_targets())
    ):
        return None
    shot = _attack_forecast(shooter, target, ranged=True)[0]
    if looses:
        volley, _kept_up = _missile_damage(
            shooter.weapon, shooter.adjusted_dexterity, shot.score
        )
        return volley, shot
    return shot.score, shot


def choose_option(
    state: BattleState,
    actor: CombatantState,
    magic: MagicRules | None = None,
    *,
    every_target: bool = False,
) -> Decision:
    """Score the actor's legal options and choose the best.

    ``magic`` is the profile's injected magic rules (:mod:`.magic`). With
    Channel rules in them, a cast past the actor's Channel for its spell is
    withdrawn from the menu (:func:`_within_channel`). With Push rules, every
    cast left on the menu gains its pushed variants, up to the Channel, for a
    player to choose; the AI does not push (:func:`_push_candidates`). With
    Borrowing rules, a cast or pushed cast the actor cannot afford is offered
    as a borrowing variant, for a player; the AI does not borrow
    (:func:`_borrow_candidates`). With Runaway rules, a Runaway the actor
    may anchor is offered, and the AI always anchors its own
    (:func:`_anchor_candidates`). With Counterspell rules, a cast pressing a
    countered spell again is flagged and left to a player
    (:func:`_mark_escalations`), and a counter against each enemy that
    could cast this turn is offered, for a player (:func:`_counter_candidates`);
    the AI neither counters nor escalates. With True Magic rules, a figure
    with a level in the True skill is offered a True cast of each spell it
    may True cast, for a player, and the workings it may begin to craft,
    which the AI weighs too (:func:`_cast_candidates`); a figure with a craft
    standing is offered its continuation (:func:`_score_options`). A figure
    a Game Master has lifted
    Channel, Push's own cap or the counter bounds for
    (``CombatantState.lifted_magic_bounds``) is offered the wider amounts;
    every other figure's menu is unchanged. A caller driving the engine with this
    policy passes the same rules the profile carries, e.g.
    ``functools.partial(choose_option, magic=rules)``: the engine refuses a
    cast past the Channel, so a menu built without them can offer one it
    will not run.

    ``every_target`` is the menu a person aims (tarmar-engine #21). The AI
    aims each attack and each damaging cast at one enemy; this menu also
    offers it at every other enemy the option may legally be aimed at, each
    priced and explained by the code that prices the AI's own (its score,
    rationale and :attr:`Candidate.forecast`), right after the AI's own
    target: ATTACK (j) and ONE LAST SHOT (l) at each adjacent enemy, CHARGE
    (b, and its yielded variant) at each enemy its jog ends beside, MISSILE
    (f) at each active enemy, an HTH strike (t) and ATTEMPT HTH (o) at each
    enemy an entry condition admits, and a damaging cast at each active
    enemy, with its pushed, borrowing and escalated variants. ``chosen`` is
    the AI's own choice, unchanged, and is one of the candidates. A figure
    in a grapple keeps its fixed menu, but for its casts.
    """
    counters = [] if magic is None else _counter_candidates(state, actor, magic)
    bursts = _BurstWorths(state, actor)
    decision = _menu(state, actor, magic, every_target, counters, bursts)
    if every_target:
        # The AI's choice is made on its own menu, so an option it aims
        # elsewhere can never displace it, whatever it scores.
        decision.chosen = _the_ais_choice(
            decision.candidates,
            _menu(state, actor, magic, False, counters, bursts).chosen,
        )
    return decision


def _menu(
    state: BattleState,
    actor: CombatantState,
    magic: MagicRules | None,
    every_target: bool,
    counters: list[Candidate],
    bursts: _BurstWorths,
) -> Decision:
    """The menu :func:`choose_option` returns, its choice the AI's own but
    with ``every_target``, the counters it is handed appended last.

    The counters (:func:`_counter_candidates`) aim at casters, not at the
    targets ``every_target`` widens, so :func:`choose_option` works them out
    once and hands the same list to the every-target menu and to the AI's
    own menu it takes the choice from (tarmar-engine #87). So with
    ``bursts``, which both menus weigh.
    """
    decision = _score_options(
        state, actor, every_target=every_target, magic=magic, bursts=bursts
    )
    if magic is not None and magic.channel is not None:
        decision = _within_channel(actor, decision, magic)
    if magic is not None and magic.push is not None:
        decision.candidates.extend(
            _push_candidates(actor, decision.candidates, magic, magic.push)
        )
    if magic is not None and magic.borrowing is not None:
        decision.candidates.extend(
            _borrow_candidates(
                state, actor, magic, magic.borrowing, every_target, bursts
            )
        )
    if magic is not None and magic.counterspell is not None:
        _mark_escalations(actor, decision, magic)
    if magic is not None:
        anchors = _anchor_candidates(state, actor, magic)
        decision.candidates.extend(anchors)
        own = next(
            (
                candidate
                for candidate in anchors
                if candidate.anchor_target == actor.combatant_id
            ),
            None,
        )
        if own is not None:
            decision.chosen = own
        decision.candidates.extend(counters)
    if movement.in_hand_to_hand(state, actor):
        _note_the_weapon_dropped_to_cast(actor, decision.candidates)
    return decision


def _the_ais_choice(candidates: list[Candidate], chosen: Candidate) -> Candidate:
    """The candidate on the every-target menu that is the AI's own choice.

    Both menus are built by the same code, so the AI's choice is on the wider
    one, field for field, ahead of every option aimed elsewhere.

    Raises:
        LookupError: the wider menu lacks it, which would be a policy bug.
    """
    for candidate in candidates:
        if candidate == chosen:
            return candidate
    raise LookupError(
        f"the every-target menu lacks the AI's choice {chosen.letter} "
        f"at {chosen.target_id}"
    )


def _is_mage(actor: CombatantState, magic: MagicRules | None) -> bool:
    """A spell known, a spell skill recorded, or a level in the True skill
    the injected rules name (:meth:`.magic.MagicRules.true_level`)."""
    return bool(actor.spells or actor.spell_skill_levels) or (
        magic is not None and magic.true_level(actor) > 0
    )


def _is_generic_counter(key: str) -> bool:
    """Is the key a generic counter's, which is learned and never cast? A
    key the catalog does not hold is none: the cast letter refuses it where
    it always did, and nothing here asks sooner."""
    spell = SPELLS.get(key)
    return spell is not None and spell.generic_counter


def _has_castings(actor: CombatantState, magic: MagicRules | None) -> bool:
    """Has the figure anything to cast: a spell it knows that can be cast
    (any but a generic counter, which is learned and never cast), or a level
    in the True skill, which lets it craft a working with no spell known?

    Narrower than :func:`_is_mage`: a figure whose only spell is a generic
    counter is a mage, who may counter and anchor, with nothing to cast.
    """
    if any(not _is_generic_counter(key) for key in actor.spells):
        return True
    return magic is not None and magic.true_level(actor) > 0


def _may_cast(
    actor: CombatantState, magic: MagicRules | None, beyond_purse: bool
) -> bool:
    """May the actor's menu offer a cast at all: something to cast
    (:func:`_has_castings`) and mana to begin it with, or, ``beyond_purse``,
    the borrowing to begin it on? The gate the cast letters stand behind
    (:func:`_score_options`); which casts they offer is the menu's to say.
    """
    return (actor.mana > 0 or beyond_purse) and _has_castings(actor, magic)


def _prone_without_a_cast(figure: CombatantState) -> bool:
    """Is the figure down with no cast letter on its menu: prone, and in
    neither a grapple nor hand-to-hand, which :func:`.actions.legal_actions`
    asks first? Hand-to-hand is read off the figure's own record of its
    partners, as it began the turn, so a partner who has stepped away since
    leaves it named rather than dropped."""
    return (
        figure.prone
        and not figure.hth_with
        and not hexes.figure_locked_by_grapple(figure.grappled_by, figure.grappling)
    )


# The options whose action a counter meets: a cast, or a craft, whose
# working's completion is opposed as a cast is (tarmar-engine #79).
_MET_BY_A_COUNTER: frozenset[str] = actions.CAST_OPTIONS | {actions.CRAFT_OPTION}


def _may_be_countered(
    state: BattleState, caster: CombatantState, magic: MagicRules
) -> bool:
    """May a counter name this figure as the caster it opposes: could a cast
    of its, or a working it sets off, meet the counter this turn
    (tarmar-engine #79, #87)?

    A counter meets a cast, or a working's completion, and lapses, its mana
    spent, with neither, so it names only a figure with one still open to it
    this turn. A figure that has chosen its action already is not named
    unless the action is a cast, or a craft action that takes its working's
    last turn (:func:`_craft_action_sets_off`). Beyond that a figure is
    named when a craft stands on it whose continuation would set it off, or
    when a cast its own menu builds would meet the counter
    (:func:`_castings_open`): a cast it can pay for, within its Channel, or
    a working it may begin that goes off the turn it is begun.

    Two places it stands are read off its own fields, as its menu reads
    them (:func:`.actions.legal_actions`). In a grapple, either side of it,
    only a spell known at Spell Mastery 3 is cast
    (:func:`_mastery_three_casts`). Prone, out of a grapple and out of
    hand-to-hand, it has no cast letter, only STAND UP, so it is not named
    (:func:`_prone_without_a_cast`).

    Hand-to-hand is not asked beyond that: its partner may disengage between
    the counter's choice and the caster's, so a figure in it now may cast or
    not by then. What it holds (its spells, purse, debt, Channel and craft)
    is read as it stands when the counter is offered. A figure with
    something to cast and the mana or debt room to begin it
    (:func:`_may_cast`) that knows a key the catalog does not hold is named,
    and none of its spells is looked up: its own cast letter refuses the key
    where it always did.
    """
    if caster.chosen_letter:
        chosen = actions.base_option(caster.chosen_letter)
        if chosen not in _MET_BY_A_COUNTER:
            return False
        if chosen == actions.CRAFT_OPTION:
            return _craft_action_sets_off(caster, caster.chosen_spell, magic)
    if caster.crafting is not None and _craft_action_sets_off(
        caster, caster.crafting.spell_key, magic
    ):
        # A prone figure may continue its craft beside STAND UP; no craft
        # stands in a grapple, which ends one.
        return True
    if _prone_without_a_cast(caster):
        return False
    borrowing = magic.borrowing
    beyond_purse = borrowing is not None and borrowing.leaves_room(caster.debt)
    if not _may_cast(caster, magic, beyond_purse):
        return False
    if any(key not in SPELLS for key in caster.spells):
        return True
    return any(
        actions.base_option(casting.letter) in actions.CAST_OPTIONS
        or _craft_action_sets_off(caster, casting.spell_key, magic)
        for casting in _castings_open(state, caster, magic, beyond_purse)
    )


def _craft_action_sets_off(
    caster: CombatantState, spell_key: str, magic: MagicRules
) -> bool:
    """Would a craft action on this working take its last turn this turn, so
    it goes off at the end of the Actions phase, where a counter meets it
    (tarmar-engine #87)?

    The continuation of the craft standing on the caster does when one turn
    is left to it (:meth:`.magic.TrueMagicRules.turns_left`) and its share
    can be paid (:meth:`.magic.TrueMagicRules.share_payable`); a craft begun
    now does when its working takes a single turn, paid as the menu that
    offers it pays it.

    With no True Magic rules injected the working cannot be named, so it is
    taken to go off and nothing of it is looked up: the caster's own menu
    refuses the craft where it always did (:func:`_score_options`).

    Raises:
        KeyError: for a key that is not a working the rules build.
    """
    true_magic = magic.true_magic
    if true_magic is None:
        return True
    craft = caster.crafting
    if craft is not None and craft.spell_key == spell_key:
        return true_magic.turns_left(craft) == 1 and true_magic.share_payable(
            craft, caster.mana
        )
    working = true_magic.working_from_key(spell_key)
    return true_magic.turns_for(working.level) == 1


def _castings_open(
    state: BattleState,
    caster: CombatantState,
    magic: MagicRules,
    beyond_purse: bool,
) -> list[Candidate]:
    """The casts and the new crafts the caster's own menu offers it this
    turn wherever a cast is offered, plain and unpriced, as a counter may
    meet them (tarmar-engine #87).

    Listed by the enumerations its menu builds them from: the spells a cast
    letter casts (:func:`_spells_cast`) where one is open to it
    (:func:`_open_to`), and the workings it may begin (:func:`_craft_keys`);
    in a grapple only those :func:`grapple_allows_casting` lets it make, as
    :func:`_mastery_three_casts` keeps (hand-to-hand is not asked,
    :func:`_may_be_countered`); with ``beyond_purse`` (Borrowing rules that
    leave it debt room), past the purse as well, as
    :func:`_borrow_candidates` lists them. Then trimmed as the menu trims
    them: past the Channel the kind of magic counts
    (:func:`_within_channel`), and past what it can pay for, from its purse
    or by borrowing (:func:`_affordable`). Nothing is priced: each is a bare
    candidate carrying its letter, spell key and whether it is a True cast.
    Pushing adds no casting a plain one does not stand for, so none is
    listed. Nor is the menu's aiming asked (a damaging cast or working is
    offered only with an enemy to aim at): a counter names only an enemy of
    the counterer's, enmity runs both ways and a spell has no range, so the
    counterer is always there to be aimed at.
    """
    castings = [
        Candidate("r", "", 0.0, "", spell_key=spell.key, true_cast=as_true is not None)
        for spell, as_true in _spells_cast(caster, magic)
        if _open_to(state, caster, spell, beyond_purse)
    ]
    true_magic = _true_magic_for(caster, magic)
    if true_magic is not None:
        castings += [
            Candidate(actions.CRAFT_OPTION, "", 0.0, "", spell_key=key)
            for key in _craft_keys(caster, magic, true_magic, beyond_purse)
        ]
    if hexes.figure_locked_by_grapple(caster.grappled_by, caster.grappling):
        castings = [
            casting
            for casting in castings
            if grapple_allows_casting(caster, casting.spell_key)
        ]
    if castings:
        castings = _within_channel(
            caster, Decision(chosen=castings[0], candidates=castings), magic
        ).candidates
    return [
        casting
        for casting in castings
        if casting.spell_key and _affordable(caster, casting, magic)
    ]


def _affordable(actor: CombatantState, casting: Candidate, magic: MagicRules) -> bool:
    """Can the actor pay for this plain casting this turn: its cost from the
    purse, or with Borrowing rules that leave it debt room, within the
    borrowing ceiling (:func:`_borrowing_bounds`), as the borrowing
    variant :func:`_borrow_candidates` would offer?"""
    spell = spell_for(casting.spell_key, magic)
    if spell.level <= actor.mana:
        return True
    borrowing = magic.borrowing
    if borrowing is None or not borrowing.leaves_room(actor.debt):
        return False
    kind = magic.cast_kind(spell, true_cast=casting.true_cast)
    _bound, ceiling = _borrowing_bounds(actor, magic, borrowing, spell, kind)
    return spell.level <= ceiling


def _continues_craft(actor: CombatantState, candidate: Candidate) -> bool:
    """Is the candidate the continuation of the craft the actor has
    standing: the craft option, while a craft stands?

    A continuation takes no pushed or borrowing variant
    (:func:`_push_candidates`, :func:`_borrow_candidates`): the craft's push
    and borrowing were fixed when it began and ride on the continuation
    itself (house reading ``craft_fixes_push_and_borrow_at_the_start``), and
    the engine refuses a craft option that differs from the craft. Nor does
    it answer to Channel again (:func:`_within_channel`).
    """
    return candidate.letter == actions.CRAFT_OPTION and actor.crafting is not None


def _press_note(contest: ContestState, spell: Spell) -> str:
    """What casting a countered spell again is, as a rationale opens."""
    return (
        f"Press the countered {spell.name} again (countered {contest.turns} "
        "time(s)), paying again for another opposed roll"
    )


def _mark_escalations(
    actor: CombatantState, decision: Decision, magic: MagicRules
) -> None:
    """Flag every cast that presses the actor's countered spell again.

    A cast of the contest's spell at the contest's target escalates
    (tarmar-engine #31): the caster pays again for another opposed roll. Each
    such cast, pushed and borrowing variants included, is marked
    ``escalate`` and scored :data:`PLAYER_ONLY_SCORE`, for a player; the AI
    does not escalate (house reading ``ai_neither_counters_nor_escalates``),
    so when it had chosen one it takes the best of the rest by the rule it
    chose with (:func:`_first_of_the_best`). Any other choice ends the contest
    when the engine records it. A contest over a cast aimed at a hex marks
    nothing, since the menu aims no cast at a hex; a player presses it by
    aiming at the same hex again, which :func:`aimed_at_hex` marks.
    """
    contest = actor.contest
    if contest is None:
        return
    spell = spell_for(contest.spell_key, magic)
    for candidate in decision.candidates:
        if candidate.spell_key != contest.spell_key or not same_recipient(
            actor, candidate.target_id, contest.target_id
        ):
            continue
        candidate.escalate = True
        candidate.score = PLAYER_ONLY_SCORE
        candidate.rationale = (
            f"{_press_note(contest, spell)}; {candidate.rationale}; the AI does "
            f"not escalate = {score_text(PLAYER_ONLY_SCORE)}"
        )
    if not decision.chosen.escalate:
        return
    others = [candidate for candidate in decision.candidates if not candidate.escalate]
    decision.chosen = _first_of_the_best(others)


def _counter_candidates(
    state: BattleState, actor: CombatantState, magic: MagicRules
) -> list[Candidate]:
    """The counters the actor may declare (tarmar-engine #31); none with no
    Counterspell rules in ``magic``.

    A mage (:func:`_is_mage`) counters a named enemy caster, not a chosen
    cast (house reading ``counter_names_a_caster``): for each enemy a
    counter may name (:func:`_may_be_countered`: one that could cast this
    turn, so the counter can meet a cast), one candidate per
    commitment the actor can afford
    (:meth:`.magic.CounterspellRules.commitments`), whether or not that
    caster has chosen its action yet, so a defender that chooses first
    counters blind. The counter opposes that caster's cast this turn
    whatever its target, and lapses, its mana spent, if no cast comes. The
    rationale names the cast when the caster has already chosen one.
    Scored :data:`PLAYER_ONLY_SCORE` and
    appended last, for a player; the AI does not counter (house reading
    ``ai_neither_counters_nor_escalates``). The rationale names the bonus the
    commitment buys on the opposed roll, less the injury band the defender's
    roll takes; and, with a familiarity bonus injected, what the defender
    knows of its own (:func:`_familiarity_note`). A figure whose counter
    bounds a Game Master has lifted is
    offered every commitment from nothing to its whole purse.
    """
    counterspell = magic.counterspell
    if counterspell is None or not _is_mage(actor, magic):
        return []
    bounds_lifted = bound_lifted(actor, COUNTER_BOUNDS)
    candidates: list[Candidate] = []
    injury, _off_balance = action_roll_penalties(actor)
    attribute = attribute_score(actor, counterspell.opposed_attribute)
    commitments = counterspell.commitments(actor.mana, bounds_lifted=bounds_lifted)
    if not commitments:
        # Nothing it can commit: no enemy's cast is looked up for a note.
        return candidates
    for caster in state.enemies_of(actor):
        if not _may_be_countered(state, caster, magic):
            continue
        chosen_cast = _chosen_cast(caster, magic)
        familiarity = _familiarity_note(actor, chosen_cast, magic)
        for mana in commitments:
            bonus = counterspell.bonus_for(mana)
            candidates.append(
                Candidate(
                    actions.COUNTER_OPTION,
                    f"{actions.option_name(actions.COUNTER_OPTION)} "
                    f"{caster.name} ({mana} MANA)",
                    PLAYER_ONLY_SCORE,
                    f"{_counter_note(caster, chosen_cast)}: "
                    f"commit {mana} mana ({actor.mana - mana} left) for "
                    f"{bonus:+d} on the opposed roll {counterspell.opposed_dice} "
                    f"+ {counterspell.opposed_attribute} {attribute} less "
                    f"{injury} injury{familiarity}; the AI does not counter = "
                    f"{score_text(PLAYER_ONLY_SCORE)}",
                    target_id=caster.combatant_id,
                    counter_mana=mana,
                    lifted_bounds=counterspell.lifted_bounds_passed(mana),
                )
            )
    return candidates


def _chosen_cast(caster: CombatantState, magic: MagicRules) -> Spell | None:
    """The spell a caster has chosen to cast this turn, as far as the menu
    knows, or ``None``: it has chosen nothing yet, or something other than a
    cast. A craft is no cast: the menu says nothing of one in progress."""
    if actions.base_option(caster.chosen_letter) not in actions.CAST_OPTIONS:
        return None
    return spell_for(caster.chosen_spell, magic)


def _counter_note(caster: CombatantState, chosen_cast: Spell | None) -> str:
    """What a counter against this caster meets, as far as the menu knows:
    the cast it has chosen (:func:`_chosen_cast`), or that it has chosen
    none yet."""
    if chosen_cast is None:
        return f"Oppose whatever {caster.name} casts this turn (not yet known)"
    pressed = (
        f", pressed again after {caster.contest.turns} counter(s)"
        if caster.contest is not None
        else ""
    )
    return f"Oppose {caster.name}'s {chosen_cast.name}{pressed}"


def _familiarity_note(
    defender: CombatantState, chosen_cast: Spell | None, magic: MagicRules
) -> str:
    """What a counter's forecast adds for the defender's own familiarity
    with the spell it opposes (tarmar-engine #77): ", and +6 for familiarity
    (spell level 2)".

    A defender knows its own familiarity, so the forecast counts it. Against
    a cast the caster has chosen it is the level the engine will add
    (:meth:`.magic.CounterspellRules.defender_familiarity`), with what that
    level rests on. Against a cast not yet known it is the least the engine
    can add whatever is cast, which is the defender's level in the True
    skill: its level in a spell and its generic counter count only against
    the spells they reach. The caster's own familiarity is no part of the
    forecast: the defender counters it blind.

    "" with no familiarity bonus injected, when nothing reads either side's
    familiarity, and where the bonus is nothing.

    Raises:
        KeyError: with a familiarity bonus injected, for a spell the
            defender knows that the catalog does not hold.
    """
    counterspell = magic.counterspell
    if counterspell is None or not counterspell.counts_familiarity:
        return ""
    true_level = magic.true_level(defender)
    if chosen_cast is None:
        level, source, least = true_level, FamiliaritySource.TRUE, "at least "
    else:
        level, source = counterspell.defender_familiarity(
            defender, chosen_cast, true_level
        )
        least = ""
    bonus = counterspell.familiarity_bonus(level)
    if bonus <= 0 or source is None:
        return ""
    whatever = ", whatever is cast" if chosen_cast is None else ""
    return (
        f", and {least}{bonus:+d} for familiarity ({source.value} level "
        f"{level}){whatever}"
    )


def _anchor_candidates(
    state: BattleState, actor: CombatantState, magic: MagicRules
) -> list[Candidate]:
    """The Runaways the actor may anchor (tarmar-engine #30); none with no
    Runaway rules in ``magic``.

    Its own, when one is running: scored :data:`OWN_RUNAWAY_ANCHOR_SCORE`,
    and :func:`_menu` makes it the AI's choice. Another living
    combatant's, when the actor is a mage (:func:`_is_mage`) and has the
    mana the helper pays: scored
    :data:`PLAYER_ONLY_SCORE`, for a player; the AI anchors only its own
    (house reading ``ai_anchors_only_itself``). The rationale gives the
    anchor roll's target as the engine will roll it. A Runaway may be a
    working's, so each is named through :func:`.magic.spell_for`.
    """
    runaway = magic.runaway
    if runaway is None:
        return []
    candidates: list[Candidate] = []
    if actor.runaway is not None:
        spell = spell_for(actor.runaway.spell_key, magic)
        candidates.append(
            Candidate(
                ANCHOR_OPTION,
                f"Anchor {spell.name}",
                OWN_RUNAWAY_ANCHOR_SCORE,
                f"{spell.name} has fed on {actor.name} for "
                f"{actor.runaway.turns_running} turn(s): "
                f"{_anchor_note(actor, runaway.self_anchor)}; the only way to "
                f"stop it, so the AI always anchors its own = "
                f"{score_text(OWN_RUNAWAY_ANCHOR_SCORE)}",
                target_id=actor.combatant_id,
                anchor_target=actor.combatant_id,
            )
        )
    if not _is_mage(actor, magic):
        return candidates
    for caster in state.combatants:
        if caster is actor or not caster.alive or caster.runaway is None:
            continue
        cost = runaway.helper_cost(caster.runaway.original_cost)
        if actor.mana < cost:
            continue
        spell = spell_for(caster.runaway.spell_key, magic)
        candidates.append(
            Candidate(
                ANCHOR_OPTION,
                f"Anchor {caster.name}'s {spell.name}",
                PLAYER_ONLY_SCORE,
                f"Pay {cost} mana ({actor.mana - cost} left): "
                f"{_anchor_note(actor, runaway.helper_anchor)}; the AI anchors "
                f"only its own = {score_text(PLAYER_ONLY_SCORE)}",
                target_id=caster.combatant_id,
                anchor_target=caster.combatant_id,
            )
        )
    return candidates


def _anchor_note(actor: CombatantState, rule: RollUnderRule) -> str:
    """An anchor roll as the menu prints it: less the injury band and an
    owed off-balance penalty, as the engine takes them
    (:func:`action_roll_penalties`)."""
    injury, off_balance = action_roll_penalties(actor)
    attribute = attribute_score(actor, rule.attribute)
    target = attribute - injury - off_balance
    return (
        f"anchor roll {rule.dice} ≤ {rule.attribute} {attribute} less "
        f"{injury} injury and {off_balance} off-balance = {target}"
    )


def _within_channel(
    actor: CombatantState, decision: Decision, magic: MagicRules
) -> Decision:
    """The decision less every cast the actor's Channel does not allow.

    A cast is withheld when its spell costs more than the actor's Channel
    for it (:meth:`.magic.MagicRules.cast_within_channel`, the engine's own
    test; unless a Game Master has lifted Channel for the actor: the cast is
    then kept, carries :data:`~.magic.CHANNEL` in
    :attr:`Candidate.lifted_bounds` and its rationale names the Channel it
    passes), or when the Channel rules give the spell no kind of magic (the
    engine would refuse either), and :attr:`Decision.withheld` says why, once
    per spell and kind of magic. The withheld casts leave the player's menu
    and the AI's choice
    alike. When the AI had chosen one, it takes the best of what remains by
    the rule it chose with (:func:`_first_of_the_best`).

    Only a kind of magic that counts the cost
    (:attr:`.magic.ChannelDerivation.counts_cost`) withholds a cast for its
    Channel, so the withheld line names the cost: for a kind that leaves it
    out the cost always fits, and a cast here pushes nothing.

    The Channel is the one the casting names
    (:meth:`.magic.MagicRules.cast_kind`): a True cast's and a working's by
    the True kind, any other cast's by its spell's own. So a recipe cast and
    a True cast of one spell are judged apart, each keeps its own withheld
    line, and a True cast's says it is one. A working the actor begins to
    craft is held as a cast is. The continuation of a craft that stands
    (:func:`_continues_craft`) is never withheld: the craft answered to
    Channel when it began and the engine does not ask again. It carries the
    bounds its craft action will report.

    The MOVE fallback for a menu left empty is defensive: every menu
    :func:`_score_options` builds holds an option that is not a cast (DODGE,
    the engaged options, standing up, Struggle Free), so ``choose_option``
    never empties one. It is probed directly.

    With no Channel rules in ``magic`` the decision comes back unchanged.
    """
    channel = magic.channel
    if channel is None:
        return decision
    kept: list[Candidate] = []
    withheld: dict[tuple[str, str | None], str] = {}
    for candidate in decision.candidates:
        if not candidate.spell_key:
            kept.append(candidate)
            continue
        spell = spell_for(candidate.spell_key, magic)
        kind = magic.cast_kind(spell, true_cast=candidate.true_cast)
        if _continues_craft(actor, candidate):
            candidate.lifted_bounds = magic.lifted_bounds_passed(
                actor, spell, candidate.push_mana, kind=kind
            )
            kept.append(candidate)
            continue
        named = f"{spell.name} as a True cast" if candidate.true_cast else spell.name
        try:
            actor_channel = channel.channel_for(actor, spell, kind)
            within = magic.cast_within_channel(actor, spell, kind=kind)
        except ChannelUnclassifiedSpell as unclassified:
            withheld.setdefault((spell.key, kind), f"{named} withheld: {unclassified}")
            continue
        if not within:
            withheld.setdefault(
                (spell.key, kind),
                f"{named} withheld: it costs {spell.level} mana, past "
                f"{actor.name}'s Channel {actor_channel} for it",
            )
            continue
        candidate.lifted_bounds = magic.lifted_bounds_passed(actor, spell, kind=kind)
        if CHANNEL in candidate.lifted_bounds:
            candidate.rationale = (
                f"{candidate.rationale}; {spell.level} mana, "
                f"{_channel_note(actor, spell, 0, actor_channel, magic, kind)}"
            )
        kept.append(candidate)
    reasons = list(withheld.values())
    if any(candidate is decision.chosen for candidate in kept):
        return Decision(chosen=decision.chosen, candidates=kept, withheld=reasons)
    if not kept:
        kept = [Candidate("a", "MOVE", 0.0, "Nothing else is legal")]
    return Decision(chosen=_first_of_the_best(kept), candidates=kept, withheld=reasons)


def _push_candidates(
    actor: CombatantState,
    candidates: list[Candidate],
    magic: MagicRules,
    push: PushRules,
) -> list[Candidate]:
    """The pushed variant of each cast on the menu, one per affordable amount.

    With Channel rules, no variant takes the casting past what the actor's
    Channel for the spell lets it take (:meth:`.magic.MagicRules.
    channel_bound`: the Channel, plus the cost for a kind of magic that
    leaves the cost out), and each names that Channel; Push's own
    optional cap still applies beneath it. Either bound a Game Master has
    lifted for the actor does not apply, and a variant past it says so
    (:func:`_push_note`) and carries it in :attr:`Candidate.lifted_bounds`.

    Scored :data:`PLAYER_ONLY_SCORE` and appended last, so they never displace
    the AI's choice: pricing a push needs the spell-by-spell payoff, and the
    AI keeps to the plain cast. The rationale gives the Control Roll's target
    as the engine will roll it: less the injury band (the Tarmar profile's,
    the only one Push runs under) and an owed off-balance penalty. A spell
    the rules give no push effect gets no pushed variant.

    A True cast and a working the actor begins to craft are pushed as a cast
    is, within the Channel their casting names
    (:meth:`.magic.MagicRules.cast_kind`), and the note names what the
    pushed casting drains (:func:`_drain_of`). Each variant is the candidate
    it varies with only the push changed, so it stays the True cast or the
    craft that candidate is. The continuation of a craft that stands takes
    none (:func:`_continues_craft`).
    """
    pushed: list[Candidate] = []
    cap_lifted = bound_lifted(actor, PUSH_CAP)
    for candidate in candidates:
        if (
            not candidate.spell_key
            or candidate.push_mana
            or _continues_craft(actor, candidate)
        ):
            continue
        spell = spell_for(candidate.spell_key, magic)
        kind = magic.cast_kind(spell, true_cast=candidate.true_cast)
        channel = magic.channel_for(actor, spell, kind)
        bound = magic.channel_bound(actor, spell, kind=kind)
        room = push.push_room(spell, actor.mana, bound, cap_lifted=cap_lifted)
        for extra_mana in range(1, room + 1):
            passed = magic.lifted_bounds_passed(actor, spell, extra_mana, kind=kind)
            note = _push_note(
                actor, candidate, spell, magic, push, extra_mana, channel, passed
            )
            pushed.append(
                replace(
                    candidate,
                    name=f"{candidate.name} (PUSH {extra_mana} MANA)",
                    score=PLAYER_ONLY_SCORE,
                    rationale=f"{note}; {_left_to_a_player(push=True, borrow=False)}",
                    push_mana=extra_mana,
                    lifted_bounds=passed,
                    forecast=None,
                )
            )
    return pushed


def _push_note(
    actor: CombatantState,
    candidate: Candidate,
    spell: Spell,
    magic: MagicRules,
    push: PushRules,
    extra_mana: int,
    channel: int | None,
    passed: tuple[str, ...],
) -> str:
    """A pushed cast's Control Roll as the menu prints it.

    The target is the one the engine will roll against: less the injury
    band and an owed off-balance penalty (:func:`action_roll_penalties`).
    ``channel`` is the actor's Channel for the casting (``None`` with no
    Channel rules), named whether or not it bounds the actor. ``passed`` is
    the bounds the push goes past (:meth:`.magic.MagicRules.
    lifted_bounds_passed`), which only a Game Master's lifting allows; each
    is named with its value. Saying that a ruling allowed it is the caller's,
    from :attr:`Candidate.lifted_bounds` (tarmar-engine #55).

    ``candidate`` is the cast pushed, ``spell`` its spell. For a True cast
    or a working the note ends with what the pushed casting drains from its
    caster when it goes off (:func:`_drain_of`).
    """
    injury, off_balance = action_roll_penalties(actor)
    attribute = attribute_score(actor, push.control_attribute)
    invested = push.mana_invested(spell, extra_mana)
    target = attribute - push.penalty_per_mana * invested - injury - off_balance
    total = casting_mana(spell, extra_mana)
    bound_notes: list[str] = []
    if channel is not None:
        kind = magic.cast_kind(spell, true_cast=candidate.true_cast)
        bound_notes.append(
            _channel_note(actor, spell, extra_mana, channel, magic, kind)
        )
    if PUSH_CAP in passed:
        bound_notes.append(f"past the push cap {push.max_push_mana}")
    channel_note = "".join(f", {note}" for note in bound_notes)
    drain = _drain_of(actor, magic, spell, extra_mana, true_cast=candidate.true_cast)
    return (
        f"Push {extra_mana} extra mana ({total} "
        f"in all{channel_note}): Control Roll {push.control_dice} ≤ "
        f"{push.control_attribute} {attribute} less "
        f"{push.penalty_per_mana} x {invested} invested, "
        f"{injury} injury and {off_balance} off-balance = {target}{drain.note}"
    )


def _channel_note(
    actor: CombatantState,
    spell: Spell,
    push_mana: int,
    channel: int,
    magic: MagicRules,
    kind: str | None,
) -> str:
    """The actor's Channel as a menu line names it for a casting of the
    spell with ``push_mana`` pushed: "Channel 7", or "past Channel 7" for a
    casting that puts more mana against it than that
    (:meth:`.magic.MagicRules.past_channel`, by the ``kind`` the casting
    names: its whole mana, or for a kind that leaves the cost out the mana
    past the cost). A working whose tier is past the
    cap the actor's level in the True skill gives
    (:meth:`.magic.MagicRules.past_tier_cap`) names that cap too ("Channel
    7, past the tier cap 4", :meth:`.magic.MagicRules.unlifted_tier_cap`);
    lifting Channel lifts it with it (house reading
    ``channel_lift_lifts_the_tier_cap``).

    Past either only on a Game Master's lifting
    (:meth:`.magic.MagicRules.lifted_bounds_passed` reports
    :data:`~.magic.CHANNEL` for both), which the line leaves to the caller
    to say from :attr:`Candidate.lifted_bounds`, in its own words
    (tarmar-engine #55)."""
    past = "past " if magic.past_channel(actor, spell, push_mana, kind=kind) else ""
    note = f"{past}Channel {channel}"
    if magic.past_tier_cap(actor, spell):
        note += f", past the tier cap {magic.unlifted_tier_cap(actor)}"
    return note


def _borrow_candidates(
    state: BattleState,
    actor: CombatantState,
    magic: MagicRules,
    borrowing: BorrowingRules,
    every_target: bool = False,
    bursts: _BurstWorths | None = None,
) -> list[Candidate]:
    """The borrowing variant of each cast, and each pushed cast, the actor
    cannot afford.

    Built from the menu as it would stand if every spell were affordable
    (:func:`_score_options` with ``beyond_purse``), so a borrowing cast is
    offered exactly where its letter and its situation (hand-to-hand, a
    grapple) allow a cast, and trimmed by Channel as the menu is. A variant
    is offered when the casting, cost and pushed mana together, lies within
    :meth:`.magic.BorrowingRules.borrowing_ceiling`: past the purse, within
    the debt the cap still allows and within what the actor's Channel for
    the spell lets the casting take (:meth:`.magic.MagicRules.channel_bound`:
    the Channel, plus the cost for a kind of magic that leaves the cost out;
    with Channel lifted for the actor, the debt cap bounds it, or with no cap
    the actor's mana, or the cost where that is greater and the kind leaves
    it out, plus its Channel), so it offers exactly what the engine accepts.
    Push's own cap holds unless lifted for the actor too.

    Scored :data:`PLAYER_ONLY_SCORE` and appended last, so they never displace
    the AI's choice: only a player's choice borrows (house reading
    ``ai_never_borrows``). The rationale names the shortfall and the debt
    roll's target as the engine will roll it, before any refund pays some of
    the debt back.

    A True cast and a working the actor begins to craft borrow as a cast
    does, within the Channel their casting names
    (:meth:`.magic.MagicRules.cast_kind`); a figure with a level in the True
    skill and no spell to cast is offered its crafts' variants
    (:func:`_has_castings`). Each variant is the candidate it varies with
    only the borrowing, and any push, changed, so it stays the True cast or
    the craft that candidate is. The continuation of a craft that stands
    takes none (:func:`_continues_craft`).
    """
    if not _has_castings(actor, magic):
        return []
    if not borrowing.leaves_room(actor.debt):
        return []
    menu = _score_options(
        state,
        actor,
        beyond_purse=True,
        every_target=every_target,
        magic=magic,
        bursts=bursts,
    )
    menu = _within_channel(actor, menu, magic)
    no_borrowing = _left_to_a_player(push=False, borrow=True)
    cap_lifted = bound_lifted(actor, PUSH_CAP)
    borrowed: list[Candidate] = []
    for candidate in menu.candidates:
        if not candidate.spell_key or _continues_craft(actor, candidate):
            continue
        spell = spell_for(candidate.spell_key, magic)
        kind = magic.cast_kind(spell, true_cast=candidate.true_cast)
        channel = magic.channel_for(actor, spell, kind)
        bound, ceiling = _borrowing_bounds(actor, magic, borrowing, spell, kind)
        if actor.mana < spell.level <= ceiling:
            shortfall = spell.level - actor.mana
            borrowed.append(
                replace(
                    candidate,
                    name=f"{candidate.name} (BORROW {shortfall} MANA)",
                    score=PLAYER_ONLY_SCORE,
                    rationale=(
                        f"{_borrow_note(actor, borrowing, spell.level)}; "
                        f"{candidate.rationale}; {no_borrowing}"
                    ),
                    borrow=True,
                )
            )
        if magic.push is None:
            continue
        first_short = max(1, actor.mana - spell.level + 1)
        last = magic.push.push_room(spell, ceiling, bound, cap_lifted=cap_lifted)
        for extra_mana in range(first_short, last + 1):
            cost = casting_mana(spell, extra_mana)
            passed = magic.lifted_bounds_passed(actor, spell, extra_mana, kind=kind)
            note = _push_note(
                actor, candidate, spell, magic, magic.push, extra_mana, channel, passed
            )
            borrowed.append(
                replace(
                    candidate,
                    name=(
                        f"{candidate.name} (PUSH {extra_mana} MANA, "
                        f"BORROW {cost - actor.mana} MANA)"
                    ),
                    score=PLAYER_ONLY_SCORE,
                    rationale=(
                        f"{note}; {_borrow_note(actor, borrowing, cost)}; "
                        f"{_left_to_a_player(push=True, borrow=True)}"
                    ),
                    push_mana=extra_mana,
                    borrow=True,
                    lifted_bounds=passed,
                    forecast=None,
                )
            )
    return borrowed


def _borrow_note(actor: CombatantState, borrowing: BorrowingRules, cost: int) -> str:
    """A borrowing cast's shortfall and debt roll as the menu prints it.

    The target is the one the engine will roll against, before any refund
    pays some of the debt back: less the injury band and an owed off-balance
    penalty (:func:`action_roll_penalties`).
    """
    shortfall = cost - actor.mana
    owed = actor.debt + shortfall
    injury, off_balance = action_roll_penalties(actor)
    target = borrowing.debt_target(actor, owed) - injury - off_balance
    return (
        f"Borrow {shortfall} mana ({cost} in all, {actor.mana} in the pool, "
        f"{owed} owed after): debt roll {borrowing.debt_dice} ≤ "
        f"{borrowing.versus} {borrowing.attribute_total(actor)} less "
        f"{borrowing.penalty_per_debt} x {owed} owed, {injury} injury and "
        f"{off_balance} off-balance = {target}"
    )


def action_roll_penalties(actor: CombatantState) -> tuple[int, int]:
    """The injury band and owed off-balance penalty a roll the figure makes as
    its action takes, as the engine's ``_action_roll_penalty`` takes them:
    the Tarmar profile's band, the only one this policy and the injected
    magic rules run under.

    Public so a caller showing a roll's odds subtracts what the engine will
    (tarmar-engine #56): a spell's chance is :func:`cast_success_chance` of
    the attribute less both. Read here by the hand-to-hand disengage
    forecast, the anchor, Control Roll and debt notes, and (the injury half
    only, as the engine's defender side of a counter takes it) the counter
    candidates (tarmar-engine #43); and through
    :func:`_action_roll_deductions` by every d20 forecast, DEFEND's threat,
    and a cast's casting and aim rolls.

    Args:
        actor: The figure about to act. Its ``off_balance`` flag is the
            penalty owed by its next action; the engine spends it when that
            action begins.

    Returns:
        ``(injury, off_balance)``, each a positive amount to subtract.
    """
    injury = TarmarReactions().injury_penalty(actor)
    off_balance = combat_math.OFF_BALANCE_PENALTY if actor.off_balance else 0
    return injury, off_balance


#: A penalty a roll takes, as ``(amount, what it is for)``: ``(2, "injury")``.
_Deduction = tuple[int, str]


def _action_roll_deductions(
    actor: CombatantState, *, next_turn: bool = False
) -> list[_Deduction]:
    """:func:`action_roll_penalties` as the deductions a rationale names.

    ``next_turn`` is a roll on the figure's next turn: this turn's action
    spends the owed off-balance, so only the injury band is left.
    """
    injury, off_balance = action_roll_penalties(actor)
    return [(injury, "injury"), (0 if next_turn else off_balance, "off-balance")]


def _deductions_text(deductions: list[_Deduction]) -> str:
    """The deductions that take something, as a rationale lists them: "2
    injury and 2 off-balance", "" when none does."""
    return combat_math.listed_text(
        f"{amount} {reason}" for amount, reason in deductions if amount
    )


def _rolled_numbers(
    actor: CombatantState,
    numbers: combat_math.AttackNumbers,
    *,
    next_turn: bool = False,
) -> tuple[combat_math.AttackNumbers, list[_Deduction]]:
    """An attack's numbers as the engine rolls them, and what came off.

    :func:`.combat_math.attack_numbers` knows the board, not the figure's
    state: the engine takes the injury band and an owed off-balance penalty
    off the bonus when it rolls (its ``_action_roll_penalty``), so every
    d20 forecast does too (tarmar-engine #56).
    """
    deductions = _action_roll_deductions(actor, next_turn=next_turn)
    taken = sum(amount for amount, _reason in deductions)
    return replace(numbers, bonus=numbers.bonus - taken), deductions


def _to_hit_less(deductions: list[_Deduction]) -> str:
    """ ", to hit less 2 injury and 2 off-balance" before a d20 forecast's
    working, "" when the roll takes nothing off."""
    listed = _deductions_text(deductions)
    return f", to hit less {listed}" if listed else ""


@dataclass(frozen=True)
class _RollUnder:
    """A 3d6 roll-under's target after its deductions, and how it reads."""

    #: The total the roll must not exceed.
    target: int
    #: "INT 14", or "INT 14 less 2 injury and 2 off-balance = 10".
    text: str


def _roll_under(name: str, score: int, deductions: list[_Deduction]) -> _RollUnder:
    """The roll under ``name`` at ``score`` less ``deductions``, as the engine
    rolls it and the rationale prints it (tarmar-engine #56)."""
    target = score - sum(amount for amount, _reason in deductions)
    listed = _deductions_text(deductions)
    if not listed:
        return _RollUnder(target, f"{name} {score}")
    return _RollUnder(target, f"{name} {score} less {listed} = {target}")


def _score_options(
    state: BattleState,
    actor: CombatantState,
    beyond_purse: bool = False,
    casting_failure: CastingFailureRules | None = None,
    every_target: bool = False,
    *,
    magic: MagicRules | None = None,
    bursts: _BurstWorths | None = None,
) -> Decision:
    """Score the actor's legal options and choose the best.

    Returns every scored candidate so the caller can emit a decision event
    with the full deliberation. The choice is the highest score; ties break
    toward the earlier letter, keeping replays deterministic.

    A grappled or grappling actor skips this scoring entirely — their turn
    choice is the fixed default from :func:`_grappled_decision`/
    :func:`_grappler_decision` (module docstring).

    ``beyond_purse`` lists every cast the situation allows, affordable or
    not: the menu :func:`_borrow_candidates` builds its variants from. The
    AI's own menu never sets it. ``casting_failure`` is the injected casting
    failure rules every cast's chance is estimated under.

    ``every_target`` adds each aimed option at every other legal target
    (:func:`choose_option`), after the AI's own; the choice made here is
    then not the AI's, and :func:`choose_option` replaces it.

    ``magic`` is the injected magic rules (tarmar-engine #77); with none the
    menu is the one above. With them the casting failure rules are their own
    (:func:`_one_casting_failure`), a figure with a level in the True skill
    has something to cast whatever spells it knows (:func:`_has_castings`),
    and wherever a cast is offered its True casts and the workings it may
    begin to craft are offered with it (:func:`_cast_candidates`).

    A figure with a craft standing is offered that craft's continuation
    after every lettered option (:func:`_crafts_of`): the craft option
    again, carrying the craft's working, push and borrowing. It is there for
    a prone figure, beside STAND UP, since a fall ends no craft, and in
    hand-to-hand, where a weapon in hand is dropped, free, at the craft
    action (Spencer's ruling of 2026-12-08, tarmar-engine #116; house
    reading ``what_else_breaks_a_craft``). No craft stands in a grapple,
    which ends one.

    Raises:
        ValueError: for a ``casting_failure`` that is not ``magic``'s own,
            and for a figure with a craft standing when no True Magic rules
            are passed to name it.
    """
    casting_failure = _one_casting_failure(magic, casting_failure)
    if actor.grappled_by is not None:
        return _grappled_decision(
            state,
            actor,
            beyond_purse,
            casting_failure,
            every_target,
            magic=magic,
            bursts=bursts,
        )
    if actor.grappling is not None:
        return _grappler_decision(
            state,
            actor,
            beyond_purse,
            casting_failure,
            every_target,
            magic=magic,
            bursts=bursts,
        )
    # The attacks on the menu and whom each may be aimed at, read where an
    # enemy pricing its DEFEND or DODGE reads them (tarmar-engine #90).
    attacks = _attack_facts(state, actor)
    engaged = attacks.engaged
    enemy = attacks.nearest
    # Beasts land here with no missile weapon and no spells (adaptation gives
    # them neither), so their legal letters are the melee-only subset —
    # a/b/c plus j/k/n when engaged.
    # Beasts have no hands to grapple with — the melee-only subset above
    # already excludes them from missiles/spells for the same reason. A
    # grapple, like any HTH, needs one of "Entering Hand-to-Hand"'s
    # conditions against its target (#823).
    hth_targets = attacks.hth_targets
    grapple_targets = _grapple_targets(hth_targets)
    # Inside hand-to-hand the HTH table is the whole menu (tarmar-engine #19).
    in_hth = attacks.in_hth
    partners = attacks.hth_partners
    can_grapple = engaged and bool(grapple_targets)
    # Whom STEP INSIDE (y) may be aimed at: the enemies beside the figure
    # whose weapon is longer than its own (tarmar-studio #369).
    longer_weapons = [
        other for other in attacks.adjacent_enemies if weapons.is_longer(other, actor)
    ]
    # Out of hand-to-hand the AI makes no strike that drops its weapon
    # (tarmar-engine #116).
    keeps_its_weapon = _ai_keeps_its_weapon(actor, in_hth=in_hth)
    # What DRAW DAGGER (u) would ready (tarmar-engine #86).
    dagger = weapons.dagger_to_draw(actor)
    rearm_choices = _rearm_choices(state, actor)
    # n DISENGAGE, "Move 1 hex any direction instead of attack", is offered
    # while any hex beside the figure is clear, as the engine places a step
    # (movement.legal_destinations); with none it would stand still, so it
    # is left off (tarmar-engine #85). Where it steps with no hex named is
    # the engine's own step, straight back from the first adjacent enemy,
    # then either flank; with no such hex, only a hex a player picks moves
    # the figure, so the AI does not take it.
    disengage_hexes = (
        movement.legal_destinations(state, actor, actions.DISENGAGE_OPTION)
        if engaged
        else frozenset()
    )
    disengage_step = (
        movement.step_away(state, actor, actions.DISENGAGE_OPTION)
        if disengage_hexes
        else None
    )
    # Every CHARGE ATTACK into hand-to-hand the figure may make (#116), read
    # once for the option and for the MOVE (a) it leaves nothing to gain by.
    hth_charges = (
        _charges_into_hand_to_hand(state, actor)
        if not engaged and not attacks.prone and not in_hth
        else []
    )
    letters = attacks.letters(
        has_spells=_may_cast(actor, magic, beyond_purse),
        can_grapple=can_grapple,
        can_run=actor.move_run > 0,
        can_sprint=actor.move_sprint > 0,
        can_pick_up=not actor.is_beast and rearm_choices["q"] is not None,
        can_change_weapon=engaged
        and not actor.is_beast
        and rearm_choices["m"] is not None,
        can_ready_weapon=not engaged
        and not actor.is_beast
        and rearm_choices["e"] is not None,
        can_drop=not actor.is_beast,
        with_yields=True,
        can_draw_dagger=dagger is not None,
        can_disengage=bool(disengage_hexes),
        can_charge_hth=bool(hth_charges),
        can_sheathe=not actor.is_beast and bool(actor.weapon.item_id),
        can_step_inside=bool(longer_weapons),
    )
    # A figure left without the weapon its fighting needs — bare hands after
    # a fumble or a throw, or a bow once engaged — wants to rearm (#780).
    bare_handed = not actor.is_beast and actor.weapon.item_id == ""
    needs_weapon = bare_handed or (
        not actor.is_beast and engaged and actor.weapon.is_missile
    )

    hurt = _hurt_fraction(actor) < HURT_THRESHOLD
    # An archer that has chosen to shoot steps back before a charge's blow
    # (tarmar-engine #140).
    steps_back = _StepsBackAhead(state, actor)
    # Whom the AI's CHARGE ATTACK (b) strikes, read once for the charge and
    # for the MOVE (a) it leaves nothing to gain by.
    charged, charge_arrival = (
        _charge_target(state, actor, enemy, steps_back)
        if "b" in letters and enemy is not None
        else (None, 0)
    )
    # Does that charge strike, now or held for Final Movement?
    charge_lands = charged is not None and steps_back.lands(charged, "b")
    # Each CHARGE ATTACK option's candidates as they are worth held for Final
    # Movement, by the option's key, for its yielded copy.
    held_charges: dict[str, list[Candidate]] = {}
    # What DEFEND (k) and DISENGAGE (n) are both priced by: the blows the
    # adjacent enemies' own menus would aim at the figure, read once.
    incoming_blows = (
        _incoming_melee_blows(state, actor)
        if {"k", actions.DISENGAGE_OPTION} & set(letters)
        else []
    )
    incoming = _threat_damage(incoming_blows)
    threat_scale = min(1.0, incoming / FULL_THREAT)
    threat_words = _threat_text(threat_scale, incoming, incoming_blows)
    # DODGE (c): the enemies with a missile weapon in hand whose own menus
    # hold a shot at the actor this turn, not every one of them: an unloaded
    # crossbow and an engaged archer whose last shot is spent loose nothing
    # (tarmar-engine #90). Each with what its shots forecast.
    missile_threats: list[tuple[CombatantState, float, Forecast]] = []
    if "c" in letters:
        for other in state.enemies_of(actor):
            shots = _shots_at(state, other, actor)
            if shots is not None:
                missile_threats.append((other, *shots))
    # DODGE moves "Jog or less" (movement.md, #819): the AI closes on the
    # nearest missile threat while dodging it, where a clear jog gets nearer
    # (#37).
    dodged = min(
        (other for other, _shots, _shot in missile_threats),
        key=lambda other: (
            combat_math.figure_distance(actor, other),
            other.combatant_id,
        ),
        default=None,
    )
    dodge_nears_it = dodged is not None and movement.default_approach(
        state, actor, "c", dodged
    ).distance < combat_math.figure_distance(actor, dodged)
    # With no missile threat to close on, the DODGE of a figure with no weapon
    # in hand jogs to a weapon or into a foe (tarmar-engine #115); read once
    # for the DODGE and for the MOVE (a) it may leave nothing to gain by.
    dodge_jog = (
        _disarmed_jog(state, actor, "c")
        if bare_handed and "c" in letters and not missile_threats
        else None
    )
    # The enemy the DODGE's jog closes on, by either rule.
    dodge_closes_on = (
        dodged.combatant_id
        if dodged is not None and dodge_nears_it
        else None
        if dodge_jog is None
        else dodge_jog.target_id
    )
    candidates: list[Candidate] = []
    for letter in letters:
        name = actions.option_name(letter)
        if letter in ("g", "p"):
            candidates.append(
                Candidate(
                    letter,
                    name,
                    STAND_UP_SCORE,
                    f"Prone: must stand up, flat = {score_text(STAND_UP_SCORE)}",
                )
            )
        elif letter == "a" and bare_handed and enemy is not None:
            candidates.append(
                _disarmed_move(
                    state,
                    actor,
                    letter,
                    dodge_jog,
                    dodge_closes_on,
                    frozenset(charge.target.combatant_id for charge in hth_charges),
                )
            )
        elif letter == "a":
            if enemy is None:
                # With no enemy standing the choice is idle, and this MOVE
                # keeps its place in the tie: there is nothing to dodge.
                candidates.append(
                    Candidate(
                        letter,
                        name,
                        0.0,
                        "No enemies remain to close on = 0.000",
                    )
                )
            else:
                distance = combat_math.figure_distance(actor, enemy)
                # The jog the engine would charge at: a figure barred from
                # jogging charges at its walk (tarmar-engine #17).
                jog = movement.option_allowance(actor, "b")
                run = movement.option_allowance(actor, letter)
                # The enemy to close on: the nearest one a clear path gets
                # nearer to, not a nearer one it cannot (#37).
                nearable = None
                if distance > 1:
                    nearable = _nearable_enemy(state, actor, letter)
                target, target_distance = nearable or (enemy, distance)
                passed_over = _passed_over_note(enemy, distance, target)
                distance = target_distance
                # Each band says which side of the line the distance fell on,
                # so a bare 0.5 is no longer an unexplained half (#301).
                if distance <= 1:
                    score = 0.0
                    band = "already adjacent, so moving gains nothing"
                elif nearable is None:
                    # Blocked from every enemy: the move the engine would
                    # make gets no nearer, so it would stand still (#37).
                    score = 0.0
                    band = (
                        f"no clear path within {combat_math.hex_span_text(run)} run "
                        "gets nearer to any enemy, so moving gains nothing"
                    )
                elif charged is target and charge_lands:
                    # The flat scores below stand for the blow a move sets
                    # up. The CHARGE ATTACK on this menu makes that blow this
                    # turn, at a jog that costs no Fatigue, where MOVE runs
                    # for one and strikes nothing; left at its flat score
                    # MOVE outranked every swing that forecast less, and a
                    # figure in plate ran at its enemy turn after turn
                    # without a blow (tarmar-engine #88).
                    score = 0.0
                    band = (
                        f"a CHARGE ATTACK jogs to {target.name} and strikes this "
                        "turn, so moving gains nothing over it"
                    )
                elif (
                    stands := _why_closing_gains_a_shooter_nothing(
                        actor, target, rearm_choices["m"]
                    )
                ) is not None:
                    # A missile weapon strikes from where its holder stands
                    # (tarmar-engine #88).
                    score = 0.0
                    band = stands
                elif (fells := _run_would_fell(actor)) is not None:
                    # The flat scores below would send a figure on its last
                    # Fatigue running, to fall where it ran to
                    # (tarmar-engine #115).
                    score = 0.0
                    band = fells
                elif distance <= jog:
                    score = round_score(MOVE_BASE_SCORE / 2)
                    band = (
                        f"within {combat_math.hex_span_text(jog)} jog, so half of "
                        f"{score_text(MOVE_BASE_SCORE)}"
                    )
                else:
                    score = round_score(MOVE_BASE_SCORE)
                    band = (
                        f"beyond {combat_math.hex_span_text(jog)} jog, so the full "
                        f"{score_text(MOVE_BASE_SCORE)}"
                    )
                candidates.append(
                    Candidate(
                        letter,
                        name,
                        score,
                        f"Close the {distance} hexes to {target.name}"
                        f"{passed_over}: {band} = {score_text(score)}",
                        target_id=target.combatant_id,
                        # A MOVE that scores nothing comes after its equals.
                        yields_ties=score <= 0,
                    )
                )
        elif letter == "b" and enemy is not None:
            distance = combat_math.figure_distance(actor, enemy)
            jog = movement.option_allowance(actor, letter)
            target = charged
            if target is None:
                target = enemy
                score = 0.0
                rationale = (
                    f"{enemy.name} is {combat_math.hexes_text(distance)} away and "
                    f"{combat_math.hex_span_text(jog)} jog along a clear path ends "
                    f"{combat_math.hexes_text(charge_arrival)} from them, out of "
                    f"charge reach, as is every other enemy = {score_text(score)}"
                )
                score, rationale = _beast_caution(actor, hurt, score, rationale)
                candidates.append(_charge(letter, target, score, rationale))
            else:
                # The nearest enemy, when the charge passes it over.
                passed_over = ""
                if target is not enemy:
                    if charge_arrival > movement.CHARGE_REACH:
                        why = "out of charge reach"
                    elif steps_back.steps(enemy):
                        why = "steps back before the blow"
                    else:
                        why = "no charge would strike them"
                    passed_over = f"{enemy.name} is nearer but {why}"
                charges = [_charge_candidate(actor, target, passed_over, hurt, letter)]
                if every_target:
                    # Every other enemy the jog ends beside, nearest first, by
                    # the reach test the AI's own pick above makes
                    # (movement.charge_reaches, #50).
                    charges.extend(
                        _charge_candidate(
                            actor,
                            other,
                            # The one passed over says nothing of itself.
                            "" if other is enemy else passed_over,
                            hurt,
                            letter,
                        )
                        for other, now, approach in _approaches(state, actor, letter)
                        if other is not target
                        and (
                            now <= movement.CHARGE_REACH
                            or movement.charge_reaches(approach)
                        )
                    )
                priced = steps_back.priced(charges)
                candidates.extend(priced.now)
                held_charges[letter] = priced.held
        elif letter == "c":
            # What the dodge guards against is the shots that may be loosed
            # at the figure, so it is priced by them, as DEFEND is by the
            # blows beside it: each threat counts in full at FULL_THREAT a
            # turn and by its share under it. Flat, 0.300 for each enemy
            # with a shot whatever the shot could do, it outranked a shot
            # of the figure's own that forecast less, and two archers in
            # plate dodged each other's arrows, stepped apart and never
            # loosed (tarmar-engine #89, #100).
            threat_scales = [
                min(1.0, shots / FULL_THREAT)
                for _other, shots, _shot in missile_threats
            ]
            score = product_of(DODGE_BASE_SCORE, round_score(math.fsum(threat_scales)))
            working = (
                f"{len(missile_threats)} missile threat(s) x "
                f"{score_text(DODGE_BASE_SCORE)} each"
            )
            if missile_threats:
                scaled = " + ".join(
                    _threat_text(scale, shots, (shot,), f" from {other.name}")
                    for (other, shots, shot), scale in zip(
                        missile_threats, threat_scales, strict=True
                    )
                )
                if len(missile_threats) > 1:
                    scaled = f"({scaled})"
                working = (
                    f"{len(missile_threats)} missile threat(s): "
                    f"{score_text(DODGE_BASE_SCORE)} base x {scaled}"
                )
            # The move it says it makes is the one the engine will make: a
            # threat no clear jog gets nearer to is dodged standing (#37).
            movement_note = ""
            if dodged is not None:
                movement_note = (
                    f", jogging toward {dodged.name}"
                    if dodge_nears_it
                    else f", standing, since no clear jog gets nearer to {dodged.name}"
                )
            dodge_target = None if dodged is None else dodged.combatant_id
            destination = None
            if dodge_jog is not None:
                # The jog of a figure with no weapon in hand, to a weapon or
                # into a foe (tarmar-engine #115). The score is the dodge's
                # own.
                dodge_target = dodge_jog.target_id
                destination = dodge_jog.destination
                movement_note = f", jogging {dodge_jog.goal_words}"
            candidates.append(
                Candidate(
                    letter,
                    name,
                    score,
                    f"{combat_math.DODGE_TEXT}; {working} "
                    f"= {score_text(score)}{movement_note}",
                    target_id=dodge_target,
                    destination=destination,
                )
            )
        elif letter == "f" and enemy is not None:
            # A hand weapon that can be thrown (dagger, spear, mace) is this
            # figure's only one: the AI keeps it rather than end the turn
            # bare-handed. Still on the menu for a player (#812).
            keeps_it = weapons.throw_leaves_no_hand_weapon(actor)
            # The AI shoots the nearest enemy; the every-target menu any.
            for defender in _aimed_at(enemies_by_distance(state, actor), every_target):
                forecast, rationale = _attack_forecast(actor, defender, ranged=True)
                score = forecast.score
                if keeps_it:
                    score = PLAYER_ONLY_SCORE
                    rationale = (
                        f"{rationale}; but the {actor.weapon.name} is the only "
                        f"hand weapon carried, so the AI keeps it = "
                        f"{score_text(score)}"
                    )
                candidates.append(
                    Candidate(
                        letter,
                        name,
                        score,
                        f"Shoot {defender.name}: {rationale}",
                        target_id=defender.combatant_id,
                        forecast=forecast,
                    )
                )
        elif letter == "j" and attacks.swing_targets:
            strikes = []
            # In hand-to-hand, at its partners, at range zero (#116).
            for defender in attacks.swing_targets:
                forecast, rationale = _attack_forecast(actor, defender, ranged=False)
                score, rationale = _beast_caution(
                    actor, hurt, forecast.score, rationale
                )
                strikes.append(
                    Candidate(
                        letter,
                        name,
                        score,
                        f"Strike {defender.name}: {rationale}",
                        target_id=defender.combatant_id,
                        forecast=forecast,
                    )
                )
            candidates.extend(_best_first(strikes, every_target))
        elif letter == "k":
            # Scaled by the credible incoming melee threat, and deliberately
            # NOT scaled up when hurt: with no healing or reinforcements,
            # mutual turtling is a stalemate machine. Against opponents who
            # can barely dent you, defending is worth almost nothing and the
            # AI keeps swinging instead.
            # Weapon Parry is shown and does not raise the score: raising it
            # made the AI defend more and win no more (tarmar-studio #372,
            # house ruling weapon_parry_leaves_defend_score).
            guard_words = (
                f"{combat_math.defend_bonus(actor, close=in_hth):+d} TN vs melee"
            )
            parts = combat_math.defend_parts_text(actor, close=in_hth)
            if parts:
                guard_words += f" ({parts})"
            score = product_of(DEFEND_BASE_SCORE, threat_scale)
            rationale = (
                f"{guard_words}; {score_text(DEFEND_BASE_SCORE)} base "
                f"x {threat_words} = {score_text(score)}"
            )
            if actor.is_beast and hurt and incoming > 0:
                # The one exception to the no-turtling stance above: a
                # badly wounded beast (body gauge) guards itself, against a
                # blow that can come. With none coming, the guard is worth
                # what anyone's is (tarmar-engine #90).
                score = round_score(score + WOUNDED_BEAST_DEFEND_BONUS)
                rationale += (
                    f", + {score_text(WOUNDED_BEAST_DEFEND_BONUS)} for a wounded "
                    f"beast's guard = {score_text(score)}"
                )
            candidates.append(Candidate(letter, name, score, rationale))
        elif letter == actions.DISENGAGE_OPTION and disengage_step is None:
            # Only hexes still beside the enemy are clear: the engine's own
            # step would stand still, so the hex is the player's to pick
            # (tarmar-engine #85).
            candidates.append(
                Candidate(
                    letter,
                    name,
                    PLAYER_ONLY_SCORE,
                    "Step away instead of attacking: no hex back or to either "
                    "flank is clear, so a player picks one of the "
                    f"{len(disengage_hexes)} clear hexes beside them; the AI does "
                    f"not = {score_text(PLAYER_ONLY_SCORE)}",
                )
            )
        elif letter == actions.DISENGAGE_OPTION:
            urgency = 4 if hurt else 1
            factors = [DISENGAGE_BASE_SCORE, urgency]
            working = (
                f"{score_text(DISENGAGE_BASE_SCORE)} base x {urgency} "
                f"({'hurt' if hurt else 'unhurt'})"
            )
            # A strike that drops a weapon the AI keeps is no blow it would
            # make (#116).
            ai_blows = MELEE_BLOW_OPTIONS - (
                HTH_STRIKE_OPTIONS if keeps_its_weapon else frozenset()
            )
            if ai_blows & frozenset(letters):
                # A figure with a blow to make where it stands gives that
                # blow up for the step, and what the step buys it is being
                # out of the enemies' blows: scaled by the same threat as
                # DEFEND, and worth nothing against enemies who can barely
                # dent it. Flat, it outranked every swing that forecast
                # less, and a figure stepped away from a knife its plate
                # turns instead of swinging (tarmar-engine #88). A figure
                # with no blow there (a bow in hand, bare hands and no way
                # into close) gives up nothing, and the step frees it to
                # shoot or rearm whatever the threat: the flat score stands.
                factors.append(threat_scale)
                working += f" x {threat_words}"
            score = product_of(*factors)
            # The step the engine expects to take with no hex named (#62),
            # printed in the forecast. The engine works it out when the
            # figure acts, so the candidate names no hex (#20).
            where = _step_words(actor, disengage_step)
            candidates.append(
                Candidate(
                    letter,
                    name,
                    score,
                    f"Step away{where} instead of attacking: {working} "
                    f"= {score_text(score)}",
                )
            )
        elif letter in ("h", "r"):
            candidates.extend(
                _cast_candidates(
                    state,
                    actor,
                    letter,
                    beyond_purse,
                    casting_failure,
                    every_target,
                    magic=magic,
                    bursts=bursts,
                )
            )
        elif letter == "u" and partners and dagger is not None:
            candidates.append(_draw_dagger_candidate(state, actor, partners, dagger))
        elif letter == actions.HTH_DISENGAGE_OPTION and partners:
            candidates.append(_hth_disengage_candidate(state, actor, partners, magic))
        elif letter == "o" and grapple_targets:
            # Deterministic target pick (lowest id among the enemies an HTH
            # entry condition admits, #823, and no hold already has, #60) —
            # score is always 0, so this candidate never wins a comparison
            # against a real attack; it only exists to show the AI considered
            # and declined it.
            candidates.extend(
                Candidate(
                    letter,
                    name,
                    GRAPPLE_ATTEMPT_SCORE,
                    f"Grapple valued at 0 ({GRAPPLE_TACTICS_RATIONALE})",
                    target_id=target.combatant_id,
                )
                for target in _aimed_at(grapple_targets, every_target)
            )

        elif letter == "sprint" and enemy is not None:
            # The sprint it says it makes is the one the engine will make: at
            # the enemy MOVE would pick, the nearest a clear path gets nearer
            # to, and standing (no Fatigue paid) when none is (#51).
            distance = combat_math.figure_distance(actor, enemy)
            nearable = None
            if distance > 1:
                nearable = _nearable_enemy(state, actor, letter)
            keeps_to_the_run = (
                f"the AI keeps to the run = {score_text(PLAYER_ONLY_SCORE)}"
            )
            if nearable is None:
                target = enemy
                why = (
                    f"already adjacent to {enemy.name}"
                    if distance <= 1
                    else "no clear path within "
                    f"{combat_math.hex_span_text(actor.move_sprint)} sprint gets "
                    "nearer to any enemy"
                )
                rationale = (
                    f"Stand where you are, {why}, so no Fatigue is paid; "
                    f"{keeps_to_the_run}"
                )
            else:
                target = nearable[0]
                passed_over = _passed_over_note(enemy, distance, target)
                rationale = (
                    f"Sprint up to {actor.move_sprint} hexes toward "
                    f"{target.name}{passed_over} for "
                    f"{movement.SPRINT_FATIGUE_COST} Fatigue; {keeps_to_the_run}"
                )
            candidates.append(
                Candidate(
                    letter,
                    actions.option_name(letter),
                    PLAYER_ONLY_SCORE,
                    rationale,
                    target_id=target.combatant_id,
                )
            )
        elif letter == "d":
            candidates.append(
                Candidate(
                    letter,
                    name,
                    PLAYER_ONLY_SCORE,
                    f"Go prone where you stand; the AI does not = "
                    f"{score_text(PLAYER_ONLY_SCORE)}",
                )
            )
        elif letter in actions.SHEATHE_OPTIONS:
            candidates.append(
                Candidate(
                    letter,
                    name,
                    PLAYER_ONLY_SCORE,
                    f"Sling the {actor.weapon.name}, hands free, the turn "
                    f"taken{_shield_note(actor, weapons.bare_hands(actor))}; "
                    f"{AI_DOES_NOT_SHEATHE_NOTE} = "
                    f"{score_text(PLAYER_ONLY_SCORE)}",
                )
            )
        elif letter == actions.STEP_INSIDE_OPTION:
            steps = []
            for target in longer_weapons:
                if _is_among(target, hth_targets) and not keeps_its_weapon:
                    score = PLAYER_ONLY_SCORE
                    rationale = (
                        f"Get inside {target.name}'s {target.weapon.name}: "
                        f"{AI_STRIKES_ITS_WAY_IN_NOTE} = {score_text(score)}"
                    )
                else:
                    entry = _forecast_step_inside(
                        state, actor, target, attacks.adjacent_enemies
                    )
                    score, rationale = entry.score, entry.rationale()
                steps.append(
                    Candidate(
                        letter,
                        name,
                        score,
                        rationale,
                        target_id=target.combatant_id,
                    )
                )
            candidates.extend(_best_first(steps, every_target))
        elif letter == "l" and enemy is not None:
            # The AI shoots the adjacent enemy with the lowest id; the
            # every-target menu each adjacent enemy.
            shot_targets = attacks.last_shot_targets()
            for shot_target in _aimed_at(shot_targets, every_target):
                forecast, rationale = _attack_forecast(actor, shot_target, ranged=True)
                candidates.append(
                    Candidate(
                        letter,
                        name,
                        forecast.score,
                        f"One last shot at {shot_target.name}, the bow ready "
                        f"before the engagement: {rationale}",
                        target_id=shot_target.combatant_id,
                        forecast=forecast,
                    )
                )
        elif letter == "t" and hth_targets:
            strikes = []
            for defender in hth_targets:
                forecast, rationale = _hth_strike_forecast(state, actor, defender)
                score = forecast.score
                if keeps_its_weapon:
                    score = PLAYER_ONLY_SCORE
                    rationale = (
                        f"{rationale}; but the {actor.weapon.name} would be "
                        f"dropped, {AI_KEEPS_ITS_WEAPON_NOTE} = {score_text(score)}"
                    )
                strikes.append(
                    Candidate(
                        letter,
                        name,
                        score,
                        f"Strike {defender.name} {rationale}",
                        target_id=defender.combatant_id,
                        forecast=forecast,
                    )
                )
            candidates.extend(_best_first(strikes, every_target))
        elif letter == actions.CHARGE_HTH_OPTION:
            # A CHARGE ATTACK ending in an HTH strike (#116), priced as the
            # strike an HTH ATTACK (t) would make from the hex the jog ends
            # in; the AI's the best of them, as its t's is. A figure with no
            # weapon in hand and one to take up scores it nothing.
            spare = (
                _weapon_to_take_up(state, actor, rearm_choices, dodge_jog)
                if bare_handed
                else None
            )
            charges = []
            for charge in hth_charges:
                forecast, rationale = _hth_strike_forecast(
                    state, charge.arrival, charge.target
                )
                score = forecast.score
                if keeps_its_weapon:
                    score = PLAYER_ONLY_SCORE
                    rationale = (
                        f"{rationale}; but the {actor.weapon.name} would be "
                        f"dropped, {AI_KEEPS_ITS_WEAPON_NOTE} = {score_text(score)}"
                    )
                elif spare is not None:
                    score = 0.0
                    rationale = (
                        f"{rationale}; but the {spare.name} is there to take up, "
                        "which they may not do in hand-to-hand = "
                        f"{score_text(score)}"
                    )
                charges.append(
                    _charge(letter, charge.target, score, rationale, forecast)
                )
            priced = steps_back.priced(charges)
            candidates.extend(_best_first(priced.now, every_target))
            held_charges[letter] = _best_first(priced.held, every_target)
        elif letter in rearm_choices:
            choice = rearm_choices[letter]
            if choice is None:
                continue
            candidates.append(
                _rearm_candidate(
                    state, actor, enemy, letter, choice, needs_weapon=needs_weapon
                )
            )
        elif actions.is_yielded(letter):
            # The yielded copy of the option, at each target it is offered at:
            # a charge's as it is worth once the steps back are taken, any
            # other's as the option itself.
            base_letter = actions.base_option(letter)
            bases = held_charges.get(base_letter) or [
                candidate for candidate in candidates if candidate.letter == base_letter
            ]
            candidates.extend(
                replace(
                    base,
                    letter=letter,
                    name=actions.option_name(letter),
                    rationale=(
                        f"As {base.name}, moving in Final Movement instead: "
                        f"{base.rationale}"
                    ),
                )
                for base in _aimed_at(bases, every_target)
            )

    craft = actor.crafting
    if craft is not None:
        true_magic = None if magic is None else magic.true_magic
        if magic is None or true_magic is None:
            raise ValueError(
                f"{actor.name} has a craft standing, and the menu was passed no "
                "True Magic rules to name it"
            )
        # In hand-to-hand too: a weapon in hand is dropped, free, at the
        # craft action (Spencer's ruling of 2026-12-08, tarmar-engine #116).
        candidates.extend(
            _crafts_of(
                state,
                actor,
                magic,
                true_magic,
                craft,
                casting_failure,
                every_target,
                standing=True,
            )
        )
    if not candidates:
        candidates = [Candidate("a", "MOVE", 0.0, "Nothing else is legal")]
    return Decision(chosen=_first_of_the_best(candidates), candidates=candidates)
