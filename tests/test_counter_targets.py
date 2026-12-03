"""A counter names only a figure that could cast this turn (tarmar-engine #79).

A counter meets a cast or a working's completion and lapses, its mana spent,
with neither. Before #79 the menu offered one against any enemy with a spell
skill recorded, so a figure that knew no spell to cast, or had nothing to pay
for one with, could be countered only for the counter to lapse. This probe
plays seeded boards of every kind of figure the gate tells apart, each figure
taking a seeded draw from its whole menu as a person might, and checks every
counter on every menu against what the figure it names holds: something to
cast, mana or debt room to begin it, and no other action already chosen. The
check reads the figure's fields, not the policy's helpers, so a change to the
gate cannot carry the check with it.
"""

from __future__ import annotations

import random
from collections import Counter

import pytest

from tarmar_engine import actions, engine, policy
from tarmar_engine.magic import MagicRules
from tarmar_engine.policy import Decision
from tarmar_engine.profile import TarmarProfile
from tarmar_engine.spells import SPELLS
from tarmar_engine.state import BattleState, CombatantState

from .replay_scenarios import _figure
from .test_counterspell import counterspell_magic_rules
from .test_engine import SeededStubRoller
from .test_offered_options_play import EVERY_MAGIC_RULE, TARMAR_ARMS, TARMAR_SPELLS
from .test_true_magic import KNOT_SKILL

#: Boards per rule set, and turns played on each.
SEEDS = 40
TURNS_PER_BOARD = 4
#: The menu draws use their own sequence, apart from the dice's.
MENU_SEED_OFFSET = 1000

#: The kinds of figure the counter gate tells apart.
FIGHTER = "fighter"
CASTER = "caster"
SKILL_ONLY = "spell skill, no spell"
RUNGS_ONLY = "generic counters only"
EMPTY_PURSE = "spells, no mana"
TRUE_ONLY = "True skill, no spell"
KINDS = (FIGHTER, CASTER, SKILL_ONLY, RUNGS_ONLY, EMPTY_PURSE, TRUE_ONLY)
#: A generic counter rung: learned, never cast.
RUNG = "counter_2"

#: The rule sets the boards are played under: Counterspell alone (no
#: borrowing, no True Magic), and every rule the engine takes.
COUNTER_MAGIC = {
    "counterspell alone": counterspell_magic_rules(),
    "every magic rule": EVERY_MAGIC_RULE,
}


def _probe_figure(
    rng: random.Random, index: int, kind: str, q: int, r: int
) -> CombatantState:
    """A figure of ``kind``, its name saying which, armed at random."""
    fields: dict = {
        "q": q,
        "r": r,
        "name": f"{kind} {index + 1}",
        "facing": rng.randrange(6),
        "weapon": rng.choice(TARMAR_ARMS),
    }
    mage = {"intelligence": 14, "wisdom": 13, "max_mana": 10, "mana": 10}
    if kind == CASTER:
        fields.update(mage, spells=rng.sample(TARMAR_SPELLS, 2))
    elif kind == SKILL_ONLY:
        fields.update(mage, spells=[], spell_skill_levels={"fire_missile": 2})
    elif kind == RUNGS_ONLY:
        fields.update(mage, spells=[RUNG])
    elif kind == EMPTY_PURSE:
        fields.update(mage, mana=0, spells=rng.sample(TARMAR_SPELLS, 2))
    elif kind == TRUE_ONLY:
        fields.update(mage, spells=[], skill_levels={KNOT_SKILL: rng.randint(1, 2)})
    return _figure(index + 1, **fields)


def _probe_board(seed: int) -> BattleState:
    """Three to five figures, free for all, one of them a caster, so every
    board has a mage that may counter."""
    rng = random.Random(seed)
    spots = [(q, r) for q in range(-3, 4) for r in range(-3, 4) if abs(q + r) <= 3]
    rng.shuffle(spots)
    kinds = [CASTER] + [rng.choice(KINDS) for _ in range(rng.randint(2, 4))]
    combatants = [
        _probe_figure(rng, index, kind, *spots[index])
        for index, kind in enumerate(kinds)
    ]
    return BattleState(arena_radius=5, combatants=combatants)


