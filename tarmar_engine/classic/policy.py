"""The classic profile's decision layer — its menu, in the shared shape.

The two profiles disagreed about what a turn *decision* is, and that
disagreement is what kept a classic battle off tarmar-studio's UI even after
its state became storable (v0.6.0):

* the Tarmar profile's :func:`tarmar_engine.policy.choose_option` is **pure**
  and returns a :class:`~tarmar_engine.policy.Decision` — the scored candidate
  menu plus the pick. The studio draws the command bar from those candidates,
  logs every one with its rationale, and (since its remote-play work) *replays*
  the menu to validate a seated player's submitted choice;
* the classic profile's turn runner instead called a callable for its **side
  effect** — set the figure's option through the game's verbs, return nothing.
  No menu, no scores, nothing to show a player or replay a choice against.

This module supplies the missing half, in the *shared* ``Candidate``/
``Decision`` types so one payload shape serves both profiles and the app above
needs no per-profile branch. It splits what melee's ``take_action`` fused:

* :func:`menu` — what this figure may legally do, from the engine's own
  :meth:`~tarmar_engine.classic.state.GameState.option_availability` (already
  the single source of truth for legality);
* :func:`choose_option` — the menu scored and picked, via the ported
  heuristics in :mod:`.ai`;
* :func:`enact` — a chosen candidate carried out through the game's verbs,
  whoever chose it;
* :func:`declare_attacks` — the combat-phase declaration melee kept separate
  from selection, so an attack is still aimed *after* every figure has moved.

**Scores are thin here, and deliberately so.** melee's AI is a decision tree,
not a scorer: it has a reason for the branch it takes and no opinion at all
about the alternatives. Inventing numbers for the rest would be worse than
admitting that, so the chosen candidate carries the tactic that produced it
and the others are listed at zero with :data:`NOT_CHOSEN` — exactly what the
Tarmar policy already does for its fixed grapple defaults, so the decision log
still shows what else was on the table.

**A behavioural difference worth naming.** Enacting an option means the
*engine* derives the movement — where it goes and which way it ends up facing
— as the Tarmar engine already does. melee's own board instead lets a human
click the destination hex. Under the unification plan tarmar's UI is
canonical, so this is the intended direction, but a classic player will notice
it: choosing "charge attack" commits to the engine's closing path, not one
they picked.
"""

from __future__ import annotations

from ..policy import Candidate, Decision
from . import ai
from .figure import Figure
from .options import MOVEMENT_ONLY_OPTIONS, WEAPON_SWITCH_OPTIONS, Option, spec
from .state import GameState

#: Rationale for a legal option the classic heuristics did not take. They are
#: listed so the decision log shows the whole menu, not just the pick.
NOT_CHOSEN = "not chosen by the classic policy"

#: The score every chosen candidate carries. The classic AI ranks nothing —
#: it commits to one branch — so this is a marker, not a measurement.
CHOSEN_SCORE = 1.0

#: Why the heuristics took each option, in the AI's own terms. Missing keys
#: fall back to the option's catalog name, which is never wrong, only terse.
TACTICS: dict[str, str] = {
    Option.STAND_UP: "down: get up before anything else",
    Option.CRAWL: "down and boxed in: crawl clear",
    Option.CHARGE_ATTACK: "close into contact and strike this turn",
    Option.ATTACK: "already in reach: stand and strike",
    Option.SHIFT_ATTACK: "a hex short: step in and strike",
    Option.SHIFT_DEFEND: "parry rather than trade blows",
    Option.MISSILE_ATTACK: "shoot, closing a hex while they loose",
    Option.ONE_LAST_SHOT: "engaged with a loaded bow: loose it",
    Option.MOVE: "close the distance at a run",
    Option.HALF_MOVE: "advance without committing to a blow",
    Option.DODGE: "close while dodging",
    Option.READY_WEAPON: "take up the best weapon carried",
    Option.CHANGE_WEAPONS: "swap to a weapon they can actually fight with",
    Option.PICK_UP: "a weapon lies in reach: take it up",
    Option.DISENGAGE: "break contact to re-arm next turn",
    Option.CAST: "cast rather than march",
    Option.HTH_ATTACK: "grapple",
    Option.DO_NOTHING: "nothing useful on offer: hold",
}


