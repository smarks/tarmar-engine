"""Compare two runs of ``grid.py``: the first is the baseline (main).

Prints, at 150 and at 1000 turns, each run's fights won, lost and
unfinished, how many finished fights ended on the Fatigue of a run, and how
the rows moved between the two; then the same for the rows with plate on
both figures and for the rows where the Figure is an archer.

With a third argument it also writes every row's counts, both runs, as CSV.

usage (from the root of a checkout, ``PYTHONPATH=.``):
    summarize.py BASELINE.json CANDIDATE.json [ROWS.csv]
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict

from fights import SHORT_LIMIT, TURN_LIMIT, Tally, tally

PLATE_STOPS = 5
ARCHERS = ("bow", "crossbow")
#: A row "moves" when its wins or its losses change by more than this, the
#: line #88 first drew.
MOVED_BY = 2


def load(path: str) -> dict[tuple, list[list]]:
    """A grid run's fights, by case."""
    with open(path) as source:
        return {tuple(row["case"]): row["fights"] for row in json.load(source)["rows"]}


def gets_through(path: str) -> dict[tuple, bool]:
    """A grid run's cases: can either figure get through the other's armour
    on an ordinary hit (``fights.someone_gets_through``)?"""
    with open(path) as source:
        return {
            tuple(row["case"]): row["gets_through"] for row in json.load(source)["rows"]
        }


def unfinished_split(rows: dict[tuple, list[list]], through: dict[tuple, bool]) -> str:
    """The fights unfinished at the long limit, split by whether a blow can
    get through armour in them: the ones that should have ended, and the
    stand-offs tarmar-engine #112 allows."""
    should_have_ended = stand_offs = 0
    for case, fights in rows.items():
        unfinished = tally(fights, TURN_LIMIT).unfinished
        if through[case]:
            should_have_ended += unfinished
        else:
            stand_offs += unfinished
    return (
        f"unfinished at {TURN_LIMIT}: {should_have_ended} where a blow can get "
        f"through armour, {stand_offs} where neither figure's can"
    )


def total(rows: dict[tuple, list[list]], limit: int) -> Tally:
    """Every fight of ``rows`` counted at ``limit``."""
    return tally([fight for fights in rows.values() for fight in fights], limit)


def compare(
    name: str, baseline: dict[tuple, list[list]], candidate: dict[tuple, list[list]]
) -> None:
    """Print one group of rows, both runs, at both limits."""
    print(f"\n{name}: {len(baseline)} rows")
    for limit in (SHORT_LIMIT, TURN_LIMIT):
        print(f"  at {limit} turns")
        print(f"    baseline:  {total(baseline, limit).text()}")
        print(f"    candidate: {total(candidate, limit).text()}")
        more_unfinished = fewer_unfinished = moved = 0
        for case, fights in baseline.items():
            before = tally(fights, limit)
            after = tally(candidate[case], limit)
            more_unfinished += after.unfinished > before.unfinished
            fewer_unfinished += after.unfinished < before.unfinished
            moved += (
                abs(after.wins - before.wins) > MOVED_BY
                or abs(after.losses - before.losses) > MOVED_BY
            )
        print(
            f"    rows more unfinished {more_unfinished}, fewer {fewer_unfinished}; "
            f"rows whose W or L moved by more than {MOVED_BY}: {moved}"
        )


def pairing_line(fights: list[list]) -> str:
    """One run's fights for a weapon pairing: W/L at the long limit, the
    fights unfinished at the short one, the share ended on a run, turns."""
    long, short = tally(fights, TURN_LIMIT), tally(fights, SHORT_LIMIT)
    on_a_run = long.ended_on_a_run / long.finished if long.finished else 0.0
    return (
        f"W{long.wins:4d} L{long.losses:4d} U@{SHORT_LIMIT} {short.unfinished:3d} "
        f"on a run {on_a_run:4.0%} turns {long.turns / long.fights:5.1f}"
    )


def by_pairing(
    name: str, baseline: dict[tuple, list[list]], candidate: dict[tuple, list[list]]
) -> None:
    """Print one group of rows by the Figure's weapon and the Partner's."""
    print(f"\n{name}, by weapon pairing: baseline | candidate")
    pairings: dict[tuple, list[list[list]]] = defaultdict(lambda: [[], []])
    for case, fights in baseline.items():
        pairings[case[:2]][0].extend(fights)
        pairings[case[:2]][1].extend(candidate[case])
    for (figure_weapon, partner_weapon), (before, after) in pairings.items():
        print(
            f"  {figure_weapon:8s} v {partner_weapon:6s} "
            f"{pairing_line(before)} | {pairing_line(after)}"
        )


COUNTS = ("wins", "losses", "unfinished", "ended_on_a_run", "turns")


def write_rows(
    path: str, baseline: dict[tuple, list[list]], candidate: dict[tuple, list[list]]
) -> None:
    """Every row's counts at both limits, both runs, as CSV."""
    case_fields = (
        "figure_weapon",
        "partner_weapon",
        "figure_stops",
        "partner_stops",
        "figure_dexterity",
        "figure_fatigue",
        "partner_fatigue",
    )
    runs = (("baseline", baseline), ("candidate", candidate))
    header = list(case_fields) + [
        f"{run}_{count}_at_{limit}"
        for run, _rows in runs
        for limit in (SHORT_LIMIT, TURN_LIMIT)
        for count in COUNTS
    ]
    with open(path, "w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(header)
        for case in baseline:
            counted = [
                getattr(tally(rows[case], limit), count)
                for _run, rows in runs
                for limit in (SHORT_LIMIT, TURN_LIMIT)
                for count in COUNTS
            ]
            writer.writerow([*case, *counted])


if __name__ == "__main__":
    baseline, candidate = load(sys.argv[1]), load(sys.argv[2])
    compare("all rows", baseline, candidate)
    print(f"  baseline:  {unfinished_split(baseline, gets_through(sys.argv[1]))}")
    print(f"  candidate: {unfinished_split(candidate, gets_through(sys.argv[2]))}")
    groups = {
        # A figure in plate at STR 12 is a kit no game deals: the rows with
        # none are the ones a game might seat.
        "no plate on either figure": lambda case: PLATE_STOPS not in case[2:4],
        "plate on either figure (the absurd boards)": (
            lambda case: PLATE_STOPS in case[2:4]
        ),
        "plate on both": lambda case: case[2] == case[3] == PLATE_STOPS,
        "the Figure an archer": lambda case: case[0] in ARCHERS,
        "the Figure a swordsman": lambda case: case[0] not in ARCHERS,
    }
    for name, belongs in groups.items():
        compare(
            name,
            {case: fights for case, fights in baseline.items() if belongs(case)},
            {case: fights for case, fights in candidate.items() if belongs(case)},
        )
    by_pairing("all rows", baseline, candidate)
    plate = groups["plate on both"]
    by_pairing(
        "plate on both",
        {case: fights for case, fights in baseline.items() if plate(case)},
        {case: fights for case, fights in candidate.items() if plate(case)},
    )
    if len(sys.argv) > 3:
        write_rows(sys.argv[3], baseline, candidate)
