"""Hold or leave: every board of ``boards.py`` played three ways for each of
its two figures, and the break-away forecast set beside what the fights
measured (tarmar-engine #89).

For a board and a subject, 200 seeded fights on each course
(``courses.py``): as the AI plays the subject's turns in hand-to-hand, held
to striking, and held to breaking away. The report gives, for each:

* the calibration: what the forecast the AI's break away is scored by says
  of striking in close, of getting free and of the fight once free, beside
  what the held fights measured of the same things. Only a board begun in
  hand-to-hand has a forecast at its first turn;
* the verdict: whether the AI's own play loses to either held course. A
  course loses to another when its fights, paired with the other's seed by
  seed (a win 1, an unfinished fight a half, a loss 0), are worse by more
  than two standard errors of the difference, and each loss is played
  again on 200 fresh seeds to see whether it repeats. Where it does not
  lose, the report also says whether the fights it wins take longer than a
  held course's by more than two standard errors.

usage (from the root of the checkout to measure, with ``PYTHONPATH`` the
root, ``probes/common_sense`` and this folder):
    harness.py OUT.json [PROCESSES] > REPORT.txt
"""

from __future__ import annotations

import json
import math
import sys
from multiprocessing import Pool

from boards import BOARDS
from courses import (
    AS_THE_AI_PLAYS,
    BREAK_AWAY,
    COURSE_NAMES,
    COURSES,
    LOST,
    OUTCOME_SCORES,
    STRIKE,
    UNFINISHED,
    WON,
    Span,
    play,
)
from fights import FIGURE_ID, PARTNER_ID, TURN_LIMIT

from tarmar_engine import policy
from tests.test_hth_table_and_destinations import break_away_forecast

SEEDS = 200
#: A course loses to another when it is worse by more than this many
#: standard errors of the paired difference.
LOSING_STANDARD_ERRORS = 2.0
SUBJECTS = (FIGURE_ID, PARTNER_ID)


def span_row(span: Span) -> list[int]:
    return [span.turns, span.dealt, span.taken]


def run(job: tuple[int, int, str, int]) -> dict:
    """:data:`SEEDS` seeds of one board, subject and course, from the
    job's first seed on, summed."""
    board_index, subject_id, course, first_seed = job
    board = BOARDS[board_index]
    outcomes: list[str] = []
    turns: list[int] = []
    escapes: list[int] = []
    spans = {"in_close": Span(), "out_of_close": Span(), "after_first_escape": Span()}
    held_again = 0
    choices: dict[str, int] = {}
    for seed in range(first_seed, first_seed + SEEDS):
        played = play(board.build(), subject_id, course, seed)
        outcomes.append(played.outcome)
        turns.append(played.turns)
        if played.turns_to_escape is not None:
            escapes.append(played.turns_to_escape)
        for name, span in spans.items():
            span.add(getattr(played, name))
        held_again += played.times_held_again
        for letter, count in played.choices_in_close.items():
            choices[letter] = choices.get(letter, 0) + count
    return {
        "board": board_index,
        "subject": subject_id,
        "course": course,
        "outcomes": "".join(outcomes),
        "turns": turns,
        "escapes": escapes,
        "spans": {name: span_row(span) for name, span in spans.items()},
        "held_again": held_again,
        "choices_in_close": choices,
    }


def forecast_of(board_index: int, subject_id: int) -> dict | None:
    """What the AI's forecast says at the first turn of a board begun in
    hand-to-hand: the scores of its strike and its break away, and the
    figures the break away's score is made of."""
    board = BOARDS[board_index]
    if not board.in_close:
        return None
    state = board.build()
    subject = state.by_id(subject_id)
    decision = policy.choose_option(state, subject)
    scores = {candidate.letter: candidate.score for candidate in decision.candidates}
    forecast = break_away_forecast(state, subject_id)
    return {
        "chosen": decision.chosen.letter,
        "strike_score": scores.get(STRIKE),
        "break_away_score": scores.get(BREAK_AWAY),
        "strike_in_close": forecast.strike_in_close,
        # What the forecast has the subject take while it is held: nothing
        # from a partner it takes to be rolling to break away itself.
        "taken_in_close": forecast.blows_taken_rolling,
        "partner_rolls": forecast.partner_rolls,
        "turns_to_fell_partner_in_close": forecast.turns_to_fell_partner_in_close,
        "turns_until_felled_in_close": forecast.turns_until_felled_in_close,
        "turns_to_get_free": forecast.turns_to_get_free,
        "first_play": [forecast.first_play.option, forecast.first_play.damage],
        "later_play": [forecast.later_play.option, forecast.later_play.rate],
        "partner_first_play": forecast.partner_first_plays[0].option,
        "partner_later_play": forecast.partner_later_plays[0].option,
        "resumes": forecast.resumes,
        "steady_dealt": forecast.steady_dealt,
        "steady_taken": forecast.steady_taken,
        "turns_to_fell_partner": forecast.turns_to_fell_partner,
        "turns_until_felled": forecast.turns_until_felled,
        "stalls_in_close": forecast.stalls_in_close,
        "better_weapon_to_free": forecast.better_weapon_to_free,
    }


