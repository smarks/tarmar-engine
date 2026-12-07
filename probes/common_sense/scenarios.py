"""Named fights a person can judge by common sense (tarmar-engine #88).

Spencer's ruling of 2026-12-07 replaced #88's grid acceptance lines with
one: the outcome of each scenario makes sense. Each scenario here says what
common sense expects of it, and the run prints what the engine in hand does:
who wins, how long it takes, how many fights end on the Fatigue of a run,
and what each figure spends its turns on.

Every figure is seated from a character sheet as tarmar-studio seats one
(``seating.py``): STR, DEX and CON 12, 40 Fatigue and a Broadsword unless
the scenario says otherwise. So a figure in Plate Armor fights at DEX 7,
cannot run, and, under STR 24 with a Broadsword, is Overloaded and walks
1 hex a turn. A figure given CON 14 has the higher movement modifier, which
lets it enter hand-to-hand with one of CON 12.

The scenarios are of three kinds, and each report names its own. A "dealt"
board seats kits tarmar-studio's generator deals (``dealing.py``), and those
carry the weight. An "absurd" board has a figure in Plate Armor, a kit no
game deals at these strengths, which Spencer's ruling holds only to ending
legitimately and making sense. The rest are "hand-built".

A fight unfinished at the turn limit is judged by whether either figure can
get through the other's armour on an ordinary hit
(``fights.someone_gets_through``): where neither can it is the stand-off of
tarmar-engine #112, which may run on; where one can it should have ended.

usage (from the root of the checkout to measure, ``PYTHONPATH=.``):
    scenarios.py OUT.json [PROCESSES] [--armour-only]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from functools import partial
from multiprocessing import Pool

from dealing import LEAST_DEALT_WEAPON_SKILL, deal
from fights import (
    FIGURE_ID,
    ROW_FIELDS,
    SHORT_LIMIT,
    TURN_LIMIT,
    Chooser,
    pair,
    play,
    someone_gets_through,
    tally,
)
from grid import ARMOUR_ONLY, QUICK_CONSTITUTION
from seating import Sheet

from tarmar_engine import actions, policy
from tarmar_engine.state import BattleState

SEEDS = 100
PLATE = "Plate Armor"
LEATHER = "Leather Armor"
DAGGER = "Dagger"
BOW = "Small Bow"
CROSSBOW = "Light Crossbow"
#: Fatigue under ``policy.HURT_THRESHOLD`` of the 40 a figure starts with.
HURT_FATIGUE = 12
#: The STR at which Plate Armor and a Broadsword are a Heavy load, not an
#: Overloaded one (60 pounds against 2.5 times STR).
PLATE_BEARING_STRENGTH = 24

SWORD_IN_PLATE = Sheet(armour=PLATE)
DAGGER_IN_PLATE = Sheet(armour=PLATE, weapon=DAGGER)
QUICK_DAGGER_IN_PLATE = replace(DAGGER_IN_PLATE, constitution=QUICK_CONSTITUTION)


@dataclass(frozen=True)
class Scenario:
    """One named fight.

    Attributes:
        name: What a person would call it.
        expect: What common sense expects of it.
        figure: The Figure's sheet, the figure named first.
        partner: The Partner's.
        distance: Hexes between them at the start.
        in_close: Do they begin in hand-to-hand?
        dealt: Are both kits ones the generator deals (``dealing.deal``)?
    """

    name: str
    expect: str
    figure: Sheet
    partner: Sheet
    distance: int = 1
    in_close: bool = False
    dealt: bool = False

    @property
    def kind(self) -> str:
        """Which of the module docstring's three kinds the board is."""
        if self.dealt:
            return "dealt"
        if PLATE in (self.figure.armour, self.partner.armour):
            return "absurd"
        return "hand-built"

    def build(self, weigh_load: bool = True) -> BattleState:
        return pair(
            self.figure,
            self.partner,
            distance=self.distance,
            in_close=self.in_close,
            weigh_load=weigh_load,
        )


