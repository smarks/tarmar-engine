"""The boards of ``boards.py`` as the AI plays them, on one engine and then
set beside another: what a change to the engine did to whole fights.

The engine played is whichever ``tarmar_engine`` is first on the path, so a
checkout of another commit is measured by running this folder's script from
that checkout's root, with this folder and ``probes/common_sense`` after it
on ``PYTHONPATH``.

usage:
    engines.py play OUT.json [PROCESSES]
    engines.py compare NAME=OUT.json NAME=OUT.json [...]

``compare`` prints every engine's tally for each board, from the side of the
figure named first, and the last engine named against each of the others,
seed by seed.
"""

from __future__ import annotations

import json
import math
import sys
from multiprocessing import Pool

from boards import BOARDS
from courses import AS_THE_AI_PLAYS, LOST, OUTCOME_SCORES, UNFINISHED, WON, play
from harness import SEEDS

#: The figure whose side the fights are counted from.
FIRST_FIGURE = 1
#: How many standard errors apart two engines must be, seed by seed, for
#: the difference to be marked.
MARKED_ERRORS = 2.0


def one_fight(job: tuple[int, int]) -> tuple[int, int, str, int]:
    """Play board ``job[0]`` on seed ``job[1]``: both, the first figure's
    outcome and the turns."""
    board_index, seed = job
    played = play(BOARDS[board_index].build(), FIRST_FIGURE, AS_THE_AI_PLAYS, seed)
    return board_index, seed, played.outcome, played.turns


def tally(fights: list[list]) -> str:
    """A board's fights in a line: won, lost, unfinished, mean and most
    turns."""
    counts = {
        outcome: sum(fight[1] == outcome for fight in fights)
        for outcome in (WON, LOST, UNFINISHED)
    }
    turns = [fight[2] for fight in fights]
    return (
        f"W{counts[WON]:3d} L{counts[LOST]:3d} U{counts[UNFINISHED]:3d}, "
        f"{sum(turns) / len(turns):6.1f} turns, {max(turns):4d} at most"
    )


def paired(fights: list[list], others: list[list]) -> tuple[float, float]:
    """The mean of what each seed's fight is worth in ``fights`` less what it
    is worth in ``others``, and the standard error of that mean."""
    worth = {fight[0]: OUTCOME_SCORES[fight[1]] for fight in fights}
    differences = [worth[other[0]] - OUTCOME_SCORES[other[1]] for other in others]
    mean = sum(differences) / len(differences)
    variance = sum((value - mean) ** 2 for value in differences) / (
        len(differences) - 1
    )
    return mean, math.sqrt(variance / len(differences))


def compare(named: list[tuple[str, dict[str, list[list]]]]) -> list[str]:
    """The lines ``compare`` prints for the engines ``named``, in order."""
    lines = [
        f"As the AI plays every board, {SEEDS} seeds each, counted for the "
        "figure named first.",
        f"A difference of more than {MARKED_ERRORS:g} standard errors, seed by "
        "seed, is marked **.",
        "",
    ]
    last_name, last = named[-1]
    width = max(len(name) for name, _fights in named)
    for board in BOARDS:
        lines.append(f"[{board.kind}] {board.name}")
        for name, fights in named:
            lines.append(f"    {name:{width}s}  {tally(fights[board.name])}")
        for name, fights in named[:-1]:
            mean, error = paired(last[board.name], fights[board.name])
            marked = " **" if abs(mean) > MARKED_ERRORS * error else ""
            lines.append(
                f"    {last_name} against {name}: {mean:+.3f} (se {error:.3f}){marked}"
            )
    return lines


if __name__ == "__main__":
    if sys.argv[1] == "play":
        processes = int(sys.argv[3]) if len(sys.argv) > 3 else 8
        jobs = [
            (board_index, seed)
            for board_index in range(len(BOARDS))
            for seed in range(SEEDS)
        ]
        with Pool(processes) as pool:
            fought = pool.map(one_fight, jobs, chunksize=10)
        by_board: dict[str, list[list]] = {board.name: [] for board in BOARDS}
        for board_index, seed, outcome, turns in fought:
            by_board[BOARDS[board_index].name].append([seed, outcome, turns])
        with open(sys.argv[2], "w") as out:
            json.dump(by_board, out)
    else:
        engines = []
        for argument in sys.argv[2:]:
            name, path = argument.split("=", 1)
            with open(path) as recorded:
                engines.append((name, json.load(recorded)))
        print("\n".join(compare(engines)))
