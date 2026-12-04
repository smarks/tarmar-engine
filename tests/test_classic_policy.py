"""The classic decision layer: one menu shape, and tactics that survive the split.

tarmar-engine#3. The point of :mod:`tarmar_engine.classic.policy` is that a
classic turn can be *shown* before it is *taken* — so these pin both halves:
the menu never drifts from the engine's own legality, and driving a whole turn
through the menu lands the same board as melee's fused ``take_action`` did.
"""

# pyright: reportArgumentType=false, reportOptionalMemberAccess=false
# (figures are placed then used, as in the ported classic suites)
from __future__ import annotations

import pytest
from hexarena.dice import Dice
from hexarena.hex import Hex

from tarmar_engine.classic import ai, policy
from tarmar_engine.classic.arena import Arena
from tarmar_engine.classic.data import BROADSWORD, DAGGER, NO_ARMOR, SMALL_BOW, STAFF
from tarmar_engine.classic.figure import Posture, create_human
from tarmar_engine.classic.options import Option
from tarmar_engine.classic.profile import CLASSIC_MELEE
from tarmar_engine.classic.state import (
    BARE_HANDS_CHOICE,
    NOTHING_ELSE_TO_READY,
    GameState,
    IllegalAction,
)


def _fighter(name: str, side: str, weapon=BROADSWORD, **gear):
    return create_human(
        name,
        12,
        12,
        side,
        weapons=[weapon, DAGGER],
        ready_weapon=weapon,
        armor=NO_ARMOR,
        **gear,
    )


def _duel(*, gap: int = 3, seed: int = 1) -> tuple[GameState, object, object]:
    """Red and Blue ``gap`` hexes apart on a small field, facing each other."""
    arena = Arena(cols=13, rows=13)
    layout = arena.layout
    red, blue = _fighter("Red", "red"), _fighter("Blue", "blue")
    blue.position, blue.facing = Hex(6, 6), 0
    red.position = blue.position
    for _ in range(gap):
        red.position = layout.neighbor(red.position, 0)
    red.facing = 3
    return GameState(arena, [red, blue], dice=Dice(seed=seed)), red, blue


class TestMenu:
    """The menu is the engine's legality, not a second opinion about it; only a
    move that would stand still is left out (:class:`TestMoveRows`, #73)."""

    def test_menu_is_exactly_the_legal_options(self) -> None:
        game, red, _blue = _duel()
        letters = [candidate.letter for candidate in policy.menu(game, red)]
        assert letters == [option.value for option in game.legal_options(red)]

    def test_menu_names_come_from_the_shared_catalog(self) -> None:
        game, red, _blue = _duel()
        move = next(
            candidate
            for candidate in policy.menu(game, red)
            if candidate.letter == Option.MOVE.value
        )
        assert move.name and move.name != Option.MOVE.value

    def test_menu_carries_the_focus_fire_target(self) -> None:
        game, red, blue = _duel()
        assert all(
            candidate.target_id == blue.uid for candidate in policy.menu(game, red)
        )

    def test_an_unavailable_option_is_absent_with_its_reason_left_to_the_engine(
        self,
    ) -> None:
        game, red, _blue = _duel()
        red.posture = Posture.PRONE
        letters = [candidate.letter for candidate in policy.menu(game, red)]
        assert Option.STAND_UP.value in letters
        assert Option.CHARGE_ATTACK.value not in letters


class TestChooseOption:
    """The pick is the ported tactics; the rest of the menu comes back at zero."""

    def test_chosen_is_the_plan_the_heuristics_intend(self) -> None:
        game, red, _blue = _duel()
        intent = ai.plan(game, red)
        decision = policy.choose_option(game, red)
        assert decision.chosen.letter == intent.option.value
        assert decision.chosen.score == policy.CHOSEN_SCORE

    def test_alternatives_are_listed_at_zero_rather_than_invented_scores(self) -> None:
        game, red, _blue = _duel()
        decision = policy.choose_option(game, red)
        others = [
            candidate
            for candidate in decision.candidates
            if candidate.letter != decision.chosen.letter
        ]
        assert others
        assert all(candidate.score == 0.0 for candidate in others)
        assert all(candidate.rationale == policy.NOT_CHOSEN for candidate in others)

    def test_the_chosen_option_appears_once_in_the_menu(self) -> None:
        game, red, _blue = _duel()
        decision = policy.choose_option(game, red)
        matching = [
            candidate
            for candidate in decision.candidates
            if candidate.letter == decision.chosen.letter
        ]
        assert len(matching) == 1

    def test_choosing_is_pure_so_a_replayed_menu_matches(self) -> None:
        game, red, _blue = _duel()
        first = policy.choose_option(game, red)
        second = policy.choose_option(game, red)
        assert [candidate.to_payload() for candidate in first.candidates] == [
            candidate.to_payload() for candidate in second.candidates
        ]
        assert red.current_option is None  # nothing was committed

    def test_a_classic_uid_survives_the_shared_candidate_payload(self) -> None:
        game, red, blue = _duel()
        payload = policy.choose_option(game, red).chosen.to_payload()
        assert payload["target_id"] == blue.uid
        assert isinstance(payload["target_id"], str)