def _label(option: Option) -> str:
    """The option's human name from the shared catalog."""
    return spec(option).name


def _moves_nowhere(
    game: GameState, figure: Figure, option: Option, target: Figure | None
) -> bool:
    """Whether ``option``, a move and nothing else, would leave ``figure`` standing.

    A candidate names no destination, so :func:`plan_for` walks the hex that
    closes on ``target`` (:func:`ai._closing_move`). With no foe, or none of
    ``option``'s reachable hexes nearer it (boxed in, or already as near as
    the move gets), the option would stand still: a MOVE, HALF MOVE or CRAWL
    that is no move (tarmar-engine #73).

    Args:
        game: The game.
        figure: The figure choosing.
        option: One of :data:`MOVEMENT_ONLY_OPTIONS`.
        target: The foe the menu's candidates are about, ``None`` when none.

    Returns:
        ``True`` when no hex the option reaches is nearer ``target``.
    """
    return target is None or ai._closing_move(game, figure, target, option) is None


def _steps_nowhere(game: GameState, figure: Figure, option: Option) -> bool:
    """Whether ``option`` is a DISENGAGE with no free hex beside ``figure``.

    Its step is taken in the combat phase, into one of the free hexes beside
    the figure (:meth:`GameState.free_adjacent_hexes`, the test the step reads
    too), so with none it would stand still, its attack given up for nothing
    (tarmar-engine #85). The board is read as the figure chooses: a hex that
    comes free before the combat phase does not put the row back.

    Args:
        game: The game.
        figure: The figure choosing.
        option: Any option on the figure's menu.

    Returns:
        ``True`` for a DISENGAGE with nowhere to step.
    """
    return option == Option.DISENGAGE and not game.free_adjacent_hexes(figure)


def menu(game: GameState, figure: Figure) -> list[Candidate]:
    """Every option ``figure`` may legally take now and that does something, unscored.

    Read off :meth:`GameState.option_availability` — the options it leaves
    untagged — so the menu offers nothing the engine refuses. Two kinds of
    legal option are left out, each one :func:`plan_for` would play as
    standing still: a MOVE, HALF MOVE or CRAWL that cannot get nearer the foe
    (:func:`_moves_nowhere`, Spencer's ruling on tarmar-engine #73), and a
    DISENGAGE with no free hex beside the figure (:func:`_steps_nowhere`,
    tarmar-engine #85). The engine's legality is untouched; ``move()`` still
    takes such an option with a path of the caller's own. The order is the
    catalog's, which is stable, so a replayed menu matches the one a player
    was shown.
    """
    target = ai._pick_target(game, figure)
    target_uid = target.uid if target is not None else ""
    candidates: list[Candidate] = []
    for option, reason in game.option_availability(figure):
        if reason is not None:
            continue
        if option in MOVEMENT_ONLY_OPTIONS and _moves_nowhere(
            game, figure, option, target
        ):
            continue
        if _steps_nowhere(game, figure, option):
            continue
        if option == Option.CAST:
            candidates.extend(cast_candidates(game, figure))
            continue
        candidates.append(
            Candidate(
                letter=option.value,
                name=_label(option),
                score=0.0,
                rationale=NOT_CHOSEN,
                target_id=target_uid or None,
            )
        )
    return candidates


