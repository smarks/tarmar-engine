"""A Classic log line that carries the outcome of the roll it tells of
(tarmar-studio #371).

A Tarmar roll event holds its outcome in its payload, so an app can mark the
word without reading the sentence. The Classic log is plain sentences, so a
line that tells of a to-hit, cast, save or escape roll is a :class:`LogLine`: a
string in every way, with the outcome beside it. Any other line is a plain
``str`` and has none, so a reader asks ``getattr(line, "outcome", None)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

#: A to-hit roll's outcome.
HITS = "hits"
MISSES = "misses"
#: A cast's, a save's or an escape's, for the figure that rolled it.
SUCCESS = "success"
FAILURE = "failure"
#: Every outcome a line may carry.
OUTCOMES = (HITS, MISSES, SUCCESS, FAILURE)


def to_hit_outcome(hit: bool) -> str:
    """The word for how a to-hit roll came out."""
    return HITS if hit else MISSES


def roll_outcome(made: bool) -> str:
    """The word for how a cast, a save or an escape came out."""
    return SUCCESS if made else FAILURE


class LogLine(str):
    """A log line and the outcome of the roll it tells of.

    It equals, hashes, prints and serializes as the sentence it is. Copying
    and pickling keep the outcome. Whatever text is built from a line (a slice,
    an f-string, ``line + "..."``, ``str(line)``) is a plain ``str`` with none,
    since the outcome is this sentence's and no other's.

    Attributes:
        outcome: One of :data:`HITS`, :data:`MISSES`, :data:`SUCCESS` and
            :data:`FAILURE`.
    """

    __slots__ = ("outcome",)

    outcome: str

    def __new__(cls, sentence: str, outcome: str) -> LogLine:
        line = super().__new__(cls, sentence)
        line.outcome = outcome
        return line

    def __reduce__(self) -> tuple[type[LogLine], tuple[str, str]]:
        """Copy and pickle, in every protocol, as the sentence and its
        outcome."""
        return type(self), (str(self), self.outcome)


def outcomes_of(lines: Iterable[str]) -> list[str | None]:
    """Each line's outcome, ``None`` for a line with none. JSON has only a
    line's sentence, so a snapshot keeps these beside its log."""
    return [line.outcome if isinstance(line, LogLine) else None for line in lines]


def with_outcomes(lines: Sequence[str], outcomes: Any) -> list[str]:
    """The log a snapshot's sentences and :func:`outcomes_of` make.

    A snapshot from before outcomes were kept has none, and one that gained or
    lost a line since cannot say whose its outcomes are: every line is then
    plain. The count is all that is compared, so a log whose lines were
    reworded or moved about keeps the outcomes in the places they were in.

    Args:
        lines: The log's sentences.
        outcomes: What the snapshot holds beside them, as JSON gave it.
            Anything but a list counts as none kept, and an entry that is not
            one of :data:`OUTCOMES` as a line with none.
    """
    if not isinstance(outcomes, list) or len(outcomes) != len(lines):
        return list(lines)
    return [
        LogLine(line, outcome) if outcome in OUTCOMES else line
        for line, outcome in zip(lines, outcomes, strict=True)
    ]
