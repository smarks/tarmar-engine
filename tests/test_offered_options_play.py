"""Every option a menu offers plays; a weapon row changes the hand, a move row
the hex.

tarmar-engine #68/#69. The tarmar-studio #146 reviewer rehearsed every option
the classic menu offered on a copy of the board, and found CHANGE WEAPONS
raising ``cannot ready a missile weapon while engaged`` for an engaged archer
(#68) and READY WEAPON re-readying the weapon already in hand (#69). This is
that rehearsal made the engine's own, over seeded boards in both profiles:
every offered option is played on a copy of the board, the turn is finished
with the AI, and nothing may raise. A weapon row (READY, CHANGE, PICK UP) must
also change what the figure holds, played the moment it is chosen; whether a
pick-up still finds its weapon after other figures act first is the game's
business, not the menu's. A classic MOVE, HALF MOVE or CRAWL must move the
figure, and the AI's own pick must be a row the menu offers (tarmar-engine #73).
A DISENGAGE must step the figure in either profile, unless the board has filled
every hex it could step to by the time it steps (tarmar-engine #85).
"""
# pyright: reportArgumentType=false, reportOptionalMemberAccess=false
# (classic figures are placed then used, as in the ported classic suites)

from __future__ import annotations

import random
from copy import deepcopy
from dataclasses import replace

import pytest
from hexarena.dice import Dice
from hexarena.hex import Hex

from tarmar_engine import engine, movement, policy
from tarmar_engine.classic import policy as classic_policy
from tarmar_engine.classic.arena import Arena
from tarmar_engine.classic.data import NO_ARMOR, STAFF, WEAPONS, WeaponKind
from tarmar_engine.classic.experience import CombatType
from tarmar_engine.classic.figure import Figure, Posture, create_human, create_wizard
from tarmar_engine.classic.options import (
    MOVEMENT_ONLY_OPTIONS,
    WEAPON_SWITCH_OPTIONS,
    Option,
)
from tarmar_engine.classic.spells import SPELLS
from tarmar_engine.classic.state import GameState
from tarmar_engine.magic import MagicRules
from tarmar_engine.policy import Candidate, Decision
from tarmar_engine.profile import TarmarProfile
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    GroundWeapon,
    WeaponLength,
)

from .replay_scenarios import BROADSWORD, MACE, SMALL_BOW, SPEAR, _figure
from .test_battle_rules_pass import DAGGER, THROWN_ROCK
from .test_counterspell import example_counterspell_rules
from .test_craft import craft_rules
from .test_engine import SeededStubRoller
from .test_magic import example_casting_failure_rules, example_magic_rules
from .test_runaway import example_runaway_rules
from .test_true_magic import KNOT_SKILL

#: Boards per profile, and turns played on each. Enough to meet engaged
#: archers, fumbled weapons, prone figures and grapples many times over.
CLASSIC_SEEDS = 60
TARMAR_SEEDS = 12
TURNS_PER_BOARD = 3

#: The classic weapon rows: their whole effect is the weapon in hand.
CLASSIC_WEAPON_ROWS = frozenset(
    option.value for option in (*WEAPON_SWITCH_OPTIONS, Option.PICK_UP)
)

#: The classic rows whose whole effect is the path: MOVE, HALF MOVE, CRAWL.
CLASSIC_MOVE_ROWS = frozenset(option.value for option in MOVEMENT_ONLY_OPTIONS)

#: The Tarmar weapon rows (READY, CHANGE, PICK UP) and the verb that plays each.
TARMAR_WEAPON_VERBS = {
    "e": engine.TurnRunner.ready_weapon,
    "m": engine.TurnRunner.change_weapon,
    "q": engine.TurnRunner.pick_up_weapon,
}

TARMAR_ARMS = (
    BROADSWORD,
    replace(SPEAR, length=WeaponLength.LONG),
    SMALL_BOW,
    MACE,
    DAGGER,
    THROWN_ROCK,
)
TARMAR_SPELLS = ("fire_missile", "shield", "heal")


# ---- classic ----------------------------------------------------------------


def _held_name(figure: Figure) -> str | None:
    """The name of the weapon in ``figure``'s hand; a twin shares it."""
    return figure.ready_weapon.name if figure.ready_weapon is not None else None