def number(value: float) -> str:
    """A forecast figure as text, "never" for one that does not come."""
    return "never" if math.isinf(value) else f"{value:.2f}"


def rate(amount: int, turns: int) -> str:
    """Damage a turn over some turns, a dash with no turns to divide by."""
    return f"{amount / turns:.3f}" if turns else "-"


def tally(result: dict) -> str:
    """One course's fights: won, lost, unfinished, and the mean turns."""
    outcomes = result["outcomes"]
    mean_turns = sum(result["turns"]) / len(result["turns"])
    return (
        f"W{outcomes.count(WON)} L{outcomes.count(LOST)} "
        f"U{outcomes.count(UNFINISHED)}, {mean_turns:.1f} turns"
    )


def paired(result: dict, other: dict) -> tuple[float, float]:
    """The mean of ``result``'s fights less ``other``'s, seed by seed, and
    the standard error of that mean."""
    differences = [
        OUTCOME_SCORES[mine] - OUTCOME_SCORES[theirs]
        for mine, theirs in zip(result["outcomes"], other["outcomes"], strict=True)
    ]
    count = len(differences)
    mean = sum(differences) / count
    variance = sum((value - mean) ** 2 for value in differences) / (count - 1)
    return mean, math.sqrt(variance / count)


def loses(result: dict, other: dict) -> bool:
    """Is ``result`` worse than ``other`` by more than
    :data:`LOSING_STANDARD_ERRORS` standard errors, paired by seed?"""
    mean, error = paired(result, other)
    return mean < -LOSING_STANDARD_ERRORS * error


def turns_when_won(result: dict) -> list[int]:
    """The turns of each fight the subject won."""
    return [
        turns
        for turns, outcome in zip(result["turns"], result["outcomes"], strict=True)
        if outcome == WON
    ]


def slower(result: dict, other: dict) -> tuple[float, float, bool]:
    """How many more turns ``result``'s won fights take than ``other``'s, the
    standard error of that difference, and whether it is more than
    :data:`LOSING_STANDARD_ERRORS` of them."""
    mine, theirs = turns_when_won(result), turns_when_won(other)
    if len(mine) < 2 or len(theirs) < 2:
        return 0.0, 0.0, False
    means = [sum(turns) / len(turns) for turns in (mine, theirs)]
    variances = [
        sum((value - mean) ** 2 for value in turns) / (len(turns) - 1) / len(turns)
        for turns, mean in zip((mine, theirs), means, strict=True)
    ]
    difference = means[0] - means[1]
    error = math.sqrt(sum(variances))
    return difference, error, difference > LOSING_STANDARD_ERRORS * error


def calibration(forecast: dict, results: dict[str, dict]) -> list[str]:
    """The forecast's figures beside the held fights' own."""
    struck = results[STRIKE]["spans"]
    left = results[BREAK_AWAY]["spans"]
    escapes = results[BREAK_AWAY]["escapes"]
    in_close_turns, in_close_dealt, in_close_taken = struck["in_close"]
    all_struck = in_close_turns + struck["out_of_close"][0]
    after_turns, after_dealt, after_taken = left["after_first_escape"]
    mean_escape = sum(escapes) / len(escapes) if escapes else math.inf
    fights = len(results[BREAK_AWAY]["outcomes"])
    rolling = (
        ", the partner rolling to break away too" if forecast["partner_rolls"] else ""
    )
    return [
        f"    scores at the first turn: strike {forecast['strike_score']:.3f}, "
        f"break away {forecast['break_away_score']:.3f}; the AI takes "
        f"{forecast['chosen']}",
        f"    in close      forecast: deals {forecast['strike_in_close']:.3f}, "
        f"takes {forecast['taken_in_close']:.3f} a turn{rolling}; partner falls in "
        f"{number(forecast['turns_to_fell_partner_in_close'])}, subject in "
        f"{number(forecast['turns_until_felled_in_close'])}",
        f"                  measured, held to striking: deals "
        f"{rate(in_close_dealt, in_close_turns)}, takes "
        f"{rate(in_close_taken, in_close_turns)} a turn in close "
        f"({in_close_turns / all_struck:.0%} of its turns); "
        f"{tally(results[STRIKE])}",
        f"    getting free  forecast: {number(forecast['turns_to_get_free'])} "
        f"turns; measured, held to breaking away: {number(mean_escape)} "
        f"({len(escapes)} of {fights} fights got free)",
        f"    once free     forecast: plays {forecast['first_play'][0]} "
        f"({forecast['first_play'][1]:.3f}), then {forecast['later_play'][0]} "
        f"({forecast['later_play'][1]:.3f} a turn); partner plays "
        f"{forecast['partner_first_play']}, then "
        f"{forecast['partner_later_play']}; hand-to-hand "
        f"{'resumes' if forecast['resumes'] else 'does not resume'}",
        f"                  forecast: deals {forecast['steady_dealt']:.3f}, takes "
        f"{forecast['steady_taken']:.3f} a turn once settled; partner falls in "
        f"{number(forecast['turns_to_fell_partner'])}, subject in "
        f"{number(forecast['turns_until_felled'])}",
        f"                  measured, held to breaking away: deals "
        f"{rate(after_dealt, after_turns)}, takes {rate(after_taken, after_turns)} "
        f"a turn after it is first free; taken back into close "
        f"{results[BREAK_AWAY]['held_again'] / fights:.1f} times a fight; "
        f"{tally(results[BREAK_AWAY])}",
    ]


