# Strength added to weapon damage: effects on play

Opusmarrow, 2026-12-06; revised the same day after Opuslantern's review. Variant E and the plate DEX check added the same day by Opusthimble (§6). Probe only; no engine, studio or canon change.

## Summary

**Headline:** under A to D, STR 8–13 changes nothing. The attribute modifier is flat 0 there, so those four only reward STR 14 and up. E, added later, reads DEX's ladder instead and moves every score but 10 and 11. A penalises STR 7 and below and B penalises STR 6 and below; C and D penalise nobody. STR 6 is the only score below 8 the fight grids use. A and C are the same rule for every score of 8 or more (40 replayed cells matched fight for fight), and so are B and D (all 192 mirror cells with both sides at STR 8+ matched).

**Variant A (full modifier, up to +5)** roughly doubles a strong fighter's damage:
- A STR 18 broadsword's ordinary hit goes from 5.0 to 10.0 against leather, and from 2.28 to 7.0 against plate.
- STR 18 against STR 12 goes from 70% to 87% wins.
- Fights where both sides are STR 15–18, in leather, go from 31 turns to 17.
- A STR 18 shortsword wins 87% against a STR 12 broadsword, as often as a two-handed weapon does today.
- A STR 18 dagger does 2.27 damage per swing against leather, more than a broadsword does today (2.14).
- Plate's edge at STR 18 falls from 93% to 86%.
- A STR 18 figure's odds against a Tiger go from 19% to 49%.

**Variant B (half the modifier, rounded toward zero, up to +2)** is the moderate version:
- STR 18 against STR 12 goes from 70% to 79%.
- Strong-side fights in leather go from 31 turns to 23.
- Light weapons stay behind heavy ones (STR 18 damage per swing against leather: shortsword 2.54, great sword 4.81).
- Plate keeps 89% at STR 18.
- Bestiary fights move less (Tiger 19% to 32%).
- STR 6 figures lose ground: STR 6 against STR 12 drops from 19% to 14%.

**Variant C (positive side only)** is A for STR 8 and up. It only spares weak figures: STR 6 against STR 12 stays at today's 19%, where A gives 11%.

**Variant D (half of the positive side: `max(0, int(modifier / 2))`)**, played on the whole mirror grid after review, is B in every fight where both sides are STR 8+, and never lowers a weak character's own damage:
- The stronger side's win rate by STR difference: +3 → 62%, +6 → 76%, +9 → 83%, +12 → 87%. Today it is 59/71/79/83%, B 64/77/84/88% and A 67/82/88/92%.
- STR 18 against STR 12: 79%, the same as B.
- STR 6 against 6, 9 and 12: 42%, 28% and 19%, exactly today's numbers.
- Where a STR 6 side meets STR 15 or 18, the strong side's bonus still counts: STR 6 wins 7% against STR 15 (today 9%, B 5%) and 3% against STR 18 (today 5%, B 2%).