def _classic_figure(rng: random.Random, index: int) -> Figure:
    """A human or wizard with one to three wieldable weapons, any or none ready."""
    strength = rng.randint(8, 16)
    side = "red" if index % 2 == 0 else "blue"
    usable = [
        weapon
        for weapon in WEAPONS.values()
        if weapon.min_strength <= strength and weapon is not STAFF
    ]
    carried = rng.sample(usable, rng.randint(1, 3))
    ready = rng.choice([*carried, None])
    if rng.random() < 0.25:
        figure = create_wizard(
            f"Wizard {index}",
            strength=strength,
            dexterity=24 - strength,
            intelligence=rng.randint(8, 14),
            side=side,
            spells_known=rng.sample(sorted(SPELLS), 3),
            weapons=carried,
            ready_weapon=ready,
            armor=NO_ARMOR,
        )
    else:
        figure = create_human(
            f"Fighter {index}",
            strength,
            24 - strength,
            side,
            weapons=carried,
            ready_weapon=ready,
            armor=NO_ARMOR,
        )
    figure.facing = rng.randrange(6)
    if rng.random() < 0.15:
        figure.posture = Posture.PRONE
    return figure


def _classic_board(seed: int) -> GameState:
    """Two to four figures crowded onto a small field, weapons lying about."""
    rng = random.Random(seed)
    arena = Arena(cols=7, rows=7)
    spots = [Hex(col, row) for col in range(1, 8) for row in range(1, 8)]
    rng.shuffle(spots)
    figures = [_classic_figure(rng, index) for index in range(rng.randint(2, 4))]
    for figure, spot in zip(figures, spots, strict=False):
        figure.position = spot
    game = GameState(
        arena,
        figures,
        dice=Dice(seed=seed),
        combat_type=rng.choice(list(CombatType)),
    )
    for spot in spots[-rng.randint(0, 2) :]:
        game.dropped.append((spot, rng.choice(list(WEAPONS.values()))))
    return game


def _finish_classic_selection(game: GameState) -> None:
    """The rest of the selection with every remaining figure on the AI, and
    the attacks declared: a DISENGAGE steps here."""
    while (figure := game.active_character()) is not None:
        classic_policy.enact(
            game, figure, classic_policy.choose_option(game, figure).chosen
        )
    classic_policy.declare_attacks(game)


def _finish_classic_turn(game: GameState) -> None:
    """The rest of the turn with every remaining figure on the AI."""
    _finish_classic_selection(game)
    game.resolve_combat()
    game.end_turn()


def _room_to_step(game: GameState, figure: Figure) -> bool:
    """Whether a hex beside ``figure`` is on the field and held by no
    conscious figure: somewhere a disengage may step (p.19; a fallen body is
    ground to stand on, p.8). Stated from the rules, not read from the engine."""
    layout = game.arena.layout
    held = {
        cell
        for other in game.figures
        if other is not figure
        and other.position is not None
        and not (other.is_dead or other.collapsed)
        for cell in other.footprint(layout)
    }
    return any(
        game.arena.contains(cell) and cell not in held
        for cell in game.arena.neighbors(figure.position)
    )


def _classic_hand_problems(
    actor: Figure, letter: str, before: str | None, engaged: bool, where: str
) -> list[str]:
    """What is wrong with ``actor``'s hand just after weapon row ``letter``.

    The row must change the hand, and an engaged figure must not end it holding
    a missile weapon, whichever row put it there: CHANGE WEAPONS refuses to
    ready one (p.13, tarmar-engine #68), and PICK UP readies what it lifts, so
    it may not lift one either (tarmar-engine #72). Stated here from the rule,
    not read back from the engine's own refusal.
    """
    problems: list[str] = []
    if _held_name(actor) == before:
        problems.append(f"{where} {letter}: hand unchanged")
    held = actor.ready_weapon
    if engaged and held is not None and held.kind == WeaponKind.MISSILE:
        problems.append(f"{where} {letter}: readied {held.name} while engaged")
    return problems


