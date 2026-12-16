"""Classic turn engine: combat ordering, force retreat, injury (Section IV).

Ported from melee's ``engine/tests/test_state.py`` — the tests that pin the
classic behaviors the Combat Example does not itself cover (attack ordering,
posture-gated fire, the forced-retreat edge cases, the reactions-to-injury
flags). Imports adapted to ``tarmar_engine.classic``; expectations untouched.
The melee tests exercising subsystems this milestone deliberately leaves
behind (hand-to-hand piles, shield rush, spells, flight-lane blockers with
practice bouts) stay in melee until milestone 4.
"""

# pyright: reportArgumentType=false
# (ported melee tests place figures then use positions; Optional stays as-is)
from __future__ import annotations

import math

import pytest
from hexarena.dice import Dice
from hexarena.hex import POINTY, Hex, HexLayout

from tarmar_engine.classic.arena import DEFAULT_LAYOUT as LAYOUT
from tarmar_engine.classic.arena import Arena
from tarmar_engine.classic.data import (
    BATTLEAXE,
    BROADSWORD,
    DAGGER,
    LARGE_SHIELD,
    LIGHT_CROSSBOW,
    MACE,
    NO_ARMOR,
    SHORTSWORD,
    SMALL_BOW,
    max_missile_shots,
)
from tarmar_engine.classic.figure import Posture, Race, create_fighter, create_human
from tarmar_engine.classic.options import Option, spec
from tarmar_engine.classic.state import GameState, IllegalAction
from tarmar_engine.hexes import COMPASS_POINTS


def _aim(figure, target) -> None:
    """Face ``figure`` toward ``target`` (a shooter aims along the line of fire)."""
    figure.facing = LAYOUT.direction_to(
        figure.position, LAYOUT.line(figure.position, target.position)[1]
    )


def _duel(dice=None):
    arena = Arena(cols=9, rows=15)
    a = create_human("A", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD)
    b = create_human("B", 12, 12, "b", weapons=[BROADSWORD], ready_weapon=BROADSWORD)
    a.position = Hex(5, 5)
    b.position = LAYOUT.neighbor(Hex(5, 5), 0)
    a.facing = LAYOUT.direction_to(a.position, b.position)
    b.facing = LAYOUT.direction_to(b.position, a.position)
    state = GameState(arena, [a, b], dice=dice or Dice())
    return state, a, b


def test_drop_prone_to_fire_a_crossbow_at_plus_one() -> None:
    arena = Arena(cols=9, rows=15)
    shooter = create_human(
        "Bow", 12, 12, "a", weapons=[LIGHT_CROSSBOW], ready_weapon=LIGHT_CROSSBOW
    )
    foe = create_human(
        "Foe", 12, 12, "b", weapons=[SHORTSWORD], ready_weapon=SHORTSWORD
    )
    shooter.position = Hex(5, 5)
    foe.position = Hex(5, 9)
    _aim(shooter, foe)  # aim along the line of fire
    state = GameState(arena, [shooter, foe])
    assert Option.GO_PRONE in state.legal_options(shooter)  # a missile holder
    state.move(shooter, Option.GO_PRONE)
    assert shooter.posture == Posture.PRONE
    shooter.current_option = Option.MISSILE_ATTACK
    state.queue_attack(shooter, foe)
    assert "+1 prone" in state.resolve_combat()[0].to_hit_breakdown


def test_stand_down_clears_the_attack_option_and_cancels_a_queued_shot() -> None:
    # stand_down is the combat-phase "hold fire" — a committed attacker flips
    # to DO_NOTHING and any shot it already queued this step is cancelled,
    # without re-running movement.
    arena = Arena(cols=9, rows=15)
    shooter = create_human(
        "Bow", 12, 12, "a", weapons=[LIGHT_CROSSBOW], ready_weapon=LIGHT_CROSSBOW
    )
    foe = create_human(
        "Foe", 12, 12, "b", weapons=[SHORTSWORD], ready_weapon=SHORTSWORD
    )
    shooter.position = Hex(5, 5)
    foe.position = Hex(5, 9)
    _aim(shooter, foe)
    state = GameState(arena, [shooter, foe])
    shooter.current_option = Option.MISSILE_ATTACK
    state.queue_attack(shooter, foe)
    assert any(pending.attacker is shooter for pending in state._pending)

    state.stand_down(shooter)
    assert shooter.current_option == Option.DO_NOTHING
    assert not any(pending.attacker is shooter for pending in state._pending)
    # A stood-down figure holds its position — no movement was re-run.
    assert shooter.position == Hex(5, 5)