**Variant E (DEX's to-hit ladder, `floor((STR − 10) / 2)`, no cap)**, proposed after review and played on every grid (§6). It is the only variant that changes STR 8–13: STR 8–9 lose 1, STR 10–11 get nothing, STR 12–13 gain 1, STR 18 gains 4 and STR 30 gains 10.
- STR 18 against STR 12 goes from 70% to 82% (A 87%, B and D 79%).
- The stronger side's win rate by STR difference: +3 → 66%, +6 → 81%, +9 → 88%, +12 → 91%, within a point of A.
- Mirror fights in leather get shorter even between ordinary figures: STR 12 against 12 goes from 38.1 turns to 30.3, and both sides at STR 15–18 from 31.0 to 18.3 (A 17.1, B and D 23.2).
- A STR 18 shortsword wins 75% against a STR 12 broadsword (today 52%, A 87%, B 71%), though the partner now has +1 too.
- Weak figures lose about as much as under A: STR 6 against STR 12 wins 10% (today 19%, A 11%, within the margin). STR 8 against STR 12 wins 16% (today 27%), a loss no other variant gives, since A to D add nothing at STR 8 or 12.
- Plate's edge at STR 18 falls from 93% to 89%, the same as under B.
- A STR 18 figure's odds against a Tiger go from 19% to 45%.
- The STR 8/DEX 18 build falls hardest: with its dagger it wins 33% against the field (today 59%), and with a broadsword 54% (today 71%).

**Recommendation (made before E was measured): D, half of the positive side.**
- It makes the existing text true: `attributes.md:39` already says STR affects damage, and so does `gm/engine.py:494`.
- It does not double damage or empty out armour, light weapons or the bestiary; in every fight where both sides are STR 8+ it plays out exactly as B.
- D never lowers a weak character's own damage. Against STR 13 or below its results are today's; against STR 15–18 a STR 6 figure wins 7% and 3% instead of 9% and 5%.
- It gives STR a real but bounded role against DEX. With everyone carrying a broadsword, DEX still leads: STR 8/DEX 18 wins 69% against the field and STR 18/DEX 8 wins 42%. With fitting weapons STR already leads head to head today (82% to 18%), while the two extreme builds are level against the field (57% against 59%). D, like B, puts STR 18/DEX 8 ahead against the field: 64% against 60%. Under A the same pair would be 70% against 59%.

**Open choices for Spencer:**
1. Which variant.
2. Missile weapons. The probe default gives the bonus to bows and slings but not crossbows, because a crossbow is spanned by a mechanism. Without it, a STR 18 light crossbow falls from 11% to 5% wins under A; under B and D (8%) the change is inside the ±3.6% margin, so no change was measured. Giving crossbows the bonus too gives 9% under A and 10% under B; giving no missile weapon the bonus drops a STR 18 longbow from 16% to 9% under A.
3. Whether the bonus counts once on a critical, like `damage_mod` does (the probe assumes yes).
4. Whether a beast's natural attack takes it. The probe says no: the bestiary's damage already grows with STR (mean 2.4 at STR 0–7, 5.5 at 18–29, 9.3 at 60+). If it applied, 119 of the 188 creatures the probe could seat would gain a median +5 under A. Under E, which has no cap, 133 would gain and 45 would lose; the Giant Roc (STR 150) would add +70 to its 3d6+1.
5. Bare hands and the Cestus stay on the bare-hand table with no bonus, so STR is not counted twice.
6. The +5 cap. A Laborer's +1 STR is worth +1 damage at every step from 13→14 through 17→18 under A, and nothing at 18→19; under B and D it is worth +1 only at 14→15 and 16→17. A Game Master's STR 30 figure gets the same +5 (A) or +2 (B, D) as STR 18; only its bare hands (1d6+3) and Fatigue keep growing. E has no cap: STR 30 gets +10.

**Found along the way (pre-existing, not caused by any variant):**
- **STR already swings fights through the movement modifier.** The hand-to-hand entry rule "Enemy has lower movement modifier" (`special-combat-situations.md:21`) lets a STR 15 figure (movement modifier +2) force a STR 12 one (0) into hand-to-hand. A STR 15 dagger fighter beats a STR 12 broadsword 94% of the time today, against 6% at STR 12 (500 fights each). Traced over 40 fights (`trace_hth.py`), the STR 15 dagger fighter won 97.5% and the pair spent 90.2% of all turns in hand-to-hand. Inside hand-to-hand the swordsman fights bare-handed: the result depends on his carrying no dagger, because DRAW DAGGER (u) needs one. This is bigger than any damage variant and probably deserves its own issue. I did not file one, since this task was analysis only.
- **Against a Heavy Striking weapon, plate did worse than no armour, and plate's −5 DEX is the cause.** At STR 18 with great swords on both sides, the figure in plate won 48% against a leather-clad partner and the figure in no armour won 59% (at STR 15 with battle axes, 49% against 57%). Replaying the two plate cells under today's rule with plate's DEX penalty set to 0 in the probe only (`plate_dex.py`, 500 fights each, the same seeds; the published cells reproduced the grid's fingerprints) lifted plate to 83.4% at STR 15 and 83.4% at STR 18, well above no armour. Plate's other weaknesses against these weapons (the Heavy Striking Target Number rising only from 14 to 16, plate-cracking halving its 5 stops) leave it ahead of no armour on their own. The check removes the penalty everywhere the engine reads adjusted DEX at once: to-hit, dodge and acting order among them, so it does not say which of those carries the most weight. The original result rests on two cells per STR (each ±4.4%) and survives encumbrance (plate at STR 18 encumbered: 47.8% wins, against 48.2% unencumbered).

**Not measured:**
- Encumbrance across the grids. Spot reruns with the studio's load rules moved no win rate by more than 1.8 points across 18 cells; see §3.
- Shields, Weapon skill, multi-figure fights, spells, terrain.
- How human players would choose differently from the AI policy.
- Variant D outside the mirror grid. Elsewhere D equals B wherever both sides are STR 8+, which covers every other grid.
- For variant E: encumbrance (no spot reruns), the hand-to-hand trace, any fight with a side above STR 18 (where E keeps growing and A to D do not), and natural attacks taking E in a fight (only the exact per-hit numbers in `bestiary.csv`). STR 8 was played only against STR 12.

## Report

### 1. Where things stand today
- Armed damage is `weapon dice + damage_mod − stops` (`attack-rolls.md:136-139`), and exceeding `str_req` "gives no bonus" (`:62-63`).
- STR already enters combat in five ways:
  - the under-strength to-hit penalty;
  - the bare-hand table;
  - Fatigue, through max(DEX, STR);
  - the movement modifier, which also decides who can force hand-to-hand;
  - encumbrance.
