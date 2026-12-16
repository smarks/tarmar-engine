"""The action-options catalog (``action-options.md``), letter for letter.

The three tables in the rules markdown are mirrored here as data so the
drift-guard test can compare the letters and names against the document, the
same way tarmar-studio's ``characters/tests/test_combat.py`` guards the §6
matrix. The engine
implements the subset in :data:`IMPLEMENTED`.

Issue #231 lit up ``o``/``t``/``v`` for the HTH grapple sub-flow: ``o``
ATTEMPT HTH is implemented as an in-place grapple attempt (see
``tarmar_engine.hexes`` module docstring for why it never actually shares a
hex). The 2026-09-29 rules pass (tarmar-studio #776–#826) added the rest:
``o``'s entry conditions, a standalone ``t`` strike, ``u`` DRAW DAGGER,
``e``/``m``/``q`` weapon handling over carried and dropped weapons, ``l``
ONE LAST SHOT, ``d`` DROP, the Sprint gait, and yielded movement. Only
``i``/``s`` DISBELIEVE remain, needing illusions the simulator lacks.

``hand-to-hand-and-grappling.md`` itself introduces a further turn-choice
vocabulary once a grapple is live — "Struggle Free"/"Strike Back"/"Hold
still" for the captive, "Maintain"/"Squeeze"/"Release" for the captor — as
bold prose bullets, not a lettered table row. action-options.md's
Hand-to-Hand Combat table was never updated with letters for these (a
content gap noted here, not invented around — see
:data:`GRAPPLED_ACTIONS`/:data:`GRAPPLER_ACTIONS` below). "Struggle Free"
and "Strike Back" explicitly reuse the documented "v"/"t" rolls, so they keep
those real letters; the rest are keyed by their own tokens rather than a
minted letter.
"""

# The two DISENGAGE keys, one a table (tarmar-engine #116): n on the Engaged
# Figures table, a one-hex step, and v on the Hand-to-Hand Combat table,
# 4d6 ≤ DEX. A held figure's Struggle Free reuses v's key and roll
# (:data:`GRAPPLED_ACTIONS`). Spencer's ruling 17 of 2026-12-09 makes an n
# chosen before an enemy came into hand-to-hand with the figure the v.
DISENGAGE_OPTION = "n"
HTH_DISENGAGE_OPTION = "v"

# STEP INSIDE (Spencer's direction of 2026-12-15, tarmar-studio #369): "Get
# inside a longer weapon than yours; its holder strikes first", y on the
# Engaged Figures table. It needs none of "Entering Hand-to-Hand"'s
# conditions and makes no attack.
STEP_INSIDE_OPTION = "y"

# Letter -> option name, exactly as action-options.md prints them.
DISENGAGED_OPTIONS: dict[str, str] = {
    "a": "MOVE",
    "b": "CHARGE ATTACK",
    "c": "DODGE",
    "d": "DROP",
    "e": "READY WEAPON",
    "f": "MISSILE ATTACK",
    "g": "STAND UP",
    "h": "CAST SPELL",
    "i": "DISBELIEVE",
}

ENGAGED_OPTIONS: dict[str, str] = {
    "j": "ATTACK",
    "k": "DEFEND",
    "l": "ONE LAST SHOT",
    "m": "CHANGE WEAPON",
    DISENGAGE_OPTION: "DISENGAGE",
    "o": "ATTEMPT HTH",
    "p": "STAND UP",
    "q": "PICK UP WEAPON",
    "r": "CAST SPELL",
    "s": "DISBELIEVE",
    "w": "SHEATHE WEAPON",
    STEP_INSIDE_OPTION: "STEP INSIDE",
}

HTH_OPTIONS: dict[str, str] = {
    "t": "HTH ATTACK",
    "u": "DRAW DAGGER",
    HTH_DISENGAGE_OPTION: "DISENGAGE",
    "x": "SHEATHE WEAPON",
}

# SHEATHE WEAPON (Spencer's ruling of 2026-12-08, tarmar-engine #116): "Sling
# weapon in hand; hands free (takes turn)", w on the Engaged Figures table
# and x on the Hand-to-Hand Combat table, as n and v are both DISENGAGE. The
# weapon is slung, still carried, to be readied later.
SHEATHE_OPTIONS: frozenset[str] = frozenset({"w", "x"})

