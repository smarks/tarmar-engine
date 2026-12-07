"""The calibration of ``harness.py`` as one table: for each board begun in
hand-to-hand and each subject, the forecast's figure and the measured one,
side by side, for the five things the break-away forecast is made of.

usage (``PYTHONPATH`` as for ``harness.py``):
    table.py OUT.json
"""

from __future__ import annotations

import json
import math
import sys

from boards import BOARDS
from courses import AS_THE_AI_PLAYS, BREAK_AWAY, STRIKE, WON
from harness import forecast_of, number, rate

COLUMNS = (
    "strike in close",
    "taken in close",
    "turns to get free",
    "dealt once free",
    "taken once free",
)


def pair(forecast: str, measured: str) -> str:
    return f"{forecast:>7s} {measured:>7s}"


def won(result: dict) -> str:
    return f"{result['outcomes'].count(WON):3d}"


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        results = json.load(source)["results"]
    by_subject: dict[tuple[int, int], dict[str, dict]] = {}
    for result in results:
        key = (result["board"], result["subject"])
        by_subject.setdefault(key, {})[result["course"]] = result
    print(
        "Each pair is the forecast's figure, then the measured one. Damage is a "
        "turn. Strike and\ntaken in close are measured on the turns in close of "
        "the fights held to striking; the rest on\nthe fights held to breaking "
        "away, once free meaning every turn after the subject is first free.\n"
        "Won is the subject's fights won of 200: as the AI plays, held to "
        "striking, held to breaking away.\n"
    )
    header = "  ".join(f"{column:>15s}" for column in COLUMNS)
    print(f"{'':6s}{header}   AI takes   won: AI strike leave")
    for (board_index, subject_id), courses in by_subject.items():
        forecast = forecast_of(board_index, subject_id)
        if forecast is None:
            continue
        board = BOARDS[board_index]
        struck = courses[STRIKE]["spans"]["in_close"]
        after = courses[BREAK_AWAY]["spans"]["after_first_escape"]
        escapes = courses[BREAK_AWAY]["escapes"]
        mean_escape = sum(escapes) / len(escapes) if escapes else math.inf
        cells = (
            pair(f"{forecast['strike_in_close']:.3f}", rate(struck[1], struck[0])),
            pair(f"{forecast['taken_in_close']:.3f}", rate(struck[2], struck[0])),
            pair(number(forecast["turns_to_get_free"]), number(mean_escape)),
            pair(f"{forecast['steady_dealt']:.3f}", rate(after[1], after[0])),
            pair(f"{forecast['steady_taken']:.3f}", rate(after[2], after[0])),
        )
        subject = board.build().by_id(subject_id).name
        print(f"[{board.kind}] {board.name} | {subject}")
        print(
            f"{'':6s}{'  '.join(cells)}   {forecast['chosen']:^8s}   "
            f"{won(courses[AS_THE_AI_PLAYS])} {won(courses[STRIKE])} "
            f"{won(courses[BREAK_AWAY])}"
        )
