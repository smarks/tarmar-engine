"""Turn results/*.csv into the report's tables (Markdown on stdout).

Win rate is the share of fights the figure wins outright (W / fights); a draw
(both down) or an unfinished fight (both up at 150 turns) is not a win. The
95% margin printed with a win rate is 1.96 x sqrt(p(1-p)/n) on the pooled count;
for a difference between two variants the margin is the unpaired
1.96 x sqrt(p1q1/n1 + p2q2/n2), which overstates the true margin because the
variants share seeds.

usage: analyze.py [SECTION ...]  (reads results/ beside this script; all sections by default)
"""

from __future__ import annotations

import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))

import variants  # noqa: E402

RESULTS = PROBE_DIRECTORY / "results"
SHORT = {"today": "today", "full": "A", "half": "B", "positive": "C", "half_floor": "D"}
MIRROR_VARIANTS = ("today", "full", "half", "half_floor")
ARMOUR_NAMES = {"none": "none", "leather_armor": "leather", "chainmail": "chain", "plate_armor": "plate"}


def load(name: str) -> list[dict]:
    with (RESULTS / f"{name}.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for key in ("fights", "wins", "losses", "draws", "unfinished", "turns_sum", "finished_turns_sum", "figure_strength", "partner_strength", "figure_dexterity", "partner_dexterity"):
            row[key] = int(row[key])
    return rows


class Tally:
    def __init__(self) -> None:
        self.fights = self.wins = self.losses = self.draws = self.unfinished = self.turns = 0

    def add(self, row: dict) -> None:
        self.fights += row["fights"]
        self.wins += row["wins"]
        self.losses += row["losses"]
        self.draws += row["draws"]
        self.unfinished += row["unfinished"]
        self.turns += row["turns_sum"]

    @property
    def win(self) -> float:
        return self.wins / self.fights

    def margin(self) -> float:
        return 1.96 * math.sqrt(self.win * (1 - self.win) / self.fights)

    def win_text(self) -> str:
        return f"{self.win:.0%} ±{self.margin():.0%}"

    def turns_text(self) -> str:
        return f"{self.turns / self.fights:.1f}"

    def unfinished_text(self) -> str:
        return f"{self.unfinished / self.fights:.1%}"


def tally(rows, key) -> dict:
    groups = defaultdict(Tally)
    for row in rows:
        groups[key(row)].add(row)
    return groups


def difference_text(first: Tally, second: Tally) -> str:
    delta = second.win - first.win
    margin = 1.96 * math.sqrt(first.win * (1 - first.win) / first.fights + second.win * (1 - second.win) / second.fights)
    return f"{delta:+.0%} ±{margin:.0%}"


def table(header: list[str], body: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in body]
    return "\n".join(lines)


# ------------------------------------------------------------------ damage per hit
def damage_tables() -> str:
    with (RESULTS / "damage_per_hit.csv").open() as handle:
        rows = [row for row in csv.DictReader(handle) if row["missile_policy"] == "bows_and_slings"]
    crossbows_all = {}
    with (RESULTS / "damage_per_hit.csv").open() as handle:
        for row in csv.DictReader(handle):
            if row["missile_policy"] == "all_missiles":
                crossbows_all[(row["weapon"], row["strength"], row["variant"], row["armour"])] = row
    index = {(row["weapon"], row["strength"], row["variant"], row["armour"]): row for row in rows}
    weapons = ["dagger", "shortsword", "broadsword", "great_sword", "halberd", "small_bow", "sling", "light_crossbow"]
    strengths = ["5", "8", "12", "14", "16", "18"]
    out = []
    for armour, label in (("leather_armor", "leather (Light, 2 stops)"), ("chainmail", "chainmail (Medium, 3 stops)"), ("plate_armor", "plate (Heavy, 5 stops; halved for Heavy Striking/Thrusting)")):
        body = []
        for weapon in weapons:
            for strength in strengths:
                cells = [weapon if strength == strengths[0] else "", strength]
                for variant in variants.VARIANTS:
                    row = index[(weapon, strength, variant, armour)]
                    cells.append(f"{float(row['ordinary_hit']):.2f} / {float(row['gets_through']):.0%}")
                if weapon in ("light_crossbow",):
                    row = crossbows_all[(weapon, strength, "full", armour)]
                    cells.append(f"{float(row['ordinary_hit']):.2f} / {float(row['gets_through']):.0%}")
                else:
                    cells.append("")
                body.append(cells)
        out.append(f"#### Against {label}\n\nE[damage of an ordinary hit] / P(it gets through)\n\n" + table(["weapon", "STR", "today", "A full", "B half", "C positive", "D half floor", "A, crossbows too"], body))
    return "\n\n".join(out)


def per_swing_table() -> str:
    with (RESULTS / "damage_per_hit.csv").open() as handle:
        rows = [row for row in csv.DictReader(handle) if row["missile_policy"] == "bows_and_slings"]
    index = {(row["weapon"], row["strength"], row["variant"], row["armour"]): row for row in rows}
    body = []
    for weapon in ("dagger", "shortsword", "broadsword", "great_sword", "halberd"):
        for strength in ("12", "16", "18"):
            cells = [weapon if strength == "12" else "", strength]
            for armour in ("leather_armor", "plate_armor"):
                for variant in ("today", "full", "half"):
                    cells.append(f"{float(index[(weapon, strength, variant, armour)]['per_swing']):.2f}")
            body.append(cells)
    return table(["weapon", "STR", "leather today", "leather A", "leather B", "plate today", "plate A", "plate B"], body)


# ------------------------------------------------------------------ mirror grid
def mirror_tables() -> str:
    # Variant D was played after review, in its own CSV, on the same cells and seeds.
    rows = load("mirror") + load("mirror_half_floor")
    out = []
    body = []
    by_difference = tally(rows, lambda row: (row["variant"], row["figure_strength"] - row["partner_strength"]))
    for difference in sorted({key[1] for key in by_difference}):
        if difference < 0:
            continue
        cells = [f"{difference:+d}"]
        for variant in MIRROR_VARIANTS:
            cells.append(by_difference[(variant, difference)].win_text())
        body.append(cells)
    out.append("#### Win rate of the stronger side by STR difference (all weapons and armour, both sides STR 6-18)\n\n" + table(["STR difference", "today", "A", "B", "D"], body))

    body = []
    pairs = tally(rows, lambda row: (row["variant"], row["figure_strength"], row["partner_strength"]))
    for first, second in ((9, 9), (12, 9), (15, 12), (18, 12), (18, 15), (18, 9), (15, 9)):
        cells = [f"{first} v {second}"]
        for variant in MIRROR_VARIANTS:
            cells.append(pairs[(variant, first, second)].win_text())
        body.append(cells)
    out.append("#### Selected pairings (pooled over weapons and armour)\n\n" + table(["STR figure v partner", "today", "A", "B", "D"], body))

    body = []
    groups = tally(rows, lambda row: (row["variant"], row["figure_armour"], row["figure_weapon"]))
    for armour in ("none", "leather_armor", "plate_armor"):
        for weapon in ("dagger", "broadsword", "great_sword", "halberd"):
            cells = [ARMOUR_NAMES[armour], weapon]
            for variant in MIRROR_VARIANTS:
                group = groups[(variant, armour, weapon)]
                cells.append(f"{group.turns_text()} / {group.unfinished_text()}")
            body.append(cells)
    out.append("#### Fight length (mean turns) / share unfinished at 150 turns, mirror matchups\n\n" + table(["armour", "weapon", "today", "A", "B", "D"], body))

    body = []
    for armour in ("none", "leather_armor", "plate_armor"):
        cells = [ARMOUR_NAMES[armour]]
        for strength_band in ((15, 18), (18,)):
            for variant in MIRROR_VARIANTS:
                group = Tally()
                for row in rows:
                    if row["variant"] == variant and row["figure_armour"] == armour and row["figure_strength"] in strength_band and row["partner_strength"] in strength_band:
                        group.add(row)
                cells.append(f"{group.turns_text()} / {group.unfinished_text()}")
        body.append(cells)
    out.append("#### Fight length / unfinished when both sides are strong (pooled over weapons)\n\n" + table(["armour", "STR 15-18 today", "A", "B", "D", "STR 18 v 18 today", "A", "B", "D"], body))

    body = []
    sixes = tally([row for row in rows if 6 in (row["figure_strength"], row["partner_strength"])], lambda row: (row["variant"], row["figure_strength"], row["partner_strength"]))
    for first, second in ((6, 6), (6, 9), (6, 12), (6, 15), (6, 18), (12, 6), (18, 6)):
        cells = [f"{first} v {second}"]
        for variant in variants.VARIANTS:
            cells.append(sixes[(variant, first, second)].win_text())
        body.append(cells)
    out.append("#### Weak figures: STR 6 (modifier −2), where A and C part (pooled over weapons and armour)\n\n" + table(["STR figure v partner", "today", "A", "B", "C", "D"], body))
    return "\n\n".join(out)


def armour_table() -> str:
    rows = load("armour")
    groups = tally(rows, lambda row: (row["variant"], row["figure_strength"], row["figure_armour"], row["figure_weapon"] == "broadsword"))
    out = []
    for broadsword, label in ((True, "both broadsword"), (False, "both with the heaviest sword-line weapon their STR meets")):
        body = []
        for strength in (9, 12, 15, 18):
            for armour in ("none", "chainmail", "plate_armor"):
                cells = [str(strength) if armour == "none" else "", ARMOUR_NAMES[armour]]
                for variant in ("today", "full", "half"):
                    group = groups.get((variant, strength, armour, broadsword))
                    cells.append(f"{group.win:.0%} / {group.losses / group.fights:.0%} / {group.unfinished_text()}" if group else "(same as broadsword)")
                body.append(cells)
        out.append(f"#### The figure against an equal partner in leather ({label}): won / lost / unfinished, 500 fights a cell\n\n" + table(["STR both", "figure wears", "today", "A", "B"], body))
    return "\n\n".join(out)


def weapons_table() -> str:
    rows = load("weapons")
    groups = tally(rows, lambda row: (row["variant"], row["figure_strength"], row["figure_armour"], row["figure_weapon"]))
    out = []
    for armour in ("leather_armor", "plate_armor"):
        body = []
        for weapon in ("dagger", "shortsword", "broadsword", "morningstar", "two_handed_sword", "battle_axe", "great_sword", "halberd", "pike_axe"):
            cells = [weapon]
            for strength in (12, 15, 18):
                for variant in ("today", "full", "half"):
                    cells.append(f"{groups[(variant, strength, armour, weapon)].win:.0%}")
            body.append(cells)
        out.append(f"#### Win rate against a STR 12 broadsword, both in {ARMOUR_NAMES[armour]} (each cell 500 fights, margin about ±4%)\n\n" + table(["weapon", "STR 12 today", "A", "B", "STR 15 today", "A", "B", "STR 18 today", "A", "B"], body))
    return "\n\n".join(out)


def missile_table() -> str:
    rows = load("missile")
    groups = tally(rows, lambda row: (row["variant"], row["missile_policy"], row["figure_strength"], row["figure_weapon"]))
    body = []
    for weapon in ("sling", "small_bow", "longbow", "light_crossbow", "heavy_crossbow"):
        for strength in (9, 12, 15, 18):
            cells = [weapon if strength == 9 else "", str(strength), f"{groups[('today', 'bows_and_slings', strength, weapon)].win:.0%}"]
            for variant in ("full", "half"):
                for policy in ("bows_and_slings", "all_missiles", "no_missiles"):
                    cells.append(f"{groups[(variant, policy, strength, weapon)].win:.0%}")
            body.append(cells)
    return "#### Missile figure's win rate against a broadsword of its own STR, 6 hexes apart, both in leather (500 fights a cell, margin about ±4%)\n\n" + table(
        ["weapon", "STR both", "today", "A bows+slings", "A all", "A none", "B bows+slings", "B all", "B none"], body
    )


def builds_table() -> str:
    rows = load("builds")
    # The broadsword loadout is the one where both sides hold a broadsword; in the
    # fit loadout a STR 12 build also holds one, but its opponent never does.
    def all_broadsword(row: dict) -> bool:
        return row["figure_weapon"] == row["partner_weapon"] == "broadsword"

    groups = tally(rows, lambda row: (row["variant"], all_broadsword(row), row["figure_strength"], row["figure_dexterity"]))
    out = []
    for broadsword, label in ((True, "everyone with a broadsword"), (False, "each with the heaviest sword-line weapon its STR meets")):
        body = []
        for strength, dexterity in ((18, 8), (16, 10), (14, 12), (13, 13), (12, 14), (10, 16), (8, 18)):
            fit = next(row["figure_weapon"] for row in rows if row["figure_strength"] == strength and not all_broadsword(row))
            cells = [f"STR {strength} / DEX {dexterity}", "" if broadsword else fit]
            for variant in ("today", "full", "half"):
                cells.append(groups[(variant, broadsword, strength, dexterity)].win_text())
            body.append(cells)
        out.append(f"#### Round robin of 26-point STR/DEX builds in leather, {label}: each build's win rate against the other six\n\n" + table(["build", "weapon", "today", "A", "B"], body))
    return "\n\n".join(out)


def beasts_table() -> str:
    rows = load("beasts")
    groups = tally(rows, lambda row: (row["variant"], row["partner_beast"], row["figure_strength"]))
    body = []
    for creature in ("Gray Wolf", "Black Bear", "Lion", "Tiger"):
        for strength in (9, 12, 15, 18):
            cells = [creature if strength == 9 else "", str(strength)]
            for variant in ("today", "full", "half"):
                group = groups[(variant, creature, strength)]
                cells.append(f"{group.win_text()} ({group.turns_text()})")
            body.append(cells)
    return "#### A broadsword figure in leather against bestiary creatures: win rate (mean turns); natural attacks take no bonus\n\n" + table(["creature", "figure STR", "today", "A", "B"], body)


def ladder_table() -> str:
    """The bonus each variant gives by STR, beside today's bare-handed table."""
    sys.path.insert(0, str(PROBE_DIRECTORY.parents[1]))
    from tarmar_engine.state import bare_handed_damage

    body = []
    for strength in (3, 5, 7, 8, 12, 13, 14, 15, 16, 17, 18, 19, 21, 24, 25, 30):
        cells = [str(strength), f"{variants.attribute_modifier(strength):+d}"]
        cells += [f"{variants.variant_bonus(variant, strength):+d}" for variant in ("full", "half", "positive", "half_floor")]
        cells.append(bare_handed_damage(strength))
        body.append(cells)
    return table(["STR", "modifier", "A", "B", "C", "D", "bare hands today"], body)


SECTIONS = {
    "ladder": ladder_table,
    "damage_per_hit": damage_tables,
    "per_swing": per_swing_table,
    "mirror": mirror_tables,
    "armour": armour_table,
    "weapons": weapons_table,
    "missile": missile_table,
    "builds": builds_table,
    "beasts": beasts_table,
}

if __name__ == "__main__":
    wanted = sys.argv[1:] or list(SECTIONS)
    for name in wanted:
        print(f"<!-- {name} -->\n{SECTIONS[name]()}\n")
