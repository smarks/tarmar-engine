"""Encumbered reruns of the longbow and light-crossbow cells at STR 12 and 18.

Written by the reviewer (Opuslantern); copied here with its paths made relative.

usage: enc_missile.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import encumbered as E
from multiprocessing import Pool
def cells():
    build, fights = E.grids.GRIDS["missile"]
    return [c for c in build(fights) if c.figure.weapon in ("longbow", "light_crossbow") and c.figure.strength in (12, 18)
            and (c.variant, c.missile_policy) in (("today", "bows_and_slings"), ("full", "bows_and_slings"))]
if __name__ == "__main__":
    work = [(c, e) for c in cells() for e in (False, True)]
    with Pool(4) as pool:
        rows = pool.map(E.evaluate, work, chunksize=1)
    for r in rows:
        n = r["fights"]
        print(f"{r['variant']:5} {r['figure_weapon']:14} STR {r['figure_strength']} enc={str(r['encumbered']):5} W {r['wins']/n:5.1%} L {r['losses']/n:5.1%} U {r['unfinished']/n:5.1%} turns {r['turns_sum']/n:5.1f}")