def archer_scenarios() -> list[Scenario]:
    """An archer free of a swordsman in plate, by weapon, armour and
    distance: the fights MOVE's price for a missile weapon is judged on."""
    scenarios = []
    for weapon_name, weapon_words, outcome in (
        (BOW, "archer", "The sword wins nearly every fight once it closes."),
        (
            CROSSBOW,
            "crossbow",
            "Its bolts get through plate, so it may well win before the sword closes.",
        ),
    ):
        for armour_name, armour_words in ((None, "unarmoured"), (LEATHER, "leather")):
            for distance in (4, 8, 12):
                scenarios.append(
                    Scenario(
                        f"{armour_words} {weapon_words} v plate sword, begun "
                        f"{distance} hexes apart",
                        "Free and in range, it shoots, or waits on its reload; "
                        f"it does not run at the swordsman. {outcome} Nobody "
                        "runs themselves unconscious.",
                        figure=Sheet(weapon=weapon_name, armour=armour_name),
                        partner=SWORD_IN_PLATE,
                        distance=distance,
                    )
                )
    return scenarios


#: The generator's figures the dealt boards seat. STR 12 bears a Broadsword
#: and Leather Armor, STR 18 a Mace and Chainmail; neither can run. An archer
#: at STR 11 bears a Longbow and Leather Armor and cannot run; at STR 14 the
#: same kit is a Light load and it can; at STR 8 it is dealt a Small Bow and
#: no armour. The brawler and the duelist are unencumbered.
FIGHTER = deal("armoured fighter", strength=12)
STRONG_FIGHTER = deal("armoured fighter", strength=18)
DUELIST = deal("unarmoured duelist", strength=11, dexterity=14)
BRAWLER = deal("brawler", strength=12, dexterity=14)
ARCHER = deal("archer", strength=11, dexterity=13)
RUNNING_ARCHER = deal("archer", strength=14, dexterity=13)
WEAK_ARCHER = deal("archer", strength=8, dexterity=13)
#: The weakest brawler the generator deals a fight: STR 8 and DEX 10 add
#: nothing to its dagger, at the lowest of the skill levels it rotates.
WEAK_BRAWLER = replace(
    deal("brawler", strength=8, dexterity=10), weapon_skill=LEAST_DEALT_WEAPON_SKILL
)

