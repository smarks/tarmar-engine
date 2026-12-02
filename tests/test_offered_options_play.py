"""Every option a menu offers plays, and a weapon row changes the hand.

tarmar-engine #68/#69. The tarmar-studio #146 reviewer rehearsed every option
the classic menu offered on a copy of the board, and found CHANGE WEAPONS
raising ``cannot ready a missile weapon while engaged`` for an engaged archer
(#68) and READY WEAPON re-readying the weapon already in hand (#69). This is
that rehearsal made the engine's own, over seeded boards in both profiles:
every offered option is played on a copy of the board, the turn is finished
with the AI, and nothing may raise. A weapon row (READY, CHANGE, PICK UP) must
also change what the figure holds, played the moment it is chosen; whether a
pick-up still finds its weapon after other figures act first is the game's
business, not the menu's.
"""
# pyright: reportArgumentType=false, reportOptionalMemberAccess=false
# (classic figures are placed then used, as in the ported classic suites)

from __future__ import annotations

import random
from copy import deepcopy
from dataclasses import replace

from hexarena.dice import Dice
from hexarena.hex import Hex

from tarmar_engine import engine, policy
from tarmar_engine.classic import policy as classic_policy
from tarmar_engine.classic.arena import Arena
from tarmar_engine.classic.data import NO_ARMOR, STAFF, WEAPONS
from tarmar_engine.classic.experience import CombatType
from tarmar_engine.classic.figure import Figure, Posture, create_human, create_wizard
from tarmar_engine.classic.options import WEAPON_SWITCH_OPTIONS, Option
from tarmar_engine.classic.spells import SPELLS
from tarmar_engine.classic.state import GameState, _held_name
from tarmar_engine.policy import Decision
from tarmar_engine.state import BattleState, CombatantState, GroundWeapon

from .replay_scenarios import BROADSWORD, MACE, SMALL_BOW, SPEAR, _figure
from .test_battle_rules_pass import DAGGER, THROWN_ROCK
from .test_engine import SeededStubRoller

#: Boards per profile, and turns played on each. Enough to meet engaged
#: archers, fumbled weapons, prone figures and grapples many times over.
CLASSIC_SEEDS = 60
TARMAR_SEEDS = 12
TURNS_PER_BOARD = 3

#: The classic weapon rows: their whole effect is the weapon in hand.
CLASSIC_WEAPON_ROWS = frozenset(
    option.value for option in (*WEAPON_SWITCH_OPTIONS, Option.PICK_UP)
)

#: The Tarmar weapon rows (READY, CHANGE, PICK UP) and the verb that plays each.
TARMAR_WEAPON_VERBS = {
    "e": engine.TurnRunner.ready_weapon,
    "m": engine.TurnRunner.change_weapon,
    "q": engine.TurnRunner.pick_up_weapon,
}

TARMAR_ARMS = (BROADSWORD, SPEAR, SMALL_BOW, MACE, DAGGER, THROWN_ROCK)
TARMAR_SPELLS = ("fire_missile", "shield", "heal")


# ---- classic ----------------------------------------------------------------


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


def _finish_classic_turn(game: GameState) -> None:
    """The rest of the turn with every remaining figure on the AI."""
    while (figure := game.active_character()) is not None:
        classic_policy.enact(
            game, figure, classic_policy.choose_option(game, figure).chosen
        )
    classic_policy.declare_attacks(game)
    game.resolve_combat()
    game.end_turn()


def _rehearse_classic(game: GameState, figure: Figure, where: str) -> list[str]:
    """Play each of ``figure``'s offered options on a copy; what went wrong."""
    problems: list[str] = []
    for candidate in classic_policy.choose_option(game, figure).candidates:
        trial = deepcopy(game)
        actor = trial._figure_by_uid(figure.uid)
        before = _held_name(actor)
        try:
            classic_policy.enact(trial, actor, candidate)
            if candidate.letter in CLASSIC_WEAPON_ROWS and _held_name(actor) == before:
                problems.append(f"{where} {candidate.letter}: hand unchanged")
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


def _tarmar_figure(rng: random.Random, index: int, q: int, r: int) -> CombatantState:
    """A fighter, archer or caster, carrying spares of any kind."""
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


def _menu(state: BattleState, combatant: CombatantState) -> Decision:
    """The menu a person aims (the widest the studio shows)."""
    return policy.choose_option(state, combatant, every_target=True)


def _weapon_row_problem(
    state: BattleState, combatant: CombatantState, letter: str
) -> str | None:
    """Why weapon row ``letter``, played at once, leaves the hand as it was."""
    verb = TARMAR_WEAPON_VERBS.get(letter)
    if verb is None:
        return None
    trial = deepcopy(state)
    actor = trial.by_id(combatant.combatant_id)
    before = deepcopy(actor.weapon)
    verb(engine.TurnRunner(trial, SeededStubRoller(0), lambda _event: None), actor)
    return f"{letter}: hand unchanged" if actor.weapon == before else None


def _rehearse_tarmar(state: BattleState, actor_id: int, seed: int) -> list[str]:
    """Play each option ``actor_id`` is offered this turn, on a copy each time."""
    sizes: list[int] = []

    def count(current: BattleState, combatant: CombatantState) -> Decision:
        decision = _menu(current, combatant)
        if combatant.combatant_id == actor_id:
            sizes.append(len(decision.candidates))
        return decision

    engine.run_turn(deepcopy(state), SeededStubRoller(seed), lambda _event: None, count)
    problems: list[str] = []
    for index in range(sizes[0] if sizes else 0):
        where = f"seed {seed} turn {state.turn} figure {actor_id} option {index}"

        def choose(current: BattleState, combatant: CombatantState) -> Decision:
            if combatant.combatant_id != actor_id:
                return policy.choose_option(current, combatant)
            decision = _menu(current, combatant)
            picked = decision.candidates[index]
            problem = _weapon_row_problem(current, combatant, picked.letter)
            if problem is not None:
                problems.append(f"{where} {problem}")
            return Decision(chosen=picked, candidates=decision.candidates)

        try:
            engine.run_turn(
                deepcopy(state), SeededStubRoller(seed), lambda _event: None, choose
            )
        except Exception as error:  # every failure is collected and asserted
            problems.append(f"{where}: {error!r}")
    return problems


def test_every_tarmar_option_offered_plays() -> None:
    problems: list[str] = []
    for seed in range(TARMAR_SEEDS):
        state = _tarmar_board(seed)
        for _turn in range(TURNS_PER_BOARD):
            if len(state.active_combatants()) < 2:
                break
            for combatant in state.active_combatants():
                problems += _rehearse_tarmar(state, combatant.combatant_id, seed)
            engine.run_turn(
                state, SeededStubRoller(seed), lambda _event: None, policy.choose_option
            )
    assert problems == []