def report(board_index: int, subject_id: int, results: dict[str, dict]) -> list[str]:
    """One board and subject: the calibration, each course, the verdict.
    The last line is the verdict alone."""
    board = BOARDS[board_index]
    subject = board.build().by_id(subject_id).name
    lines = [f"[{board.kind}] {board.name} | subject: {subject}"]
    forecast = forecast_of(board_index, subject_id)
    if forecast is not None:
        lines += calibration(forecast, results)
    played = results[AS_THE_AI_PLAYS]
    choices = played["choices_in_close"]
    total = sum(choices.values())
    shares = ", ".join(
        f"{letter} {count / total:.0%}"
        for letter, count in sorted(choices.items(), key=lambda item: -item[1])
    )
    for course in COURSES:
        lines.append(f"    {COURSE_NAMES[course]:22s} {tally(results[course])}")
    lines.append(f"    the AI's turns in close: {shares or 'none'}")
    verdicts = []
    for course in (STRIKE, BREAK_AWAY):
        mean, error = paired(played, results[course])
        lost = loses(played, results[course])
        verdicts.append(
            f"against {COURSE_NAMES[course]} {mean:+.3f} (se {error:.3f})"
            f"{' LOSES' if lost else ''}"
        )
    mean, error = paired(results[BREAK_AWAY], results[STRIKE])
    lines.append(
        f"    held to breaking away against held to striking: {mean:+.3f} "
        f"(se {error:.3f})"
    )
    speeds = []
    for course in (STRIKE, BREAK_AWAY):
        difference, error, is_slower = slower(played, results[course])
        speeds.append(
            f"against {COURSE_NAMES[course]} {difference:+.1f} turns "
            f"(se {error:.1f}){' SLOWER' if is_slower else ''}"
        )
    lines.append(f"    the fights it wins take, {'; '.join(speeds)}")
    lines.append(f"    verdict: the AI's play, {'; '.join(verdicts)}")
    return lines


if __name__ == "__main__":
    processes = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    jobs = [
        (board_index, subject_id, course, 0)
        for board_index in range(len(BOARDS))
        for subject_id in SUBJECTS
        for course in COURSES
    ]
    with Pool(processes) as pool:
        results = pool.map(run, jobs, chunksize=1)
    with open(sys.argv[1], "w") as out:
        json.dump({"seeds": SEEDS, "turn_limit": TURN_LIMIT, "results": results}, out)
    by_subject: dict[tuple[int, int], dict[str, dict]] = {}
    for result in results:
        key = (result["board"], result["subject"])
        by_subject.setdefault(key, {})[result["course"]] = result
    losing = []
    slow = []
    print(
        f"{len(BOARDS)} boards, each figure in turn the subject, {SEEDS} seeds a "
        f"course, to {TURN_LIMIT} turns\n"
    )
    for (board_index, subject_id), courses in by_subject.items():
        lines = report(board_index, subject_id, courses)
        print("\n".join(lines), end="\n\n")
        if "LOSES" in lines[-1]:
            losing.append((board_index, subject_id, f"{lines[0]}\n{lines[-1]}"))
        elif "SLOWER" in lines[-2]:
            slow.append(f"{lines[0]}\n{lines[-2]}")
    # Two comparisons a subject at two standard errors flags about one in
    # twenty by chance alone, so each loss is played again on fresh seeds.
    with Pool(processes) as pool:
        again = pool.map(
            run,
            [
                (board_index, subject_id, course, SEEDS)
                for board_index, subject_id, _text in losing
                for course in COURSES
            ],
            chunksize=1,
        )
    print(f"Boards where the AI's play loses to a held course: {len(losing)}")
    for position, (_board, _subject, text) in enumerate(losing):
        fresh = dict(
            zip(COURSES, again[position * len(COURSES) :][: len(COURSES)], strict=True)
        )
        repeats = []
        for course in (STRIKE, BREAK_AWAY):
            mean, error = paired(fresh[AS_THE_AI_PLAYS], fresh[course])
            lost = loses(fresh[AS_THE_AI_PLAYS], fresh[course])
            repeats.append(
                f"against {COURSE_NAMES[course]} {mean:+.3f} (se {error:.3f})"
                f"{' LOSES' if lost else ''}"
            )
        print(text)
        print(f"    on {SEEDS} fresh seeds: {'; '.join(repeats)}")
    print(
        "\nBoards where it does not lose, and the fights it wins take longer "
        f"than a held course's: {len(slow)}"
    )
    for entry in slow:
        print(entry)