ALL_OPTIONS: dict[str, str] = {**DISENGAGED_OPTIONS, **ENGAGED_OPTIONS, **HTH_OPTIONS}

# The options the engine executes. i/s (DISBELIEVE) need illusions the
# simulator does not model. o/t/v are HTH options: o needs one of "Entering
# Hand-to-Hand"'s conditions (tarmar-studio #823), t is a bare-handed or
# dagger strike at HTH range (#815), and v is the HTH DISENGAGE (a grappled
# figure's Struggle Free). u DRAW DAGGER is offered to a figure in
# hand-to-hand with a dagger to draw (tarmar-engine #19), and never to a held
# one, which may not ready a new weapon (tarmar-engine #102).
IMPLEMENTED: frozenset[str] = frozenset(
    {
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "j",
        "k",
        "l",
        "m",
        DISENGAGE_OPTION,
        "o",
        "p",
        "q",
        "r",
        "t",
        "u",
        HTH_DISENGAGE_OPTION,
        "w",
        "x",
        STEP_INSIDE_OPTION,
    }
)

# movement.md's Speed table lets option a MOVE at Run *or* Sprint ("Run/
# Sprint", action-options.md). The letter is one; the gaits are two, and a
# figure chooses between them (tarmar-studio #818). "sprint" is option a at
# the Sprint gait, keyed by its own token as the grapple vocabularies are.
# Row b, CHARGE ATTACK, is "Jog or less" ending in a "Melee attack, or
# CHARGE ATTACK (HTH): strike with bare hands or dagger".
# The melee attack is b; the HTH is a strike with bare hands or a dagger,
# under the entry conditions an HTH ATTACK (t) needs, not a grapple
# (Spencer's rulings of 2026-12-08, tarmar-engine #116). A figure holding
# another weapon drops it first, as for t. It is option b's other ending,
# keyed by its own token as "sprint" is option a's other gait.
CHARGE_HTH_OPTION = "charge_hth"
# The variants of a lettered option keyed by their own token, by name. Each
# is its row's option; a game that shows the row's letter shows "sprint" as a
# and CHARGE ATTACK (HTH) as b.
MOVE_VARIANTS: dict[str, str] = {
    "sprint": "MOVE (SPRINT)",
    CHARGE_HTH_OPTION: "CHARGE ATTACK (HTH)",
}
# The two endings of a CHARGE ATTACK: both jog at their target and take no
# placed hex.
CHARGE_OPTIONS: frozenset[str] = frozenset({"b", CHARGE_HTH_OPTION})
# The options whose chooser closes into hand-to-hand with the enemy it aims
# at: ATTEMPT HTH, an HTH ATTACK, a CHARGE ATTACK into hand-to-hand and STEP
# INSIDE. An enemy that chose one at a figure agrees to hand-to-hand with it
# ("they close in too", ``combat_math.hth_entry_reason``).
CLOSING_INTO_HTH_OPTIONS: frozenset[str] = frozenset(
    {"o", "t", CHARGE_HTH_OPTION, STEP_INSIDE_OPTION}
)

# turn-sequence.md: "any combatant may hold their Initial Movement and move
# in Final Movement instead" (tarmar-studio #819). A yielded option is the
# same option with its movement taken in phase 4; its key is the option's
# key plus this suffix. Offered for the options whose movement the engine
# derives toward a target: MOVE (both gaits), CHARGE ATTACK (both endings)
# and DODGE. A key added later comes last, so a menu keeps its historic order.
YIELD_SUFFIX = "_yield"
YIELDABLE: tuple[str, ...] = ("a", "sprint", "b", "c", CHARGE_HTH_OPTION)


def yield_key(key: str) -> str:
    """The yielded variant of a movement option."""
    return f"{key}{YIELD_SUFFIX}"


def base_option(key: str) -> str:
    """The option a key performs: a yielded variant's own option, else itself."""
    if key.endswith(YIELD_SUFFIX):
        return key[: -len(YIELD_SUFFIX)]
    return key


def is_yielded(key: str) -> bool:
    """Does this key take its movement in Final Movement?"""
    return key.endswith(YIELD_SUFFIX)


def option_name(key: str) -> str:
    """The printed name of any option key the menu can carry."""
    base = base_option(key)
    name = (
        MOVE_VARIANTS.get(base)
        or ALL_OPTIONS.get(base)
        or MAGIC_ACTIONS.get(base)
        or base.upper()
    )
    if is_yielded(key):
        return f"{name} (YIELD: MOVE IN FINAL MOVEMENT)"
    return name