def test_a_missile_only_figure_cannot_defend() -> None:
    # p.20: "A figure may only defend with a non-missile weapon ready, to parry."
    arena = Arena(cols=9, rows=15)
    archer = create_human(
        "Archer",
        9,
        15,
        "a",
        weapons=[SMALL_BOW],
        ready_weapon=SMALL_BOW,
        armor=NO_ARMOR,
    )
    foe = create_human(
        "Foe",
        14,
        10,
        "b",
        weapons=[SHORTSWORD],
        ready_weapon=SHORTSWORD,
        armor=NO_ARMOR,
    )
    archer.position = Hex(5, 5)
    archer.facing = 0
    foe.position = LAYOUT.neighbor(Hex(5, 5), 0)
    foe.facing = 3  # adjacent, engaged
    state = GameState(arena, [archer, foe])
    assert Option.SHIFT_DEFEND not in state.legal_options(archer)  # only a bow ready
    assert dict(state.option_availability(archer))[Option.SHIFT_DEFEND] is not None
    assert Option.SHIFT_DEFEND in state.legal_options(foe)  # a swordsman may parry


def test_one_last_shot_looses_a_single_arrow() -> None:
    # p.7 option l: One Last Shot is *one* shot, even for a bow that gets two
    # on unhindered fire (p.14, option f).
    arena = Arena(cols=9, rows=15)
    archer = create_human(
        "Archer",
        9,
        15,
        "a",
        weapons=[SMALL_BOW],
        ready_weapon=SMALL_BOW,
        armor=NO_ARMOR,
    )
    foe = create_human(
        "Foe",
        14,
        10,
        "b",
        weapons=[SHORTSWORD],
        ready_weapon=SHORTSWORD,
        armor=NO_ARMOR,
    )
    archer.position = Hex(5, 5)
    foe.position = LAYOUT.neighbor(Hex(5, 5), 0)  # adjacent -> the parting shot
    _aim(archer, foe)
    state = GameState(arena, [archer, foe])
    assert max_missile_shots(SMALL_BOW, archer.base_adj_dx) == 2  # two on option f
    archer.current_option = Option.ONE_LAST_SHOT
    state.queue_attack(archer, foe)
    assert state._pending[0].shots == 1  # but the parting shot is one


def test_a_missile_hit_does_not_arm_a_force_retreat() -> None:
    # p.20: "missile or thrown weapon hits ... don't count" toward forcing a retreat.
    arena = Arena(cols=9, rows=15)
    archer = create_human(
        "Archer",
        9,
        15,
        "a",
        weapons=[SMALL_BOW],
        ready_weapon=SMALL_BOW,
        armor=NO_ARMOR,
    )
    foe = create_human(
        "Foe",
        14,
        10,
        "b",
        weapons=[SHORTSWORD],
        ready_weapon=SHORTSWORD,
        armor=NO_ARMOR,
    )
    archer.position = Hex(5, 5)
    foe.position = LAYOUT.neighbor(Hex(5, 5), 0)  # adjacent
    _aim(archer, foe)
    state = GameState(arena, [archer, foe], dice=Dice(scripted=[1, 1, 1] + [3] * 12))
    archer.current_option = Option.ONE_LAST_SHOT
    state.queue_attack(archer, foe)
    result = state.resolve_combat()[0]
    assert result.hit and result.damage > 0  # the arrow landed and hurt
    assert not state.can_force_retreat(archer, foe)  # a missile hit doesn't arm it