class TestEnact:
    """A chosen candidate becomes a moved figure — whoever chose it."""

    def test_enacting_the_ai_pick_matches_take_action(self) -> None:
        driven, driven_red, _ = _duel()
        ai.take_action(driven, driven_red)

        chosen, chosen_red, _ = _duel()
        policy.enact(
            chosen, chosen_red, policy.choose_option(chosen, chosen_red).chosen
        )

        assert chosen_red.current_option == driven_red.current_option
        assert chosen_red.position == driven_red.position
        assert chosen_red.facing == driven_red.facing

    def test_a_player_may_take_an_option_the_ai_did_not(self) -> None:
        game, red, _blue = _duel()
        decision = policy.choose_option(game, red)
        other = next(
            candidate
            for candidate in decision.candidates
            if candidate.letter not in (decision.chosen.letter, Option.PASS.value)
        )
        policy.enact(game, red, other)
        assert red.current_option.value == other.letter

    def test_a_movement_option_closes_toward_the_named_foe(self) -> None:
        game, red, blue = _duel(gap=4)
        before = game.arena.distance(red.position, blue.position)
        half = next(
            candidate
            for candidate in policy.menu(game, red)
            if candidate.letter == Option.HALF_MOVE.value
        )
        policy.enact(game, red, half)
        assert game.arena.distance(red.position, blue.position) < before

    def test_pass_defers_rather_than_committing_an_option(self) -> None:
        game, red, _blue = _duel()
        deferral = next(
            candidate
            for candidate in policy.menu(game, red)
            if candidate.letter == Option.PASS.value
        )
        game.begin_selection()
        active = game.active_character()
        policy.enact(game, active, deferral)
        assert active.uid in game.passed
        assert active.current_option is None

    def test_a_weapon_option_takes_up_the_best_spare(self) -> None:
        game, red, _blue = _duel()
        ready = next(
            candidate
            for candidate in policy.menu(game, red)
            if candidate.letter == Option.READY_WEAPON.value
        )
        policy.enact(game, red, ready)
        assert red.ready_weapon is DAGGER  # the only spare carried


class TestDeclareAttacks:
    """Attacks are declared after everyone has moved, and only once."""

    def test_a_figure_that_chose_a_strike_gets_its_attack_queued(self) -> None:
        game, red, blue = _duel(gap=1)
        game.begin_selection()
        while (figure := game.active_character()) is not None:
            policy.enact(game, figure, policy.choose_option(game, figure).chosen)
        assert not game._pending
        policy.declare_attacks(game)
        assert any(
            pending.attacker is red or pending.attacker is blue
            for pending in game._pending
        )

    def test_an_already_queued_attack_is_left_alone(self) -> None:
        game, red, blue = _duel(gap=1)
        game.begin_selection()
        active = game.active_character()
        foe = blue if active is red else red
        active.current_option = Option.SHIFT_ATTACK
        game.queue_attack(active, foe)
        queued = len(game._pending)
        policy.declare_attacks(game)  # would raise if it re-declared
        assert (
            len([pending for pending in game._pending if pending.attacker is active])
            == queued
        )