DEALT_SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "fighter v fighter, begun 6 hexes apart",
        "Even: near half each, settled by blows in a few dozen turns.",
        figure=FIGHTER,
        partner=FIGHTER,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "fighter at STR 18 v fighter at STR 12, begun 6 hexes apart",
        "The strong fighter wins the large majority: Chainmail, +4 a blow "
        "and twice the reach of a jog.",
        figure=STRONG_FIGHTER,
        partner=FIGHTER,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "fighter v duelist, begun 6 hexes apart",
        "The fighter's Broadsword and Leather Armor outweigh the duelist's "
        "Saber and Main-Gauche: the fighter wins the majority.",
        figure=FIGHTER,
        partner=DUELIST,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "fighter v brawler, begun 6 hexes apart",
        "The brawler is the quicker and unarmoured: it takes the fight into "
        "close, where its dagger strikes at +4 and the sword cannot be "
        "swung. Either may win; nobody falls to running.",
        figure=FIGHTER,
        partner=BRAWLER,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "fighter v archer, begun 8 hexes apart",
        "The archer shoots as the fighter closes; once it has, the sword "
        "wins. Most fights go to the fighter.",
        figure=FIGHTER,
        partner=ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "fighter v archer who can run, begun 8 hexes apart",
        "As above, and the archer does not run at the fighter: free, it "
        "shoots. Nobody runs themselves unconscious.",
        figure=FIGHTER,
        partner=RUNNING_ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "fighter at STR 18 v archer who can run, begun 8 hexes apart",
        "The archer shoots and does not run at the fighter; the fighter in "
        "Chainmail wins the large majority.",
        figure=STRONG_FIGHTER,
        partner=RUNNING_ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "duelist v brawler, begun 6 hexes apart",
        "Equally quick, so neither forces close: the Saber outreaches the "
        "dagger, and the duelist wins the majority.",
        figure=DUELIST,
        partner=BRAWLER,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "duelist v archer who can run, begun 8 hexes apart",
        "The archer shoots as the duelist closes, and does not run at it; "
        "the duelist wins most once it is beside the archer.",
        figure=DUELIST,
        partner=RUNNING_ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "brawler v archer who can run, begun 8 hexes apart",
        "The archer shoots and does not run at the brawler, who is no "
        "quicker and so cannot force close; the brawler closes and strikes "
        "with its dagger. Either may win.",
        figure=BRAWLER,
        partner=RUNNING_ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "archer who can run v archer, begun 8 hexes apart",
        "They shoot it out where they stand: neither runs at the other, and "
        "the fight ends by arrows.",
        figure=RUNNING_ARCHER,
        partner=ARCHER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "weak archer v fighter at STR 18, begun 8 hexes apart",
        "A Small Bow at STR 8 scarcely marks Chainmail: the archer shoots "
        "while it can and does not run at the fighter, who wins nearly "
        "every fight.",
        figure=WEAK_ARCHER,
        partner=STRONG_FIGHTER,
        distance=8,
        dealt=True,
    ),
    Scenario(
        "hurt fighter at STR 18 held in close by a hurt brawler",
        "#88's own situation on dealt kits: free, the fighter swings rather "
        "than step away or wander, and wins the majority, by blows.",
        figure=replace(STRONG_FIGHTER, fatigue=HURT_FATIGUE),
        partner=replace(BRAWLER, fatigue=HURT_FATIGUE),
        in_close=True,
        dealt=True,
    ),
    Scenario(
        "weak brawler v fighter at STR 18, begun 6 hexes apart",
        "#88's weak blow against heavy armour, on kits a game deals: the "
        "fighter is the quicker, so the brawler cannot force close, and its "
        "dagger scarcely gets through Chainmail. The fighter wins every "
        "fight; the brawler strikes when it can reach rather than run "
        "about, and nobody falls to running.",
        figure=WEAK_BRAWLER,
        partner=STRONG_FIGHTER,
        distance=6,
        dealt=True,
    ),
    Scenario(
        "hurt weak brawler beside a fighter at STR 18",
        "A real threat and a blow that scarcely counts: the caution stays, "
        "so the hurt brawler steps away; it does not run its Fatigue out, "
        "and the fighter wins.",
        figure=replace(WEAK_BRAWLER, fatigue=HURT_FATIGUE),
        partner=STRONG_FIGHTER,
        dealt=True,
    ),
    Scenario(
        "archer who can run held in close by a brawler",
        "#89's situation on dealt kits: the archer gets free to shoot when "
        "it can rather than punch; the brawler's dagger in close is the "
        "better weapon there. Either may win; nobody falls to running.",
        figure=RUNNING_ARCHER,
        partner=BRAWLER,
        in_close=True,
        dealt=True,
    ),
)

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "plate sword v plate dagger, begun in close",
        "The dagger is the quicker figure and takes the sword back into "
        "close each time it gets free, where the dagger strikes and the "
        "sword cannot: the sword wins the majority, not the large majority, "
        "by blows. Both are Overloaded and at DEX 7, so blows land seldom "
        "and the fight is long.",
        figure=SWORD_IN_PLATE,
        partner=QUICK_DAGGER_IN_PLATE,
        in_close=True,
    ),
    Scenario(
        "the same, both hurt (the board #88 was filed on)",
        "As above, and the sword's side is the more dextrous here: the "
        "sword wins the majority, by blows.",
        figure=Sheet(armour=PLATE, dexterity=13, fatigue=HURT_FATIGUE),
        partner=replace(QUICK_DAGGER_IN_PLATE, fatigue=HURT_FATIGUE),
        in_close=True,
    ),
    Scenario(
        f"plate sword v plate dagger at STR {PLATE_BEARING_STRENGTH} both, "
        "begun in close",
        "Strong enough to bear plate (a Heavy load, a Walk of 5) and to get "
        "through it on most hits: the sword wins the majority, quickly.",
        figure=replace(SWORD_IN_PLATE, strength=PLATE_BEARING_STRENGTH),
        partner=replace(QUICK_DAGGER_IN_PLATE, strength=PLATE_BEARING_STRENGTH),
        in_close=True,
    ),
    Scenario(
        "plate sword v plate dagger, begun 5 hexes apart, equal movement",
        "The dagger cannot force hand-to-hand, so the sword wins nearly "
        "every fight; they close at a hex a turn and strike.",
        figure=SWORD_IN_PLATE,
        partner=DAGGER_IN_PLATE,
        distance=5,
    ),
    Scenario(
        "leather sword v plate dagger, begun 3 hexes apart",
        "The dagger in plate is the quicker by the rules (CON 14) but walks "
        "1 hex a turn; once it has the swordsman in close its dagger "
        "strikes at +4 and the sword cannot be swung. Either may win; "
        "nobody falls to running.",
        figure=Sheet(armour=LEATHER),
        partner=QUICK_DAGGER_IN_PLATE,
        distance=3,
    ),
    Scenario(
        "STR 16 v STR 10, sabers, leather both, begun 3 hexes apart",
        "The strong figure wins the large majority: +3 a blow against +0.",
        figure=Sheet(armour=LEATHER, weapon="Saber", strength=16),
        partner=Sheet(armour=LEATHER, weapon="Saber", strength=10),
        distance=3,
    ),
    Scenario(
        "plate sword v plate sword, begun 3 hexes apart",
        "Even: near half each, settled by blows.",
        figure=SWORD_IN_PLATE,
        partner=SWORD_IN_PLATE,
        distance=3,
    ),
    Scenario(
        "plate Great Sword at STR 16 v plate sword, begun 3 hexes apart",
        "The Great Sword wins the large majority: it halves plate and adds +3 a blow.",
        figure=Sheet(armour=PLATE, weapon="Great Sword", strength=16),
        partner=SWORD_IN_PLATE,
        distance=3,
    ),
    Scenario(
        "plate crossbow v plate dagger, begun 6 hexes apart",
        "The crossbow shoots while it is free, and wins the majority: its "
        "bolt gets through plate, the dagger scarcely does.",
        figure=Sheet(armour=PLATE, weapon=CROSSBOW),
        partner=QUICK_DAGGER_IN_PLATE,
        distance=6,
    ),
    Scenario(
        "plate crossbow v plate dagger, begun in close",
        "Held in close the crossbow cannot shoot and at DEX 7 scarcely "
        "breaks away, so the dagger may win this one, slowly; the fight "
        "still ends.",
        figure=Sheet(armour=PLATE, weapon=CROSSBOW),
        partner=QUICK_DAGGER_IN_PLATE,
        in_close=True,
    ),
    Scenario(
        "plate archer held in close by bare-handed plate (#89's board)",
        "Bare hands at STR 12 cannot get through plate and the bow can only "
        "once free: a long fight is acceptable, and it should still end, "
        "not on running.",
        figure=Sheet(armour=PLATE, weapon=BOW),
        partner=Sheet(armour=PLATE, weapon=None, constitution=QUICK_CONSTITUTION),
        in_close=True,
    ),
    Scenario(
        "plate archer with a sword at its belt, held in close by plate dagger",
        "The archer changes to the sword, the weapon that works, once it "
        "is out of close. The dagger is the quicker figure and takes it "
        "back into close each time it gets free, so the archer wins the "
        "majority, not the large majority.",
        figure=Sheet(armour=PLATE, weapon=BOW, spares=("Broadsword",)),
        partner=QUICK_DAGGER_IN_PLATE,
        in_close=True,
    ),
    Scenario(
        "unarmoured archer v plate sword, begun 8 hexes apart",
        "Free and in range, it shoots; it does not run at the swordsman. "
        "The sword wins nearly every fight once it closes. Nobody runs "
        "themselves unconscious.",
        figure=Sheet(weapon=BOW),
        partner=SWORD_IN_PLATE,
        distance=8,
    ),
    Scenario(
        "unarmoured dagger at DEX 14 v plate sword, begun 3 hexes apart",
        "The pairing Spencer called absurd: the dagger is the quicker and "
        "may take the fight into close, where the sword cannot be swung. A "
        "long fight is acceptable; nobody falls to running.",
        figure=Sheet(weapon=DAGGER, dexterity=14),
        partner=SWORD_IN_PLATE,
        distance=3,
    ),
    Scenario(
        "hurt leather sword beside an unhurt leather sword",
        "A real threat, and a blow of its own worth more than a step: the "
        "hurt figure fights on, and loses the large majority.",
        figure=Sheet(armour=LEATHER, fatigue=HURT_FATIGUE),
        partner=Sheet(armour=LEATHER),
    ),
    Scenario(
        "hurt unarmoured dagger beside an unhurt plate sword, equal movement",
        "A real threat and no blow worth making: the caution stays, so the "
        "hurt figure steps away rather than swing or stand.",
        figure=Sheet(weapon=DAGGER, fatigue=HURT_FATIGUE),
        partner=SWORD_IN_PLATE,
    ),
    Scenario(
        "plate dagger with a sword at its belt v plate sword, equal movement",
        "The sword gets through plate far better than the dagger: the "
        "figure changes to its sword, and the fight is near even.",
        figure=Sheet(armour=PLATE, weapon=DAGGER, spares=("Broadsword",)),
        partner=SWORD_IN_PLATE,
        distance=3,
    ),
    *(
        scenario
        for scenario in archer_scenarios()
        # The unarmoured archer at 8 hexes is the scenario above.
        if (scenario.figure.weapon, scenario.figure.armour, scenario.distance)
        != (BOW, None, 8)
    ),
    *DEALT_SCENARIOS,
)