# hand-to-hand-and-grappling.md's own turn-choice vocabulary for a live
# grapple. Keyed by the rules' bold prose terms (module docstring explains
# the letter gap); "Struggle Free"/"Strike Back" keep the real "v"/"t"
# letters since the page explicitly says they reuse those rolls.
GRAPPLED_ACTIONS: dict[str, str] = {
    HTH_DISENGAGE_OPTION: "STRUGGLE FREE",
    "t": "STRIKE BACK",
    "hold_still": "HOLD STILL",
}

# What else a held figure may do, by the same page: cast a spell it can cast
# with no gestures and no incantation (Spell Mastery 3, tarmar-studio #821).
# Offered beside the three above when the figure can. It may not draw a
# dagger: the page says it cannot "ready a new weapon", and strikes back with
# one only "if already drawn" (tarmar-engine #102, which withdrew tarmar-studio
# #822's DRAW DAGGER for a held figure).
GRAPPLED_EXTRA_ACTIONS: dict[str, str] = {
    "r": "CAST SPELL",
}

# The options that put a weapon in hand: READY WEAPON, CHANGE WEAPON and
# PICK UP WEAPON, in that order.
REARM_OPTIONS: tuple[str, str, str] = ("e", "m", "q")

# The options that ready a new weapon: the three above and DRAW DAGGER. A held
# figure takes none of them; hand-to-hand-and-grappling.md says it cannot
# "ready a new weapon" (tarmar-engine #102), and the engine's refusal of one
# chosen before the grapple took hold says so in those words.
NEW_WEAPON_OPTIONS: frozenset[str] = frozenset({*REARM_OPTIONS, "u"})

# The grappler's own turn choices, same gap, same convention.
GRAPPLER_ACTIONS: dict[str, str] = {
    "maintain": "MAINTAIN",
    "squeeze": "SQUEEZE",
    "release": "RELEASE",
}

# The two CAST SPELL letters: disengaged (h) and engaged or in hand-to-hand (r).
CAST_OPTIONS: frozenset[str] = frozenset({"h", "r"})

# Counterspell (tarmar-engine #31) is a magic reaction with no row in
# action-options.md's tables. It is keyed by its own token, as the grapple
# vocabularies are, so the lettered tables the drift guard pins stay the
# document's. A whole action that stands still; offered only with injected
# Counterspell rules (``tarmar_engine.magic.CounterspellRules``).
COUNTER_OPTION = "counter"
# Crafting a working (tarmar-engine #77) is keyed the same way: one more
# magic action outside the lettered tables, a whole action that stands still.
# It runs only with injected True Magic rules
# (``tarmar_engine.magic.TrueMagicRules``), and the option chosen again while
# a craft stands is that craft's continuation.
CRAFT_OPTION = "craft"
MAGIC_ACTIONS: dict[str, str] = {
    COUNTER_OPTION: "COUNTER SPELL",
    CRAFT_OPTION: "CRAFT WORKING",
}
# Anchoring a Runaway (tarmar-engine #30) is keyed the same way again: a whole
# action, like a cast, that stands still. ``policy.ANCHOR_OPTION`` names the
# same key.
ANCHOR_OPTION = "anchor"

# The magic a grapple leaves either side: a cast of a spell known at Spell
# Mastery 3, under either CAST SPELL letter (the engine checks the spell
# again when it is cast), and the counter and the anchor, which Spencer ruled
# count as casting (2026-12-08). Not a working: a grapple ends a craft and
# none begins in one (house reading ``craft_begins_where_a_cast_may``).
GRAPPLE_MAGIC_OPTIONS: frozenset[str] = frozenset(
    {*CAST_OPTIONS, COUNTER_OPTION, ANCHOR_OPTION}
)

# The whole menu of each side of a live grapple, as hand-to-hand-and-
# grappling.md gives it, with the magic above. Anything else a figure chose
# before the grapple took hold is refused when it acts, its turn lost
# (tarmar-engine #122): an option added later is refused by default.
HELD_MENU: frozenset[str] = frozenset({*GRAPPLED_ACTIONS, *GRAPPLE_MAGIC_OPTIONS})
HOLDING_MENU: frozenset[str] = frozenset({*GRAPPLER_ACTIONS, *GRAPPLE_MAGIC_OPTIONS})
# The side a refused choice was made on, the ``stale_choice_refused`` value of the
# refusal's payload: a consuming game words the line from it and the letter.
REFUSED_WHILE_HELD = "held"
REFUSED_WHILE_HOLDING = "holding"