def test_initiative_order_is_adjdx_desc_then_uid() -> None:
    # Per-character initiative selection: order by adjusted DX highest
    # first, ties broken by uid — deterministic, and drawing zero dice.
    from tarmar_engine.classic.data import DAGGER

    arena = Arena(cols=9, rows=15)
    fast = create_human("Fast", 10, 14, "a", weapons=[DAGGER], ready_weapon=DAGGER)
    slow = create_human("Slow", 14, 10, "b", weapons=[DAGGER], ready_weapon=DAGGER)
    tie_a = create_human("TieA", 12, 12, "a", weapons=[DAGGER], ready_weapon=DAGGER)
    tie_b = create_human("TieB", 12, 12, "b", weapons=[DAGGER], ready_weapon=DAGGER)
    state = GameState(arena, [slow, tie_b, fast, tie_a])
    by_uid = {f.name: f.uid for f in state.figures}
    order = state.initiative()
    # Fast (DX 14) first, Slow (DX 10) last; the two DX-12 figures between
    # them in uid order (tie_a was created before tie_b -> f2 < f3).
    assert order[0] == by_uid["Fast"]
    assert order[-1] == by_uid["Slow"]
    assert order[1:3] == sorted([by_uid["TieA"], by_uid["TieB"]])


def test_attack_ordering_is_highest_adjdx_first() -> None:
    # Both declared, but 'a' has higher adjDX and lands a lethal triple before
    # 'b' (lower adjDX) gets to strike, so 'b''s attack never resolves.
    state, a, b = _duel(Dice(scripted=[1, 1, 1, 6, 6]))  # a: total 3 -> triple, 12x3
    b.wounded_last_turn = True  # -2 DX, so 'b' is slower
    a.current_option = Option.SHIFT_ATTACK
    b.current_option = Option.SHIFT_ATTACK
    state.queue_attack(b, a)  # declared first, but lower adjDX
    state.queue_attack(a, b)  # higher adjDX -> resolves first
    results = state.resolve_combat()
    assert len(results) == 1  # 'b' was slain before it could strike
    assert b.is_dead
    assert a.damage_taken == 0


def test_knockdown_on_eight_plus_hits() -> None:
    # 8 hits in one turn fells (but does not kill) the unarmored target.
    state, a, b = _duel(
        Dice(
            scripted=[
                2,
                3,
                3,  # a to-hit total 8 -> hit
                4,
                4,  # broadsword 2d = 8, b unarmored -> 8 hits, ST 12 -> 4
            ]
        )
    )
    a.current_option = Option.SHIFT_ATTACK
    state.queue_attack(a, b)
    state.resolve_combat()
    assert b.hits_this_turn == 8
    assert not b.collapsed
    assert b.posture == Posture.PRONE


def test_force_retreat_pushes_enemy_and_can_advance() -> None:
    state, a, b = _duel(Dice(scripted=[2, 3, 3, 5, 4]))  # a hits b for some ST
    a.current_option = Option.SHIFT_ATTACK
    state.queue_attack(a, b)
    state.resolve_combat()
    assert a.dealt_st_damage_this_turn and a.hits_this_turn == 0
    vacated = b.position
    new_pos = state.force_retreat(a, b, advance=True)
    assert state.arena.distance(a.position, new_pos) == 1
    assert a.position == vacated  # advanced into the vacated hex


def test_force_retreat_breaks_ties_deterministically() -> None:
    """With several legal retreat hexes the choice is stable: the hex furthest
    from the attacker, settled on (col, row) — never dependent on neighbour-
    iteration or set ordering."""
    state, attacker, target = _duel()
    # Arm a force retreat directly, isolating the destination choice from combat.
    attacker.dealt_st_damage_this_turn = True
    attacker.force_retreat_targets_this_turn = [target.uid]
    attacker.hits_this_turn = 0
    assert state.can_force_retreat(attacker, target)

    layout = state.arena.layout
    start_distance = layout.distance(attacker.position, target.position)
    occupied = set(state.occupied(exclude=target))
    candidates = [
        hex_position
        for hex_position in state.arena.neighbors(target.position)
        if hex_position not in occupied
        and layout.distance(attacker.position, hex_position) > start_distance
    ]
    assert len(candidates) > 1  # the multi-candidate case

    def tie_break_key(hex_position):
        return (
            layout.distance(attacker.position, hex_position),
            hex_position.col,
            hex_position.row,
        )

    expected = max(candidates, key=tie_break_key)
    destination = state.force_retreat(attacker, target)
    assert destination == expected
    # Furthest hex, and order-independent (reversing the candidate list is same).
    assert layout.distance(attacker.position, destination) == max(
        layout.distance(attacker.position, c) for c in candidates
    )
    assert destination == max(reversed(candidates), key=tie_break_key)


