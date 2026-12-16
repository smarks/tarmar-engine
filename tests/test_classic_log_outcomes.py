"""A Classic log line that tells of a roll carries its outcome
(tarmar-studio #371).

Each roll is played through the engine, and the outcome is read off the line
the turn logged. The sentences themselves are pinned by the other Classic
tests, which read the same lines as plain strings.
"""

from __future__ import annotations

import copy
import json
import pickle

import pytest
from hexarena.dice import Dice
from hexarena.hex import Hex

from tarmar_engine.classic import persistence
from tarmar_engine.classic.arena import DEFAULT_LAYOUT, Arena
from tarmar_engine.classic.data import (
    DAGGER,
    NO_ARMOR,
    PLATE,
    SHORTSWORD,
    SMALL_BOW,
    SMALL_SHIELD,
    Weapon,
)
from tarmar_engine.classic.figure import Figure, Posture, create_human, create_wizard
from tarmar_engine.classic.log_line import (
    FAILURE,
    HITS,
    MISSES,
    OUTCOMES,
    SUCCESS,
    LogLine,
    outcomes_of,
    with_outcomes,
)
from tarmar_engine.classic.narrative import narrate_fumble, narrate_spell
from tarmar_engine.classic.options import Option
from tarmar_engine.classic.profile import CLASSIC_MELEE
from tarmar_engine.classic.spells import MAGIC_FIST, SPELLS
from tarmar_engine.classic.state import GameState

#: Dice for whatever a scene rolls after the roll under test.
SPARE = [3] * 12

#: Where a duel's figures stand, and the hex behind the target.
STRIKER_HEX = Hex(5, 5)
TARGET_HEX = DEFAULT_LAYOUT.neighbor(STRIKER_HEX, 0)
BEYOND_TARGET = DEFAULT_LAYOUT.neighbor(TARGET_HEX, 0)


def told(state: GameState, words: str) -> str:
    """The one logged line that contains ``words``."""
    found = [line for line in state.log if words in line]
    assert len(found) == 1, (words, state.log)
    return found[0]


def outcome(line: str) -> str | None:
    """A line's outcome, read as an app reads it."""
    return getattr(line, "outcome", None)


# ---- weapons ----------------------------------------------------------------


def a_duel(
    dice: list[int],
    *,
    weapon: Weapon = SHORTSWORD,
    target_armor=NO_ARMOR,
) -> tuple[GameState, Figure, Figure]:
    """Two fighters of DX 12, each in the other's front hex."""
    striker = create_human(
        "Striker", 12, 12, "a", weapons=[weapon], ready_weapon=weapon
    )
    target = create_human(
        "Target",
        12,
        12,
        "b",
        weapons=[SHORTSWORD],
        ready_weapon=SHORTSWORD,
        armor=target_armor,
    )
    striker.position, striker.facing = STRIKER_HEX, 0
    target.position = TARGET_HEX
    target.facing = 3
    state = GameState(
        Arena(cols=9, rows=15), [striker, target], dice=Dice(scripted=[*dice, *SPARE])
    )
    return state, striker, target


@pytest.mark.parametrize(
    ("dice", "armor", "words", "expected"),
    [
        ([3, 3, 3, 4, 4], NO_ARMOR, "connects for 7", HITS),
        ([3, 3, 3, 1, 1], PLATE, "the armour turns it aside", HITS),
        ([1, 1, 1, 4, 4], NO_ARMOR, "a crushing blow", HITS),
        ([5, 5, 5], NO_ARMOR, "and misses", MISSES),
        ([6, 6, 5], NO_ARMOR, "fumbles and drops", MISSES),
        ([6, 6, 6], NO_ARMOR, "shatters with the blow", MISSES),
    ],
)
def test_a_blow_carries_its_to_hit_roll(dice, armor, words, expected) -> None:
    state, striker, target = a_duel(dice, target_armor=armor)
    striker.current_option = Option.ATTACK
    state.queue_attack(striker, target)
    state.resolve_combat()
    assert outcome(told(state, words)) == expected