class TestRunnerDrivenByTheMenu:
    """The whole point: a turn driven off the menu is the turn melee played."""

    def _turn(self, *, menu_driven: bool) -> GameState:
        game, _red, _blue = _duel(gap=1, seed=7)

        def by_menu(state, figure):
            return policy.choose_option(state, figure).chosen

        def by_verbs(state, figure):
            ai.take_action(state, figure)
            ai.queue_attack_for(state, figure)
            return None

        CLASSIC_MELEE.run_turn(
            game, Dice(seed=7), lambda _line: None, by_menu if menu_driven else by_verbs
        )
        return game

    def test_menu_driven_turn_matches_the_direct_ai_turn(self) -> None:
        by_menu = self._turn(menu_driven=True)
        by_verbs = self._turn(menu_driven=False)
        assert [
            (figure.name, figure.position, figure.facing, figure.damage_taken)
            for figure in by_menu.figures
        ] == [
            (figure.name, figure.position, figure.facing, figure.damage_taken)
            for figure in by_verbs.figures
        ]

    def test_the_turn_logs_and_settles(self) -> None:
        lines: list[str] = []
        game, _red, _blue = _duel(gap=1, seed=7)
        CLASSIC_MELEE.run_turn(
            game,
            Dice(seed=7),
            lines.append,
            lambda state, figure: policy.choose_option(state, figure).chosen,
        )
        assert lines
        assert game.turn_number == 2


def _armed_duel(*, gap: int, weapons: list, ready) -> tuple[GameState, object]:
    """:func:`_duel` with Red re-armed: ``weapons`` carried, ``ready`` in hand."""
    game, red, _blue = _duel(gap=gap)
    red.weapons = list(weapons)
    red.ready_weapon = ready
    return game, red


def _offered(game: GameState, figure) -> dict[str, object]:
    """The menu's entries by letter (CAST aside, one entry per letter)."""
    return {candidate.letter: candidate for candidate in policy.menu(game, figure)}


def _reason(game: GameState, figure, option: Option) -> str | None:
    return dict(game.option_availability(figure))[option]


class TestWeaponSwitchRows:
    """An offered switch plays, and changes the hand (tarmar-engine #68/#69)."""

    def test_an_engaged_archer_re_slings_its_bow_rather_than_raising(self) -> None:
        # The #68 board: Red's Small bow is its only weapon, Blue's Broadsword
        # is beside it. Option m may not ready a missile weapon (p.13), so the
        # one change on offer is to re-sling the bow (#425), and it plays.
        game, red = _armed_duel(gap=1, weapons=[SMALL_BOW], ready=SMALL_BOW)
        assert game.engaged(red)
        assert game.switch_choices(red, Option.CHANGE_WEAPONS) == [BARE_HANDS_CHOICE]
        change = _offered(game, red)[Option.CHANGE_WEAPONS.value]
        policy.enact(game, red, change)
        assert red.ready_weapon is None
        assert SMALL_BOW in red.weapons  # slung, not dropped

    def test_an_engaged_archer_with_a_dagger_changes_to_the_dagger(self) -> None:
        game, red = _armed_duel(gap=1, weapons=[SMALL_BOW, DAGGER], ready=SMALL_BOW)
        policy.enact(game, red, _offered(game, red)[Option.CHANGE_WEAPONS.value])
        assert red.ready_weapon is DAGGER

    def test_an_empty_handed_engaged_archer_is_not_offered_the_bow(self) -> None:
        # Greyed with the real cause, not the generic one (review of #68).
        game, red = _armed_duel(gap=1, weapons=[SMALL_BOW], ready=None)
        assert game.switch_choices(red, Option.CHANGE_WEAPONS) == []
        assert Option.CHANGE_WEAPONS.value not in _offered(game, red)
        assert (
            _reason(game, red, Option.CHANGE_WEAPONS)
            == "cannot ready a missile weapon while engaged"
        )

    def test_a_one_weapon_figure_never_re_readies_the_weapon_in_hand(self) -> None:
        # The #69 row "Ready the Light crossbow" for the crossbow in hand: the
        # held weapon is never a switch choice, so the row's pick is the one
        # real change left, re-slinging it.
        game, red = _armed_duel(gap=4, weapons=[BROADSWORD], ready=BROADSWORD)
        assert game.switch_choices(red, Option.READY_WEAPON) == [BARE_HANDS_CHOICE]
        ready = _offered(game, red)[Option.READY_WEAPON.value]
        assert policy.plan_for(game, red, ready).ready == BARE_HANDS_CHOICE
        policy.enact(game, red, ready)
        assert red.ready_weapon is None

    def test_a_figure_with_nothing_to_take_up_is_not_offered_ready_weapon(
        self,
    ) -> None:
        game, red = _armed_duel(gap=4, weapons=[], ready=None)
        assert Option.READY_WEAPON.value not in _offered(game, red)
        assert _reason(game, red, Option.READY_WEAPON) == NOTHING_ELSE_TO_READY

    def test_a_twin_on_the_ground_is_not_a_pick_up(self) -> None:
        # Dropping a Broadsword to take up a Broadsword changes nothing (#69).
        game, red = _armed_duel(gap=4, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, BROADSWORD))
        assert game.dropped_in_reach(red) == []
        assert Option.PICK_UP.value not in _offered(game, red)
        game.dropped.append((red.position, DAGGER))
        assert game.dropped_in_reach(red) == [DAGGER]