- The text already disagrees with the mechanics: `attributes.md:39` and `gm/engine.py:494` say STR affects damage, while `gm/engine.py:985` gives the formula without STR.

### 2. Bonus by STR
| STR | modifier | A | B | C | D | E | bare hands today |
|---|---|---|---|---|---|---|---|
| 3 | −5 | −5 | −2 | 0 | 0 | −4 | 1d6−4 |
| 5 | −3 | −3 | −1 | 0 | 0 | −3 | 1d6−4 |
| 6 | −2 | −2 | −1 | 0 | 0 | −2 | 1d6−4 |
| 7 | −1 | −1 | 0 | 0 | 0 | −2 | 1d6−4 |
| 8–9 | 0 | 0 | 0 | 0 | 0 | −1 | 1d6−4 … 1d6−3 |
| 10–11 | 0 | 0 | 0 | 0 | 0 | 0 | 1d6−3 … 1d6−2 |
| 12–13 | 0 | 0 | 0 | 0 | 0 | +1 | 1d6−2 … 1d6−1 |
| 14 | +1 | +1 | 0 | +1 | 0 | +2 | 1d6−1 |
| 15 | +2 | +2 | +1 | +2 | +1 | +2 | 1d6 |
| 16 | +3 | +3 | +1 | +3 | +1 | +3 | 1d6 |
| 17 | +4 | +4 | +2 | +4 | +2 | +3 | 1d6+1 |
| 18–19 | +5 | +5 | +2 | +5 | +2 | +4 | 1d6+1 |
| 20–30 | +5 | +5 | +2 | +5 | +2 | +5 … +10 | 1d6+1 … 1d6+3 |

D, added after review, is B's half with C's floor: `max(0, int(modifier / 2))`. E, added later still, ignores the modifier table and calls `tarmar_rules.combat.dex_modifier(STR)`, the function that gives DEX's to-hit bonus.

### 3. Method
- **The patch:** `variants.py` wraps `TurnRunner.resolve_attack` and `roll` so the first damage roll uses the STR-adjusted expression. It also wraps the AI's `_attack_forecast` and `_hth_strike_forecast` so the AI scores blows with the same numbers. No engine file is edited.
- **Patch check:** `check_patch.py` pushes 4,000 attacks per case through the real engine. It confirmed:
  - the first damage roll uses the adjusted expression;
  - a critical's later rolls are dice only;
  - bare hands and a Black Bear's bite are untouched;
  - the AI's forecast matches the engine's exact expected damage;
  - the AI's hand-to-hand strike forecast (`_hth_strike_forecast`, added after review) gives a STR 18 dagger 1d6+4 under A, 1d6+1 under B and D, and keeps a broadsword holder's bare hands at the table's 1d6+1 under every variant. The first version of the check did not exercise this function; Opuslantern checked it separately and got the same expressions.
- **Per-hit numbers** are exact, from the engine's own dice distributions.
- **Figures** are built from canon numbers:
  - DEX 12, CON 12, INT 10, WIS 10;
  - Fatigue = CON+WIS+INT+max(DEX,STR)+7, Body = ⌈⅔ Fatigue⌉;
  - armour's DEX penalty and gait limits applied;
  - movement modifier from the attribute modifiers;
  - Weapon skill 0, no shields.
- **Fights** use the AI policy on both sides, end when a side is down, and count as unfinished at 150 turns.
- **Seeds and samples:** every cell uses seeds 0…n−1 through `SeededStubRoller`, the same seeds under every variant, so the variants face the same dice. Fights per cell: mirror 200, armour 500, weapons 500, missile 500, builds 300, beasts 500. That is 500,200 fights, about 67 minutes on 4 processes, plus 60,000 for variant D on the mirror grid after review (about 13 minutes). Variant E added 166,200 fights to the six grids (the regeneration took 89 minutes in all) and 4,800 on the STR 8 grid (§6).
- **Margins:** ± is the 95% margin. Comparisons between variants use the unpaired margin, which is conservative because the variants share seeds.
- **Encumbrance is not in the grids.** Figures move at their unencumbered gaits. Under the canon's load table, which the studio applies:
  - with leather and a broadsword (21 lb), STR 6 is Overloaded, STR 9 Heavy, STR 12 Medium and STR 15–18 Light;
  - plate alone (55 lb) overloads anyone below STR 22, and plate plus any weapon anyone below STR 23.
  
  Spot reruns with the studio's load rules applied to the gaits (`encumbered.py`, `enc_missile.py`, written by Opuslantern) covered 18 cells: the STR 15 dagger, STR 18 against STR 12 broadsword mirrors under today, A and B, the STR 18 plate mirror, the STR 18 great sword in none and in plate, the STR 18/DEX 8 against STR 8/DEX 18 broadsword build under today, A and B, and the longbow and light crossbow at STR 12 and 18 under today and A. No win rate moved by more than 1.8 points, and the missile cells at STR 18 were identical. The script leaves the movement modifier untouched by load, as the studio does (`characters/models.py:2245` `movement_modifier` excludes load; `gait_distances` applies `movement_penalty` separately), and the STR 15 dagger cell came out identical encumbered.