def test_a_fumble_that_was_a_hit_says_so() -> None:
    """No special total is both today; the line takes the roll's word for it,
    and a caller that gives none gets the miss every fumble has been."""
    _state, striker, _target = a_duel([])
    assert narrate_fumble(striker, SHORTSWORD, broke=True).outcome == MISSES
    assert narrate_fumble(striker, SHORTSWORD, broke=False, hit=True).outcome == HITS


def test_a_blow_at_thin_air_rolled_nothing() -> None:
    """The target disengages before the blow lands, so no dice are thrown."""
    state, striker, target = a_duel([])
    striker.current_option = Option.SHIFT_ATTACK
    state.queue_attack(striker, target)
    target.current_option = Option.DISENGAGE
    state.disengage_move(target, BEYOND_TARGET)
    striker.dexterity = 8  # the slower figure strikes after the step
    state.resolve_combat()
    line = told(state, "slips out of reach")
    assert type(line) is str


def a_shot(dice: list[int], *, bystander_at: Hex) -> GameState:
    """An archer of DX 12 shoots at a figure three hexes east, with another
    figure on the same line."""
    archer = create_human(
        "Archer", 12, 12, "a", weapons=[SMALL_BOW], ready_weapon=SMALL_BOW
    )
    archer.position, archer.facing = Hex(2, 2), 0
    target = Figure(name="Target", strength=10, dexterity=8, side="b")
    target.position = Hex(5, 2)
    bystander = Figure(name="Bystander", strength=30, dexterity=10, side="b")
    bystander.position = bystander_at
    state = GameState(
        Arena(cols=12, rows=12),
        [archer, target, bystander],
        dice=Dice(scripted=[*dice, *SPARE]),
    )
    archer.current_option = Option.MISSILE_ATTACK
    state.queue_attack(archer, target)
    state.resolve_combat()
    return state


@pytest.mark.parametrize(
    ("dice", "bystander_at"),
    [
        ([6, 6, 5], Hex(3, 2)),  # too high to fly past the one in its way
        ([5, 5, 5, 2, 2, 2], Hex(7, 2)),  # misses, flies on, and strikes
    ],
)
def test_a_shot_that_strikes_whoever_it_meets_says_it_hits(dice, bystander_at) -> None:
    """The flight rolled at them, as a missile spell's does."""
    state = a_shot(dice, bystander_at=bystander_at)
    line = told(state, "an unavoidable hit")
    assert "Bystander" in line and outcome(line) == HITS


def test_a_shot_that_flies_on_is_still_a_miss_of_its_target() -> None:
    state = a_shot([5, 5, 5, 2, 2, 2], bystander_at=Hex(7, 2))
    assert outcome(told(state, "and misses")) == MISSES


# ---- hand to hand -----------------------------------------------------------


def a_grab(dice: list[int], *, target_armor=NO_ARMOR) -> tuple[GameState, str, Figure]:
    """One figure grabs another from behind, or from in front when the
    target's armour makes it slower; what came of it, and who grabbed."""
    state, attacker, defender = a_duel(dice, weapon=DAGGER, target_armor=target_armor)
    if target_armor is NO_ARMOR:
        defender.facing = 0
    return state, state.hth_attack(attacker, defender), attacker


def test_a_defence_that_throws_the_grapple_off_is_a_success() -> None:
    state, came_of_it, _attacker = a_grab([5])
    assert came_of_it == "shrugged"
    assert outcome(told(state, "shrugs off")) == SUCCESS


def test_a_defence_that_earns_a_free_hit_is_a_success() -> None:
    """The free hit's own line tells of no roll: it is automatic."""
    state, came_of_it, _attacker = a_grab([6], target_armor=PLATE)
    assert came_of_it == "free_hit"
    assert outcome(told(state, "twists free")) == SUCCESS
    assert type(told(state, "an unavoidable hit")) is str


def test_a_grapple_that_takes_hold_carries_none() -> None:
    """The line is about the attacker, and only the defender rolled."""
    state, came_of_it, _attacker = a_grab([2])
    assert came_of_it == "grappled"
    assert type(told(state, "drags")) is str