# The options that loose a shot: MISSILE ATTACK (f), with a bow, sling or
# crossbow or a weapon thrown, and ONE LAST SHOT (l). Neither is on the
# Hand-to-Hand Combat table, and one chosen before an enemy came into
# hand-to-hand with the shooter is refused when it acts, its turn lost
# (Spencer's ruling of 2026-12-08, tarmar-engine #116): the refusal's
# ``stale_choice_refused`` is :data:`REFUSED_SHOT_IN_HAND_TO_HAND`, the
# close-range shot's, not a grapple side's. A weapon to ready, change or pick
# up chosen before then is not refused; the figure readies it.
SHOT_OPTIONS: frozenset[str] = frozenset({"f", "l"})
REFUSED_SHOT_IN_HAND_TO_HAND = "shot_in_hand_to_hand"

# The options that swing the weapon in hand: ATTACK (j) and CHARGE ATTACK (b).
# With a long weapon one chosen before an enemy came into hand-to-hand with
# the figure is refused when it acts, its turn lost: inside its reach a long
# weapon strikes no one (Spencer's direction of 2026-12-15, tarmar-studio
# #369). The refusal's ``stale_choice_refused`` is
# :data:`REFUSED_LONG_WEAPON_IN_HAND_TO_HAND`.
SWING_OPTIONS: frozenset[str] = frozenset({"j", "b"})
REFUSED_LONG_WEAPON_IN_HAND_TO_HAND = "long_weapon_in_hand_to_hand"
# The ``stale_choice_refused`` of one of them whose weapon was fumbled away
# or broken after it was chosen and before the figure acted, by its free
# attack at an enemy stepping inside: bare hands make no ATTACK, so the blow
# is lost (a reading of tarmar-studio #369).
REFUSED_WEAPON_LOST = "weapon_lost"