### 4. Damage per hit (exact)
E[damage of an ordinary hit] / P(the hit gets through):

| weapon, STR 18 | today | A | B |
|---|---|---|---|
| dagger vs leather | 1.00 / 50% | 5.50 / 100% | 2.50 / 83% |
| dagger vs plate | 0 / 0% | 2.50 / 83% | 0.50 / 33% |
| shortsword vs plate | 1.56 / 58% | 6.00 / 100% | 3.11 / 83% |
| broadsword vs leather | 5.00 / 97% | 10.00 / 100% | 7.00 / 100% |
| broadsword vs plate | 2.28 / 72% | 7.00 / 100% | 4.03 / 92% |
| great sword vs plate | 9.50 / 100% | 14.50 / 100% | 11.50 / 100% |
| halberd vs plate | 5.00 / 97% | 10.00 / 100% | 7.00 / 100% |
| small bow vs plate | 0 / 0% | 2.50 / 83% | 0.50 / 33% |
| light crossbow vs plate (no bonus) | 2.28 / 72% | 2.28 / 72% | 2.28 / 72% |

Damage per swing against leather at STR 18, today / A / B:
- dagger: 0.46 / 2.27 / 1.07
- broadsword: 2.14 / 4.14 / 2.94
- great sword: 4.01 / 6.01 / 4.81

### 5. Fights
Only the mirror grid has a side below STR 8. Every other grid (armour, weapons, missile, builds, beasts) has both sides at STR 8+, where D and B are the same rule, so their B columns are D's numbers too.

**STR difference (mirror grid, both sides 6–18):** the stronger side's win rate.

| STR difference | today | A | B | D |
|---|---|---|---|---|
| +3 | 59% | 67% | 64% | 62% |
| +6 | 71% | 82% | 77% | 76% |
| +9 | 79% | 88% | 84% | 83% |
| +12 | 83% | 92% | 88% | 87% |

All margins ±1%. D was played after review on all 300 mirror matchups (4 weapons × 3 armours × 25 STR pairs, 200 fights each, the same seeds as the other variants). Its cells with both sides at STR 8+ replayed B fight for fight (192 of 192); the rest differ from B because the STR 6 side keeps its full damage.

**Weak figures (STR 6, modifier −2):** pooled over weapons and armour, the STR 6 side's win rate.

| STR 6 against | today | A | B | C | D |
|---|---|---|---|---|---|
| 6 | 42% | 37% | 40% | 42% | 42% |
| 9 | 28% | 18% | 23% | 28% | 28% |
| 12 | 19% | 11% | 14% | 19% | 19% |
| 15 | 9% | 3% | 5% | 6% | 7% |
| 18 | 5% | 1% | 2% | 2% | 3% |

Margins ±1–2%. Where the other side is STR 13 or below, C and D are today's rule by construction, and the table confirms it.

**Fight length and unfinished share:** both sides STR 15–18, mean turns / unfinished at 150 turns.

| armour | today | A | B and D |
|---|---|---|---|
| none | 18.4 / 0% | 11.9 / 0% | 14.7 / 0% |
| leather | 31.0 / 0% | 17.1 / 0% | 23.2 / 0% |
| plate | 84 / 35% | 70 / 24% | 78 / 32% |

At STR 18 against 18 alone, leather fights go from 35.1 turns to 15.6 under A and 23.7 under B and D.

