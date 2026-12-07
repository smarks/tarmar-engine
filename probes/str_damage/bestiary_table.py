"""What each variant would do to bestiary creatures if natural attacks took it.

The probes' default keeps natural attacks out (variants.py); this table measures
the alternative. For every creature in tarmar-studio's bestiary fixture whose
natural attack the studio's pass 1 seats (``figures.natural_attack``): its STR,
its attack, and the exact E[damage of an ordinary hit] against leather (2 stops)
and plate (5 stops; halved for a Heavy class), today and with each variant's
bonus. Under F a Piercing natural attack would take the larger of the creature's
STR and DEX steps (finesse), as a Piercing weapon does.

usage: bestiary_table.py OUT.csv  (prints a summary)
"""

from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))

import figures  # noqa: E402
import variants  # noqa: E402
from tarmar_engine import combat_math  # noqa: E402
from tarmar_engine import resolution as combat  # noqa: E402

TARGETS = {"leather": ("Light", 2), "plate": ("Heavy", 5)}


def main() -> None:
    rows = []
    every_strength = []
    for name, fields in sorted(figures.beasts().items()):
        every_strength.append(fields["strength"])
        attack = figures.natural_attack(fields)
        if attack is None:
            continue
        row = {"beast": name, "strength": fields["strength"], "attack": attack.name, "weapon_class": attack.weapon_class, "damage": attack.damage}
        for variant in variants.VARIANTS:
            bonus = variants.weapon_damage_bonus(
                variant, fields["strength"], fields["dexterity"], attack.weapon_class
            )
            expression = variants.adjusted_expression(attack.damage, bonus)
            row[f"{variant}_bonus"] = bonus
            for target, (tier, stops) in TARGETS.items():
                applied = combat.applied_armour_stops(stops, attack.weapon_class, tier)
                row[f"{variant}_vs_{target}"] = round(combat_math.expected_damage(expression, applied), 3)
        rows.append(row)
    output = Path(sys.argv[1])
    with output.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"bestiary: {len(every_strength)} creatures; STR <=13: {sum(s <= 13 for s in every_strength)}, "
          f"14-17: {sum(14 <= s <= 17 for s in every_strength)}, 18+: {sum(s >= 18 for s in every_strength)}, "
          f"30+: {sum(s >= 30 for s in every_strength)}")
    print(f"seated by pass 1: {len(rows)} -> {output}")
    for variant in variants.VARIANTS:
        for target in TARGETS:
            today = [row[f"today_vs_{target}"] for row in rows]
            changed = [row[f"{variant}_vs_{target}"] for row in rows]
            gained = sum(1 for before, after in zip(today, changed, strict=True) if after > before)
            print(f"  {variant:8} vs {target:7}: mean E[ordinary hit] {statistics.mean(changed):5.2f} "
                  f"(today {statistics.mean(today):5.2f}); creatures gaining {gained}; "
                  f"median gain among them {statistics.median([a - b for a, b in zip(changed, today, strict=True) if a > b] or [0]):4.2f}")
    strong = [row for row in rows if row["strength"] >= 18]
    print(f"  STR 18+ creatures seated: {len(strong)}; today vs leather mean {statistics.mean(r['today_vs_leather'] for r in strong):.2f}, "
          f"A {statistics.mean(r['full_vs_leather'] for r in strong):.2f}, B {statistics.mean(r['half_vs_leather'] for r in strong):.2f}")


if __name__ == "__main__":
    main()