def _could_cast(figure: CombatantState, magic: MagicRules) -> bool:
    """Could a cast or a craft of the figure's meet a counter this turn,
    read from what it holds?"""
    if figure.chosen_letter:
        chosen = actions.base_option(figure.chosen_letter)
        if chosen not in actions.CAST_OPTIONS and chosen != actions.CRAFT_OPTION:
            return False
    if figure.crafting is not None:
        return True
    to_cast = any(not SPELLS[key].generic_counter for key in figure.spells) or (
        magic.true_magic is not None and figure.skill_levels.get(KNOT_SKILL, 0) > 0
    )
    debt_cap = None if magic.borrowing is None else magic.borrowing.max_debt
    may_borrow = magic.borrowing is not None and (
        debt_cap is None or figure.debt < debt_cap
    )
    return to_cast and (figure.mana > 0 or may_borrow)


def _kind(figure: CombatantState) -> str:
    """The kind a probe figure was made as, from its name."""
    return figure.name.rsplit(" ", 1)[0]


@pytest.mark.parametrize("magic_name", sorted(COUNTER_MAGIC))
def test_a_counter_names_only_a_figure_that_could_cast(magic_name: str) -> None:
    magic = COUNTER_MAGIC[magic_name]
    profile = TarmarProfile(magic=magic)
    problems: list[str] = []
    named = Counter[str]()
    passed_over = Counter[str]()
    for seed in range(SEEDS):
        state = _probe_board(seed)
        draws = random.Random(seed + MENU_SEED_OFFSET)

        def choose(current: BattleState, actor: CombatantState) -> Decision:
            decision = policy.choose_option(current, actor, magic, every_target=True)
            targets = {
                candidate.target_id
                for candidate in decision.candidates
                if candidate.letter == actions.COUNTER_OPTION
            }
            for enemy in current.enemies_of(actor):
                if enemy.combatant_id in targets:
                    named[_kind(enemy)] += 1
                    if not _could_cast(enemy, magic):
                        problems.append(
                            f"seed {seed} turn {current.turn}: {actor.name} "
                            f"offered a counter against {enemy.name} "
                            f"(chose {enemy.chosen_letter!r}, mana {enemy.mana}, "
                            f"debt {enemy.debt})"
                        )
                elif targets and not _could_cast(enemy, magic):
                    passed_over[_kind(enemy)] += 1
            decision.chosen = decision.candidates[
                draws.randrange(len(decision.candidates))
            ]
            return decision

        for _turn in range(TURNS_PER_BOARD):
            if len(state.active_combatants()) < 2:
                break
            engine.run_turn(
                state, SeededStubRoller(seed), lambda _event: None, choose, profile
            )
    assert problems == []
    # The probe met what it is about: counters offered against each kind
    # that could cast (one with an empty purse, where it may borrow), and
    # each kind that could not passed over by a figure offered a counter
    # against someone else.
    castable_here = {CASTER}
    if magic.true_magic is not None:
        castable_here.add(TRUE_ONLY)
    if magic.borrowing is not None:
        castable_here.add(EMPTY_PURSE)
    for kind in castable_here:
        assert named[kind] > 0, f"no counter ever named a {kind}"
    for kind in (SKILL_ONLY, RUNGS_ONLY, EMPTY_PURSE):
        assert passed_over[kind] > 0, f"no {kind} was ever passed over"


def test_a_true_only_figure_counts_only_with_true_magic() -> None:
    # Without True Magic rules a True skill casts nothing: the figure is no
    # caster to counter, and the probe's own check agrees.
    rng = random.Random(0)
    figure = _probe_figure(rng, 0, TRUE_ONLY, 0, 0)
    assert not _could_cast(figure, COUNTER_MAGIC["counterspell alone"])
    assert _could_cast(figure, COUNTER_MAGIC["every magic rule"])
