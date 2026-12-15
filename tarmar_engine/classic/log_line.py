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

#: A to-hit roll's outcome.
HITS = "hits"
MISSES = "misses"
#: A cast's, a save's or an escape's, for the figure that rolled it.
SUCCESS = "success"
FAILURE = "failure"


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


def with_outcomes(lines: Sequence[str], outcomes: Sequence[str | None]) -> list[str]:
    """The log a snapshot's sentences and :func:`outcomes_of` make.

    Outcomes that are not one to a line belong to some other log: a snapshot
    from before they were kept has none, and one whose log was edited since
    cannot say whose they are. Every line is then plain.
    """
    if len(outcomes) != len(lines):
        return list(lines)
    return [
        line if outcome is None else LogLine(line, outcome)
        for line, outcome in zip(lines, outcomes, strict=True)
    ]