def legal_actions(
    *,
    engaged: bool,
    prone: bool,
    has_missile: bool,
    has_spells: bool,
    has_melee_target: bool,
    can_grapple: bool = False,
    can_run: bool = True,
    can_sprint: bool = False,
    has_melee_weapon: bool = True,
    has_last_shot: bool = False,
    can_strike_hth: bool = False,
    can_pick_up: bool = False,
    can_change_weapon: bool = False,
    can_ready_weapon: bool = False,
    can_drop: bool = False,
    with_yields: bool = False,
    in_hth: bool = False,
    can_draw_dagger: bool = False,
    can_disengage: bool = True,
    can_charge_hth: bool = False,
    swings_in_close: bool = False,
    can_sheathe: bool = False,
    can_step_inside: bool = False,
) -> list[str]:
    """The implemented option keys legal for an actor's situation.

    Prone figures must stand (g/p) — movement.md counts all their hexes as
    rear, and the engine gives them no crawling attacks. Missile attacks
    need a missile or throwable weapon ready and no engagement; casting
    needs a castable spell. ``can_grapple`` (engaged, an adjacent target an
    HTH entry condition admits, not already grappled or grappling) appends
    "o" ATTEMPT HTH after every scored-higher option, so a tie never picks
    it over plain ATTACK.

    Every keyword after ``can_grapple`` arrived with the 2026-09-29 rules
    pass, and each defaults to the menu the engine offered before it, so a
    caller that does not pass one sees no change:

    * ``can_run`` (default True) — option a needs the Run gait (#778).
    * ``can_sprint`` — the Sprint gait, "sprint" (#818).
    * ``has_melee_weapon`` (default True) — j and b are "Melee attack
      (non-missile)": bare hands are HTH (t), a bow is no club (#815).
    * ``has_last_shot`` — l ONE LAST SHOT, engaged with a missile weapon
      "ready before engaged" (#776).
    * ``can_strike_hth`` — t HTH ATTACK against an enemy an HTH entry
      condition admits, bare-handed or with a dagger (#815/#823); a figure
      holding another weapon drops it first, free (tarmar-engine #116).
    * ``can_pick_up`` / ``can_change_weapon`` / ``can_ready_weapon`` — q, m
      and e (#780).
    * ``can_drop`` — d DROP, disengaged and standing.
    * ``with_yields`` — append the yielded variant of every movement option
      on the menu (#819).

    ``can_charge_hth`` (tarmar-engine #116): :data:`CHARGE_HTH_OPTION`, row
    b's CHARGE ATTACK ending in an HTH strike, for a disengaged figure with
    hands and an enemy in charge reach that an HTH entry condition would
    admit from the hex the charge ends in. Hand-to-hand needs free hands or
    a dagger in hand: a figure holding another weapon drops it, free, as it
    closes (Spencer's rulings of 2026-12-08), as it does for o and t.

    ``can_disengage`` (default True, tarmar-engine #85): n DISENGAGE, "Move 1
    hex any direction instead of attack", is offered only while a hex beside
    the figure is clear (``movement.legal_destinations``); without one it
    would give up the attack and stand still.

    ``in_hth`` (tarmar-engine #19): a figure in hand-to-hand is offered
    action-options.md's Hand-to-Hand Combat table, standing or down: t HTH
    ATTACK ("Bare hands or dagger"; a figure holding another weapon drops it
    first, free), u DRAW DAGGER when ``can_draw_dagger`` (a dagger carried,
    not in hand), v DISENGAGE ("stand, move to adjacent"), and r for "CAST
    SPELL — Hands free (a weapon in hand drops, free) or no-gesture spell"
    when it has a spell (Spencer's ruling of 2026-12-08, tarmar-engine
    #116). With
    ``swings_in_close``, a medium weapon in hand (a bow or crossbow makes no
    melee attack, and a long weapon none in close, tarmar-studio #369), j
    ATTACK comes last: the weapon kept in close swings at its partner at range zero, −4
    to hit (Spencer's rulings of 2026-12-08, tarmar-engine #116). No j at a
    third enemy beside it (coordinator's ruling under the standing rule;
    Spencer may overrule).

    ``can_sheathe`` (a weapon in hand, Spencer's ruling of 2026-12-08,
    tarmar-engine #116): SHEATHE WEAPON comes last, w to an engaged figure
    that is standing and x in hand-to-hand. A disengaged figure is not
    offered it, nor a held one (its menu is the hold's, #122).

    ``can_step_inside`` (tarmar-studio #369): y STEP INSIDE, for a standing
    figure engaged and beside an enemy whose weapon is longer than its own
    (``weapons.is_longer``). It comes last of all.

    New keys are appended after the historic ones, so a menu scored as
    before ties the way it did before.

    A live grapple's turn choices (:data:`GRAPPLED_ACTIONS`/
    :data:`GRAPPLER_ACTIONS`) are not returned here — they replace this
    function's whole vocabulary for a grappled or grappling actor, handled
    directly by ``battle.policy.choose_option``.
    """
    if in_hth:
        letters = ["t"]
        if can_draw_dagger:
            letters.append("u")
        letters.append(HTH_DISENGAGE_OPTION)
        if has_spells:
            letters.append("r")
        if swings_in_close:
            letters.append("j")
        if can_sheathe:
            letters.append("x")
        return letters
    if prone:
        return ["p" if engaged else "g"]
    if engaged:
        letters = ["k", DISENGAGE_OPTION] if can_disengage else ["k"]
        if has_melee_weapon:
            letters.insert(0, "j")
        if has_spells:
            letters.append("r")
        if can_grapple:
            letters.append("o")
        if has_last_shot:
            letters.append("l")
        if can_strike_hth:
            letters.append("t")
        if can_change_weapon:
            letters.append("m")
        if can_pick_up:
            letters.append("q")
        if can_sheathe:
            letters.append("w")
        if can_step_inside:
            letters.append(STEP_INSIDE_OPTION)
        return letters
    letters = ["c"]
    if can_run:
        letters.insert(0, "a")
    if has_melee_target and has_melee_weapon:
        letters.insert(1 if can_run else 0, "b")
    if has_missile:
        letters.append("f")
    if has_spells:
        letters.append("h")
    if can_sprint:
        letters.append("sprint")
    if can_drop:
        letters.append("d")
    if can_strike_hth:
        letters.append("t")
    if can_ready_weapon:
        letters.append("e")
    if can_pick_up:
        letters.append("q")
    if can_charge_hth:
        letters.append(CHARGE_HTH_OPTION)
    if with_yields:
        letters += [yield_key(key) for key in YIELDABLE if key in letters]
    return letters