def _rehearse_classic(game: GameState, figure: Figure, where: str) -> list[str]:
    """Play each of ``figure``'s offered options on a copy; what went wrong."""
    problems: list[str] = []
    decision = classic_policy.choose_option(game, figure)
    menu = classic_policy.menu(game, figure)
    if menu and not any(
        (entry.letter, entry.spell_key)
        == (decision.chosen.letter, decision.chosen.spell_key)
        for entry in menu
    ):
        # The AI's pick is one of the rows a person is offered (#73: it used to
        # pick a MOVE that stood still, a row the menu leaves out).
        problems.append(
            f"{where}: the AI picked {decision.chosen.letter}, off the menu"
        )
    for candidate in decision.candidates:
        trial = deepcopy(game)
        actor = trial._figure_by_uid(figure.uid)
        before = _held_name(actor)
        position = actor.position
        engaged = trial.engaged(actor)
        try:
            classic_policy.enact(trial, actor, candidate)
            if candidate.letter in CLASSIC_WEAPON_ROWS:
                problems += _classic_hand_problems(
                    actor, candidate.letter, before, engaged, where
                )
            if candidate.letter in CLASSIC_MOVE_ROWS and actor.position == position:
                # A move row moves: one that would stand still is not offered
                # (tarmar-engine #73).
                problems.append(f"{where} {candidate.letter}: stood still")
            if candidate.letter == Option.DISENGAGE.value:
                # A DISENGAGE steps in the combat phase. One offered with no
                # hex to step to stood still (tarmar-engine #85); one with a
                # hex left when it steps must take it. A board filled since
                # the choice is no fault of the menu's.
                if not _room_to_step(game, figure):
                    problems.append(f"{where} {candidate.letter}: nowhere to step")
                _finish_classic_selection(trial)
                if actor.position == position and _room_to_step(trial, actor):
                    problems.append(f"{where} {candidate.letter}: stood still")
                trial.resolve_combat()
                trial.end_turn()
                continue
            _finish_classic_turn(trial)
        except Exception as error:  # every failure is collected and asserted
            problems.append(f"{where} {candidate.letter}: {error!r}")
    return problems


def test_every_classic_option_offered_plays() -> None:
    problems: list[str] = []
    for seed in range(CLASSIC_SEEDS):
        game = _classic_board(seed)
        for turn in range(TURNS_PER_BOARD):
            if len({figure.side for figure in game.living() if figure.can_act()}) < 2:
                break
            game.begin_selection()
            while (figure := game.active_character()) is not None:
                where = f"seed {seed} turn {turn} {figure.name}"
                problems += _rehearse_classic(game, figure, where)
                classic_policy.enact(
                    game, figure, classic_policy.choose_option(game, figure).chosen
                )
            classic_policy.declare_attacks(game)
            game.resolve_combat()
            game.end_turn()
    assert problems == []


# ---- Tarmar -----------------------------------------------------------------

#: Every magic rule the engine takes, with the tests' invented numbers, so the
#: Tarmar boards also meet True casts and crafts, pushes, borrowing, counters,
#: Runaway anchors and casting failures (True Magic, tarmar-engine #77).
EVERY_MAGIC_RULE = replace(
    craft_rules(),
    casting_success_tiers=example_magic_rules().casting_success_tiers,
    counterspell=example_counterspell_rules(),
    runaway=example_runaway_rules(),
    casting_failure=example_casting_failure_rules(),
)

#: The Tarmar profiles the boards are played under: bare, and with every rule.
TARMAR_MAGIC = {"no magic rules": None, "every magic rule": EVERY_MAGIC_RULE}


def _tarmar_figure(rng: random.Random, index: int, q: int, r: int) -> CombatantState:
    """A fighter, archer or caster (some with a True skill), carrying spares."""
    fields: dict = {
        "q": q,
        "r": r,
        "facing": rng.randrange(6),
        "weapon": rng.choice(TARMAR_ARMS),
        "spare_weapons": [
            replace(spare) for spare in rng.sample(TARMAR_ARMS, rng.randint(0, 2))
        ],
        "prone": rng.random() < 0.1,
    }
    if rng.random() < 0.25:
        fields.update(
            intelligence=14,
            wisdom=13,
            max_mana=10,
            mana=10,
            spells=rng.sample(TARMAR_SPELLS, 2),
            skill_levels={KNOT_SKILL: rng.randint(0, 2)},
        )
    return _figure(index + 1, **fields)


def _tarmar_board(seed: int) -> BattleState:
    rng = random.Random(seed)
    spots = [(q, r) for q in range(-2, 3) for r in range(-2, 3) if abs(q + r) <= 2]
    rng.shuffle(spots)
    combatants = [
        _tarmar_figure(rng, index, *spots[index]) for index in range(rng.randint(2, 4))
    ]
    ground = [
        GroundWeapon(*spot, weapon=replace(rng.choice(TARMAR_ARMS)))
        for spot in spots[-rng.randint(0, 2) :]
    ]
    return BattleState(arena_radius=4, combatants=combatants, ground_weapons=ground)