#: The refusal CHANGE WEAPONS and PICK UP share for an engaged figure (p.13).
MISSILE_WHILE_ENGAGED = "cannot ready a missile weapon while engaged"


class TestPickUpRows:
    """PICK UP readies what it lifts, so it reads the rule CHANGE WEAPONS reads:
    an engaged figure may not take up a missile weapon (tarmar-engine #72)."""

    def test_an_engaged_fighter_is_not_offered_the_bow_at_its_feet(self) -> None:
        # The #72 board: an engaged Broadsword fighter, a Small bow underfoot.
        game, red = _armed_duel(gap=1, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, SMALL_BOW))
        assert game.engaged(red)
        assert game.dropped_in_reach(red) == []
        assert Option.PICK_UP.value not in _offered(game, red)
        assert _reason(game, red, Option.PICK_UP) == MISSILE_WHILE_ENGAGED

    def test_the_verb_refuses_the_bow_the_menu_leaves_out(self) -> None:
        game, red = _armed_duel(gap=1, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, SMALL_BOW))
        with pytest.raises(IllegalAction, match=MISSILE_WHILE_ENGAGED):
            game.pick_up_weapon(red, SMALL_BOW.name)
        assert red.ready_weapon is BROADSWORD
        assert (red.position, SMALL_BOW) in game.dropped

    def test_an_engaged_fighter_takes_the_blade_beside_the_bow(self) -> None:
        game, red = _armed_duel(gap=1, weapons=[], ready=None)
        game.dropped += [(red.position, SMALL_BOW), (red.position, DAGGER)]
        assert game.dropped_in_reach(red) == [DAGGER]
        policy.enact(game, red, _offered(game, red)[Option.PICK_UP.value])
        assert red.ready_weapon is DAGGER

    def test_a_free_fighter_may_still_pick_up_a_bow(self) -> None:
        game, red = _armed_duel(gap=4, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, SMALL_BOW))
        assert not game.engaged(red)
        assert game.dropped_in_reach(red) == [SMALL_BOW]
        policy.enact(game, red, _offered(game, red)[Option.PICK_UP.value])
        assert red.ready_weapon is SMALL_BOW

    def test_once_free_names_what_it_could_take_after_breaking_away(self) -> None:
        # The AI's disengage-then-rearm plan asks what lies there for later.
        game, red = _armed_duel(gap=1, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, SMALL_BOW))
        assert game.dropped_in_reach(red, engaged=False) == [SMALL_BOW]

    def test_only_a_twin_in_reach_greys_with_nothing_else_to_ready(self) -> None:
        game, red = _armed_duel(gap=4, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped.append((red.position, BROADSWORD))
        assert _reason(game, red, Option.PICK_UP) == NOTHING_ELSE_TO_READY

    @pytest.mark.parametrize(
        ("lying", "named", "refusal"),
        [
            (SMALL_BOW, SMALL_BOW.name, MISSILE_WHILE_ENGAGED),
            (STAFF, STAFF.name, "cannot take a wizard's staff"),
            (SMALL_BOW, "Longsword", "no Longsword within reach"),
        ],
    )
    def test_a_refused_pick_up_changes_nothing_on_the_board(
        self, lying, named: str, refusal: str
    ) -> None:
        # Refused before the board is touched, as a refused switch is (#77):
        # a Dagger beside the refused weapon keeps PICK UP on the menu, so
        # the refusal is the pick-up's own (review of #72).
        game, red = _armed_duel(gap=1, weapons=[BROADSWORD], ready=BROADSWORD)
        game.dropped += [(red.position, lying), (red.position, DAGGER)]
        assert Option.PICK_UP in game.legal_options(red)
        facing, option = red.facing, red.current_option
        with pytest.raises(IllegalAction, match=refusal):
            game.move(red, Option.PICK_UP, facing=(facing + 3) % 6, ready=named)
        assert (red.facing, red.current_option) == (facing, option)
        assert red.ready_weapon is BROADSWORD
        assert (red.position, lying) in game.dropped

    def test_nothing_lying_in_reach_greys_with_the_empty_ground(self) -> None:
        game, red = _armed_duel(gap=4, weapons=[BROADSWORD], ready=BROADSWORD)
        assert _reason(game, red, Option.PICK_UP) == "nothing on the ground in reach"


def test_an_engaged_thrower_takes_up_its_blade_not_its_bow() -> None:
    # The same rule on the third path that fills a hand: after a throw the
    # thrower takes up a carried weapon, never a missile one while engaged (#72).
    game, red = _armed_duel(
        gap=1, weapons=[SMALL_BOW, BROADSWORD, DAGGER], ready=DAGGER
    )
    assert game.engaged(red)
    game._discard_thrown(red)
    assert red.ready_weapon is BROADSWORD


def _letters(game: GameState, figure) -> list[str]:
    return [candidate.letter for candidate in policy.menu(game, figure)]


def _caged_duel() -> tuple[GameState, object, object]:
    """:func:`_duel` with Red ringed by six friends: no hex it could move to."""
    game, red, blue = _duel(gap=4)
    layout = game.arena.layout
    for direction in range(6):
        friend = _fighter(f"Red friend {direction}", "red")
        friend.position = layout.neighbor(red.position, direction)
        game.figures.append(friend)
    red.facing = 0  # its back to Blue
    return game, red, blue


class TestMoveRows:
    """A MOVE, HALF MOVE or CRAWL that cannot get nearer is not offered: it
    would play as standing still (tarmar-engine #73, Spencer's ruling)."""

    def test_a_downed_figure_beside_its_foe_is_not_offered_crawl(self) -> None:
        # The #73 board: prone and adjacent, no crawl gets nearer.
        game, red, blue = _duel(gap=1)
        red.posture = Posture.PRONE
        assert Option.CRAWL in game.legal_options(red)
        assert Option.CRAWL.value not in _letters(game, red)
        assert Option.STAND_UP.value in _letters(game, red)

    def test_the_engine_still_takes_a_crawl_away_with_its_own_path(self) -> None:
        # The menu offers less than the rules allow, never more: a caller that
        # names its own hexes may still crawl away (p.16).
        game, red, blue = _duel(gap=1)
        red.posture = Posture.PRONE
        away = game.arena.layout.neighbor(red.position, 0)
        game.move(red, Option.CRAWL, path=[away])
        assert red.position == away

    def test_a_downed_figure_that_can_crawl_nearer_is_offered_crawl(self) -> None:
        game, red, blue = _duel(gap=4)
        red.posture = Posture.PRONE
        crawl = _offered(game, red)[Option.CRAWL.value]
        layout = game.arena.layout
        before = layout.distance(red.position, blue.position)
        policy.enact(game, red, crawl)
        assert layout.distance(red.position, blue.position) < before

    def test_a_caged_figure_is_offered_no_move(self) -> None:
        game, red, _blue = _caged_duel()
        assert Option.MOVE in game.legal_options(red)
        assert Option.HALF_MOVE in game.legal_options(red)
        letters = _letters(game, red)
        assert Option.MOVE.value not in letters
        assert Option.HALF_MOVE.value not in letters
        assert Option.DO_NOTHING.value in letters

    def test_a_free_figure_with_room_is_offered_every_move(self) -> None:
        game, red, _blue = _duel(gap=4)
        letters = _letters(game, red)
        assert Option.MOVE.value in letters
        assert Option.HALF_MOVE.value in letters

    def test_with_no_foe_left_no_move_is_offered(self) -> None:
        game, red, blue = _duel(gap=4)
        game.figures.remove(blue)
        letters = _letters(game, red)
        assert Option.MOVE.value not in letters
        assert Option.HALF_MOVE.value not in letters

    def test_the_caged_ai_holds_from_the_menu(self) -> None:
        # The AI's own fallback was a MOVE that stood still; it is now the
        # hold the menu offers, on the menu once, and enacting it is the same
        # as the AI's own take_action.
        game, red, _blue = _caged_duel()
        decision = policy.choose_option(game, red)
        assert decision.chosen.letter == Option.DO_NOTHING.value
        assert [candidate.letter for candidate in decision.candidates].count(
            Option.DO_NOTHING.value
        ) == 1
        driven, driven_red, _ = _caged_duel()
        ai.take_action(driven, driven_red)
        policy.enact(game, red, decision.chosen)
        assert red.current_option == driven_red.current_option == Option.DO_NOTHING
        assert (red.position, red.facing) == (driven_red.position, driven_red.facing)

    @pytest.mark.parametrize(
        ("board", "ai_holds"), [(_caged_duel, True), (lambda: _duel(gap=4), False)]
    )
    def test_a_hold_a_person_picks_keeps_its_facing(self, board, ai_holds) -> None:
        # Whether or not the AI would hold here, a person's DO NOTHING never
        # turns the figure: it may not hinge on the AI's hidden plan (#73).
        game, red, _blue = board()
        red.facing = 0  # its back to Blue
        decision = policy.choose_option(game, red)
        assert (decision.chosen.letter == Option.DO_NOTHING.value) is ai_holds
        # The row as the person is shown it: the AI's own entry when it holds.
        hold = next(
            candidate
            for candidate in decision.candidates
            if candidate.letter == Option.DO_NOTHING.value
        )
        position = red.position
        policy.enact(game, red, hold)
        assert (red.position, red.facing) == (position, 0)


def _boxed_in_duel(
    *, open_direction: int | None = None
) -> tuple[GameState, object, object]:
    """Red face to face with Blue, every other hex beside Red held by a friend.

    With ``open_direction`` the friend in that direction is left out, so the
    one hex there is free.
    """
    game, red, blue = _duel(gap=1)
    layout = game.arena.layout
    for direction in range(6):
        hex_position = layout.neighbor(red.position, direction)
        if hex_position == blue.position or direction == open_direction:
            continue
        friend = _fighter(f"Red friend {direction}", "red")
        friend.position = hex_position
        game.figures.append(friend)
    return game, red, blue


class TestDisengageRow:
    """A DISENGAGE with no free hex beside the figure is not offered: it would
    give up the attack and stand still (tarmar-engine #85)."""

    def test_a_boxed_in_figure_is_not_offered_disengage(self) -> None:
        game, red, _blue = _boxed_in_duel()
        assert game.engaged(red)
        assert Option.DISENGAGE in game.legal_options(red)
        letters = _letters(game, red)
        assert Option.DISENGAGE.value not in letters
        assert Option.SHIFT_ATTACK.value in letters
        assert game.free_adjacent_hexes(red) == []

    def test_a_figure_with_one_free_hex_is_offered_it_and_steps_there(self) -> None:
        game, red, _blue = _boxed_in_duel(open_direction=0)
        free = game.arena.layout.neighbor(red.position, 0)
        disengage = _offered(game, red)[Option.DISENGAGE.value]
        policy.enact(game, red, disengage)
        policy.declare_attacks(game)
        assert red.position == free
        assert red.disengaged_this_turn

    def test_a_fallen_body_does_not_stop_the_step(self) -> None:
        # A fallen body is ground a figure may stand on (p.8), as the engine's
        # disengage_move holds, so the hex is free for the menu and the step
        # alike. The step used to refuse an unconscious figure's hex the menu
        # had counted free, and stood still (#85's class, melee #290).
        game, red, _blue = _boxed_in_duel(open_direction=0)
        body = _fighter("Fallen", "red")
        body.position = game.arena.layout.neighbor(red.position, 0)
        body.damage_taken = body.strength  # ST 0: unconscious, not dead
        game.figures.append(body)
        assert body.collapsed and not body.is_dead
        disengage = _offered(game, red)[Option.DISENGAGE.value]
        policy.enact(game, red, disengage)
        policy.declare_attacks(game)
        assert red.position == body.position

    def test_the_menu_is_read_as_the_figure_chooses(self) -> None:
        # The step is taken in the combat phase, but the row goes by the board
        # the figure chooses on: a hex that would come free later is no offer.
        game, red, _blue = _boxed_in_duel()
        assert Option.DISENGAGE.value not in _letters(game, red)
        game.figures.remove(
            next(figure for figure in game.figures if figure.name == "Red friend 0")
        )
        assert Option.DISENGAGE.value in _letters(game, red)

    def test_the_engine_still_takes_a_disengage_chosen_by_its_own_verbs(
        self,
    ) -> None:
        # As with #73's moves, the menu offers less than the rules allow: the
        # engine's legality is untouched.
        game, red, _blue = _boxed_in_duel()
        game.move(red, Option.DISENGAGE)
        assert red.current_option == Option.DISENGAGE
