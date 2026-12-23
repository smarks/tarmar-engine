"""Pure engine state — dataclasses, DB-free, serializable to Battle.state_json.

The engine never touches the ORM: the service layer snapshots each Character
into a :class:`CombatantState` once at battle creation, and from then on the
battle lives entirely in these dataclasses, round-tripped through
``Battle.state_json`` between turns.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import (
    MISSING,
    Field,
    asdict,
    dataclass,
    field,
    fields,
    is_dataclass,
)
from enum import StrEnum
from functools import cache
from typing import Any, get_args, get_type_hints

from tarmar_rules import dex_modifier

from . import hexes
from .snapshot_baseline import FIELDS_BEFORE_ADDITIONS, FIELDS_BEFORE_LATER_ADDITIONS

# special-combat-situations.md — Bare-Handed Damage by STR, as
# (top-of-band STR, damage expression) rows; the first band the STR fits wins.
BARE_HANDED_DAMAGE_TABLE: tuple[tuple[int, str], ...] = (
    (8, "1d6-4"),
    (10, "1d6-3"),
    (12, "1d6-2"),
    (14, "1d6-1"),
    (16, "1d6"),
    (20, "1d6+1"),
    (24, "1d6+2"),
    (30, "1d6+3"),
    (40, "2d6+1"),
    (50, "3d6+1"),
)

# Unarmed strikes have no catalog row; they resolve on the matrix as a
# Striking attack (hand-to-hand-and-grappling.md: "bare hands resolve on the
# **Striking** row"). Every bare-handed blow is an HTH action (option t):
# a grappled figure's Strike Back, a grappler's Squeeze, and a standalone
# strike once an HTH entry condition holds (tarmar-studio #815/#823).
UNARMED_WEAPON_CLASS = "Striking"

#: A combatant's Fatigue pool, as its :class:`CombatantState` field names it.
FATIGUE_POOL = "fatigue"
#: A combatant's Body pool, likewise.
BODY_POOL = "body"
#: The combatant's own pools a rule may take from (a spell's damage, a
#: Runaway's overflow, a debt band's cost), each with its maximum's field.
CASTER_POOLS: Mapping[str, str] = {
    BODY_POOL: "max_body",
    FATIGUE_POOL: "max_fatigue",
}


def check_caster_pool(name: str, pool: str | None, *, allow_none: bool = False) -> None:
    """Refuse a pool name that is not one of :data:`CASTER_POOLS`.

    Args:
        name: The field being checked, for the message.
        pool: The pool name, or ``None`` where ``allow_none`` permits it.
        allow_none: May the field be ``None`` (no pool)?

    Raises:
        ValueError: for any other name.
    """
    if allow_none and pool is None:
        return
    if pool not in CASTER_POOLS:
        choices = f"one of {sorted(CASTER_POOLS)}" + (" or None" if allow_none else "")
        raise ValueError(f"{name} must be {choices}, not {pool!r}")


def bare_handed_damage(strength: int) -> str:
    """Damage expression for a bare-handed strike at the given STR."""
    for top_of_band, expression in BARE_HANDED_DAMAGE_TABLE:
        if strength <= top_of_band:
            return expression
    return BARE_HANDED_DAMAGE_TABLE[-1][1]


class WeaponLength(StrEnum):
    """How far a melee weapon reaches (tarmar-studio #369): what its holder may
    do with it once an enemy is inside its reach, which is hand-to-hand
    (:func:`.weapons.length_in_hand`)."""

    LONG = "long"
    MEDIUM = "medium"
    SHORT = "short"


@dataclass
class WeaponState:
    """A weapon as the engine sees it. ``item_id`` empty = unarmed.

    The rate fields carry weapons.md's Notes column for missile weapons
    (tarmar-studio #781); :func:`tarmar_engine.weapons.missile_rate_from_note`
    reads them off the published note so a game never retypes the numbers.
    Their defaults — never a second shot, loaded every turn — are the
    behaviour of every weapon the table gives no note.
    """

    item_id: str = ""
    name: str = "bare hands"
    weapon_class: str = UNARMED_WEAPON_CLASS
    damage: str = "1d6-3"
    str_req: int = 0
    is_missile: bool = False
    is_thrown: bool = False
    #: A dagger: usable at HTH range ("Bare hands or dagger", the HTH table),
    #: and what DRAW DAGGER (u) readies.
    hth_usable: bool = False
    #: attack-rolls.md fumble 6: "weapon takes stress (breaks on a second
    #: fumble)". The stress belongs to the weapon, so it travels with it.
    stressed: bool = False
    #: weapons.md "2 shots/turn if adjDEX N+": N, or 0 for never.
    double_shot_dex: int = 0
    #: weapons.md crossbow notes: turns per shot at base (2 = every other
    #: turn, 3 = every 3rd turn); 1 = every turn.
    reload_turns: int = 1
    #: …and the adjDEX that shortens it ("every if 14+"), with the cycle it
    #: shortens to. 0 = no quicker cycle.
    quick_reload_dex: int = 0
    quick_reload_turns: int = 1
    #: Turns until this weapon is loaded again (0 = loaded). It belongs to
    #: the weapon, so a fired crossbow dropped and picked up is still
    #: unloaded (review of #781).
    reload_turns_left: int = 0
    #: Takes both hands, so a shield gives its holder nothing
    #: (armor-and-shields.md; :meth:`CombatantState.shield_counts_beside`,
    #: tarmar-engine #128). Written to a snapshot only when set.
    two_handed: bool = False
    #: How far it reaches: a :class:`WeaponLength`. A dagger is short whatever
    #: this says (:func:`.weapons.fits_in_close`), so a battle saved before
    #: the field plays on as it was. Nothing for a bow or crossbow, which
    #: makes no melee attack. Written to a snapshot only when set.
    length: str = WeaponLength.MEDIUM
    #: The weapon's own modifier to hit, a magic or granted bonus the item
    #: carries (tarmar-studio #431). It is added to the bonus of every blow
    #: struck with the weapon in which the striker's skill counts
    #: (:func:`.combat_math.attack_numbers`), so not to a blow made bare-handed
    #: or with the Flexible / Snare row of a grapple. A weapon's own damage
    #: modifier is the game's to fold into ``damage``. Written to a snapshot
    #: only when set.
    to_hit_modifier: int = 0

    def __post_init__(self) -> None:
        """Refuse a length that is none, which would play as a medium one.

        Raises:
            ValueError: when ``length`` is no :class:`WeaponLength`.
        """
        if self.length not in tuple(WeaponLength):
            raise ValueError(
                f"{self.name}: length must be one of "
                f"{', '.join(WeaponLength)}, not {self.length!r}"
            )


@dataclass
class GroundWeapon:
    """A weapon lying in a hex: dropped by a fumble, dropped to change or pick
    up another, or thrown (tarmar-studio #780/#812)."""

    q: int
    r: int
    weapon: WeaponState = field(default_factory=WeaponState)

    @property
    def position(self) -> tuple[int, int]:
        return (self.q, self.r)


@dataclass
class RunawayState:
    """A spell running away from its caster (tarmar-engine #30).

    Kept on the combatant it feeds on, across turns and in the snapshot,
    only by a profile with injected Runaway rules
    (``tarmar_engine.magic.RunawayRules``).

    Attributes:
        spell_key: The spell that ran away.
        original_cost: The mana its casting cost, pushed mana included.
        turns_running: 0 on the turn it starts; one more at each drain.
        caught_from: The combatant whose Runaway a failed helper's anchor
            spread to this one, or ``None``.
        target_id: The friend a continuing spell was cast on (tarmar-studio
            #372), or ``None`` for one on the combatant, and for any other
            spell. Written to a snapshot only when set, under
            :data:`FIGURE_ADDITIONS_KEY`.
    """

    spell_key: str
    original_cost: int
    turns_running: int = 0
    caught_from: int | None = None
    target_id: int | None = None


@dataclass
class FriendSpell:
    """A continuing spell a friend keeps up on a combatant (tarmar-studio
    #372).

    Kept on the figure it protects, so whatever reads that figure's defences
    finds it there; its caster renews it and pays for it
    (:meth:`BattleState.spells_kept_by`).

    Attributes:
        spell_key: The spell.
        caster_id: The combatant who keeps it up.
    """

    spell_key: str
    caster_id: int


@dataclass
class CounterState:
    """A counter a defender has declared against a caster (tarmar-engine #31).

    Kept on the defender from its declaration until the caster's cast meets
    it, or until the Actions phase ends, whichever comes first; only a
    profile with injected Counterspell rules
    (``tarmar_engine.magic.CounterspellRules``) declares one.

    Attributes:
        caster_id: The caster the counter opposes.
        mana_committed: The mana the defender paid to declare it.
        declared_turn: The turn it was declared.
    """

    caster_id: int
    mana_committed: int
    declared_turn: int


@dataclass
class ContestState:
    """A spell standing countered, which its caster may press again
    (tarmar-engine #31).

    Kept on the caster across turns, and in the snapshot, until the caster
    gets the spell through, a cast of it meets no counter, or the caster
    chooses anything but casting it again at the same target.

    Attributes:
        spell_key: The spell countered.
        target_id: The target it was cast at.
        defender_ids: The combatants whose counter stopped it last.
        turns: How many times it has been countered in this contest.
        target_hex: The hex it was aimed at, for a cast that named a hex and
            no figure (tarmar-studio #365), or ``None``. Written to a
            snapshot only when set, under :data:`FIGURE_ADDITIONS_KEY`.
    """

    spell_key: str
    target_id: int | str | None
    defender_ids: list[int]
    turns: int
    target_hex: tuple[int, int] | None = None


@dataclass
class CraftState:
    """A working its caster is crafting over several turns (tarmar-engine
    #77).

    Kept on the caster across turns, and in the snapshot, from the craft
    action that begins it until the working goes off or is lost; only a
    profile with injected True Magic rules
    (``tarmar_engine.magic.TrueMagicRules``) begins one. The mana gathered so
    far is not stored: it is always ``TrueMagicRules.gathered`` of the craft,
    because a share that cannot be taken ends the craft before ``turns_done``
    rises.

    Attributes:
        spell_key: The working crafted: its key names its effect and tier.
        push_mana: The mana pushed past the working's tier, fixed when the
            craft begins.
        borrow: May a share the pool cannot pay be borrowed? Fixed when the
            craft begins.
        turns_done: The craft actions taken, the first included.
        borrowed: How much of the mana gathered was borrowed.
        target_id: The figure the latest craft action named, or ``None``.
    """

    spell_key: str
    push_mana: int
    borrow: bool
    turns_done: int
    borrowed: int
    target_id: int | None


@dataclass
class CombatantState:
    """One combatant's full mutable state plus the frozen stat snapshot."""

    combatant_id: int
    name: str
    archetype: str = ""
    # Attribute snapshot (effective values; DEX is combat DEX with the
    # armour penalty folded in, per attack-rolls.md).
    strength: int = 10
    dexterity: int = 10
    intelligence: int = 10
    wisdom: int = 10
    constitution: int = 10
    # Pools. ``fatigue``/``body`` are current values and may go negative —
    # the injury thresholds live below zero (tarmar-studio's characters.models).
    max_fatigue: int = 20
    max_body: int = 14
    fatigue: int = 20
    body: int = 14
    # Spatial state.
    q: int = 0
    r: int = 0
    facing: int = 0
    # Loadout snapshot.
    weapon: WeaponState = field(default_factory=WeaponState)
    weapon_skill_level: int = 0
    #: The figure's level in the Weapon Parry skill, whatever weapon it
    #: holds: what its DEFEND adds to the +4 with a melee weapon in hand
    #: (``combat_math.weapon_parry_bonus``, which caps it; tarmar-studio
    #: #372). Written to a snapshot only when set.
    weapon_parry_level: int = 0
    armour_tier: str = "None"
    stops: int = 0
    #: The Target Number bonus of the shield carried ready, whatever weapon is
    #: in hand: it counts while :attr:`shield_counts` says so.
    shield_bonus: int = 0
    #: How much of ``stops`` is the shield's: the Stops of the shield carried ready,
    #: counted in ``stops`` already and never added to it. A held figure's
    #: shield stops nothing (``combat_math.stops_counted``, tarmar-studio
    #: #372). Written to a snapshot only when set; a battle saved without it
    #: plays on with every stop counted as armour.
    shield_stops: int = 0
    #: How much of ``dexterity`` is the shield's: its DEX penalty, 0 or less,
    #: taken off ``dexterity`` already. It is given back while the shield does
    #: not count (:attr:`adjusted_dexterity`, tarmar-engine #128). Written to
    #: a snapshot only when set.
    shield_dex_penalty: int = 0
    move_walk: int = 4
    move_jog: int = 7
    #: movement.md gait distances. A gait the figure may not use — chainmail
    #: and heavier "Cannot Run or Sprint", a Medium load likewise, leather
    #: "Cannot Sprint" (armor-and-shields.md, movement.md) — is 0, and the
    #: option that needs it is not offered (tarmar-studio #778/#818). Sprint
    #: defaults to 0 so a game that has not seated a sprint distance gets
    #: none, rather than one invented here.
    move_run: int = 12
    move_sprint: int = 0
    #: movement.md's Movement Modifier (CON + STR + DEX modifiers). Read by
    #: the HTH entry condition "has a lower movement modifier than you".
    movement_modifier: int = 0
    #: Weapons carried but not in hand — slung, sheathed, a spare dagger.
    #: READY WEAPON (e), CHANGE WEAPON (m) and DRAW DAGGER (u) take from here.
    spare_weapons: list[WeaponState] = field(default_factory=list)
    #: Effective Weapon-skill level with each weapon by ``item_id``: what a
    #: figure's skill becomes when it readies, changes to or picks up that
    #: weapon. A weapon missing from the map is used at level 0; the engine
    #: records the readied weapon's level here whenever it leaves the hand.
    weapon_skills: dict[str, int] = field(default_factory=dict)
    # Magic.
    max_mana: int = 0
    mana: int = 0
    spells: list[str] = field(default_factory=list)
    #: The continuing spells the combatant keeps up on itself.
    active_spells: list[str] = field(default_factory=list)
    #: Those friends keep up on it (tarmar-studio #372). Written to a
    #: snapshot only when there are any, under :data:`FIGURE_ADDITIONS_KEY`.
    friend_spells: list[FriendSpell] = field(default_factory=list)
    #: spell-mastery.md level per spell key (2 = no gestures, 3 = no verbal
    #: incantation). A spell missing from the map is at level 1. A grappled
    #: caster renews only level 2+ spells and casts only level 3+ ones
    #: (tarmar-studio #821).
    spell_mastery: dict[str, int] = field(default_factory=dict)
    #: Recorded per-spell skill levels, by spell key, as the game
    #: keeps them (tarmar-studio derives them from ``Character.spells``). Read by
    #: injected Channel rules (``tarmar_engine.magic.ChannelRules``) and, with
    #: a familiarity bonus injected, by a counter's opposed roll
    #: (``tarmar_engine.magic.CounterspellRules``); a spell missing from the
    #: map is at level 0. The menu reads only whether any is recorded, which
    #: makes a figure a mage (``tarmar_engine.policy._is_mage``).
    spell_skill_levels: dict[str, int] = field(default_factory=dict)
    #: The caster's level in general skills a kind of magic's Channel may
    #: derive from instead of the spell's own level, by the injected skill
    #: key (``ChannelDerivation.source_skill``). Missing: level 0.
    skill_levels: dict[str, int] = field(default_factory=dict)
    #: Mana borrowed and not yet settled (tarmar-engine #28). Only a profile
    #: with injected Borrowing rules adds to it; it persists across turns,
    #: and the caller writes it back to the character after the battle.
    #: Written to a snapshot only when something is owed.
    debt: int = 0
    #: The spell running away from this combatant (tarmar-engine #30), or
    #: ``None``. Only a profile with injected Runaway rules starts one; it
    #: persists across turns until it is anchored or the combatant dies.
    #: Written to a snapshot only when set.
    runaway: RunawayState | None = None
    #: The turns each Runaway this combatant anchored had run, by spell key
    #: (tarmar-engine #30): its growth is added to a recast of the spell's
    #: rolled effect while the key is here. A key leaves when this combatant
    #: no longer keeps its spell up on anyone. Written to a snapshot only
    #: when non-empty.
    anchored_turns_running: dict[str, int] = field(default_factory=dict)
    #: The counter this combatant has declared and not yet seen resolved
    #: (tarmar-engine #31), or ``None``. Written to a snapshot only when set.
    counter: CounterState | None = None
    #: The spell of this combatant's that stands countered, which it may
    #: press again (tarmar-engine #31), or ``None``. Persists across turns.
    #: Written to a snapshot only when set.
    contest: ContestState | None = None
    #: The working this combatant is crafting (tarmar-engine #77), or
    #: ``None``. Only a profile with injected True Magic rules begins one; it
    #: persists across turns until the working goes off or is lost. Written
    #: to a snapshot only when set.
    crafting: CraftState | None = None
    # Team tag. Empty means free-for-all — this combatant is its own team of
    # one, an enemy of everybody. A non-empty tag makes every combatant
    # carrying the same tag a teammate: never offered as a target
    # (``BattleState.enemies_of`` is the one gate all targeting reads
    # through), and victory upstream is last *team* standing.
    team: str = ""
    # Figure size and kind. ``size_hexes`` > 1 means a multi-hex footprint
    # (tarmar_engine.hexes); ``is_beast`` routes the AI's melee-only subset
    # and body-based flee/defend thresholds (battle.policy).
    size_hexes: int = 1
    is_beast: bool = False
    # Turn state.
    alive: bool = True
    conscious: bool = True
    #: Did a Runaway take the last of this figure's mana? While none has come
    #: back, that alone keeps it unconscious, whatever its Fatigue and Body
    #: (``reactions.InjuryReactions.what_keeps_down``, tarmar-studio #372). Over
    #: when the figure wakes, or starts a turn on its feet however it got
    #: there. Written to a snapshot only when set.
    emptied_by_runaway: bool = False
    prone: bool = False
    # Fumble state (attack-rolls.md §7): off-balance costs −2 on the next
    # action, whatever that action is (tarmar-studio #811). Weapon stress
    # lives on the weapon (``WeaponState.stressed``).
    off_balance: bool = False
    # Whether this engagement's One Last Shot has been taken — reset the
    # first turn the figure starts disengaged (tarmar-studio #776). A
    # crossbow's reload is the weapon's own (``WeaponState``).
    last_shot_spent: bool = False
    # Enemies this figure is in hand-to-hand with: entered by a grapple
    # attempt or an HTH strike, kept while the two stay adjacent or until a
    # DISENGAGE (v) succeeds. Both records agree and name only a partner
    # beside the figure: anything that moves a figure parts it from a
    # partner it leaves (BattleState.part_hand_to_hand_out_of_reach), and
    # BattleState.hand_to_hand_record_faults says where they do not. Inside
    # it neither needs an entry condition again, a strike with bare hands or
    # a dagger (t) takes the HTH +4, and the figure's menu is the HTH table
    # (hand-to-hand-and-grappling.md; tarmar-studio #867, tarmar-engine #19).
    hth_with: list[int] = field(default_factory=list)
    # Enemies a Game Master has ruled this figure may enter hand-to-hand
    # with by agreement ("or they simply agree", hand-to-hand-and-
    # grappling.md). The consuming game fills it from its own record of the
    # ruling (tarmar-studio #867); the engine reads it as one more entry
    # condition, holding for the pair when either figure lists the other.
    # Written to a snapshot only when it names someone.
    hth_agreed_with: list[int] = field(default_factory=list)
    # The magic bounds a Game Master has lifted for this figure, each one of
    # ``magic.LIFTABLE_BOUNDS`` (Channel, Push's own cap, a counter's
    # commitment bounds). The consuming game fills it from its own record of
    # the ruling (tarmar-studio #37); the menu and the engine read it through
    # ``magic.bound_lifted``. Written to a snapshot only when it lifts one.
    lifted_magic_bounds: list[str] = field(default_factory=list)
    # The workings a Game Master has named for this figure, by working key
    # (tarmar-engine #77): the only ones it may craft of an effect that needs
    # a grant. The consuming game fills it from its own record of the ruling,
    # as it fills ``hth_agreed_with``; the menu and the engine read it
    # through ``magic.MagicRules.granted`` and never change it. Written to a
    # snapshot only when it names one.
    granted_workings: list[str] = field(default_factory=list)
    # Defend chosen this turn (+4 TN vs melee, and Weapon Parry's on top)
    defending: bool = False
    # Dodge chosen this turn (combat_math.DODGE_TEXT is what it gives)
    dodging: bool = False
    yielded: bool = False  # yielded initial movement, moves in phase 4
    # HTH grapple state (hand-to-hand-and-grappling.md). Exactly one of a
    # held pair: the captive's grappled_by names their captor, the captor's
    # grappling names who they hold. Persistent across turns — deliberately
    # not cleared by reset_for_turn — the hold lasts until Struggle Free
    # succeeds or the grappler Releases, not just for the turn it starts.
    grappled_by: int | None = None
    grappling: int | None = None
    # The turn's chosen action-option (action-options.md letter) and its
    # parameters, decided by the policy before movement because the option
    # constrains both the move allowance and the phase-5 action.
    chosen_letter: str = ""
    chosen_target: int | None = None
    #: The hex the chosen cast is aimed at, axial ``(q, r)``, or ``None`` for
    #: one aimed at a figure (tarmar-studio #365;
    #: ``tarmar_engine.policy.legal_aim_hexes``). Written to a snapshot only
    #: when set, under :data:`FIGURE_ADDITIONS_KEY`.
    chosen_target_hex: tuple[int, int] | None = None
    chosen_spell: str = ""
    #: Extra mana the chosen cast pushes into its spell (tarmar-engine #27);
    #: 0 is an ordinary cast. Only a profile with injected Push rules acts on
    #: it.
    chosen_push_mana: int = 0
    #: Does the chosen cast borrow the mana it lacks (tarmar-engine #28)?
    #: Only a profile with injected Borrowing rules acts on it. Written to a
    #: snapshot only when set.
    chosen_borrow: bool = False
    #: Is the chosen cast a True cast (tarmar-engine #77)? Only a profile
    #: with injected True Magic rules acts on it. Written to a snapshot only
    #: when set.
    chosen_true_cast: bool = False
    #: The combatant whose Runaway the chosen action anchors, the actor's own
    #: id for its own (tarmar-engine #30), or ``None``. Written to a snapshot
    #: only when set.
    chosen_anchor: int | None = None
    #: The counter the chosen action declares, ``(caster id, mana to
    #: commit)`` (tarmar-engine #31), or ``None``. Written to a snapshot only
    #: when set.
    chosen_counter: tuple[int, int] | None = None
    #: The hex the chosen option places the figure at, axial ``(q, r)``, or
    #: ``None`` for the move the option derives itself (tarmar-engine #20;
    #: ``tarmar_engine.movement``).
    chosen_destination: tuple[int, int] | None = None
    moved_this_turn: bool = False
    dealt_damage_this_turn: bool = False
    took_damage_this_turn: bool = False
    # special-combat-situations.md's Forced Retreat: "If you dealt physical
    # hits and took none". A landed weapon or bare-handed blow, whatever the
    # armour stopped; spells are not physical hits (tarmar-studio #813).
    dealt_physical_hit_this_turn: bool = False
    took_physical_hit_this_turn: bool = False
    #: Did a grapple this figure was in, holding or held, end this turn,
    #: whichever way? Forced Retreat is closed to it, by it and against it,
    #: until the next turn (``retreat.TarmarForcedRetreat.fresh_from_a_hold``,
    #: tarmar-studio #372). Written to a snapshot only when set.
    hold_ended_this_turn: bool = False
    #: Did a healing spell wake this figure this turn? It is up in the fight
    #: again, and does nothing of its own until the next turn (:attr:`may_act`,
    #: tarmar-studio #372). Written to a snapshot only when set.
    woke_this_turn: bool = False
    #: Has this figure made its one free attack of the turn, at an enemy
    #: stepping inside its longer weapon (``movement.why_no_free_strike``,
    #: tarmar-studio #369)? Written to a snapshot only when set.
    free_strike_made_this_turn: bool = False
    #: The weapon that free attack fumbled away or broke, by name, or "" for
    #: none: an ATTACK or CHARGE ATTACK the figure had chosen and not yet made
    #: goes with it (``actions.REFUSED_WEAPON_LOST``). Written to a snapshot
    #: only when set.
    weapon_lost_this_turn: str = ""
    # Enemies this figure was adjacent to when it disengaged (option n) this
    # turn: a slower one may still strike it, at the adjDEX difference
    # (special-combat-situations.md, tarmar-studio #777).
    disengaged_from: list[int] = field(default_factory=list)
    # Post-armour damage taken this turn, as a count. Feeds the profile
    # seam's reaction and retreat mechanics (tarmar_engine.reactions /
    # tarmar_engine.retreat); the Tarmar profile maintains it but keys no
    # behavior off it.
    hits_this_turn: int = 0
    # Melee-structure reaction flag: wounded by this-many-hits-last-turn
    # (rolled forward by HitCountReactions.end_of_turn, read by its
    # dx_penalty). Unused by the Tarmar profile.
    wounded_last_turn: bool = False
    # Melee-structure forced-retreat entitlements: ids of enemies this
    # combatant hit with damaging melee blows this turn, each spent by one
    # push (tarmar_engine.retreat.MeleeStyleForcedRetreat). Unused by the
    # Tarmar profile, whose phase 6 keys off the damage flags above.
    retreat_push_targets_this_turn: list[int] = field(default_factory=list)
    # Fatal roll chain: sequence numbers of the to-hit/damage/threshold roll
    # events that led to this combatant's death (filled by the engine).
    fatal_chain: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Refuse a shield's share of the stops that is no share of them, and
        a DEX penalty that would add to DEX.

        Raises:
            ValueError: when ``shield_stops`` is below 0 or above ``stops``,
                or ``shield_dex_penalty`` is above 0.
        """
        if not 0 <= self.shield_stops <= self.stops:
            raise ValueError(
                f"{self.name}: shield_stops must be between 0 and stops "
                f"({self.stops}), which it is a part of, not {self.shield_stops}"
            )
        if self.shield_dex_penalty > 0:
            raise ValueError(
                f"{self.name}: shield_dex_penalty must be 0 or less, not "
                f"{self.shield_dex_penalty}"
            )

    @property
    def position(self) -> tuple[int, int]:
        return (self.q, self.r)

    @position.setter
    def position(self, value: tuple[int, int]) -> None:
        self.q, self.r = value

    @property
    def weapon_stressed(self) -> bool:
        """Is the readied weapon stressed? Read-only: the stress is the
        weapon's own (``WeaponState.stressed``) since v0.9.5, and this name
        stays for every reader of the old field."""
        return self.weapon.stressed

    @staticmethod
    def shield_counts_beside(weapon: WeaponState) -> bool:
        """Does a shield count with ``weapon`` in hand?

        armor-and-shields.md: "Beside a weapon that takes both hands ... a
        shield gives you nothing" (Spencer's direction of 2026-12-15,
        tarmar-engine #128). The one rule: its Target Number bonus, its stops
        and its DEX penalty count together or not at all. Empty hands let it
        count.
        """
        return not weapon.two_handed

    @property
    def shield_counts(self) -> bool:
        """Does the figure's shield count with what it has in hand now?"""
        return self.shield_counts_beside(self.weapon)

    @property
    def has_shield(self) -> bool:
        """Does it carry a shield ready that gives or costs it anything?"""
        return bool(self.shield_bonus or self.shield_stops or self.shield_dex_penalty)

    def dexterity_with(self, weapon: WeaponState) -> int:
        """Its combat DEX with ``weapon`` in hand: without its shield's
        penalty when the shield does not count beside that weapon."""
        if self.shield_counts_beside(weapon):
            return self.dexterity
        return self.dexterity - self.shield_dex_penalty

    @property
    def adjusted_dexterity(self) -> int:
        """Its combat DEX now, adjDEX: what every roll, order, forecast and
        score reads, and never :attr:`dexterity` itself, which holds the
        shield's penalty whether or not the shield counts."""
        return self.dexterity_with(self.weapon)

    @property
    def active(self) -> bool:
        """Still fighting: alive and conscious."""
        return self.alive and self.conscious

    @property
    def may_act(self) -> bool:
        """Still fighting, and not woken only this turn: a figure a healing
        spell wakes acts from the next one (house reading
        ``woken_figure_acts_next_turn``)."""
        return self.active and not self.woke_this_turn

    @property
    def footprint(self) -> tuple[tuple[int, int], ...]:
        """The hex cluster this figure occupies (head hex first)."""
        return hexes.footprint(self.position, self.facing, self.size_hexes)

    @property
    def front_hexes(self) -> frozenset[tuple[int, int]]:
        """The hexes this figure attacks into and engages through."""
        return hexes.front_hexes(self.position, self.facing, self.size_hexes)

    @property
    def dex_bonus(self) -> int:
        """d20 to-hit bonus from combat DEX on the shared STR/DEX ladder
        (``tarmar_rules.dex_modifier``)."""
        return dex_modifier(self.adjusted_dexterity)

    @property
    def renewal_order_key(self) -> int:
        """Phase-2 ordering: DEX+INT+WIS, high first (turn-sequence.md)."""
        return self.adjusted_dexterity + self.intelligence + self.wisdom

    def reset_for_turn(self) -> None:
        """Clear the per-turn flags at the start of a turn."""
        self.defending = False
        self.dodging = False
        self.yielded = False
        self.chosen_letter = ""
        self.chosen_target = None
        self.chosen_target_hex = None
        self.chosen_spell = ""
        self.chosen_push_mana = 0
        self.chosen_borrow = False
        self.chosen_true_cast = False
        self.chosen_anchor = None
        self.chosen_counter = None
        self.chosen_destination = None
        self.moved_this_turn = False
        self.dealt_damage_this_turn = False
        self.took_damage_this_turn = False
        self.dealt_physical_hit_this_turn = False
        self.took_physical_hit_this_turn = False
        self.hold_ended_this_turn = False
        self.woke_this_turn = False
        self.free_strike_made_this_turn = False
        self.weapon_lost_this_turn = ""
        self.disengaged_from = []
        self.hits_this_turn = 0
        self.retreat_push_targets_this_turn = []
        # One that is up has come back from whatever felled it, whoever put it
        # on its feet, so an old Runaway is no reason for its next fall.
        if self.conscious:
            self.emptied_by_runaway = False


#: Combatant fields :meth:`BattleState.to_dict` writes only when they hold
#: something other than their default; :meth:`BattleState.from_dict`
#: restores a missing one to its default.
SNAPSHOT_FIELDS_WRITTEN_WHEN_SET: tuple[str, ...] = (
    "hth_agreed_with",
    "lifted_magic_bounds",
    "debt",
    "chosen_borrow",
    "runaway",
    "chosen_anchor",
    "anchored_turns_running",
    "counter",
    "contest",
    "chosen_counter",
    "crafting",
    "granted_workings",
    "chosen_true_cast",
)

#: The snapshot's key for what its figures hold that v0.9.32 and before have
#: no field for (:mod:`.snapshot_baseline`), by combatant id; and for what the
#: weapons lying on the ground do, by their place in the list.
FIGURE_ADDITIONS_KEY = "figure_additions"
GROUND_WEAPON_ADDITIONS_KEY = "ground_weapon_additions"
#: The snapshot's key for what its figures and the weapons on the ground hold
#: that v0.9.38 and before have no field for
#: (:data:`.snapshot_baseline.FIELDS_BEFORE_LATER_ADDITIONS`): every field
#: added since, and every one added later. v0.9.33 to v0.9.38 pass over it;
#: from v0.9.39 it is read leaving out what the release has no field for, so
#: a battle from a later release loads in an earlier one without them.
LATER_ADDITIONS_KEY = "later_additions"
#: Under :data:`LATER_ADDITIONS_KEY`, the figures' by combatant id and the
#: ground's by place, as the two keys above hold theirs.
LATER_FIGURE_ADDITIONS_KEY = "figures"
LATER_GROUND_WEAPON_ADDITIONS_KEY = "ground_weapons"

#: The combatant fields a snapshot holds as a mapping, and the state class
#: :meth:`BattleState.from_dict` rebuilds each as.
_SNAPSHOT_STATE_CLASSES: Mapping[str, type] = {
    "runaway": RunawayState,
    "counter": CounterState,
    "contest": ContestState,
    "crafting": CraftState,
}


def _default_of(held: Field) -> object:
    """What a dataclass field holds when nothing is given for it;
    :data:`~dataclasses.MISSING` for one that must be given."""
    if held.default_factory is not MISSING:
        return held.default_factory()
    return held.default


#: What each field written only when set holds when it is not.
SNAPSHOT_FIELD_DEFAULTS: dict[str, object] = {
    held.name: _default_of(held)
    for held in fields(CombatantState)
    if held.name in SNAPSHOT_FIELDS_WRITTEN_WHEN_SET
}


def _take_additions(
    whole: Any,
    saved: dict,
    known_by_class: Mapping[str, frozenset[str]] = FIELDS_BEFORE_ADDITIONS,
) -> dict:
    """Take out of a snapshot every field an older release has no name for,
    and return those that are set.

    Any field ``known_by_class`` does not name is one, on the figure or on
    whatever it holds at any depth, so a field added to a class is saved apart
    by being added.

    Args:
        whole: The figure, weapon or state saved.
        saved: What :func:`dataclasses.asdict` made of it, which loses them.
        known_by_class: The fields the older release has, by class name:
            v0.9.32's (:mod:`.snapshot_baseline`) unless another is given.

    Returns:
        Each field taken that holds something other than its default, by name;
        and under a field left in place, what was taken from what it holds. A
        list's are by their place in it, a string as JSON has it.
    """
    known = known_by_class[type(whole).__name__]
    additions: dict = {}
    for held in fields(whole):
        if held.name not in saved:
            continue
        value = getattr(whole, held.name)
        if held.name not in known:
            taken = saved.pop(held.name)
            if value != _default_of(held):
                additions[held.name] = taken
            continue
        within: dict = {}
        if is_dataclass(value):
            within = _take_additions(value, saved[held.name], known_by_class)
        elif isinstance(value, list) and value and is_dataclass(value[0]):
            within = _take_additions_of_each(value, saved[held.name], known_by_class)
        if within:
            additions[held.name] = within
    return additions


def _take_additions_of_each(
    whole: list,
    saved: list[dict],
    known_by_class: Mapping[str, frozenset[str]] = FIELDS_BEFORE_ADDITIONS,
) -> dict[str, dict]:
    """:func:`_take_additions` of each in a list, by its place, for those
    that have any."""
    taken = {
        str(place): _take_additions(held, saved[place], known_by_class)
        for place, held in enumerate(whole)
    }
    return {place: additions for place, additions in taken.items() if additions}


def _with_additions(saved: dict, additions: dict) -> dict:
    """A snapshot with its additions (:func:`_take_additions`) put back;
    ``saved`` is left as it was. What is under a field that was left in place
    goes back into what that field holds."""
    whole = {**saved}
    for name, value in additions.items():
        if name not in saved:
            whole[name] = value
        elif isinstance(saved[name], list):
            whole[name] = _with_additions_to_each(saved[name], value)
        else:
            whole[name] = _with_additions(saved[name], value)
    return whole


def _with_additions_to_each(saved: list[dict], additions: dict) -> list[dict]:
    """:func:`_with_additions` for each in a list, by its place."""
    return [
        _with_additions(held, additions.get(str(place), {}))
        for place, held in enumerate(saved)
    ]


@cache
def _held_class(whole: type, name: str) -> type | None:
    """The state class a field of ``whole`` holds, alone, in a list or as an
    optional; None for one that holds no state class."""
    hint = get_type_hints(whole)[name]
    for candidate in (hint, *get_args(hint)):
        if isinstance(candidate, type) and is_dataclass(candidate):
            return candidate
    return None


def _known_only(whole: type, saved: Any) -> Any:
    """What a snapshot holds for a ``whole``, or a list of them, with every
    field this release has no name for left out, at any depth."""
    if isinstance(saved, list):
        return [_known_only(whole, held) for held in saved]
    if not isinstance(saved, dict):
        return saved
    names = {held.name for held in fields(whole)}
    kept = {}
    for name, value in saved.items():
        if name not in names:
            continue
        held = _held_class(whole, name)
        kept[name] = value if held is None else _known_only(held, value)
    return kept


def _with_later_additions(whole: type, saved: dict, additions: dict) -> dict:
    """:func:`_with_additions` for what is under :data:`LATER_ADDITIONS_KEY`,
    leaving out any field this release has no name for, so a battle saved by
    a later one loads here without it.

    Args:
        whole: The class ``saved`` is of.
        saved: Its snapshot, with the other additions put back; left as it was.
        additions: Its later additions (:func:`_take_additions`).
    """
    names = {held.name for held in fields(whole)}
    merged = {**saved}
    for name, value in additions.items():
        if name not in names:
            continue
        held = _held_class(whole, name)
        if name not in saved:
            merged[name] = value if held is None else _known_only(held, value)
        elif held is not None and isinstance(saved[name], list):
            merged[name] = [
                _with_later_additions(held, one, value.get(str(place), {}))
                for place, one in enumerate(saved[name])
            ]
        elif held is not None and saved[name] is not None:
            merged[name] = _with_later_additions(held, saved[name], value)
    return merged


@dataclass
class BattleState:
    """The whole battle between turns: arena, combatants, event counter."""

    arena_radius: int = 8
    turn: int = 0
    next_sequence: int = 1
    combatants: list[CombatantState] = field(default_factory=list)
    #: Weapons lying on the field (tarmar-studio #780).
    ground_weapons: list[GroundWeapon] = field(default_factory=list)

    def active_combatants(self) -> list[CombatantState]:
        return [combatant for combatant in self.combatants if combatant.active]

    def part_hand_to_hand_out_of_reach(
        self, figure: CombatantState, *, driven_from: CombatantState | None = None
    ) -> list[CombatantState]:
        """Part ``figure`` from every active hand-to-hand partner no longer
        beside it, on both records, and return them (Spencer's ruling 17 of
        2026-12-09, tarmar-engine #116: the records agree with where the
        figures stand). Whatever moved the figure calls it: a step, a
        shift, a push, a turn of a body more than a hex long.

        A felled partner is left as it is, unparted and unreported: it is
        out of the fight, nothing reads it (``movement.in_hand_to_hand``
        reads only active partners, and :meth:`hand_to_hand_record_faults`
        skips it), and the next turn's start prunes it, as it prunes one
        felled beside the figure.

        Args:
            figure: The figure that moved.
            driven_from: A partner it is parted from even beside it: the one
                that pushed it back in a Forced Retreat and followed, since
                "Whatever moves the two of you apart puts you back at
                weapon's length" (Spencer's ruling of 2026-12-16,
                tarmar-studio #385).
        """
        parted = [
            other
            for other in self.combatants
            if other is not figure
            and other.active
            and (
                other.combatant_id in figure.hth_with
                or figure.combatant_id in other.hth_with
            )
            and (
                other is driven_from
                or not hexes.figures_adjacent(figure.footprint, other.footprint)
            )
        ]
        for other in parted:
            if other.combatant_id in figure.hth_with:
                figure.hth_with.remove(other.combatant_id)
            if figure.combatant_id in other.hth_with:
                other.hth_with.remove(figure.combatant_id)
        return parted

    def hand_to_hand_record_faults(self) -> list[str]:
        """Where two active figures' hand-to-hand records disagree with each
        other or with where they stand: a partner that does not name the
        figure back, or one not beside it. Empty when they agree. A felled
        partner may stay named until the turn's start prunes it; nothing
        reads it meanwhile (``movement.in_hand_to_hand`` reads only active
        partners)."""
        faults = []
        for figure in self.active_combatants():
            for partner_id in figure.hth_with:
                partner = self.by_id(partner_id)
                if not partner.active:
                    continue
                if figure.combatant_id not in partner.hth_with:
                    faults.append(
                        f"{figure.name} names {partner.name} as a hand-to-hand "
                        "partner, and is not named back"
                    )
                if not hexes.figures_adjacent(figure.footprint, partner.footprint):
                    faults.append(
                        f"{figure.name} and {partner.name} are recorded in "
                        "hand-to-hand and are not beside each other"
                    )
        return faults

    def enemies_of(self, combatant: CombatantState) -> list[CombatantState]:
        """Every other active combatant, minus living teammates.

        With no teams in play (every ``team`` empty) this is the historic
        free-for-all: everyone else is an enemy. A non-empty ``team`` names
        teammates, who are never enemies — the single chokepoint the AI's
        targeting, engagement, and combat math all read through.
        """
        return [
            other
            for other in self.combatants
            if other.active
            and other.combatant_id != combatant.combatant_id
            and (not combatant.team or other.team != combatant.team)
        ]

    def teammates_of(self, combatant: CombatantState) -> list[CombatantState]:
        """Every other living combatant sharing the combatant's team tag,
        conscious or not.

        The combatant itself is not among them, and a figure with no team
        tag has none: an empty tag is a team of one, never a shared team.
        """
        if not combatant.team:
            return []
        return [
            other
            for other in self.combatants
            if other.alive
            and other.combatant_id != combatant.combatant_id
            and other.team == combatant.team
        ]

    def spells_kept_by(
        self, caster: CombatantState
    ) -> list[tuple[str, CombatantState]]:
        """Every continuing spell the caster keeps up and the figure it is
        on: those on the caster itself, then those on friends, in the
        battle's order."""
        own = [(key, caster) for key in caster.active_spells]
        return own + [
            (kept.spell_key, figure)
            for figure in self.combatants
            for kept in figure.friend_spells
            if kept.caster_id == caster.combatant_id
        ]

    def occupied_hexes(self) -> set[tuple[int, int]]:
        """Every hex covered by a living figure's footprint."""
        return {
            cell
            for combatant in self.combatants
            if combatant.alive
            for cell in combatant.footprint
        }

    def figures_in(self, cells: Iterable[tuple[int, int]]) -> list[CombatantState]:
        """Every living figure, conscious or not, whose body covers any of
        ``cells``, each listed once: in the order of the first of the cells
        it covers, then by combatant id."""
        found: dict[int, CombatantState] = {}
        for cell in cells:
            for combatant in sorted(
                self.combatants, key=lambda figure: figure.combatant_id
            ):
                if combatant.alive and cell in combatant.footprint:
                    found.setdefault(combatant.combatant_id, combatant)
        return list(found.values())

    def by_id(self, combatant_id: int) -> CombatantState:
        for combatant in self.combatants:
            if combatant.combatant_id == combatant_id:
                return combatant
        raise KeyError(f"No combatant with id {combatant_id}")

    def to_dict(self) -> dict:
        data = asdict(self)
        # A Game Master's agreement (tarmar-studio #867) and lifted magic
        # bounds (tarmar-studio #37), Borrowing's debt
        # and choice (tarmar-engine #28), a Runaway and its anchor choice
        # (#30), a counter, a contest and a counter choice (#31), a
        # craft, granted workings and a True cast choice (#77) are
        # written only when set, so a battle that uses none of them
        # snapshots as it always has. "Set" is "not the default": a chosen
        # anchor may name combatant 0. What an older engine has no field for
        # goes beside the figures, by combatant id (a string, as JSON has
        # it), or beside the weapons on the ground, and only when there is any.
        # A field of the battle's own that it lacks stays at the top, where it
        # is passed over, and is written only when set too.
        known = FIELDS_BEFORE_ADDITIONS[type(self).__name__]
        for held in fields(self):
            unset = getattr(self, held.name) == _default_of(held)
            if held.name not in known and unset:
                del data[held.name]
        # A field v0.9.38 lacks as well is taken first, to a key of its own:
        # v0.9.33 to v0.9.38 put back what is beside the figures, and refuse
        # one there they have no name for too.
        added: dict[str, dict] = {}
        later: dict[str, dict] = {}
        for combatant, saved in zip(self.combatants, data["combatants"], strict=True):
            for name in SNAPSHOT_FIELDS_WRITTEN_WHEN_SET:
                if saved[name] == SNAPSHOT_FIELD_DEFAULTS[name]:
                    del saved[name]
            combatant_id = str(combatant.combatant_id)
            later_additions = _take_additions(
                combatant, saved, FIELDS_BEFORE_LATER_ADDITIONS
            )
            if later_additions:
                later[combatant_id] = later_additions
            additions = _take_additions(combatant, saved)
            if additions:
                added[combatant_id] = additions
        if added:
            data[FIGURE_ADDITIONS_KEY] = added
        later_lying = _take_additions_of_each(
            self.ground_weapons, data["ground_weapons"], FIELDS_BEFORE_LATER_ADDITIONS
        )
        lying = _take_additions_of_each(self.ground_weapons, data["ground_weapons"])
        if lying:
            data[GROUND_WEAPON_ADDITIONS_KEY] = lying
        later_kept = {
            key: held
            for key, held in (
                (LATER_FIGURE_ADDITIONS_KEY, later),
                (LATER_GROUND_WEAPON_ADDITIONS_KEY, later_lying),
            )
            if held
        }
        if later_kept:
            data[LATER_ADDITIONS_KEY] = later_kept
        return data

    @classmethod
    def from_dict(cls, data: dict) -> BattleState:
        combatants = []
        added = data.get(FIGURE_ADDITIONS_KEY, {})
        later = data.get(LATER_ADDITIONS_KEY, {})
        later_added = later.get(LATER_FIGURE_ADDITIONS_KEY, {})
        for raw_entry in data.get("combatants", []):
            combatant_id = str(raw_entry.get("combatant_id"))
            entry = _with_later_additions(
                CombatantState,
                _with_additions(raw_entry, added.get(combatant_id, {})),
                later_added.get(combatant_id, {}),
            )
            weapon = WeaponState(**entry.pop("weapon", {}))
            # Before v0.9.5 the stress flag sat on the combatant; a snapshot
            # written then carries it there, and it belongs to the weapon.
            if entry.pop("weapon_stressed", False):
                weapon.stressed = True
            spares = [WeaponState(**spare) for spare in entry.pop("spare_weapons", [])]
            # JSON has no tuple: a hex (tarmar-engine #20, tarmar-studio
            # #365) and a counter choice (#31) come back as lists, and each is
            # compared as a tuple.
            for name in ("chosen_destination", "chosen_counter", "chosen_target_hex"):
                pair = entry.pop(name, None)
                if pair is not None:
                    entry[name] = tuple(pair)
            for name, state_class in _SNAPSHOT_STATE_CLASSES.items():
                held = entry.pop(name, None)
                if held is not None:
                    entry[name] = state_class(**held)
            entry["friend_spells"] = [
                FriendSpell(**kept) for kept in entry.pop("friend_spells", [])
            ]
            contest = entry.get("contest")
            if contest is not None and contest.target_hex is not None:
                contest.target_hex = tuple(contest.target_hex)
            combatants.append(
                CombatantState(weapon=weapon, spare_weapons=spares, **entry)
            )
        later_lying = later.get(LATER_GROUND_WEAPON_ADDITIONS_KEY, {})
        ground = [
            GroundWeapon(**{**lying, "weapon": WeaponState(**lying["weapon"])})
            for lying in (
                _with_later_additions(
                    GroundWeapon, one, later_lying.get(str(place), {})
                )
                for place, one in enumerate(
                    _with_additions_to_each(
                        data.get("ground_weapons", []),
                        data.get(GROUND_WEAPON_ADDITIONS_KEY, {}),
                    )
                )
            )
        ]
        # Every other field is as JSON has it, one added since included; one
        # that JSON cannot hold as it is needs rebuilding here, and
        # tests/test_snapshot_rollback.py fails until it is.
        rest = {held.name: data[held.name] for held in fields(cls) if held.name in data}
        return cls(**{**rest, "combatants": combatants, "ground_weapons": ground})