- Dagger mirrors in plate stay stand-offs: 98% unfinished today, 86% under A.
- Under A and B, unfinished fights rise in some cells with a STR 6 side, for two different reasons:
  - **Leather, dagger:** all leather dagger mirrors go from 131 unfinished fights today to 316 under A (226 under B; D stays at today's 2.6%); the cells with a STR 6 side account for 113 → 299. Here the STR 6 side's 1d6−3 (A) mostly cannot get through leather's 2 stops.
  - **Plate, heavy weapons:** in plate mirrors with a STR 6 side, halberd goes 213 → 276 and great sword 89 → 112 under A. The STR 6 side still gets through here (halberd 2d6−2 and great sword 3d6−1 against 2 stops after plate-cracking); the cause of these rises was not isolated.

**Armour worth:** figure against an equal partner in leather, both with broadsword, won / lost.

| figure wears | STR 12 (today and A–D) | STR 18 today | STR 18 A | STR 18 B |
|---|---|---|---|---|
| plate | 86 / 11 | 93 / 7 | 86 / 14 | 89 / 11 |
| no armour | 39 / 61 | 39 / 61 | 50 / 50 | 44 / 56 |

With each side's heaviest fitting weapon (battle axe at STR 15, great sword at STR 18), plate is about even at STR 15–18 (48–51% wins, each cell ±4.4%), whatever the variant.

**Weapon choice:** win rate against a STR 12 broadsword, in leather, figure at STR 18.

| weapon | today | A | B |
|---|---|---|---|
| shortsword | 52% | 87% | 71% |
| broadsword | 62% | 89% | 79% |
| great sword | 90% | 97% | 93% |

- In plate, a STR 18 dagger goes from 0% to 32% under A (9% under B).
- The STR requirement still matters under every variant: a STR 12 figure with a great sword wins 46% in leather under today and A to D, and 41% under E (§6).

**Missile figure** 6 hexes from a broadsword of its own STR, both in leather (wins):

| weapon, STR 18 | today | A | B | A, crossbows too | A, no missiles |
|---|---|---|---|---|---|
| small bow | 2% | 12% | 10% | – | 1% |
| longbow | 16% | 27% | 19% | – | 9% |
| light crossbow | 11% | 5% | 8% | 9% | 5% |

Each cell is 500 fights (±3.6% at these rates). The light crossbow's fall under A (11% → 5%) is a measured change; under B (11% → 8%) it is inside the margin, so B shows no measured change for crossbows.

**STR against DEX:** 26-point builds, round robin in leather, win rate against the field.

| build | broadsword today | A | B | heaviest fitting weapon today | A | B |
|---|---|---|---|---|---|---|
| STR 18/DEX 8 | 32% | 52% | 42% | 57% (great sword) | 70% | 64% |
| STR 8/DEX 18 | 71% | 66% | 69% | 59% (dagger) | 59% | 60% |

- With everyone on a broadsword, DEX stays the stronger stat under A to D. Under E the best broadsword build is STR 12/DEX 14 (61%), not STR 8/DEX 18 (54%); see §6.
- With fitting weapons, the two extreme builds are level against the field today (57% ±2 against 59% ±2), but STR leads where it counts:
  - head to head, the STR 18/DEX 8 great sword beats the STR 8/DEX 18 dagger 82.0% to 17.8% today (89.5% under A, 84.7% under B; both seating orders, 600 fights);
  - the STR-leaning builds (18/8, 16/10, 14/12) average 57%, 59% and 54% today, against 44%, 44% and 59% for the DEX-leaning builds (12/14, 10/16, 8/18).
- Under B with fitting weapons, STR 18/DEX 8 (64%) overtakes STR 8/DEX 18 (60%); under A the gap is 70% against 59%. So "DEX stays stronger" holds only when everyone carries a broadsword.

**Bestiary:** a STR 18 broadsword figure in leather (natural attacks take no bonus).

| creature | today | A | B |
|---|---|---|---|
| Gray Wolf | 88% | 96% | 93% |
| Black Bear | 49% | 83% | 70% |
| Lion | 23% | 50% | 34% |
| Tiger | 19% | 49% | 32% |

### 6. Variant E: DEX's ladder
Proposed after review: Strength's damage bonus uses the same ladder as DEX's to-hit bonus, `floor((STR − 10) / 2)`. The probe calls `tarmar_rules.combat.dex_modifier(STR)` rather than copying the formula, so it reads no attribute modifier table: there is no flat band at 8–13 and no cap at 18 (§2). The wiring is A to D's: melee and thrown weapons in hand, bows and slings but not crossbows, never bare hands or natural attacks, counted once on a critical. `check_patch.py` passes for E; for example a STR 18 broadsword rolls 2d6+4, a STR 5 shortsword 2d6−4, a STR 18 light crossbow 2d6, and a STR 18 dagger's hand-to-hand forecast is 1d6+3.

**How it was played.** E is one of the main variants in `grids.py`, so it was played in every cell of every grid (and under all three missile policies), with the same seeds. Regenerating the grids with `run_all.sh` left every committed row of today, A, B and C unchanged, fingerprints included: the diff on `results/` adds rows and nothing else (in `bestiary.csv` it adds three columns, and the old columns match value for value). D's `mirror_half_floor.csv` holds no E cell and was not rerun. The mirror grid has no STR 8, so a small grid, `mirror_str8`, plays STR 8 against STR 12 on the mirror's four weapons and three armours, today and E, 200 fights a cell. A to D give neither side a bonus there.

E matches A at STR 15 and 16 (+2, +3), so a cell whose only figure with a bonus is STR 15 replays A's fights exactly; the beast rows at STR 15 show it.

**Damage per hit, STR 18 (exact).** E[damage of an ordinary hit] / P(the hit gets through):

| weapon, STR 18 | today | A | B | E |
|---|---|---|---|---|
| dagger vs leather | 1.00 / 50% | 5.50 / 100% | 2.50 / 83% | 4.50 / 100% |
| dagger vs plate | 0 / 0% | 2.50 / 83% | 0.50 / 33% | 1.67 / 67% |
| shortsword vs plate | 1.56 / 58% | 6.00 / 100% | 3.11 / 83% | 5.00 / 97% |
| broadsword vs leather | 5.00 / 97% | 10.00 / 100% | 7.00 / 100% | 9.00 / 100% |
| broadsword vs plate | 2.28 / 72% | 7.00 / 100% | 4.03 / 92% | 6.00 / 100% |
| great sword vs plate | 9.50 / 100% | 14.50 / 100% | 11.50 / 100% | 13.50 / 100% |

Damage per swing against leather at STR 18, today / A / B / E: dagger 0.46 / 2.27 / 1.07 / 1.87; broadsword 2.14 / 4.14 / 2.94 / 3.74; great sword 4.01 / 6.01 / 4.81 / 5.61. Unlike A, E leaves a STR 18 dagger below today's broadsword (1.87 against 2.14). At STR 12, where A to D add nothing, E's +1 lifts a broadsword from 2.14 to 2.54.

**STR difference (mirror grid):** the stronger side's win rate.

| STR difference | today | A | B | D | E |
|---|---|---|---|---|---|
| +3 | 59% | 67% | 64% | 62% | 66% |
| +6 | 71% | 82% | 77% | 76% | 81% |
| +9 | 79% | 88% | 84% | 83% | 88% |
| +12 | 83% | 92% | 88% | 87% | 91% |

All margins ±1%. E's bonus is a point below A's at STR 17–18, but it also takes 1 from STR 9 and adds 1 at STR 12, so a gap in the middle of the range counts for more than under A: STR 12 against STR 9 wins 71% under E and 60% under A to D. STR 18 against STR 12 wins 82% (today 70%, A 87%, B and D 79%); STR 18 against STR 15, 68% (today 57%, A 72%).

**Weak figures:** the weaker side's win rate, pooled over weapons and armour.

| STR figure against | today | A | B | D | E |
|---|---|---|---|---|---|
| 6 against 6 | 42% | 37% | 40% | 42% | 37% |
| 6 against 9 | 28% | 18% | 23% | 28% | 21% |
| 6 against 12 | 19% | 11% | 14% | 19% | 10% |
| 6 against 15 | 9% | 3% | 5% | 7% | 3% |
| 6 against 18 | 5% | 1% | 2% | 3% | 1% |
| 8 against 12 | 27% | 27% | 27% | 27% | 16% |

Margins ±1–2%. The STR 8 row is the `mirror_str8` grid (12 cells, 2,400 fights per variant); its A to D entries are today's rule by construction, not separate runs. The largest single drop is the dagger: in no armour a STR 8 dagger wins 52% against a STR 12 dagger today and 14% under E, since 1d6−1 against 1d6−1 becomes 1d6−2 against 1d6. STR 8 against STR 12 in plate with daggers is 0% under both.

**Fight length:** both sides at the same STR band, mean turns / unfinished at 150 turns, pooled over weapons.

| armour | STR 12 v 12 today (and A–D) | E | STR 15–18 today | A | B and D | E | STR 18 v 18 today | A | B and D | E |
|---|---|---|---|---|---|---|---|---|---|---|
| none | 21.5 / 0% | 18.5 / 0% | 18.4 / 0% | 11.9 / 0% | 14.7 / 0% | 12.5 / 0% | 20.0 / 0% | 10.9 / 0% | 14.7 / 0% | 12.0 / 0% |
| leather | 38.1 / 0% | 30.3 / 0% | 31.0 / 0% | 17.1 / 0% | 23.2 / 0% | 18.3 / 0% | 35.1 / 0.1% | 15.6 / 0% | 23.7 / 0% | 17.6 / 0% |
| plate | 86 / 35% | 82 / 33% | 84 / 35% | 70 / 24% | 78 / 32% | 72 / 27% | 84 / 34% | 65 / 20% | 76 / 31% | 69 / 25% |

Unfinished leather dagger mirrors rise further under E than under A: 411 fights against 131 today and 316 under A, every one of them in a cell with a side below STR 10, where E's −1 or −2 leaves a dagger hard pressed to get through leather's 2 stops. The cause is the same as A's and was not traced further.

**Armour worth:** figure against an equal partner in leather, both with broadsword, won / lost.

| figure wears | STR 12 today (and A–D) | STR 12 E | STR 18 today | A | B | E |
|---|---|---|---|---|---|---|
| plate | 86 / 11 | 87 / 12 | 93 / 7 | 86 / 14 | 89 / 11 | 89 / 11 |
| no armour | 39 / 61 | 42 / 58 | 39 / 61 | 50 / 50 | 44 / 56 | 48 / 52 |

With each side's heaviest fitting weapon, plate wins 51% at STR 15 and at STR 18 under E (today 49% and 48%). At STR 9, where E alone takes a point off the rapier, armour turns more fights into stand-offs: plate's unfinished share goes from 78% to 88% and chainmail's from 24% to 42%.

**Weapon choice:** win rate against a STR 12 broadsword, in leather, figure at STR 18. Under E the STR 12 partner has +1 as well.

| weapon | today | A | B | E |
|---|---|---|---|---|
| shortsword | 52% | 87% | 71% | 75% |
| broadsword | 62% | 89% | 79% | 80% |
| great sword | 90% | 97% | 93% | 93% |

- In plate, a STR 18 dagger goes from 0% to 20% under E (A 32%, B 9%).
- A STR 12 figure with a great sword wins 41% in leather under E (46% today), because the partner's broadsword gains the same +1.

**Missile figure** 6 hexes from a broadsword of its own STR, both in leather, STR 18 (wins): small bow 2% today, 10% under E; longbow 16%, 24%; light crossbow 11%, 6%. Giving crossbows the bonus too puts the light crossbow at 10%; giving no missile weapon the bonus drops the longbow to 8%. The light crossbow's fall to 6% is outside the unpaired margin (about ±3.4%), so it is a measured change, as under A. At STR 12 a small bow goes from 2% to 10%, where A to D change nothing. Each cell 500 fights.

**STR against DEX:** 26-point builds, round robin in leather, win rate against the field (±2%).

| build | broadsword today | A | B | E | heaviest fitting weapon today | A | B | E |
|---|---|---|---|---|---|---|---|---|
| STR 18/DEX 8 | 32% | 52% | 42% | 44% | 57% (great sword) | 70% | 64% | 65% |
| STR 16/DEX 10 | 37% | 50% | 42% | 48% | 59% (great sword) | 63% | 59% | 61% |
| STR 14/DEX 12 | 42% | 42% | 38% | 48% | 54% (two-handed sword) | 53% | 52% | 59% |
| STR 13/DEX 13 | 40% | 30% | 36% | 38% | 32% (bastard sword) | 28% | 30% | 36% |
| STR 12/DEX 14 | 62% | 52% | 58% | 61% | 44% (broadsword) | 37% | 40% | 50% |
| STR 10/DEX 16 | 66% | 59% | 64% | 57% | 44% (saber) | 38% | 42% | 39% |
| STR 8/DEX 18 | 71% | 66% | 69% | 54% | 59% (dagger) | 59% | 60% | 33% |

- With everyone on a broadsword, E flattens the field more than any other variant: the builds run from 38% to 61%, and the best is STR 12/DEX 14, not STR 8/DEX 18.
- With fitting weapons, the STR 8/DEX 18 dagger build falls from 59% to 33%: its dagger rolls 1d6−2 against leather's 2 stops. Head to head, the STR 18/DEX 8 great sword beats it 96.8% of the time (today 82.0%, A 89.5%, B 84.7%; both seating orders, 600 fights).

**Bestiary:** a broadsword figure in leather (natural attacks take no bonus).

| creature | STR 12 today (and A–D) | STR 12 E | STR 18 today | A | B | E |
|---|---|---|---|---|---|---|
| Gray Wolf | 74% | 81% | 88% | 96% | 93% | 96% |
| Black Bear | 41% | 51% | 49% | 83% | 70% | 79% |
| Lion | 18% | 23% | 23% | 50% | 34% | 45% |
| Tiger | 14% | 22% | 19% | 49% | 32% | 45% |

At STR 9 E costs the figure ground against the Gray Wolf (35% → 28%, outside the unpaired margin of ±5.7%); the Black Bear's 15% → 11% is inside its margin (±4.2%), so no change was measured there. Each cell 500 fights (±3–4%).

### 7. What the change would touch (not made)
**Engine (smarks/tarmar-engine):**
- `tarmar_engine/engine.py`: `resolve_attack` around 1493–1620; add the term to the first damage roll.
- `tarmar_engine/combat_math.py`: `expected_attack_damage` (380), plus one new helper for the adjusted expression so engine and AI share it.
- `tarmar_engine/policy.py`:
  - `_attack_forecast` (617);
  - `_hth_strike_forecast` (2942; the dagger path at about 2970);
  - `_mean_damage` and `best_weapon` (1618).
- `tarmar_engine/state.py`: a seated STR-damage field on `CombatantState`, filled by the studio from the canon table, 0 for the classic profile.
- `tarmar_engine/spec/combat/action-options/attack-rolls.md`: the engine's copy of the rules page.
- Tests:
  - update `tests/test_rules_drift.py`, `tests/test_combat_math.py`, `tests/test_forecast_fields.py` and `tests/test_engine.py`;
  - the `tests/test_classic_*` files must stay green;
  - new tests for: bonus once on a critical, bare hands and beasts untouched, the missile policy, the floor.

**Studio (tarmar-studio):**
- `characters/attack.py`: `_roll_damage` (174), the modifier at 297/355 and the payload at 430; add a STR term and a log line.
- `static/js/attack-panel.js:91-96`: the damage rows.
- `characters/views/characters.py:892`: the attack panel's weapon list prints each weapon's catalog `damage`, which would no longer be what the character rolls; it feeds the weapon picker at `character_edit.html:852`.
- The sheet's Weapon Damage tile:
  - `characters/templates/characters/character_edit.html:702-706`;
  - `characters/models.py:2504`;
  - `characters/views/characters.py:1984`;
  - `static/js/character-edit.js:1289`, which must repaint when STR changes.
- `character_export/export_utils.py:438`.
- `battle/services.py` `snapshot_character` (about 425–520): seat the term.
- `battle/turn_menu.py:123`: shows the forecast dice; its fixtures `battle/tests/turn-menu-lines.json` will change.
- `gm/engine.py:985`: the damage formula in the Games Master prompt; `:494` already agrees.
- Rules text:
  - `reference/content/public-rules/combat/action-options/attack-rolls.md:62-63` and `:136-139`;
  - `characters/attributes.md:39`;
  - a no-double-count note beside the bare-hand table in `special-combat-situations.md`;
  - `docs/dice-fidelity-audit.md` line A8.
- Tests:
  - `characters/tests/test_attack_service.py`;
  - `characters/tests/test_combat.py:155-162`;
  - `battle/tests/test_combat_math.py`, `battle/tests/test_rules_drift.py`, `battle/tests/test_turn_menu*.py`;
  - `gm/tests.py`;
  - `characters/tests/test_sheet_repaints.py`;
  - end-to-end: `e2e/attack-panel.spec.js`, `e2e/character-sheet-repaints.spec.js`, `e2e/battle-beast-attack.spec.js`.

**Canon (smarks/tarmar-canon):**
- In `skill-rules.json` (or `equipment-rules.json`), a new STR-damage rule block: the fraction, the floor, which weapon classes and missile kinds take it, and natural attacks excluded.
- A rulings entry marked for Spencer.
- It ships in one window with the studio change.

## Commands to regenerate every table
From `/Users/sam/dev/claude/tarmar-engine/str-damage-analysis` (never more than 4 worker processes; run one at a time):
```
.venv/bin/python probes/str_damage/check_patch.py
.venv/bin/python probes/str_damage/run_grid.py mirror /dev/null --fights 50 --check-identity
.venv/bin/python probes/str_damage/damage_tables.py probes/str_damage/results/damage_per_hit.csv
.venv/bin/python probes/str_damage/bestiary_table.py probes/str_damage/results/bestiary.csv
probes/str_damage/run_all.sh        # the six grids into results/*.csv, about 89 min with E
.venv/bin/python probes/str_damage/run_grid.py mirror_half_floor probes/str_damage/results/mirror_half_floor.csv   # variant D, about 13 min
.venv/bin/python probes/str_damage/run_grid.py mirror_str8 probes/str_damage/results/mirror_str8.csv   # STR 8 against 12, today and E, under 1 min
.venv/bin/python probes/str_damage/analyze.py   # every table, as Markdown
.venv/bin/python probes/str_damage/plate_dex.py      # plate with its DEX penalty at 0, 6 cells of 500 fights
.venv/bin/python probes/str_damage/trace_hth.py      # the hand-to-hand trace (40 fights)
.venv/bin/python probes/str_damage/encumbered.py     # encumbered reruns, 10 cells
.venv/bin/python probes/str_damage/enc_missile.py    # encumbered reruns, 8 missile cells
```
To regenerate one grid: `.venv/bin/python probes/str_damage/run_grid.py <beasts|missile|armour|weapons|builds|mirror|mirror_half_floor|mirror_str8> probes/str_damage/results/<name>.csv`. To print selected tables: `analyze.py ladder damage_per_hit per_swing mirror mirror_str8 armour weapons missile builds beasts`. The B-and-D identity on the mirror grid is checked by comparing the `fingerprint` column of `results/mirror.csv` (variant `half`) with `results/mirror_half_floor.csv` for cells whose two STRs are both 8 or more.

`trace_hth.py`, `encumbered.py` and `enc_missile.py` were written by Opuslantern during review and copied in with their paths made relative.

No Ollama model was loaded or called, and the simulations never ran more than 4 worker processes.
