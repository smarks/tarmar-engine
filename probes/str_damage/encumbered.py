"""Written by the reviewer (Opuslantern); copied here with its paths made relative.

usage: encumbered.py

Rerun chosen cells twice: the probe's figures as built, and with the studio's
encumbrance applied to gaits (armour + weapon weight against STR, canon levels).
Movement modifier is untouched (the studio keeps load out of it)."""
import csv, sys, json
from multiprocessing import Pool
from pathlib import Path
PROBE = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE))
import run_grid, grids, figures  # noqa

LEVELS = json.load(open(figures.CANON_DIRECTORY / "equipment-rules.json"))["encumbrance"]["levels"]
_original_figure = figures.figure

def encumbered_figure(combatant_id, *, strength, weapon_id, armour_id, position, facing, dexterity=12):
    seated = _original_figure(combatant_id, strength=strength, weapon_id=weapon_id, armour_id=armour_id,
                              position=position, facing=facing, dexterity=dexterity)
    weight = (figures.EQUIPMENT["armor"][armour_id]["weight"] if armour_id != "none" else 0)
    weight += figures.EQUIPMENT["weapons"][weapon_id]["weight"] if weapon_id else 0
    level = next(l for l in LEVELS if l["max_multiplier"] is None or weight <= strength * l["max_multiplier"])
    mm, pen = seated.movement_modifier, level["penalty"]
    forbidden = set(level["forbidden_gaits"])
    if level["walk_limit"] is not None:
        seated.move_walk = level["walk_limit"]
    else:
        seated.move_walk = max(0, 4 + mm + pen) or 1
    seated.move_jog = seated.move_walk if "jog" in forbidden else (max(0, 7 + mm + pen) or seated.move_walk)
    seated.move_run = 0 if ("run" in forbidden or seated.move_run == 0) else max(0, 12 + mm + pen)
    seated.move_sprint = 0 if ("sprint" in forbidden or seated.move_sprint == 0) else max(0, 18 + mm + pen)
    seated._level = level["key"]
    return seated

def evaluate(args):
    cell, encumber = args
    if encumber:
        figures.figure = encumbered_figure
    else:
        figures.figure = _original_figure
    row = run_grid.evaluate(cell)
    row["encumbered"] = encumber
    return row

def cells():
    picks = []
    for grid, pred in (
        ("weapons", lambda c: c.figure.weapon == "dagger" and c.figure.armour == "leather_armor" and c.figure.strength == 15 and c.variant == "today"),
        ("mirror", lambda c: c.figure.weapon == "broadsword" and c.figure.armour == "leather_armor" and c.figure.strength == 18 and c.partner.strength == 12 and c.variant in ("today","full","half")),
        ("mirror", lambda c: c.figure.weapon == "broadsword" and c.figure.armour == "plate_armor" and c.figure.strength == 18 and c.partner.strength == 18 and c.variant == "today"),
        ("armour", lambda c: c.figure.strength == 18 and c.figure.weapon == "great_sword" and c.figure.armour in ("none","plate_armor") and c.variant == "today"),
        ("builds", lambda c: c.figure.weapon == "broadsword" and {(c.figure.strength, c.figure.dexterity), (c.partner.strength, c.partner.dexterity)} == {(18,8),(8,18)} and c.figure.strength == 18),
    ):
        build, fights = grids.GRIDS[grid]
        picks += [c for c in build(fights) if pred(c)]
    return picks

if __name__ == "__main__":
    work = [(c, e) for c in cells() for e in (False, True)]
    with Pool(4) as pool:
        rows = pool.map(evaluate, work, chunksize=1)
    for r in rows:
        n = r["fights"]
        print(f"{r['grid']:7} {r['variant']:5} F STR{r['figure_strength']}/DEX{r['figure_dexterity']} {r['figure_weapon']} {r['figure_armour']:13} v P STR{r['partner_strength']}/DEX{r['partner_dexterity']} {r['partner_armour']:13} enc={str(r['encumbered']):5} "
              f"W {r['wins']/n:5.1%} L {r['losses']/n:5.1%} U {r['unfinished']/n:5.1%} turns {r['turns_sum']/n:6.1f}")
