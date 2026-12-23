"""Attack arithmetic shared by the engine and the AI policy.

One function computes the Target Number and to-hit bonus for a prospective
attack — the policy scores candidates with it (via
``tarmar_rules.hit_probability``) and the engine resolves the real roll
with the very same numbers, so what the AI believed and what the dice faced
can never drift apart.

All base resolution comes from :mod:`.resolution` (the engine's face of the
drift-guarded
``tarmar_rules`` d20 core); this module only assembles its inputs from the battle state:
facing arcs and range bands (``tarmar_engine.hexes``), Defend/Dodge TN
bonuses (``special-combat-situations.md``), and active spell effects
(``battle.spells``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from . import actions, hexes, weapons
from . import resolution as combat
from .dice import parse_dice_expression, sum_ways, with_added_modifier
from .spells import DODGE_DEX_CHECK_PENALTY, Spell, get_spell
from .state import BattleState, CombatantState, WeaponState

#: ``"1 hex"`` / ``"8 hexes"``, here beside :func:`figure_distance` so the AI's
#: forecast and the engine's resolution log say the same thing about reach.
#: Defined in :mod:`hexes`, which names a far hex with it (tarmar-engine #97).
hexes_text = hexes.hexes_text

# attack-rolls.md §7 fumble table: off-balance is −2 to your next action.
OFF_BALANCE_PENALTY = 2

# Weapon Parry (skills-glossary.md, "Adds to your defense roll when parrying
# a melee attack with a weapon"; Spencer's ruling of 2026-12-15,
# tarmar-studio #372): what a level adds to a DEFEND's Target Number bonus,
# and the most the skill adds.
WEAPON_PARRY_TN_PER_LEVEL = 1
WEAPON_PARRY_TN_MOST = 3


@dataclass(frozen=True)
class AttackNumbers:
    """Everything known about an attack before any die is thrown."""

    target_number: int
    bonus: int
    arc: str
    situational: int
    range_penalty: int
    distance: int
    #: Is it a melee attack with a weapon that is no dagger made in
    #: hand-to-hand, at range zero (:func:`swings_at_range_zero`)? Its
    #: ``range_penalty`` is then :data:`.hexes.RANGE_ZERO_TO_HIT`.
    at_range_zero: bool = False


#: What a swing at range zero is called where it is printed.
RANGE_ZERO_WORDS = "range zero"


def reach_text(numbers: AttackNumbers) -> str:
    """Where an attack is made from, as the engine's log and the AI's
    forecast both print it after "at": ``"1 hex"``, or for a swing at range
    zero ``"range zero (-4 to hit)"`` (tarmar-engine #116)."""
    if numbers.at_range_zero:
        return f"{RANGE_ZERO_WORDS} ({numbers.range_penalty:+d} to hit)"
    return hexes_text(numbers.distance)


def hex_span_text(count: int) -> str:
    """``"a 9-hex"`` / ``"an 8-hex"`` / ``"an 18-hex"``: a span of hexes with
    the article its spoken number takes, for "within a 9-hex run".

    The number is read aloud for the article: "an" before eight, eleven,
    eighteen and the eighties, and before a leading thousands group that
    reads so (eleven thousand, eight hundred); "a" before every other.
    """
    leading = count
    while leading >= 1000:
        leading //= 1000
    vowel_sound = str(leading).startswith("8") or leading in (11, 18)
    article = "an" if vowel_sound else "a"
    return f"{article} {count}-hex"


#: The first letters that take "an" rather than "a" (:func:`with_article`).
ARTICLE_AN_LETTERS = frozenset("aeiou")


def with_article(word: str) -> str:
    """``word`` with its indefinite article: "an elf", "a Longbow", "an axe".

    The word form of :func:`hex_span_text`'s numeric one (tarmar-engine #59):
    "an" before a vowel letter, "a" before any other, whatever the case. The
    first letter suffices for every weapon, armour, race and tier name the
    engine's catalogs and the studio's default canon held on 2026-10-21; a
    name opening on a silent "h" ("hour") or a "you" or "w" sound ("unit",
    "one") would take the wrong article, and so would a leading digit ("a
    8-hex", "an 11-hex"), whose spoken number decides: that is
    :func:`hex_span_text`'s numeric form.

    Args:
        word: The word or name, as narration prints it.

    Returns:
        The article, a space, and ``word`` unchanged.

    Raises:
        ValueError: ``word`` is empty, which has no article.
    """
    if not word:
        raise ValueError("an empty word takes no article")
    article = "an" if word[0].casefold() in ARTICLE_AN_LETTERS else "a"
    return f"{article} {word}"


def listed_text(items: Iterable[str]) -> str:
    """Several names as a sentence lists them: "Ada", "Ada and Bram", "Ada,
    Bram and Cy", and "" for none. The one wording of such a list."""
    listed = list(items)
    if len(listed) <= 1:
        return "".join(listed)
    return f"{', '.join(listed[:-1])} and {listed[-1]}"


def figure_distance(a: CombatantState, b: CombatantState) -> int:
    """Hex distance between two combatants' footprints (closest edge)."""
    return hexes.figure_distance(a.footprint, b.footprint)


def figures_adjacent(a: CombatantState, b: CombatantState) -> bool:
    """Are two combatants in melee reach (footprints one hex apart)?"""
    return hexes.figures_adjacent(a.footprint, b.footprint)


def action_order_key(combatant: CombatantState) -> tuple[int, int]:
    """Where a figure acts in the Actions phase: adjusted DEX, high to low,
    ties to the lower combatant id (turn-sequence.md)."""
    return -combatant.adjusted_dexterity, combatant.combatant_id


def acts_before(first: CombatantState, second: CombatantState) -> bool:
    """Does ``first`` act before ``second`` in the Actions phase?"""
    return action_order_key(first) < action_order_key(second)


def in_close(attacker: CombatantState) -> bool:
    """Is the figure in hand-to-hand, as its own record has it: a partner in
    ``hth_with``, and no beast (a beast keeps its own attack)? The engine
    reads the board instead (``movement.in_hand_to_hand``) and passes it to
    :func:`attack_numbers`; a forecast reads the record."""
    return not attacker.is_beast and bool(attacker.hth_with)


def blow_lands_in_close(
    attacker: CombatantState, defender: CombatantState, *, attacker_in_close: bool
) -> bool:
    """Is a melee blow from ``attacker`` at ``defender`` made in hand-to-hand?

    Only when the attacker is in hand-to-hand (``attacker_in_close``) and
    the defender is beside it when the blow lands: its partner, or a figure
    beside it that is no partner (Spencer's rulings of 2026-12-08,
    tarmar-engine #116). A strike at a figure that has stepped away, as a
    disengaging figure is struck, is an ordinary melee attack, with neither
    range zero's −4 nor the HTH +4 (ruling 16, of 2026-12-09): the target is
    no longer in reach of the hex the pair fight in.
    """
    return attacker_in_close and figures_adjacent(attacker, defender)


def swings_at_range_zero(attacker: CombatantState, *, close: bool) -> bool:
    """Is ``attacker``'s melee attack made at range zero?

    Spencer's rulings of 2026-12-08 (tarmar-engine #116): hand-to-hand needs
    free hands or a dagger in hand, and any melee attack a figure in
    hand-to-hand (``close``) makes with a medium weapon in hand
    (:func:`.weapons.swings_in_close`; a long one makes none there,
    tarmar-studio #369) is at range zero, −4
    to hit (:data:`.hexes.RANGE_ZERO_TO_HIT`), whoever it is aimed at: its
    partner, or a figure beside it struck with an ATTACK or CHARGE ATTACK it
    chose before the pair closed.
    """
    return close and weapons.swings_in_close(attacker)


def strikes_short_in_close(attacker: CombatantState, *, close: bool) -> bool:
    """Is ``attacker``'s melee attack made in hand-to-hand with a short
    weapon, at the HTH +4 (Spencer's rulings of 2026-12-08, tarmar-engine
    #116, for bare hands and a dagger; tarmar-studio #369 for any short
    weapon, :func:`.weapons.has_short_weapon`)? Any melee attack a figure in
    hand-to-hand (``close``) makes with one in hand, whoever it is aimed at.
    An HTH strike adds the +4 itself; this is for an ATTACK or CHARGE
    ATTACK."""
    return close and weapons.has_short_weapon(attacker)


def engages(enemy: CombatantState) -> bool:
    """Can ``enemy`` engage anyone? movement.md: "In an armed enemy's front
    hex" — so armed (a weapon in hand, or a beast's natural ones) — and a
    prone figure has no front hexes ("Prone/crawling: All hexes count as
    rear"). tarmar-studio #820."""
    return enemy.active and not enemy.prone and weapons.is_armed(enemy)


def engaging_fronts(
    state: BattleState, actor: CombatantState
) -> list[tuple[frozenset[tuple[int, int]], int]]:
    """``(front hexes, size)`` of every enemy that :func:`engages`: what
    :func:`hexes.figure_engaged` weighs a body against, wherever it stands."""
    return [
        (enemy.front_hexes, enemy.size_hexes)
        for enemy in state.enemies_of(actor)
        if engages(enemy)
    ]


def is_engaged(state: BattleState, actor: CombatantState) -> bool:
    """Is ``actor`` engaged per movement.md's table, footprints included?

    Only enemies that :func:`engages` count. The Tarmar engagement seam
    (``engagement.TarmarEngagement``) reads this same function, so the AI's
    menu and the engine's movement stop cannot disagree.
    """
    return hexes.figure_engaged(
        actor.footprint, actor.size_hexes, engaging_fronts(state, actor)
    )


#: The entry reason for a pair a Game Master has ruled agree to hand-to-hand
#: (``CombatantState.hth_agreed_with``; tarmar-studio #867).
GAME_MASTER_AGREEMENT = "a Game Master rules they agree"


def hth_entry_reason(
    state: BattleState, actor: CombatantState, target: CombatantState
) -> str | None:
    """Why ``actor`` may enter HTH with ``target``, or ``None`` if it may not.

    hand-to-hand-and-grappling.md, "Entering Hand-to-Hand": "only if one of
    these holds: the enemy has their back to a wall, is down/prone/kneeling,
    has a lower movement modifier than you, you're attacking from their
    rear, or they simply agree" (tarmar-studio #823). The open arena's only
    wall is its edge: a target whose rear hex lies outside the arena has its
    back to it. Kneeling is not a state the engine keeps.

    Agreement (#867, coordinator's ruling under the standing rule; Spencer
    may overrule) is read off the board in two cases: an enemy that has
    itself chosen to close with the actor this turn (ATTEMPT HTH, an HTH
    strike or a CHARGE ATTACK into hand-to-hand aimed at it,
    ``actions.CLOSING_INTO_HTH_OPTIONS``), and two bare-handed figures,
    whose only fighting is hand-to-hand. A bare-handed figure against an
    armed one keeps the conditions. Beyond those two, agreement is a Game
    Master's ruling the consuming game records: a pair agrees when either
    figure lists the other in ``hth_agreed_with``, so agreement holds both
    ways even if only one list was filled (Spencer's ruling of 2026-10-09 on
    tarmar-studio #867).
    A pair already in hand-to-hand needs none, and both strike
    (t) at the HTH +4 with bare hands or a dagger: a partner holding another
    weapon drops it to strike, or swings it at range zero, −4 to hit
    (Spencer's rulings of 2026-12-08, tarmar-engine #116).
    """
    if not figures_adjacent(actor, target):
        return None
    if target.combatant_id in actor.hth_with:
        return "already in hand-to-hand"
    if target.prone:
        return "they are down"
    if hexes.arc_of(target.position, target.facing, actor.position) == "rear":
        return "from their rear"
    behind = hexes.add(target.position, (target.facing + 3) % 6)
    if not hexes.in_arena(behind, state.arena_radius):
        return "their back is to the wall"
    if target.movement_modifier < actor.movement_modifier:
        return "they are slower"
    if (
        actions.base_option(target.chosen_letter) in actions.CLOSING_INTO_HTH_OPTIONS
        and target.chosen_target == actor.combatant_id
    ):
        return "they close in too"
    if _bare_handed(actor) and _bare_handed(target):
        return "both bare-handed"
    if (
        target.combatant_id in actor.hth_agreed_with
        or actor.combatant_id in target.hth_agreed_with
    ):
        return GAME_MASTER_AGREEMENT
    return None


def _bare_handed(combatant: CombatantState) -> bool:
    return not combatant.is_beast and combatant.weapon.item_id == ""


def bare_handed_expression(combatant: CombatantState) -> str:
    """special-combat-situations.md's Bare-Handed Damage at the figure's STR."""
    from .state import bare_handed_damage

    return bare_handed_damage(combatant.strength)


def blow_damage_bonus(attacker: CombatantState, weapon: WeaponState) -> int:
    """The STR (or finesse) bonus one blow with ``weapon`` adds to its damage.

    attack-rolls.md (tarmar-rules#4): an armed blow adds the wielder's STR
    ladder value, a Piercing weapon the larger of the STR and DEX values, a
    crossbow nothing (``tarmar_rules.weapon_damage_bonus``). Bare hands keep
    their own STR table and a beast's natural attacks take nothing, so both
    get 0. A weapon without rollable damage ("by STR") is the caller's to
    keep out of the engine: nothing checks a :class:`WeaponState`'s damage
    when it is built, and :func:`blow_damage_expression`, the damage roll
    and every forecast raise ``ValueError`` on an expression that does not
    parse.

    Read from the wielder at the moment of the blow, never stored on the
    weapon, which may change hands. The engine's damage roll and every
    forecast reach it through :func:`blow_damage_expression`, so they cannot
    disagree.

    Args:
        attacker: The figure striking; its ``strength`` is effective STR and
            its DEX combat DEX with ``weapon`` in hand, armour penalty
            included (:meth:`.state.CombatantState.dexterity_with`).
        weapon: The weapon the blow is struck with.

    Returns:
        The bonus, negative for a weak figure.
    """
    if attacker.is_beast or not weapon.item_id:
        return 0
    return combat.weapon_damage_bonus(
        strength=attacker.strength,
        dexterity=attacker.dexterity_with(weapon),
        weapon_class=weapon.weapon_class,
    )


def blow_damage_expression(attacker: CombatantState, weapon: WeaponState) -> str:
    """The dice one blow with ``weapon`` rolls: its damage with
    :func:`blow_damage_bonus` folded into the modifier (``2d6+1``).

    A critical's extra rolls take the dice of this expression and none of
    its modifier, so the bonus, like the weapon's own modifier, counts once.
    """
    return with_added_modifier(weapon.damage, blow_damage_bonus(attacker, weapon))


def spells_on(figure: CombatantState) -> set[str]:
    """The continuing spells up on a figure, its own and those its friends
    keep up on it. Each counts once however many keep it up (house reading
    ``two_shields_count_once``)."""
    return {*figure.active_spells, *(kept.spell_key for kept in figure.friend_spells)}


def spell_tn_bonus(defender: CombatantState) -> int:
    """TN added by the continuing spells up on the defender (e.g. Shield)."""
    return sum(get_spell(key).tn_bonus for key in spells_on(defender))


def spell_attacker_penalty(defender: CombatantState) -> int:
    """To-hit penalty the spells up on the defender impose on attacks at them
    (Blur)."""
    return sum(get_spell(key).attacker_penalty for key in spells_on(defender))


def spell_aim_penalty(target: CombatantState | None) -> int:
    """What the spells up on a spell's target take off the DEX it is aimed on
    (Shield, tarmar-studio #372), or nothing for an empty hex. A figure that
    is down is still shielded, though it dodges nothing
    (:func:`dodge_against_spell`)."""
    if target is None:
        return 0
    return sum(get_spell(key).aim_penalty for key in spells_on(target))


def is_held(figure: CombatantState) -> bool:
    """Is the figure held in a grapple by someone else?

    hand-to-hand-and-grappling.md, "Being Grappled": among what a held
    figure cannot do is "gain any benefit from a shield, or Dodge/Defend".
    That describes the held figure's own state, not who is striking at it,
    so it binds every attacker and not the captor alone (tarmar-engine #13).
    The figure doing the holding is not held.
    """
    return figure.grappled_by is not None


def dodge_counts(figure: CombatantState) -> bool:
    """Does the figure's DODGE count against what is loosed at it?

    The one reading of it, for a missile or a thrown weapon
    (:func:`attack_numbers`) and for a spell's aim roll, the engine's and
    the forecast's: a figure dodging, unless it is held (:func:`is_held`;
    Spencer's ruling of 2026-12-15, tarmar-engine #127).
    """
    return figure.dodging and not is_held(figure)


def shield_protects(figure: CombatantState) -> bool:
    """Does the figure's shield add its Target Number and its stops now?

    Not beside a weapon that takes both hands, where it gives nothing and
    costs no DEX (``CombatantState.shield_counts``, tarmar-engine #128), and
    not while the figure is held (:func:`is_held`), where it gives nothing
    and is still on the arm, its DEX penalty with it (Spencer's ruling of
    2026-12-15, tarmar-studio #372). The figure holding it keeps its own.
    """
    return figure.shield_counts and not is_held(figure)


def stops_counted(figure: CombatantState) -> int:
    """The armour stops that come off what strikes the figure now.

    Everything it wears and carries (``CombatantState.stops``), less its
    shield's share of them (``CombatantState.shield_stops``) when the shield
    does not protect it (:func:`shield_protects`): what it wears stops what
    it always did. Every weapon, blow, squeeze and spell, and the
    forecast of each, reads it here, before a Heavy Striking weapon halves
    what is left.
    """
    if shield_protects(figure):
        return figure.stops
    return figure.stops - figure.shield_stops


def shield_change_text(
    figure: CombatantState, before: WeaponState, after: WeaponState
) -> str:
    """What ``after`` in the figure's hand in place of ``before`` makes of its
    shield, as the log and the menu say it: "shield (+2 TN, 1 stop, -1 DEX) is
    out of use: the Great Hammer takes both hands", or "... is back in use".
    Of a held figure, whose shield does nothing until it is free
    (:func:`is_held`), the second says that too. Nothing for a figure with no
    shield, or where the change makes no difference to it (tarmar-engine
    #128)."""
    counts = figure.shield_counts_beside(after)
    if not figure.has_shield or counts == figure.shield_counts_beside(before):
        return ""
    stops = figure.shield_stops
    parts = [
        *([f"{figure.shield_bonus:+d} TN"] if figure.shield_bonus else []),
        *([f"{stops} stop{'' if stops == 1 else 's'}"] if stops else []),
        *([f"{figure.shield_dex_penalty:+d} DEX"] if figure.shield_dex_penalty else []),
    ]
    shield = f"shield ({', '.join(parts)})"
    if not counts:
        return f"{shield} is out of use: the {after.name} takes both hands"
    freed = " once nobody holds them" if is_held(figure) else ""
    return f"{shield} is back in use{freed}"


#: What a DODGE gives the figure, as the log and the menu both print it:
#: special-combat-situations.md's +4 against what is shot or thrown at it
#: (:func:`attack_numbers`), and the same off the DEX of a spell's aim
#: (:func:`dodge_against_spell`).
DODGE_TEXT = (
    f"{hexes.DEFEND_DODGE_TN_BONUS:+d} TN vs missiles and thrown weapons, "
    f"{-DODGE_DEX_CHECK_PENALTY:+d} DEX to aim a spell at them"
)


def weapon_parry_bonus(figure: CombatantState, *, close: bool | None = None) -> int:
    """What Weapon Parry adds to the figure's DEFEND, were it defending.

    :data:`WEAPON_PARRY_TN_PER_LEVEL` a level, to
    :data:`WEAPON_PARRY_TN_MOST`, with a melee weapon in hand
    (:func:`.weapons.has_melee_weapon`, what ATTACK is made with: a hand
    weapon that can be thrown is one, bare hands and a missile weapon are
    none). A beast parries with no weapon, and a held figure's Defend counts
    for nothing. Nor does a long weapon parry in hand-to-hand, where it
    cannot strike (:func:`.weapons.too_long_in_close`, tarmar-studio #369).
    Read when the blow is struck, so a weapon lost since parries nothing.

    Args:
        figure: The figure defending.
        close: Is it in hand-to-hand? ``None`` reads its own record
            (:func:`in_close`); the engine passes what the board says.
    """
    if figure.is_beast or is_held(figure) or not weapons.has_melee_weapon(figure):
        return 0
    if close is None:
        close = in_close(figure)
    if close and weapons.too_long_in_close(figure):
        return 0
    return min(
        WEAPON_PARRY_TN_PER_LEVEL * figure.weapon_parry_level, WEAPON_PARRY_TN_MOST
    )


def defend_bonus(figure: CombatantState, *, close: bool | None = None) -> int:
    """What DEFEND adds to the figure's Target Number against a blow that is
    no missile's, were it defending: the +4 and Weapon Parry's on top
    (:func:`weapon_parry_bonus`), or nothing while it is held
    (:func:`is_held`). ``close`` is as :func:`weapon_parry_bonus` has it."""
    if is_held(figure):
        return 0
    return hexes.DEFEND_DODGE_TN_BONUS + weapon_parry_bonus(figure, close=close)


def defend_parts_text(figure: CombatantState, *, close: bool | None = None) -> str:
    """The two parts of :func:`defend_bonus` as the log and the forecast both
    print them: ``"+4 Defend, +2 Weapon Parry"``. Empty when the skill adds
    nothing, and the bonus is the plain +4 every DEFEND gives."""
    parry = weapon_parry_bonus(figure, close=close)
    if not parry:
        return ""
    return f"{hexes.DEFEND_DODGE_TN_BONUS:+d} Defend, {parry:+d} Weapon Parry"


def attack_numbers(
    attacker: CombatantState,
    defender: CombatantState,
    *,
    ranged: bool = False,
    weapon_class: str | None = None,
    extra_situational: int = 0,
    ignore_attacker_skill: bool = False,
    ignore_defender_bonuses: bool = False,
    close: bool | None = None,
    defender_close: bool | None = None,
) -> AttackNumbers:
    """TN and to-hit bonus for attacker striking defender, situation included.

    Situational modifiers applied (dex-adjustments.md): the defender's arc
    (side +2 / rear +4; a prone defender counts every hex as rear), range for
    missile and thrown attacks, range zero for a melee attack made in
    hand-to-hand with a medium weapon (:func:`swings_at_range_zero`,
    −4, tarmar-engine #116; only a blow with the weapon in hand, so not one
    that ignores the attacker's skill), and active-spell penalties.
    ``close`` says whether the attacker is in hand-to-hand; ``None`` reads it
    off the attacker's record (:func:`in_close`). Either way the blow is made
    in close only at a defender beside the attacker
    (:func:`blow_lands_in_close`). Defend and Dodge
    add their +4 to the Target Number against the attack types they cover
    (special-combat-situations.md): Defend vs melee, Dodge vs missiles/thrown.
    Weapon Parry adds to a Defend made with a melee weapon in hand
    (:func:`defend_bonus`); ``defender_close`` says whether the defender is
    in hand-to-hand, where a long one parries nothing, and ``None`` reads its
    record too.

    Multi-hex figures: distance runs footprint edge to footprint edge, and a
    multi-hex defender's arc is read from its head hex — the rules publish no
    per-body-hex arc for large figures, so the head's facing governs.

    The HTH grapple sub-flow (hand-to-hand-and-grappling.md) reuses this same
    arithmetic through four overrides, all off by default so every existing
    caller is unaffected:

    * ``weapon_class`` resolves the Target Number against a class other than
      the attacker's readied weapon — a grapple attempt checks the
      Flexible/Snare row instead of the weapon's own class.
    * ``extra_situational`` adds a flat to-hit bonus outside the normal
      arc/range/spell arithmetic — the HTH +4 both sides get once sharing a
      hex (:data:`hexes.HTH_TO_HIT_BONUS`).
    * ``ignore_attacker_skill`` drops the attacker's weapon skill, its
      strength-fit penalty and its own to-hit modifier — "No Weapon skill
      applies" to a bare-handed HTH action, whatever the attacker's
      readied-weapon skill level, and the blow is not made with it.
    * ``ignore_defender_bonuses`` drops every defence: the shield, the Shield
      spell and Blur, the DEX dodge modifier, and the Defend/Dodge state. A
      Squeeze ignores them all (Spencer's ruling, tarmar-studio #372, D17).

    A fifth is not an override at all but a fact read off the defender: a
    defender whose ``grappled_by`` is set loses its shield and its
    Defend/Dodge stance against **every** attacker, not only its captor,
    because "gain any benefit from a shield, or Dodge/Defend" is on the same
    section's list of what a held figure cannot do (#13). Its DEX dodge
    modifier and any active-spell TN bonus are not on that list and stand.
    What its shield stops goes too, where the damage is worked out
    (:func:`stops_counted`). A weapon in hand that takes both hands costs it
    the shield as well, against every attacker (:func:`shield_protects`).

    The weapon in hand's own modifier to hit
    (:attr:`.state.WeaponState.to_hit_modifier`, tarmar-studio #431) is added
    to the bonus wherever its skill counts, beside DEX, skill and the
    strength fit, not to the situation.
    """
    distance = figure_distance(attacker, defender)
    arc = hexes.arc_of(defender.position, defender.facing, attacker.position)
    situational = hexes.arc_to_hit_bonus(arc, defender_prone=defender.prone)

    range_penalty = 0
    at_range_zero = False
    if ranged:
        # A throwable weapon thrown — a dagger, a javelin, a thrown rock,
        # whatever row of the matrix it resolves on — takes dex-adjustments.md's
        # "Range (Thrown Weapons): −1 to hit per hex"; bows, slings and
        # crossbows take the megahex table (tarmar-studio #812).
        if attacker.weapon.is_thrown:
            range_penalty = hexes.thrown_range_penalty(distance)
        else:
            range_penalty = hexes.missile_range_penalty(distance)
    elif not ignore_attacker_skill and swings_at_range_zero(
        attacker,
        close=blow_lands_in_close(
            attacker,
            defender,
            attacker_in_close=in_close(attacker) if close is None else close,
        ),
    ):
        at_range_zero = True
        range_penalty = hexes.RANGE_ZERO_TO_HIT
    situational += range_penalty
    if not ignore_defender_bonuses:
        situational -= spell_attacker_penalty(defender)
    situational += extra_situational

    bonus = combat.to_hit_bonus(
        effective_dexterity=attacker.adjusted_dexterity,
        skill_level=0 if ignore_attacker_skill else attacker.weapon_skill_level,
        effective_strength=attacker.strength,
        str_req=None if ignore_attacker_skill else (attacker.weapon.str_req or None),
        situational=situational,
    )
    if not ignore_attacker_skill:
        bonus += attacker.weapon.to_hit_modifier

    # A held figure loses its shield and its two defensive stances and
    # nothing else (:func:`is_held`), so a Shield spell already up and the
    # defender's DEX dodge modifier both stand. Read off the defender rather
    # than left to the one call site that passed ``ignore_defender_bonuses``
    # (#13), so a third party's blow finds it as the captor's Squeeze does.
    defend_dodge = 0
    if not ignore_defender_bonuses:
        if ranged and dodge_counts(defender):
            defend_dodge = hexes.DEFEND_DODGE_TN_BONUS
        if not ranged and defender.defending:
            defend_dodge = defend_bonus(defender, close=defender_close)

    if ignore_defender_bonuses:
        shield_and_spell_bonus = 0
        defender_dodge = 0
    else:
        shield_bonus = defender.shield_bonus if shield_protects(defender) else 0
        shield_and_spell_bonus = shield_bonus + spell_tn_bonus(defender)
        defender_dodge = combat.dodge_modifier(defender.adjusted_dexterity)

    target = (
        combat.target_number(
            weapon_class or attacker.weapon.weapon_class,
            defender.armour_tier,
            shield_bonus=shield_and_spell_bonus,
            defender_dodge=defender_dodge,
        )
        + defend_dodge
    )
    return AttackNumbers(
        target_number=target,
        bonus=bonus,
        arc=arc,
        situational=situational,
        range_penalty=range_penalty,
        distance=distance,
        at_range_zero=at_range_zero,
    )


def expected_damage(expression: str, stops_applied: int, repetitions: int = 1) -> float:
    """Exact E[max(damage − stops, 0)] for a dice expression rolled N times.

    The truncation matters: a saber (2d6−2) against 5 stops has a *mean*
    below the stops but still gets damage through on high rolls, and an AI
    scoring with a clamped mean would (wrongly) never attack heavy armour.
    ``repetitions`` models a critical's multiple damage rolls — the dice
    multiply, the damage modifier counts once, and armour comes off the
    summed total once (attack-rolls.md: "roll the weapon's damage dice
    **twice**"; tarmar-studio #824).
    """
    return float(_exact_expected_damage(expression, stops_applied, repetitions))


#: What the log and the AI's forecasts say of a spell that ignores armour, where
#: any other blow's line says how much the armour stops.
ARMOUR_NO_HELP = "armour no help"


def stops_against_spell(spell: Spell, target: CombatantState) -> int:
    """What a figure's armour takes off the damage a spell deals it: the
    stops that count for it now (:func:`stops_counted`), or nothing from a
    spell that skips armour, as a Ball does for everyone in it (house reading
    ``spell_damage_armour``). The engine's damage and the AI's forecasts all
    read it here."""
    return 0 if spell.ignores_armour else stops_counted(target)


def dodge_against_spell(target: CombatantState | None) -> int:
    """What a spell's target takes off the DEX it is aimed on by dodging: the
    dodge's re-mapped +4 TN (#56), or nothing for a figure whose dodge does
    not count (:func:`dodge_counts`: it is not dodging, or is held), one that
    has fallen since it dodged, or an empty hex."""
    dodges = target is not None and target.active and dodge_counts(target)
    return DODGE_DEX_CHECK_PENALTY if dodges else 0


def expected_share(expression: str, stops_applied: int, divisor: int) -> Fraction:
    """:func:`expected_damage` of a figure's share of a spell's burst: the
    damage divided by ``divisor``, rounding down, and any armour stops that
    count against the spell (:func:`stops_against_spell`) taken off what is
    left. Exact, so shares add up the same in any order (tarmar-engine #65)."""
    return _exact_expected_damage(expression, stops_applied, divisor=divisor)


# A menu asks for the same few dice, stops and shares hundreds of times.
@lru_cache(maxsize=1024)
def _exact_expected_damage(
    expression: str, stops_applied: int, repetitions: int = 1, divisor: int = 1
) -> Fraction:
    """:func:`expected_damage` as the exact fraction it is: the damage that
    gets through, summed over every way the dice can fall, over the number
    of ways; with a ``divisor``, :func:`expected_share`.

    It was a sum of floating-point products, whose last bit depended on how
    the interpreter adds floats (Python 3.12 changed ``sum``). Three d6 came
    to 10.500000000000002 on 3.11 and 10.5 on 3.14, and a forecast that is
    an exact tie at the third decimal (a Small Bow's 4.1125 a hit at P(hit)
    0.400) printed 4.113 on the one and 4.112 on the other, so a recorded
    battle replayed on one interpreter and not the other (tarmar-engine
    #65).
    """
    count, sides, modifier = parse_dice_expression(expression)
    dice_rolled = count * repetitions
    landed = sum(
        max(0, (total + modifier) // divisor - stops_applied) * rolls
        for total, rolls in sum_ways(dice_rolled, sides).items()
    )
    return Fraction(landed, sides**dice_rolled)


#: How far a hit chance may sit from a whole count of the d20's faces and
#: still be read as that count: the noise of float arithmetic, no more.
HIT_CHANCE_TOLERANCE = 1e-9


def _d20_chance(hit_chance: float) -> Fraction:
    """A d20 attack's chance to hit as the exact fraction it is: so many of
    the die's faces, from the natural 20 alone to all of them.

    Raises:
        ValueError: ``hit_chance`` is not a whole count of the d20's faces
            to within :data:`HIT_CHANCE_TOLERANCE`, or is under one face or
            over all of them.
    """
    faces = round(hit_chance * combat.DIE_FACES)
    is_a_count = math.isclose(
        hit_chance,
        faces / combat.DIE_FACES,
        rel_tol=0.0,
        abs_tol=HIT_CHANCE_TOLERANCE,
    )
    if not is_a_count or not 1 <= faces <= combat.DIE_FACES:
        raise ValueError(
            f"hit chance {hit_chance!r} is not a count of the d20's "
            f"{combat.DIE_FACES} faces, from 1 / {combat.DIE_FACES} to 1"
        )
    return Fraction(faces, combat.DIE_FACES)


def expected_landed_damage(
    expression: str, stops_applied: int, hit_chance: float
) -> float:
    """Expected post-armour damage of one landed d20 attack, criticals
    included, exactly as the engine resolves one.

    A natural 20 always hits, so it is one face in twenty of the attacks and
    1 / (20 x P(hit)) of the hits: every hit of an attack that lands only on
    a 20. On it the dice are rolled :data:`tarmar_rules.CRIT_DAMAGE_ROLLS`
    times, and a confirm roll made at the attack's own Target Number and
    bonus, so with the attack's own chance, makes the critical severe and
    the dice :data:`tarmar_rules.SEVERE_CRIT_DAMAGE_ROLLS` (attack-rolls.md).
    Every d20 attack the engine resolves takes that path, a weapon's swing
    or shot and a strike in close alike (tarmar-engine #56).

    The natural 20 was once given one share in twenty of the hits, P(hit)
    times too little, and its severe critical left out (tarmar-engine #65).
    Against armour an ordinary hit scarcely gets through, where the 20 is
    most of what a blow deals, that forecast far less than the fights
    measured: under a fifth of what bare hands dealt through plate, and a
    little over a quarter of a dagger's.

    Args:
        expression: The dice one hit rolls, e.g. ``"2d6-1"``.
        stops_applied: The armour stops that come off the hit's damage.
        hit_chance: The attack's chance to hit, as
            :func:`.resolution.hit_probability` gives it: a whole count of
            the d20's faces over 20, from 0.05 (a natural 20 always hits)
            to 1. A float within :data:`HIT_CHANCE_TOLERANCE` of such a
            count is read as it; any other value is refused, not rounded
            to the nearest face.

    Returns:
        The expected damage of a hit, given that the attack hit.

    Raises:
        ValueError: ``hit_chance`` is not such a count.
    """
    single = _exact_expected_damage(expression, stops_applied)
    critical = _exact_expected_damage(
        expression, stops_applied, repetitions=combat.CRIT_DAMAGE_ROLLS
    )
    severe = _exact_expected_damage(
        expression, stops_applied, repetitions=combat.SEVERE_CRIT_DAMAGE_ROLLS
    )
    # The chance is a count of the d20's faces, and is worked with as that
    # fraction, so the whole expectation is exact and its one rounding, to
    # the nearest float, is the same on every interpreter.
    chance = _d20_chance(hit_chance)
    natural_twenty = Fraction(1, combat.DIE_FACES)
    on_a_twenty = (1 - chance) * critical + chance * severe
    ordinary = chance - natural_twenty
    return float((ordinary * single + natural_twenty * on_a_twenty) / chance)


@lru_cache(maxsize=1024)
def _chance_through(
    expression: str, stops_applied: int, repetitions: int = 1
) -> Fraction:
    """The chance that a dice expression rolled ``repetitions`` times, its
    modifier counted once, comes to more than the armour stops."""
    count, sides, modifier = parse_dice_expression(expression)
    dice_rolled = count * repetitions
    through = sum(
        rolls
        for total, rolls in sum_ways(dice_rolled, sides).items()
        if total + modifier > stops_applied
    )
    return Fraction(through, sides**dice_rolled)


def damaging_blow_chance(
    expression: str, stops_applied: int, hit_chance: float
) -> float:
    """The chance that a d20 attack does any damage at all: that it hits and
    its damage gets past the armour, a natural 20's extra dice counted as
    :func:`expected_landed_damage` counts them.

    What stops a figure stepping inside a longer weapon (tarmar-studio #369).

    Args:
        expression: The dice one hit rolls.
        stops_applied: The armour stops that come off the hit's damage.
        hit_chance: The attack's chance to hit, as
            :func:`.resolution.hit_probability` gives it.

    Raises:
        ValueError: ``hit_chance`` is not a count of the d20's faces.
    """
    chance = _d20_chance(hit_chance)
    natural_twenty = Fraction(1, combat.DIE_FACES)
    critical = _chance_through(expression, stops_applied, combat.CRIT_DAMAGE_ROLLS)
    severe = _chance_through(expression, stops_applied, combat.SEVERE_CRIT_DAMAGE_ROLLS)
    on_a_twenty = (1 - chance) * critical + chance * severe
    ordinary = (chance - natural_twenty) * _chance_through(expression, stops_applied)
    return float(ordinary + natural_twenty * on_a_twenty)


def expected_attack_damage(
    attacker: CombatantState, defender: CombatantState, hit_chance: float
) -> float:
    """Expected post-armour damage of one landed swing or shot with the
    attacker's weapon, its STR or finesse bonus included
    (:func:`blow_damage_expression`), criticals too
    (:func:`expected_landed_damage`, which ``hit_chance`` is for)."""
    stops = combat.applied_armour_stops(
        stops_counted(defender), attacker.weapon.weapon_class, defender.armour_tier
    )
    return expected_landed_damage(
        blow_damage_expression(attacker, attacker.weapon), stops, hit_chance
    )