def cast_candidates(game: GameState, figure: Figure) -> list[Candidate]:
    """One candidate per spell ``figure`` could actually cast, and at whom.

    The classic analogue of :func:`tarmar_engine.policy._cast_candidates`. A
    bare CAST entry would name an option a chooser cannot act on: which spell
    to cast was melee's AI re-deriving its own preference in the combat phase,
    invisible to anyone else and unoverridable by them. Each entry here names
    its spell in ``spell_key`` and its subject in ``target_id``, which together
    are everything :meth:`GameState.queue_spell` needs.

    Empty when nothing is castable — so the CAST option disappears from the
    menu rather than sitting there as an offer the queue would reject.
    """
    return [
        Candidate(
            letter=Option.CAST.value,
            name=f"{_label(Option.CAST)} {spell.name}",
            score=0.0,
            rationale=NOT_CHOSEN,
            target_id=target.uid,
            spell_key=spell.id,
        )
        for spell, target, _st in ai.castable_spells(game, figure)
    ]


def choose_option(game: GameState, figure: Figure) -> Decision:
    """Score ``figure``'s legal options and choose one — the classic pick.

    Mirrors :func:`tarmar_engine.policy.choose_option`'s contract: pure,
    dice-free, and returning every candidate so the caller can log the whole
    deliberation. The chosen one is whatever :func:`tarmar_engine.classic.ai.plan`
    intends; the rest come back at zero with :data:`NOT_CHOSEN`.

    A figure with no turn to take (it cannot act, or the plan is ``None``)
    still gets a decision: the held no-op, so a selection pass always advances.
    """
    candidates = menu(game, figure)
    intent = ai.plan(game, figure)
    option = Option.DO_NOTHING if intent is None else intent.option
    target_uid = intent.target_uid if intent is not None else ""
    rationale = TACTICS.get(option, _label(option))
    # A CAST is the one option whose menu entries differ by more than a letter,
    # so the pick has to name the spell the heuristics settled on — otherwise
    # it would replace an arbitrary one of the caster's spell entries.
    spell_key, cast_target = "", ""
    if option == Option.CAST:
        cast = ai._cast_plan(game, figure)
        if cast is not None:
            spell, cast_subject, _st = cast
            spell_key, cast_target = spell.id, cast_subject.uid
    chosen = Candidate(
        letter=option.value,
        name=(
            f"{_label(option)} {spell_key and _spell_name(spell_key)}".strip()
            if spell_key
            else _label(option)
        ),
        score=CHOSEN_SCORE,
        rationale=rationale,
        target_id=cast_target or target_uid or None,
        spell_key=spell_key,
    )
    # The plan's option is legal by construction, so it is already in the menu:
    # replace that entry rather than appending a duplicate.
    candidates = [
        chosen if _same_entry(candidate, chosen) else candidate
        for candidate in candidates
    ]
    if all(not _same_entry(candidate, chosen) for candidate in candidates):
        # DO NOTHING for a figure that cannot act at all: the menu is empty
        # because the engine offers it nothing, but the turn still has to move on.
        candidates.append(chosen)
    return Decision(chosen=chosen, candidates=candidates)


def _spell_name(spell_key: str) -> str:
    """The spell's printed name, or its id if the catalog has never heard of it."""
    from .spells import SPELLS

    spell = SPELLS.get(spell_key)
    return spell.name if spell is not None else spell_key


def _same_entry(candidate: Candidate, chosen: Candidate) -> bool:
    """Whether two candidates name the same menu entry.

    The letter alone identifies every option but CAST, which has an entry per
    spell; comparing the spell as well keeps the AI's pick from overwriting a
    different spell's entry and dropping its own from the menu.
    """
    return candidate.letter == chosen.letter and candidate.spell_key == chosen.spell_key