def test_force_retreat_is_spent_and_cannot_chain() -> None:
    """One qualifying melee hit grants exactly ONE push, even with advance=True.

    p.20 grants "force the enemy to retreat one hex at the end of the turn" --
    a single shove, not an unbounded walk.
    """
    state, attacker, target = _duel(Dice(scripted=[2, 3, 3, 5, 4]))  # a clean hit
    attacker.current_option = Option.SHIFT_ATTACK
    state.queue_attack(attacker, target)
    state.resolve_combat()
    assert state.can_force_retreat(attacker, target)  # armed by the hit
    state.force_retreat(attacker, target, advance=True)  # spend the one push
    assert not state.can_force_retreat(attacker, target)  # ...and it is gone
    assert target.uid not in attacker.force_retreat_targets_this_turn
    with pytest.raises(IllegalAction):  # no second shove
        state.force_retreat(attacker, target, advance=True)


def test_force_retreat_rejects_targets_the_menu_never_offers() -> None:
    """Execution mirrors the menu: only a living, opposing foe the attacker
    actually struck this turn can be pushed -- never a teammate, an untouched
    enemy, or a fallen body."""
    arena = Arena(cols=9, rows=15)
    attacker = create_human(
        "Atk", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    struck_foe = create_human(
        "Struck", 12, 12, "b", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    other_foe = create_human(
        "Other", 12, 12, "b", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    teammate = create_human(
        "Mate", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    attacker.position = Hex(5, 5)
    struck_foe.position = LAYOUT.neighbor(Hex(5, 5), 0)
    other_foe.position = LAYOUT.neighbor(Hex(5, 5), 2)
    teammate.position = LAYOUT.neighbor(Hex(5, 5), 4)
    state = GameState(arena, [attacker, struck_foe, other_foe, teammate])
    # The attacker dealt qualifying melee damage to struck_foe only.
    attacker.dealt_st_damage_this_turn = True
    attacker.force_retreat_targets_this_turn = [struck_foe.uid]
    attacker.hits_this_turn = 0

    assert state.can_force_retreat(attacker, struck_foe)  # the one it may push
    # Everything the menu (enemies_of + can_force_retreat) never offers is refused:
    for illegal_target in (teammate, other_foe):
        assert not state.can_force_retreat(attacker, illegal_target)
        with pytest.raises(IllegalAction):
            state.force_retreat(attacker, illegal_target)
    # A struck foe knocked unconscious this turn is a fallen body: no longer pushable.
    struck_foe.unconscious = True
    struck_foe.damage_taken = struck_foe.strength  # ST 0 -> collapsed
    assert struck_foe.collapsed
    assert not state.can_force_retreat(attacker, struck_foe)
    with pytest.raises(IllegalAction):
        state.force_retreat(attacker, struck_foe)


def test_end_turn_rolls_wound_flag_forward() -> None:
    state, a, b = _duel()
    b.hits_this_turn = 6
    state.end_turn()
    assert b.wounded_last_turn  # 5+ hits last turn -> -2 next turn
    assert b.hits_this_turn == 0


def test_one_attack_per_turn_rejects_a_second_declaration() -> None:
    # Section VII: a figure attacks once per turn. A second declaration — whether
    # queued in the same combat phase or attempted after resolving — is illegal.
    state, a, b = _duel(Dice(scripted=[3] * 12))
    a.current_option = Option.SHIFT_ATTACK
    state.queue_attack(a, b)

    with pytest.raises(IllegalAction):
        state.queue_attack(a, b)  # already queued this phase

    assert len(state.resolve_combat()) == 1  # exactly one swing resolves
    assert a.attacked_this_turn

    with pytest.raises(IllegalAction):
        state.queue_attack(a, b)  # already attacked this turn


# ---- weapon pickup obeys the ready rules (tarmar-studio #286 / #287) ---------
# ``pick_up_weapon`` used to set ``ready_weapon`` directly, skipping both guards
# the READY WEAPON path applies: the weapon's ST requirement (Section III — a
# too-heavy weapon cannot be wielded, and ``Figure.__post_init__`` refuses to
# deserialize the combination, bricking the saved battle) and the two-handed
# shield rule (both hands on the weapon means the shield goes down). Each of
# these FAILED before the fix.


def _pickup_scene(figure):
    """Place ``figure`` alone on a small board, empty-handed."""
    arena = Arena(cols=7, rows=7)
    figure.position, figure.facing = Hex(3, 3), 0
    return GameState(arena, [figure], dice=Dice(seed=1))


def test_pick_up_refuses_a_weapon_too_heavy_to_wield() -> None:
    # The #286 brick, distilled: a ST 8 figure may not take an ST 11 mace off
    # the ground — the same refusal READY WEAPON (and the deserializer's
    # invariant) would give it.
    weakling = create_human(
        "Weakling", 8, 16, "red", weapons=[], ready_weapon=None, armor=NO_ARMOR
    )
    state = _pickup_scene(weakling)
    state._drop_to_ground(MACE, weakling.position)

    with pytest.raises(IllegalAction):
        state.pick_up_weapon(weakling, "Mace")
    assert weakling.ready_weapon is None
    assert MACE not in weakling.weapons
    assert any(weapon is MACE for _hex, weapon in state.dropped)  # still there


def test_dropped_in_reach_omits_weapons_too_heavy_to_wield() -> None:
    # The AI re-arms from ``dropped_in_reach``; a weapon the figure cannot
    # wield must never be offered, or the planner walks into the refusal.
    weakling = create_human(
        "Weakling", 8, 16, "red", weapons=[], ready_weapon=None, armor=NO_ARMOR
    )
    state = _pickup_scene(weakling)
    state._drop_to_ground(MACE, weakling.position)  # needs ST 11
    state._drop_to_ground(DAGGER, weakling.position)  # no requirement

    in_reach = state.dropped_in_reach(weakling)
    assert DAGGER in in_reach
    assert MACE not in in_reach


def test_picking_up_a_two_handed_weapon_unreadies_the_shield() -> None:
    # The #287 leak, distilled: a shield-bearer who takes a two-handed weapon
    # off the ground has both hands on it — the shield goes down, exactly as
    # READY WEAPON rules it.
    bearer = create_human(
        "Bearer",
        15,
        9,
        "red",
        weapons=[],
        ready_weapon=None,
        armor=NO_ARMOR,
        shield=LARGE_SHIELD,
    )
    state = _pickup_scene(bearer)
    state._drop_to_ground(BATTLEAXE, bearer.position)  # two-handed, ST 15
    assert bearer.shield_ready

    state.pick_up_weapon(bearer, "Battleaxe")
    assert bearer.ready_weapon is BATTLEAXE
    assert not bearer.shield_ready


def test_an_elf_below_its_strength_floor_is_named_with_an() -> None:
    # "an elf's ST may not begin below 6", not "a elf's" (tarmar-engine #59).
    with pytest.raises(ValueError, match="^an elf's ST may not begin below 6 "):
        create_fighter("Yaria", 5, 19, "red", race=Race.ELF)
    with pytest.raises(ValueError, match="^a dwarf's ST may not begin below 10 "):
        create_fighter("Borin", 9, 15, "red", race=Race.DWARF)


# ---- a hex is named by its bearing, not its coordinates (tarmar-engine #97) --
# The words a neighbour is expected under are read from where its centre is
# drawn, north up, not from any list of hexarena's directions: the comment on
# hexarena.hex.CUBE_DIRECTIONS gives the pointy-top order one direction off.

SQRT_THREE = math.sqrt(3)


def drawn_centre(layout: HexLayout, position: Hex) -> tuple[float, float]:
    """Where a hex's centre is drawn, (east, north), hexes of unit size, on
    the odd offset map ``layout`` names: flat-top odd-q, odd columns shoved
    half a hex south; pointy-top odd-r, odd rows shoved half a hex east (the
    redblobgames schemes hexarena.hex follows)."""
    assert layout.odd
    column, row = position.col - 1, position.row - 1
    if layout.orientation == POINTY:
        return SQRT_THREE * (column + (row & 1) / 2), -1.5 * row
    return 1.5 * column, -SQRT_THREE * (row + (column & 1) / 2)


def drawn_compass_point(layout: HexLayout, start: Hex, end: Hex) -> str:
    """The compass point ``end``'s centre lies at from ``start``'s, as drawn."""
    (start_east, start_north), (end_east, end_north) = (
        drawn_centre(layout, start),
        drawn_centre(layout, end),
    )
    degrees = math.degrees(math.atan2(end_north - start_north, end_east - start_east))
    return COMPASS_POINTS[round(degrees / 45) % len(COMPASS_POINTS)]


def test_each_neighbour_is_named_by_the_compass_point_it_is_drawn_at() -> None:
    for layout in (LAYOUT, HexLayout(orientation=POINTY, odd=True)):
        arena = Arena(cols=9, rows=15, layout=layout)
        for origin in (Hex(5, 5), Hex(4, 4)):
            for neighbour in layout.neighbors(origin):
                word = drawn_compass_point(layout, origin, neighbour)
                assert arena.bearing(origin, neighbour).text == f"1 hex {word}"


def test_the_drawn_compass_points_are_the_boards_six_lines() -> None:
    """The flat-top board's lines run north, north-east, south-east, south,
    south-west and north-west; the pointy-top board's east, north-east,
    north-west, west, south-west and south-east."""
    pointy = HexLayout(orientation=POINTY, odd=True)
    for layout, expected in (
        (
            LAYOUT,
            {"north", "north-east", "south-east", "south", "south-west", "north-west"},
        ),
        (
            pointy,
            {"east", "north-east", "north-west", "west", "south-west", "south-east"},
        ),
    ):
        origin = Hex(5, 5)
        assert {
            drawn_compass_point(layout, origin, neighbour)
            for neighbour in layout.neighbors(origin)
        } == expected


def test_a_far_classic_hex_is_named_by_distance_and_legs() -> None:
    arena = Arena(cols=9, rows=15)
    assert arena.bearing(Hex(5, 8), Hex(5, 5)).text == "3 hexes north"
    # Three columns over on the same row zig-zags: off the six lines.
    assert (
        arena.bearing(Hex(4, 4), Hex(7, 4)).text
        == "3 hexes (2 north-east, 1 south-east)"
    )


def test_classic_equal_legs_at_a_compass_point_are_east_and_west() -> None:
    """On the flat-top board the lines run north and south, so the two
    equal legs that meet exactly at a compass point are east (between
    north-east and south-east) and west (between south-west and north-west);
    every other pair of equal legs within six hexes keeps its two legs."""
    arena = Arena(cols=15, rows=15)
    origin = Hex(7, 7)
    at_a_point = {
        frozenset({"north-east", "south-east"}): "east",
        frozenset({"south-west", "north-west"}): "west",
    }
    named = []
    for col in range(arena.cols):
        for row in range(arena.rows):
            target = Hex(col, row)
            found = arena.bearing(origin, target)
            if found.distance > 6 or found.aside is None:
                continue
            if found.direction_hexes != found.aside_hexes:
                continue
            point = at_a_point.get(frozenset({found.direction, found.aside}))
            assert found.compass == point, target
            if point is None:
                assert found.text == (
                    f"{found.distance} hexes ({found.direction_hexes}"
                    f" {found.direction}, {found.aside_hexes} {found.aside})"
                ), target
            else:
                assert found.text == f"{found.distance} hexes {point}", target
                named.append((found.distance, point))
    assert sorted(named) == sorted(
        (span, point) for span in (2, 4, 6) for point in ("east", "west")
    )
    assert arena.bearing(Hex(4, 4), Hex(6, 4)).text == "2 hexes east"
    assert arena.bearing(Hex(4, 4), Hex(2, 4)).text == "2 hexes west"


def _walker(arena: Arena | None = None):
    """A lone mover at (5, 5) with a far, unengaging foe, for path refusals."""
    arena = arena or Arena(cols=9, rows=15)
    mover = create_human(
        "A", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    foe = create_human("B", 12, 12, "b", weapons=[BROADSWORD], ready_weapon=BROADSWORD)
    mover.position = Hex(5, 5)
    foe.position = Hex(8, 14)
    return arena, mover, foe


def test_a_path_off_the_arena_is_refused_by_its_bearing() -> None:
    arena, mover, foe = _walker()
    mover.position = Hex(1, 5)
    state = GameState(arena, [mover, foe])
    off_board = LAYOUT.neighbor(Hex(1, 5), 5)  # north-west, past column 1
    with pytest.raises(IllegalAction) as refused:
        state.move(mover, Option.MOVE, path=[off_board])
    assert str(refused.value) == (
        "A's path leaves the arena 1 hex north-west of their start (column 0, row 4)"
    )


def test_a_path_that_jumps_is_refused_by_its_bearing() -> None:
    arena, mover, foe = _walker()
    state = GameState(arena, [mover, foe])
    with pytest.raises(IllegalAction) as refused:
        state.move(mover, Option.MOVE, path=[Hex(5, 3)])
    assert str(refused.value) == (
        "A's path step 1, 2 hexes north of their start (column 5, row 3), is not next"
        " to the hex before it"
    )


def test_a_path_through_a_figure_is_refused_by_its_bearing() -> None:
    arena, mover, foe = _walker()
    friend = create_human(
        "C", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    friend.position = Hex(5, 4)
    state = GameState(arena, [mover, foe, friend])
    with pytest.raises(IllegalAction) as refused:
        state.move(mover, Option.MOVE, path=[Hex(5, 4), Hex(5, 3)])
    assert str(refused.value) == (
        "A's path is blocked 1 hex north of their start (column 5, row 4): that hex"
        " is occupied"
    )


def test_a_path_past_an_enemy_front_is_refused_by_its_bearing() -> None:
    arena, mover, foe = _walker()
    foe.position = Hex(5, 2)
    foe.facing = 3  # south, toward the mover: its front takes in (5, 3)
    state = GameState(arena, [mover, foe])
    with pytest.raises(IllegalAction) as refused:
        state.move(
            mover,
            Option.MOVE,
            path=[Hex(5, 4), Hex(5, 3), LAYOUT.neighbor(Hex(5, 3), 5)],
        )
    assert str(refused.value) == (
        "A must stop on entering the enemy front 2 hexes north of their start"
        " (column 5, row 3)"
    )


def test_a_flyer_landing_on_a_figure_is_refused_by_its_bearing() -> None:
    arena, mover, foe = _walker()
    friend = create_human(
        "C", 12, 12, "a", weapons=[BROADSWORD], ready_weapon=BROADSWORD
    )
    friend.position = Hex(5, 3)
    mover.flying = True
    state = GameState(arena, [mover, foe, friend])
    with pytest.raises(IllegalAction) as refused:
        state.move(mover, Option.MOVE, path=[Hex(5, 4), Hex(5, 3)])
    assert str(refused.value) == (
        "A cannot land 2 hexes north of their start (column 5, row 3): that hex is"
        " occupied"
    )


def test_a_disengage_into_a_taken_hex_is_refused_by_its_bearing() -> None:
    arena = Arena(cols=9, rows=15)
    runner = create_human(
        "Runner", 12, 12, "a", weapons=[SHORTSWORD], ready_weapon=SHORTSWORD
    )
    foe = create_human(
        "Foe", 12, 12, "b", weapons=[SHORTSWORD], ready_weapon=SHORTSWORD
    )
    friend = create_human(
        "Friend", 12, 12, "a", weapons=[SHORTSWORD], ready_weapon=SHORTSWORD
    )
    runner.position = Hex(5, 5)
    runner.facing = 0
    foe.position = LAYOUT.neighbor(Hex(5, 5), 0)
    foe.facing = LAYOUT.direction_to(foe.position, runner.position)
    friend.position = LAYOUT.neighbor(Hex(5, 5), 3)  # south, where it would step
    state = GameState(arena, [runner, foe, friend])
    runner.current_option = Option.DISENGAGE
    with pytest.raises(IllegalAction) as refused:
        state.disengage_move(runner, friend.position)
    assert str(refused.value) == (
        "Runner cannot disengage 1 hex south, to column 5, row 6: that hex is not free"
    )


def test_a_move_too_far_to_attack_is_counted_as_every_line_counts() -> None:
    # "moved 1 hex", not "moved 1 hex(es)" (tarmar-engine #97).
    for moved, words in ((1, "1 hex"), (3, "3 hexes")):
        state, a, b = _duel()
        a.current_option = Option.ATTACK
        a.moved_this_turn = moved
        with pytest.raises(IllegalAction) as refused:
            state.queue_attack(a, b)
        assert str(refused.value).startswith(f"A moved {words} this turn — too far")


def test_a_move_too_far_to_cast_is_counted_as_every_line_counts() -> None:
    state, a, _b = _duel()
    cast_budget = state.rules.movement_budget(
        a.movement_allowance, spec(Option.CAST).movement_cap
    )
    for moved in (cast_budget + 1, cast_budget + 2):
        a.moved_this_turn = moved
        expected = "1 hex" if moved == 1 else f"{moved} hexes"
        assert state.turn_cast_block_reason(a) == f"moved {expected} this turn"