@pytest.mark.parametrize(
    ("die", "words", "expected"),
    [
        (1, "wrenches free", SUCCESS),
        (5, "struggles to break free", FAILURE),
    ],
)
def test_an_escape_carries_its_roll(die, words, expected) -> None:
    state, _came_of_it, attacker = a_grab([2])
    state.dice = Dice(scripted=[die])
    state.attempt_hth_disengage(attacker)
    assert outcome(told(state, words)) == expected


def test_a_blow_that_goes_wide_into_a_pile_carries_each_roll_on_its_own_line() -> None:
    """The miss and the hit have an outcome each. The line that ties them
    together has none."""
    state, striker, _target = a_duel([])
    downed = create_human("Downed", 12, 12, "b", weapons=[DAGGER])
    friend = create_human("Friend", 12, 12, "a", weapons=[DAGGER])
    for figure in (downed, friend):
        figure.position = TARGET_HEX
        figure.posture = Posture.PRONE
    state = GameState(
        state.arena,
        [striker, friend, downed],
        dice=Dice(scripted=[6, 6, 4, 3, 3, 3, *SPARE]),
    )
    downed.hth_opponents, friend.hth_opponents = [friend.uid], [downed.uid]
    striker.current_option = Option.SHIFT_ATTACK
    state.queue_attack(striker, downed)
    state.resolve_combat()
    assert outcome(told(state, "and misses")) == MISSES
    assert outcome(told(state, "connects for")) == HITS
    assert type(told(state, "goes wide of")) is str


# ---- the shield rush --------------------------------------------------------


@pytest.mark.parametrize(
    ("dice", "words", "expected"),
    [
        ([5, 5, 5], "slips aside", MISSES),
        ([3, 3, 3, 6, 5, 4], "crashes to the ground", HITS),
        ([3, 3, 3, 1, 1, 1], "keeps their feet", HITS),
    ],
)
def test_a_shield_rush_carries_the_rushers_roll(dice, words, expected) -> None:
    state, rusher, target = a_duel(dice, weapon=DAGGER)
    rusher.shield, rusher.shield_ready = SMALL_SHIELD, True
    state.shield_rush(rusher, target)
    state.resolve_combat()
    assert outcome(told(state, words)) == expected


def test_a_rush_at_a_foe_too_heavy_to_move_rolled_nothing() -> None:
    state, rusher, target = a_duel([], weapon=DAGGER)
    rusher.shield, rusher.shield_ready = SMALL_SHIELD, True
    target.strength = 2 * rusher.strength + 1
    state.shield_rush(rusher, target)
    assert type(told(state, "massive to budge")) is str


# ---- spells -----------------------------------------------------------------


def a_cast(
    dice: list[int],
    *,
    spell_key: str = "magic_fist",
    st_used: int = 1,
    bystander_at: Hex | None = None,
    at_self: bool = False,
) -> GameState:
    """A wizard of DX 12 casts at a figure two hexes east, with perhaps
    another figure on the same line."""
    wizard = create_wizard(
        "Merlin",
        strength=20,
        dexterity=12,
        intelligence=13,
        side="red",
        spells_known=[spell_key],
    )
    wizard.position, wizard.facing = Hex(2, 2), 0
    target = Figure(name="Target", strength=10, dexterity=8, side="blue")
    target.position = Hex(4, 2)
    figures = [wizard, target]
    if bystander_at is not None:
        bystander = Figure(name="Bystander", strength=30, dexterity=10, side="blue")
        bystander.position = bystander_at
        figures.append(bystander)
    wizard.current_option = Option.CAST
    state = GameState(Arena(cols=12, rows=12), figures, dice=Dice(scripted=dice))
    aimed_at = wizard if at_self else target
    state.queue_spell(wizard, SPELLS[spell_key], aimed_at, st_used=st_used)
    state.resolve_combat()
    return state


@pytest.mark.parametrize(
    ("dice", "words", "expected"),
    [
        ([2, 2, 2, 6], "connects for", SUCCESS),
        ([5, 5, 5], "goes wide", FAILURE),
        ([6, 6, 5], "the spell fizzles", FAILURE),
        ([6, 6, 6], "the backlash knocks", FAILURE),
    ],
)
def test_a_cast_carries_its_roll(dice, words, expected) -> None:
    assert outcome(told(a_cast(dice), words)) == expected