def plan_for(game: GameState, figure: Figure, candidate: Candidate) -> ai.Plan:
    """The concrete move ``candidate`` means for ``figure``.

    The AI's own pick re-derives exactly (:func:`ai.plan` is deterministic), so
    the common path is the tactics verbatim. A *different* option — a human's
    pick off the same menu — is derived here instead: the engine closes toward
    the named foe under that option where the option moves, faces it where it
    does not, and takes up the best weapon on offer where the option is about
    weapons.

    That last derivation is a deliberate simplification: a ``Candidate`` names
    an option and a foe, never which sword to draw or which hex to end on. The
    studio's command bar offers options, so the engine settles the rest — see
    the module docstring's note on the difference from melee's board.
    """
    intent = ai.plan(game, figure)
    if intent is not None and intent.option.value == candidate.letter:
        return intent

    option = Option(candidate.letter)
    target = ai._figure_by_uid(game, candidate.target_id) or ai._pick_target(
        game, figure
    )
    if target is None:
        return ai.Plan(option)

    facing = ai._turn_in_place_facing(game, figure, target)
    option_spec = spec(option)
    if option in WEAPON_SWITCH_OPTIONS:
        return ai.Plan(
            option,
            facing=facing,
            target_uid=target.uid,
            ready=_switch_pick(game, figure, option),
        )
    if option == Option.PICK_UP:
        dropped = game.dropped_in_reach(figure)
        best = max(dropped, key=ai._weapon_power, default=None)
        return ai.Plan(
            option, target_uid=target.uid, ready=best.name if best is not None else ""
        )
    if option_spec.movement_cap != "none":
        closing = ai._closing_move(game, figure, target, option)
        if closing is not None:
            destination, path = closing
            travel_facing = ai._travel_facing(
                game.arena.layout, figure, destination, target
            )
            return ai.Plan(
                option,
                path=list(path or []),
                target_uid=target.uid,
                facing=travel_facing,
            )
    return ai.Plan(option, facing=facing, target_uid=target.uid)


def _switch_pick(game: GameState, figure: Figure, option: Option) -> str:
    """What a READY WEAPON or CHANGE WEAPONS off the menu takes up.

    The strongest carried weapon among :meth:`GameState.switch_choices` (by
    :func:`ai._weapon_power`), else re-slinging to bare hands when that is the
    one change left. Drawn only from the choices the switch rules accept and
    never the weapon already in hand, so the row the menu offers plays and
    changes the hand (tarmar-engine #68/#69): an engaged archer carrying
    nothing else re-slings its bow rather than readying it, which option m
    forbids (p.13).

    Args:
        game: The game the figure stands in.
        figure: The figure taking the option.
        option: READY WEAPON or CHANGE WEAPONS.

    Returns:
        The choice name for :meth:`GameState.move`'s ``ready``, or ``""``
        when the option has nothing to take up (the menu does not offer it).
    """
    choices = game.switch_choices(figure, option)
    carried = [weapon for weapon in figure.weapons if weapon.name in choices]
    if carried:
        return max(carried, key=ai._weapon_power).name
    return choices[0] if choices else ""


def enact(game: GameState, figure: Figure, candidate: Candidate) -> None:
    """Carry out ``candidate`` for ``figure`` through the game's own verbs.

    The one path from a chosen menu entry to a moved figure, whether the AI
    chose it or a player did. ``PASS`` defers instead of committing an option,
    so it goes through :meth:`GameState.pass_action` rather than ``move``.
    """
    if candidate.letter == Option.PASS.value:
        game.pass_action(figure)
        return
    if candidate.letter == Option.CAST.value and candidate.spell_key:
        # Record which spell was chosen, for the combat phase to honour. The
        # spell is queued there, not here, because melee declares attacks only
        # once every figure has moved (see :func:`declare_attacks`).
        figure.declared_spell_id = candidate.spell_key
        figure.declared_spell_target = str(candidate.target_id or "")
    ai.apply(game, figure, plan_for(game, figure, candidate))


def declare_attacks(game: GameState) -> None:
    """Queue the combat-phase attack of every figure that chose one.

    Kept apart from selection on purpose: melee declares attacks only once
    every figure has moved, so a blow is aimed at where its target actually
    stands. Figures that already have an attack pending (a driver that used the
    game's verbs directly) are left alone.
    """
    for figure in list(game.figures):
        if figure.can_act():
            ai.queue_attack_for(game, figure)