class _TarmarRehearsal:
    """One profile's rehearsal: its magic rules on the menus and in the turns."""

    def __init__(self, magic: MagicRules | None) -> None:
        self.magic = magic
        self.profile = TarmarProfile(magic=magic)

    def menu(self, state: BattleState, combatant: CombatantState) -> Decision:
        """The menu a person aims (the widest the studio shows)."""
        return policy.choose_option(state, combatant, self.magic, every_target=True)

    def ai(self, state: BattleState, combatant: CombatantState) -> Decision:
        """The AI's choice under the same rules."""
        return policy.choose_option(state, combatant, self.magic)

    def run_turn(
        self, state: BattleState, seed: int, choose, events: list | None = None
    ) -> None:
        emit = (lambda _event: None) if events is None else events.append
        engine.run_turn(state, SeededStubRoller(seed), emit, choose, self.profile)

    def weapon_row_problem(
        self, state: BattleState, combatant: CombatantState, letter: str
    ) -> str | None:
        """Why weapon row ``letter``, played at once, leaves the hand as it was."""
        verb = TARMAR_WEAPON_VERBS.get(letter)
        if verb is None:
            return None
        trial = deepcopy(state)
        actor = trial.by_id(combatant.combatant_id)
        before = deepcopy(actor.weapon)
        runner = engine.TurnRunner(
            trial, SeededStubRoller(0), lambda _event: None, profile=self.profile
        )
        verb(runner, actor)
        return f"{letter}: hand unchanged" if actor.weapon == before else None

    def rehearse(self, state: BattleState, actor_id: int, seed: int) -> list[str]:
        """Play each option ``actor_id`` is offered this turn, on a copy each time."""
        sizes: list[int] = []

        def count(current: BattleState, combatant: CombatantState) -> Decision:
            decision = self.menu(current, combatant)
            if combatant.combatant_id == actor_id:
                sizes.append(len(decision.candidates))
            return decision

        self.run_turn(deepcopy(state), seed, count)
        problems: list[str] = []
        for index in range(sizes[0] if sizes else 0):
            where = f"seed {seed} turn {state.turn} figure {actor_id} option {index}"
            letters: list[str] = []

            def choose(current: BattleState, combatant: CombatantState) -> Decision:
                if combatant.combatant_id != actor_id:
                    return self.ai(current, combatant)
                decision = self.menu(current, combatant)
                picked = decision.candidates[index]
                letters.append(picked.letter)
                problem = self.weapon_row_problem(current, combatant, picked.letter)
                if problem is not None:
                    problems.append(f"{where} {problem}")
                return Decision(
                    chosen=_as_a_player_picks(current, combatant, picked),
                    candidates=decision.candidates,
                )

            events: list[dict] = []
            try:
                self.run_turn(deepcopy(state), seed, choose, events)
            except Exception as error:  # every failure is collected and asserted
                problems.append(f"{where} {letters}: {error!r}")
            name = state.by_id(actor_id).name
            if letters[:1] == ["n"] and _disengaged_nowhere(events, name):
                # A DISENGAGE offered with no hex to step to gave up its
                # attack and stood still (tarmar-engine #85).
                problems.append(f"{where} n: stood still")
        return problems


def _as_a_player_picks(
    state: BattleState, combatant: CombatantState, picked: Candidate
) -> Candidate:
    """``picked`` as a player plays it. A DISENGAGE whose own step has no hex
    (only hexes beside the enemy are clear) is offered for a player to pick
    one of them (tarmar-engine #85), so the first, in sorted order, is named.
    With no clear hex at all there is none to name: the row is played as it
    is, and :func:`_disengaged_nowhere` reports it standing still."""
    if picked.letter != "n" or movement.step_away(state, combatant, "n") is not None:
        return picked
    hexes_offered = sorted(movement.legal_destinations(state, combatant, "n"))
    if not hexes_offered:
        return picked
    return replace(picked, destination=hexes_offered[0])


def _disengaged_nowhere(events: list[dict], name: str) -> bool:
    """Whether the turn's log says ``name``'s DISENGAGE (n) found no hex to
    step to."""
    return any(
        event["event_type"] == "info"
        and event["actor"] == name
        and event["message"].endswith("has nowhere to disengage to")
        for event in events
    )


@pytest.mark.parametrize("magic_name", sorted(TARMAR_MAGIC))
def test_every_tarmar_option_offered_plays(magic_name: str) -> None:
    rehearsal = _TarmarRehearsal(TARMAR_MAGIC[magic_name])
    problems: list[str] = []
    for seed in range(TARMAR_SEEDS):
        state = _tarmar_board(seed)
        for _turn in range(TURNS_PER_BOARD):
            if len(state.active_combatants()) < 2:
                break
            for combatant in state.active_combatants():
                problems += rehearsal.rehearse(state, combatant.combatant_id, seed)
            rehearsal.run_turn(state, seed, rehearsal.ai)
    assert problems == []