def evaluate(
    index: int,
    choose_option: Chooser = policy.choose_option,
    weigh_load: bool = True,
) -> dict:
    """Every seed of one scenario: each fight's row, what each figure
    chose over all of them, what each chose first, and whether either can
    get through the other's armour."""
    scenario = SCENARIOS[index]
    build = partial(scenario.build, weigh_load)
    rows = []
    choices = {"figure": Counter(), "partner": Counter()}
    first = {"figure": Counter(), "partner": Counter()}
    for seed in range(SEEDS):
        opening: dict[int, str] = {}
        fight = play(build, seed, opening=opening, choose_option=choose_option)
        rows.append(fight.as_row())
        for figure_id, chosen in fight.choices.items():
            side = "figure" if figure_id == FIGURE_ID else "partner"
            choices[side].update(chosen)
            if figure_id in opening:
                first[side][opening[figure_id]] += 1
    return {
        "number": index + 1,
        "kind": scenario.kind,
        "name": scenario.name,
        "expect": scenario.expect,
        "gets_through": someone_gets_through(build()),
        "fights": rows,
        "choices": {side: dict(counted) for side, counted in choices.items()},
        "first": {side: dict(counted) for side, counted in first.items()},
    }


def shares(counted: dict[str, int], most: int = 5) -> str:
    """The options a figure chose most, each with its share of its turns."""
    total = sum(counted.values())
    ranked = sorted(counted.items(), key=lambda item: -item[1])[:most]
    return ", ".join(
        f"{actions.option_name(letter)} ({letter}) {count / total:.0%}"
        for letter, count in ranked
    )