def test_a_protection_carries_its_casting_and_not_its_effect() -> None:
    state = a_cast([2, 2, 2], spell_key="stone_flesh", st_used=2, at_self=True)
    assert outcome(told(state, "the spell takes hold")) == SUCCESS


def test_what_a_spell_then_does_carries_none() -> None:
    state = a_cast([2, 2, 2], spell_key="slow_movement", st_used=2)
    assert outcome(told(state, "the spell takes hold")) == SUCCESS
    assert type(told(state, "wades as through deep water")) is str


@pytest.mark.parametrize(
    ("dice", "bystander_at", "words", "expected"),
    [
        ([6, 6, 2, 6], Hex(3, 2), "square in its path", HITS),
        ([4, 4, 5], Hex(3, 2), "fizzles out against", FAILURE),
        ([5, 5, 5, 2, 2, 2, 6], Hex(6, 2), "flies on and catches", HITS),
    ],
)
def test_a_spell_that_meets_someone_else_carries_the_roll_at_them(
    dice, bystander_at, words, expected
) -> None:
    state = a_cast(dice, bystander_at=bystander_at)
    assert outcome(told(state, words)) == expected


def test_the_cast_that_flew_on_is_still_a_failure() -> None:
    state = a_cast([5, 5, 5, 2, 2, 2, 6], bystander_at=Hex(6, 2))
    assert outcome(told(state, "goes wide")) == FAILURE


def test_a_spell_that_was_made_to_hit_rolled_nothing() -> None:
    """Only a scripted resolution forces a cast. Its line keeps its words."""
    state = a_cast([2, 2, 2, 6])
    result = state.spell_results[0]
    wizard, target = state.figures
    rolled = narrate_spell(wizard, target, result)
    result.auto_hit = True
    forced = narrate_spell(wizard, target, result)
    assert outcome(rolled) == SUCCESS
    assert type(forced) is str and forced == rolled


@pytest.mark.parametrize(
    ("save", "words", "expected"),
    [
        ([4, 4, 3], "off their feet", FAILURE),
        ([2, 2, 2], "keeps their feet", SUCCESS),
    ],
)
def test_a_trip_save_is_the_targets(save, words, expected) -> None:
    """Six hits before armour, then three dice against the target's best of ST
    and DX."""
    state = a_cast([2, 2, 2, 4, 4, 4, *save], st_used=3)
    assert outcome(told(state, words)) == expected


def test_a_cast_lost_before_it_was_rolled_carries_none() -> None:
    wizard = create_wizard(
        "Merlin",
        strength=8,
        dexterity=12,
        intelligence=13,
        side="red",
        spells_known=["magic_fist"],
    )
    wizard.position, wizard.facing = Hex(2, 2), 0
    wizard.current_option = Option.CAST
    target = Figure(name="Target", strength=10, dexterity=8, side="blue")
    target.position = Hex(4, 2)
    state = GameState(Arena(cols=12, rows=12), [wizard, target], dice=Dice(scripted=[]))
    state.queue_spell(wizard, MAGIC_FIST, target, st_used=3)
    wizard.damage_taken = 6
    state.resolve_combat()
    assert type(told(state, "too weakened")) is str


# ---- what a line is ---------------------------------------------------------

SENTENCE = 'Ragnar (red) swings — and "connects" for 7.'


@pytest.fixture
def line() -> LogLine:
    return LogLine(SENTENCE, HITS)


def test_a_line_reads_as_its_sentence(line) -> None:
    assert line == SENTENCE and hash(line) == hash(SENTENCE)
    assert repr(line) == repr(SENTENCE)
    assert json.dumps([line]) == json.dumps([SENTENCE])
    assert line in {SENTENCE} and SENTENCE in {line}
    assert "\n".join([line, line]) == f"{SENTENCE}\n{SENTENCE}"


@pytest.mark.parametrize(
    "duplicate",
    [
        copy.copy,
        copy.deepcopy,
        *(
            lambda line, protocol=protocol: pickle.loads(pickle.dumps(line, protocol))
            for protocol in range(pickle.HIGHEST_PROTOCOL + 1)
        ),
    ],
)
def test_a_copy_is_the_same_line(line, duplicate) -> None:
    twin = duplicate(line)
    assert type(twin) is LogLine
    assert twin == SENTENCE and twin.outcome == HITS