def unfinished_verdict(result: dict) -> str:
    """What a scenario's fights unfinished at the turn limit are: none, the
    stand-off #112 allows, or fights that should have ended."""
    unfinished = tally(result["fights"], TURN_LIMIT).unfinished
    if not unfinished:
        return "every fight ended"
    if result["gets_through"]:
        return f"{unfinished} unfinished though a blow can get through armour"
    return f"{unfinished} unfinished, neither able to get through armour"


def report(result: dict) -> str:
    """One scenario's results as text."""
    lines = [
        f"{result['number']}. [{result['kind']}] {result['name']}",
        f"  expect: {result['expect']}",
    ]
    for limit in (SHORT_LIMIT, TURN_LIMIT):
        lines.append(f"  at {limit}: {tally(result['fights'], limit).text()}")
    lines.append(f"  at {TURN_LIMIT}: {unfinished_verdict(result)}")
    for side in ("figure", "partner"):
        lines.append(f"  {side} chose: {shares(result['choices'][side])}")
        lines.append(f"  {side} first: {shares(result['first'][side])}")
    return "\n".join(lines)


def run(choose_option: Chooser, indexes: list[int]) -> None:
    """Play the scenarios at ``indexes`` as the command line asks, write
    them and print each one's report."""
    arguments = [argument for argument in sys.argv[1:] if argument != ARMOUR_ONLY]
    weigh_load = ARMOUR_ONLY not in sys.argv
    processes = int(arguments[1]) if len(arguments) > 1 else 8
    with Pool(processes) as pool:
        results = pool.map(
            partial(evaluate, choose_option=choose_option, weigh_load=weigh_load),
            indexes,
            chunksize=1,
        )
    with open(arguments[0], "w") as out:
        json.dump(
            {
                "turn_limit": TURN_LIMIT,
                "seeds": SEEDS,
                "weigh_load": weigh_load,
                "fields": list(ROW_FIELDS),
                "scenarios": results,
            },
            out,
        )
    for result in results:
        print(report(result))


if __name__ == "__main__":
    run(policy.choose_option, list(range(len(SCENARIOS))))