@pytest.mark.parametrize(
    "build",
    [
        str,
        "{}".format,
        lambda line: f"{line}",
        lambda line: f"{line} And again.",
        lambda line: line + " And again.",
        lambda line: "Then: " + line,
        lambda line: line + line,
        lambda line: line[:],
        lambda line: line[:6],
        lambda line: line.replace("red", "blue"),
        lambda line: line.strip(),
        lambda line: "".join([line]),
        lambda line: json.loads(json.dumps(line)),
    ],
)
def test_text_built_from_a_line_has_no_outcome(line, build) -> None:
    assert type(build(line)) is str


# ---- the turn and the snapshot ----------------------------------------------


def a_fought_turn() -> tuple[GameState, list[str]]:
    """One whole turn of two fighters trading blows, and what its sink got."""
    state, striker, target = a_duel([5, 5, 5, 3, 3, 3, 1, 1])
    heard: list[str] = []

    def strike_the_other(game: GameState, figure: Figure) -> None:
        figure.current_option = Option.SHIFT_ATTACK
        game.queue_attack(figure, target if figure is striker else striker)

    CLASSIC_MELEE.run_turn(state, None, heard.append, strike_the_other)
    return state, heard


def test_the_sink_gets_the_outcomes() -> None:
    _state, heard = a_fought_turn()
    assert [word for word in outcomes_of(heard) if word] == [MISSES, HITS]


def test_a_snapshot_keeps_the_outcomes_beside_the_log_it_always_wrote() -> None:
    state, _heard = a_fought_turn()
    snapshot = persistence.state_to_json(state)
    assert snapshot["log"] == state.log
    assert all(type(line) is str for line in snapshot["log"])
    restored = persistence.state_from_json(json.loads(json.dumps(snapshot)))
    assert restored.log == state.log
    assert outcomes_of(restored.log) == outcomes_of(state.log)
    assert {HITS, MISSES, None} == set(outcomes_of(restored.log))
    assert persistence.state_to_json(restored) == snapshot


def test_a_snapshot_from_before_outcomes_loads_plain() -> None:
    state, _heard = a_fought_turn()
    snapshot = persistence.state_to_json(state)
    del snapshot["log_outcomes"]
    restored = persistence.state_from_json(snapshot)
    assert restored.log == state.log
    assert all(type(line) is str for line in restored.log)


def test_a_log_cut_short_takes_no_lines_outcome_for_anothers() -> None:
    state, _heard = a_fought_turn()
    snapshot = persistence.state_to_json(state)
    del snapshot["log"][0]
    restored = persistence.state_from_json(snapshot)
    assert restored.log == state.log[1:]
    assert all(type(line) is str for line in restored.log)


@pytest.mark.parametrize("kept", [None, 7, "hits", {"0": HITS}, True])
def test_outcomes_that_are_no_list_are_none_kept(kept) -> None:
    state, _heard = a_fought_turn()
    snapshot = {**persistence.state_to_json(state), "log_outcomes": kept}
    restored = persistence.state_from_json(snapshot)
    assert restored.log == state.log
    assert all(type(line) is str for line in restored.log)


def test_a_word_that_is_no_outcome_leaves_its_line_plain() -> None:
    kept = ["banana", 7, "", None, ["hits"], *OUTCOMES]
    lines = [f"Line {number}." for number in range(len(kept))]
    rebuilt = with_outcomes(lines, kept)
    assert rebuilt == lines
    assert outcomes_of(rebuilt) == [None] * 5 + list(OUTCOMES)


def test_a_reworded_log_of_the_same_length_keeps_its_outcomes_in_place() -> None:
    """The count is all a snapshot can be checked by."""
    assert outcomes_of(with_outcomes(["Edited."], [HITS])) == [HITS]


def test_with_outcomes_undoes_outcomes_of() -> None:
    lines = ["One.", LogLine("Two.", FAILURE)]
    assert outcomes_of(lines) == [None, FAILURE]
    rebuilt = with_outcomes(["One.", "Two."], [None, FAILURE])
    assert rebuilt == lines and outcomes_of(rebuilt) == [None, FAILURE]
