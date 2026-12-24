# tarmar-engine

The shared Tarmar turn engine: the six-phase battle loop (initiative, movement,
attacks, injury, spells) with its action catalog, combat math, spell
definitions, and the utility AI policy — pure Python, no Django anywhere in
the import chain.

Seeded from tarmar-studio's `battle/engine/` (plus `battle/spells.py` and
`battle/policy.py`) in tarmar-studio #240 milestone 1, as a clean copy taken
at tarmar-studio commit `98d80213` with imports repointed at the shared
packages; the git history of these mechanics up to that point lives in the
tarmar-studio repo.

## Rules profiles

Structural mechanics are governed by **rules profiles** (`tarmar_engine.profile`,
tarmar-studio #240 milestone 2) — melee's proven `Ruleset` seam ported up a
level, from resolution mechanics to turn structure. A `RulesProfile` bundles
six areas, each a small swappable component:

| Area | Seam | Tarmar default | Melee-style variant (structure only) |
|---|---|---|---|
| Turn structure | `RulesProfile.phases` / `run_turn` | the six-phase `TurnRunner` | melee's four-phase turn (movement, adjDX-ordered attacks, forced retreats, end of turn), run by the classic profile |
| Resolution | `resolution_policy.ResolutionPolicy` | d20 roll-over vs the TN matrix (`tarmar-rules`, unchanged) | classic 3d6 roll-under adjDX; four dice vs dodge (missiles) / defend (melee); the p.10 special totals |
| Option catalog | `options.OptionCatalog` | the lettered `actions.py` tables, gait movement caps | melee's taxonomy: contexts, fraction-of-MA caps, attack/dodge/defend/cast flags |
| Facing/engagement | `engagement.EngagementRules` | size-band thresholds, multi-hex auto-engage | one-directional front-hex engagement; downed figures engage no one; large figures need two engagers |
| Forced retreat | `retreat.ForcedRetreatRules` | dealt-and-untouched pushes the chosen target; blocked victim saves 3d6 ≤ DEX | per-target push entitlements armed by melee damage only, spent per push, optional advance, no save |
| Reactions to injury | `reactions.InjuryReactions` | pools ≤ 0 fell; deep-below-zero survival saves | hit-count wound/knockdown thresholds and pool death lines — **all injected**, no rulebook numbers |
| Grapple/HTH | `profile.GrappleRules` | movement lock, grappled/grappler vocabularies, HTH +4 | the full classic HTH pile machinery (`classic.state._HthMixin`, milestone 4) |
| Reactions data | `reactions.HitCountReactions` thresholds | — | `classic.data.classic_reactions()`: 5+ hits wound (-2 DX), 8+ knock down, ST 0 fells, ST -1 kills, ST ≤ 3 lasting -3 |

Arc classification is deliberately **shared, not profiled**: both games split
the six directions front/side/rear identically and award +2 side / +4 rear,
so `hexes.arc_of` serves every profile.

`profile.TARMAR` is the default everywhere (`run_turn` without a profile is
the Tarmar profile, bit-for-bit — the milestone-1 suite passes unchanged).

### The classic Melee profile (milestone 3)

`get_profile("classic-melee")` lazily loads `tarmar_engine.classic` — the
**segregated** subpackage holding everything SJG-derived: the rulebook data
(`classic/data.py` — weapon/armor/shield tables, Section III constants,
injury thresholds, the special to-hit and spell-cast totals — beside the
`classic/spells.py` Wizard spell catalog) and the classic combat machinery
ported from the melee project's engine (figure, arena, facing, ruleset,
`classic.state.GameState`, and — since milestone 4, when melee itself became
a consumer of this package — hand-to-hand piles, the shield rush, the
combat-phase general disengage, practice bouts, Section IX experience, and
the prose narrative layer). The profile wires the
shared melee-structure seam components with those numbers, resolves by
`ClassicResolution` (3d6 roll-under), and its `run_turn` drives the classic
`GameState` through the four-phase turn.

Its acceptance bar is the rulebook's nine-turn Combat Example, imported
verbatim from melee (`tests/test_combat_example.py` — expectations untouched,
only imports adapted), plus melee's facing/retreat/reaction edge-case tests.
Watch it run:

```bash
uv run pytest tests/test_combat_example.py -v
```

Per the unification plan's copyright note, no Tarmar-canon module imports the
classic subpackage (a guard test enforces it); the classic data never leaks
into the shared mechanics.

### The classic spell layer (milestone 5)

Since milestone 5 the SPELL layer (TFT: Wizard) lives here natively, under
Spencer's spell-canon ruling: **Tarmar's magic.md-faithful magic stays canon
for the Tarmar profile** (`tarmar_engine/spells.py`, untouched), and **the
14-spell classic Wizard suite is classic-profile-only** — ported verbatim
from melee into the segregated subpackage. `classic/spells.py` carries the
catalog (IQ tiers, ST costs, durations, heavy-target variants, every number
cited against the reference text); the cast flow (target legality, the
declare/resolve queue, missile-spell line-of-flight, dodging's four-dice
shift, fizzles, lasting-spell bookkeeping and expiry) fills the spell hooks
milestone 4 installed (`_pending_casts`/`spell_results`, `_resolve_cast`,
`_expire_active_spells`, `Figure.SPELL_CATALOG` — now bound to the classic
catalog by default); `Ruleset` gains melee's `resolve_spell` composition
method and its mutation hooks; the spell narrations join
`classic/narrative.py`. Melee's spell/wizard tests ride along verbatim
(`tests/test_classic_spells.py`, `test_classic_spell_batch.py`,
`test_classic_staff.py`, `test_classic_wizard_weapons.py`).

### Snapshotting a classic battle

Both state types now carry the same snapshot contract, so a consumer that
serves battles out of a database can hold either profile's state:

```python
snapshot = game.to_dict()  # JSON-safe; store it
game = GameState.from_dict(snapshot)  # resumes exactly, dice included
```

`classic/persistence.py` (ported from melee's `board/persistence.py`, trimmed
to the engine) round-trips the arena, the ruleset identity, the turn and
initiative-selection state, the log, the dropped weapons, the queued attacks
AND casts, and every figure — gear from the catalogs by name, a monster's
ad-hoc weapon or hide by value, the wizard's identity and lasting-spell
records intact. Drift guards assert the persisted key set equals the
dataclass field set for `Figure`, `PendingAttack` and `PendingCast`, and that
every `GameState` attribute is either serialized or in the documented
omission set.

The one departure from melee's save/load: **the dice stream round-trips too**
— the scripted queue and the RNG state both — so a restored battle draws the
same future rolls. Melee restarted the stream on each load; turn rewind,
deterministic resume, and validating a remote player's choice against a
replay of the option menu all need it not to. The write-only audit trails
(`spell_results`, `damage_events`, `applied_results`) are deliberately left
out; the rules never read them back and `end_turn` clears them.

### Deciding a classic turn

A classic turn can now be *shown* before it is *taken* — what a database-backed
UI needs, and what melee's board never had to separate. `classic/policy.py`
splits the decision three ways, over the classic heuristics ported into
`classic/ai.py` from melee's `engine/ai.py`:

```python
from tarmar_engine.classic import policy

decision = policy.choose_option(game, figure)  # pure: the scored menu + a pick
policy.enact(game, figure, decision.chosen)  # or enact a *player's* pick
policy.declare_attacks(game)  # combat phase, after everyone moved
```

`Candidate`/`Decision` are the **shared** types from `tarmar_engine.policy`, so
one menu payload serves both profiles; `Candidate.target_id` therefore admits
either profile's identifier (Tarmar's int combatant id, classic's string
`uid`). Scores are thin on purpose — melee's AI is a decision tree, not a
scorer, so the pick carries the tactic that produced it and the alternatives
come back at zero rather than with invented numbers.

`ClassicMeleeProfile.run_turn` accepts either shape of `choose_option`: return
a `Candidate` and the runner enacts it; drive the game's verbs yourself and
return `None` (melee's board, and the mechanics tests). Attacks are declared
between selection and resolution either way, so a blow is aimed at where its
target actually stands.

**A behavioural difference worth naming:** enacting an option lets the *engine*
derive the movement and facing, as the Tarmar engine already does. Melee's own
board instead lets a human click the destination hex.

### Choosing a classic *spell*

Deciding the turn left one thing still the AI's private business: **which
spell**. The menu offered a bare `CAST` option, and the combat phase re-derived
the spell from the heuristics — so a cast chosen by anyone but the AI was
silently overruled. The menu now names the spell:

```python
for candidate in policy.menu(game, wizard):
    candidate.letter, candidate.spell_key, candidate.target_id
    # "cast", "magic_fist", "dummy"   <- one entry per castable spell

policy.enact(game, wizard, chosen)  # records the declaration
policy.declare_attacks(game)  # queues the spell that was declared
```

Each entry comes from `GameState.spell_targets` — the engine's single source
for what a spell may be aimed at — so nothing is offered that `queue_spell`
would reject, and a caster with nothing castable is offered no `CAST` at all
rather than an option that dead-ends.

The choice is *recorded* on the figure (`declared_spell_id` /
`declared_spell_target`, per-turn like every other declaration) rather than
queued on the spot, because melee declares attacks only once every figure has
moved. A declaration that has since gone illegal — the target felled, the ST
spent — stands the caster down, which is what melee already did when its own
re-derivation came back empty.

**Affordability is the rules' bound, not the AI's.** `ai.CAST_RESERVE_ST` is a
tactic knob: the AI keeps ST back because the pool is also its hit points. A
menu shown to a player applies no reserve, since the rules let a cast take a
wizard to 0 ST — hiding a legal cast behind the AI's caution would offer less
than the queue accepts. `ai.cast_st_for` is the one affordability rule both
read.

## The battle-rules pass (v0.9.5)

tarmar-studio #776–#826 (and #867's agreement rule) held the Tarmar profile
to its rules pages. A v0.9.4 snapshot still loads. **An adapter that fills
none of the new fields does not play as before**: these changes take effect
on the default path, with no field set:

- bare-handed figures have no plain attack (`j`/`b`); they fight through
  HTH (`t`), which needs an entry condition, except that two bare-handed
  figures, or an enemy closing on you, enter it by agreement (#815, #823,
  #867). Inside hand-to-hand only a partner using bare hands or a dagger
  strikes at +4; an armed partner keeps its weapon at its normal bonus,
  and whether it must drop to `t` is carried to tarmar-studio #867 (since
  ruled: inside hand-to-hand the menu is the HTH table, see "The
  hand-to-hand menu and placed moves" below);
- an engaged figure holding a bow gets One Last Shot (`l`), not a bow-club
  `j` (#776, #815);
- ATTEMPT HTH (`o`) is offered only when an entry condition holds (#823),
  and never at an enemy already in a hold, which the grapple refuses
  (`target_held`, tarmar-engine #60);
- a forced retreat pushes into any clear hex, the save only when none is
  clear (#779); a push needs damage past the armour, never a spell (#813);
- the injury band applies to initiative and the retreat save (#817);
- a critical adds the damage modifier once (#824);
- a dropped weapon lies in its hex and the figure picks it up (`q`) (#780);
- a second fumble on a stressed weapon breaks it whatever the roll (#814);
- off-balance is spent by the next action, whatever it is (#811);
- mana is kept on an ordinary failed cast (#816);
- prone and unarmed enemies do not engage (#820);
- a slower enemy strikes a disengaging figure at the adjDEX gap (#777);
- an unconscious caster's spells end (#826);
- the menu gains yielded movement, DODGE jogs toward a missile threat, and
  DROP is offered (#819).

Pinning 0.9.5 in tarmar-studio (at 4e3aee2) fails 22 of its tests, each
because it pinned one of these changes. 17 are the studio's copies of engine
tests (draw dagger unimplemented, #822; crit expectations, #824; retreat
setups, #813/#779; grapple setups, #823; the engaged archer defending,
#776; the beast and grapple menus, #819/#823). Two control-mode grapple
tests and a dice-fidelity grapple test need an HTH entry condition in
their setup (#823). The dice-fidelity blocked retreat needs its victim
boxed in (#779). The seed-42 golden battle's hash moves: it ends at turn
61, not 143, and its first changed decision is an archer no longer engaged
by a bare-handed figure (#820/#815).

What a consuming game now fills in:

| Field | What it carries |
|---|---|
| `move_run` / `move_sprint` | the gait distances; **0 bars the gait** (chainmail, a Medium load: "Cannot Run or Sprint"). `move_sprint` defaults to 0. |
| `movement_modifier` | movement.md's modifier, read by the HTH entry condition "lower movement modifier" |
| `spare_weapons`, `weapon_skills` | weapons carried but not in hand, and the figure's effective Weapon-skill level with each weapon by `item_id` |
| `spell_mastery` | Spell Mastery level per spell key (a grappled caster renews at 2+, casts at 3+) |
| `WeaponState.hth_usable` | a dagger (HTH strikes, DRAW DAGGER) |
| `WeaponState.double_shot_dex` / `reload_turns` / `quick_reload_*` | missile rates; `tarmar_engine.weapons.missile_rate_from_note` reads them off weapons.md's Notes cell |

The menu (`policy.choose_option`'s candidates) is the legal menu, and gains
keys a manual player can pick: `sprint`, the yielded movers (`a_yield`,
`sprint_yield`, `b_yield`, `c_yield`), `d`, `e`, `l`, `m`, `q`, standalone
`t`, and `u` for a figure in hand-to-hand with a dagger to draw (never a
held one, #102). `run_turn` takes an optional
`choose_retreat` for the pusher's forced-retreat choices.
`tarmar_engine.house_rulings` records every reading the engine makes where a
page is silent, each marked for Spencer.

## Magic mechanics: structure here, numbers injected (v0.9.8)

The magic-mechanics pages are DM-only and this repository is public, so the
engine follows the classic profile's precedent: **all injected, no rulebook
numbers.** `tarmar_engine.magic` holds each mechanic's structure, and every
number and table arrives in a `MagicRules` the caller builds from its own
canon and passes as `TarmarProfile(magic=rules)`. The default profile
(`TARMAR`, `magic=None`) runs exactly as before: no new events and no new
payload keys. (Since v0.9.15 the casting roll's failure totals are injected
too, so the default profile no longer carries them; see "The casting roll's
failure totals" below.) The tests use invented numbers.

| `MagicRules` field | What the engine does with it |
|---|---|
| `casting_success_tiers` (`CastingSuccessTier`: `key`, `label`, `natural_totals`, `effect_bonus`, `mana_refund`) | After a **successful** casting roll, the natural total picks a tier; it is narrated (a `status` event carrying `success_tier`), its refund is paid back before any Control Roll (capped at the cost, pushed mana included), and its bonus adds to the spell's rolled damage or healing. A tier never rescues a failed roll (tarmar-engine #26). |
| `push` (`PushRules`: `control_dice`, `control_attribute`, `penalty_per_mana`, `base_cost_counts_as_invested`, `failure_bands`, `automatic_runaway_totals`, `effect_bonus_per_mana_by_kind`, `max_push_mana` (a secondary cap, `None` for none; Channel supersedes it), `spell_effect_bonus_per_mana`) | Each cast on the menu gains pushed variants (`Candidate.push_mana`, score 0, for a player; the AI does not push), but only for a spell whose kind of rolled effect (`SpellEffectKind`: damage, healing) the rules give a push bonus; a continuing spell is never pushed. In phase 5, after a successful casting roll, a Control Roll is made roll-under against the attribute less the penalty per mana invested and the casting roll's injury and off-balance penalties; a failure's margin picks a `ControlBand` (injected `key`, `label`, `is_runaway`, `spell_takes_effect`, `push_bonus_applies`), and an automatic-Runaway natural total takes the first Runaway band. The pushed mana is paid with the cost (tarmar-engine #27). |
| `channel` (`ChannelRules`: `derivations` by kind-of-magic key, `kind_by_spell`, `default_kind`; each `ChannelDerivation`: `source_skill`, `multiplier`, `offset`) | A caster's Channel for a spell is `multiplier` x a recorded level + `offset`, never below 0, by the derivation for the spell's kind of magic. The level read is the one recorded for the spell being cast (`CombatantState.spell_skill_levels`) when `source_skill` is `None`, or in the named general skill (`CombatantState.skill_levels`) otherwise; an unrecorded level reads as 0. Channel bounds the whole mana of one casting, cost and pushed mana together: the menu drops any cast and any pushed variant past it (the AI takes the best of what remains), the engine raises on a casting past it, and the cast event names it (`channel`, `channel_kind`, and "Channel N" in the message). `PushRules.max_push_mana` still applies beneath it; the tighter holds (tarmar-engine #29). |

To put Push on the AI's menu, drive the turn with
`functools.partial(policy.choose_option, magic=rules)`; with Channel rules
injected, a menu built without them can offer a cast the engine refuses. A
Runaway is flagged (`runaway: True`); with injected Runaway rules its later
turns run too (#30, v0.9.13, below). Borrowing (#28) arrived in v0.9.12 and
Counterspell (#31) in v0.9.14, below.

## The hand-to-hand menu and placed moves (v0.9.9)

Spencer's rulings of 2026-10-09 (tarmar-studio #867, #819, #866), in
tarmar-engine #19 and #20. Both change the default path.

**Inside hand-to-hand the menu is the HTH table** (#19). A figure whose
`hth_with` names an active enemy beside it is offered action-options.md's
Hand-to-Hand Combat table and nothing else, standing or down:
`actions.legal_actions(..., in_hth=True, can_draw_dagger=...)` returns `t`
(bare hands, or the dagger in hand, at +4), `u` when a dagger is carried and
not in hand, `v` DISENGAGE, and `r` for the casts the table allows ("If
hands free or no-gesture spell": no weapon in hand, or Spell Mastery 2). No
`j` at a third enemy beside it (coordinator's ruling under the standing rule
on the issue's open question; Spencer may overrule). Since v0.9.31 (#116) a
figure holding a weapon that is no dagger drops it to strike (t) and is
offered `j` at its partner, at range zero, −4 to hit; until then it had no
`j` at all and punched beside the weapon. Since v0.9.33 what a weapon does
there is its length's to say ("Weapon reach and STEP INSIDE"). Since v0.9.31
too every cast is offered, a weapon in hand dropped, free, for one that needs the hands (the
table now reads "Hands free (a weapon in hand drops, free) or no-gesture
spell"), and `x` SHEATHE WEAPON slings a weapon in hand. The struck figure strikes back at
+4 with no entry condition. `v` outside a
grapple is `TurnRunner.hth_disengage`: 4d6 ≤ effective DEX, stand, step to an
adjacent clear hex, leave hand-to-hand with every partner; a Struggle Free
that succeeds leaves it too. `cast_spell` checks the cast's condition again
when it is cast. A beast keeps its own menu, and a caster in hand-to-hand takes no walk-slow step out of it.

**A candidate may carry a hex** (#20). `Candidate.destination` is an axial
`(q, r)` or `None`; `to_payload()` writes `"destination": [q, r]` only when
one is named, so a candidate without one logs as before.
`tarmar_engine.movement` holds the rule: `placement(state, figure, key)`
says which kind of placed move an option allows, `legal_destinations` lists
the hexes, `refusal` says why a hex is not one.

| Kind | Options | Hex | When |
|---|---|---|---|
| shift | `j`, `k`, `m`, `o`, `r`, `w`, `y` | adjacent, footprint clear, still engaged with every enemy it was engaged with, and since v0.9.33 beside a target it needs there ("A Shift ends beside its target") | Initial Movement |
| step | `n`, `v` (and Struggle Free) | adjacent, footprint clear | Actions |
| gait | `a`, `sprint`, `c`, `d`, `a_yield`, `sprint_yield`, `c_yield` | reached within the gait along a clear path, stopping where it would be engaged | its movement phase |

A figure in hand-to-hand or a grapple has only `v`'s step. A CHARGE goes at
its target and takes no hex. The engine checks the hex when the option is
chosen and again when the move is made; a hex it may not take is refused in
an `info` event (`destination_refused`) and the option makes the move it
makes with none. Leaving an engagement is DISENGAGE's (`n`), so a Shift
that would leave one is refused (coordinator's ruling under the standing
rule; Spencer may overrule). The AI names no hex: its engaged options stand
still, its DROP drops in place, its MOVE, CHARGE and DODGE close on their
target, and its `n`, `v` and Struggle Free leave the step to the engine when
the figure acts, the forecast printing the step it expects. `movement.gait_allowance` is the one jog rule the engine moves
by and the policy prices a charge by (#17). `CombatantState` gains
`chosen_destination`.

**Whom a step away steps from (tarmar-engine #62, v0.9.20).**
`movement.step_away_from(state, actor, letter)` is the figure a step away
(`n` or `v`) with no hex picked steps straight back from, then to either
flank (`movement.step_away_hex`), or `None` when there is nobody: for `n`
the first active enemy beside it in the state's order, for a held figure's
`v` (Struggle Free) its captor, for any other `v` the first active partner
beside it in `hth_with` order. `movement.left_behind(state, actor, letter)`
is the whole list, the one stepped from first: the enemies a DISENGAGE
records in `disengaged_from`, or the partners a break away leaves
hand-to-hand with. Both raise `ValueError` for any other letter.
`TurnRunner.disengage_step` and `TurnRunner.hth_disengage` read
`left_behind` (the list, for `disengaged_from` and `hth_ended`); the
policy's `n` forecast and a held figure's Struggle Free forecast read
`step_away_from`, and its `v` break-away forecast reads `left_behind`. The
engine's `TurnRunner.grapple_struggle_free` still reads the captor from
`grappled_by` directly, which is what the held branch returns. The policy's
private `_hth_partners` is gone. No battle's events change.

## A Game Master's agreement to hand-to-hand (v0.9.10)

"Entering Hand-to-Hand" ends "or they simply agree". The engine reads two
agreements off the board (an enemy closing in, two bare-handed figures);
anything beyond them is a Game Master's ruling the consuming game records
(Spencer's ruling of 2026-10-09 on tarmar-studio #867: "a Game Master marks
a battle, or a pair, as 'HTH by agreement'; players alone still need the
engine's entry condition"). `CombatantState.hth_agreed_with` lists the
enemies a figure may enter hand-to-hand with on that ruling. The agreement
is symmetric: when either figure lists the other, `hth_entry_reason` returns
`combat_math.GAME_MASTER_AGREEMENT` ("a Game Master rules they agree") both
ways, checked after the two read off the board. It is additive: empty, nothing
changes, and `BattleState.to_dict` writes it only when it names someone.

## The engaged cast stands still (v0.9.11)

An engaged cast (`r`) no longer takes the walk-slow step of two hexes that
the disengaged `f` and `h` take in Final Movement (#34): its Move column is
"Shift/still" (action-options.md), so it shifts one hex only to a chosen
hex. The option catalog's cap for `r` is "none".

## Borrowing, numbers injected (v0.9.12)

A caster short of mana may borrow the rest (tarmar-engine #28).
`MagicRules.borrowing` takes a `BorrowingRules`: `debt_dice`,
`debt_attributes` (summed, each `INT` or `WIS`), `penalty_per_debt`,
`failure` (a `BorrowingFailure`: `key`, `label`, `is_runaway`; replaced by
`failure_bands` in v0.9.21, below), `automatic_failure_totals`, `max_debt`
(`None`: Channel alone bounds the casting, so Channel rules must be injected
too) and `refunds_pay_debt_first`.
As with the rest of `tarmar_engine.magic`, every number and label is the
caller's; the tests use invented ones.

- **Menu.** `choose_option(..., magic=rules)` appends a borrowing variant
  (`Candidate.borrow`, score 0, `"borrow": true` in its payload) for each
  cast, and each pushed cast, the actor cannot afford, wherever its
  situation allows a cast, within the debt the cap still allows and within
  the Channel. The rationale names the shortfall and the debt roll's target.
  The AI never borrows.
- **Cast.** A cast chosen with `chosen_borrow` that costs more than the
  pool empties it and adds the shortfall to `CombatantState.debt`, when the
  cast pays (a success, or a failure that loses mana). The cast event
  carries `borrowed` and `debt`. Past the cap, or with no Borrowing rules,
  the engine raises; without the choice the caster lacks the mana as before.
- **Debt roll.** After the spell's aim and effect, whatever became of the
  spell, a `debt` roll is made roll-under against the attributes less the
  penalty per point owed; a natural total on the automatic list fails
  whatever the target. A `status` event carries `debt_roll`, `dice`,
  `natural`, `target`, `debt`, `held` and `automatic`; a failure adds a
  second naming the injected failure (`debt_failure`, `label`, `runaway`).
  The spell stands either way.
- **Refunds.** With `refunds_pay_debt_first`, a tier's refund pays the debt
  before it refills the pool, before the debt roll.
- **Snapshot.** `debt` persists across turns; `BattleState.to_dict` writes
  `debt` and `chosen_borrow` only when set, so a battle without Borrowing
  snapshots as it always has. The caller writes `debt` back to the
  character after the battle.

The readings the engine takes on the page's silences are in
`tarmar_engine.house_rulings` (`debt_roll_after_effect`,
`borrowed_when_the_cast_pays`, `borrowing_counts_toward_channel`,
`ai_never_borrows`, `debt_persists_on_the_combatant`,
`refunds_pay_debt_first`), each marked for Spencer.

## Runaway's later turns, numbers injected (v0.9.13)

A spell whose control is lost feeds on its caster every later turn until it
is anchored again (tarmar-engine #30). `MagicRules.runaway` takes a
`RunawayRules`: `drain_multiplier_of_cost` and `drain_flat` (the drain a
turn is the multiplier x the original cost + the flat amount),
`overflow_pool` (`"body"` or `"fatigue"`), `death_multiplier_of_max`
(`None`: no death line), `self_anchor` and `helper_anchor` (each a
`RollUnderRule`: `dice`, `attribute`), `helper_cost_multiplier_of_cost`,
`helper_failure_catches_helper` and `effect_bonus_per_turn`. Every number
is the caller's; the tests use invented ones. Without it a Runaway is the
payload flag, as before.

- **Where it begins.** The Control Roll's Runaway band and automatic totals,
  a Borrowing failure that is a Runaway, and the casting roll's Runaway
  total (injected through `MagicRules.casting_failure` since v0.9.15) each
  set `CombatantState.runaway` (a `RunawayState`: `spell_key`,
  `original_cost`, pushed mana included, `turns_running`, `caught_from`)
  and emit a `status` event carrying `runaway_begins`, `spell` and
  `original_cost`. A combatant already feeding one keeps it, and an `info`
  event names the one kept (`runaway_kept`).
- **Each later turn.** In phase 2, before the renewals, the drain comes off
  the caster's mana; when the mana is gone a conscious caster falls
  unconscious by the engine's usual collapse, and the rest of the drain,
  and every later turn's, comes off the overflow pool, which may go
  negative. A `status` event carries `runaway_drain`, `spell`, `turn`,
  `drained_mana`, `drained_pool`, `pool`, `pool_left`, `mana`,
  `unconscious` and `effect_bonus_per_turn`. At or past the death line the
  caster dies: a `status` event carrying `runaway_death` (`pool`,
  `pool_left`, `death_line`), then the usual `death` event, and the Runaway
  ends. The spell's effect is not applied again; the turn count and the
  growth per turn are for the caller to narrate.
- **Anchoring.** `choose_option(..., magic=rules)` offers `anchor`
  (`Candidate.anchor_target`, `"anchor_target"` in its payload): to a
  conscious combatant for its own Runaway, which the AI always takes, and
  to any other mage (a spell known or a spell skill recorded, and since
  v0.9.22 a level in the True skill; see "True Magic" below) with the mana
  for the helper's cost, for each living combatant's Runaway, at a score of
  0. The choice is `CombatantState.chosen_anchor`. In phase 5 the anchor is
  a whole action that stands still: a helper pays its cost, then an
  `anchor` roll, roll-under against the injected attribute less the injury
  band and off-balance penalty. Held, the Runaway ends: a continuing spell
  becomes an ordinary active spell of the anchorer, to renew or let lapse,
  and any other spell, its effect already had, simply stops. Failed, it
  runs on, and a failed helper is caught by one of its own when the rules
  say so (one already feeding a Runaway keeps it). A held anchor records
  the turns the Runaway ran in the anchorer's
  `CombatantState.anchored_turns_running` (by spell key). The anchorer's
  next cast of that spell adds `effect_bonus_per_turn` x those turns where
  a tier's bonus is added, and uses the record up. A continuing spell rolls
  no effect, so for it the growth is narrative only, and its record goes
  when the spell leaves the anchorer's active spells. A `status` event
  carries `spell`, `anchor_target`, `helper` (the helper's id, `None` for
  the caster's own), `held`, `anchor_roll`, `target`, `paid`, `mana_left`,
  `caught`, and on a hold `runaway_turns_running`.
- **Snapshot.** `runaway`, `chosen_anchor` and `anchored_turns_running`
  are written only when set, so a battle without Runaway rules snapshots as
  it always has. A death ends the dead combatant's Runaway.

The readings on the page's silences are in `tarmar_engine.house_rulings`
(`one_runaway_at_a_time`, `runaway_drain_in_renew_phase`,
`runaway_effect_is_narrated_not_reapplied`,
`anchor_takes_casting_penalties`, `ai_anchors_only_itself`,
`anchored_spell_becomes_the_anchorers`), each marked for Spencer.

## Counterspell, numbers injected (v0.9.14)

Any mage may commit mana to counter an enemy caster's spell this turn, and
a countered caster may press the spell again on later turns
(tarmar-engine #31).
`MagicRules.counterspell` takes a `CounterspellRules`: `opposed_dice` and
`opposed_attribute` (`"INT"` or `"WIS"`) for the opposed roll,
`mana_per_bonus` (a side gains 1 per that much mana invested),
`ties_go_to_caster`, and `defender_min_mana` and `defender_max_mana`
(`None`: the purse alone bounds a commitment; Channel does not). Every
number is the caller's; the tests use invented ones. Without it nothing
changes.

- **The counter.** `choose_option(..., magic=rules)` offers `counter`
  (`actions.COUNTER_OPTION`, keyed outside the lettered tables;
  `Candidate.counter_mana`, `"counter_mana"` in its payload, `target_id` the
  caster) to any mage against each enemy that could cast this turn (since
  v0.9.22 a level in the True skill makes a mage too; see "True Magic"
  below), once per commitment it can afford, at a score of 0: the AI never
  counters. An enemy could cast when the casts its own menu builds hold one
  it may make this turn: a spell known that is no generic counter, or a True
  cast, within its Channel as its kind of magic counts it (a kind that
  leaves the cost out always fits the cost), and paid for from its purse or,
  with Borrowing rules, within the debt the cap still leaves; or a working it
  may begin that goes off the turn it is begun. A craft standing on it names
  it when its continuation takes the working's last turn and its share can
  be paid (`TrueMagicRules.turns_left`, `TrueMagicRules.share_payable`). One
  that has already chosen an action is named only for a cast, or a craft
  action that takes its working's last turn (tarmar-engine #79, #87: a
  counter against any other figure could only lapse). Nor, with no craft
  standing, is a figure in a grapple (either side) that knows no spell to
  cast at Spell Mastery 3 (`policy.GRAPPLE_CAST_MASTERY`), or a prone figure
  in neither a grapple nor hand-to-hand, whose menu is STAND UP. Hand-to-hand
  itself is not asked: a partner may disengage between the counter's choice
  and the caster's. A counter names a
  caster, not a cast: it is offered whether or not the caster has chosen its action
  yet, so a defender that chooses first counters blind, and it opposes that
  caster's cast this turn whatever its target. The choice is
  `CombatantState.chosen_counter`
  (`(caster id, mana)`). A counter is a whole action that stands still. In
  phase 5 it pays its commitment and sets `CombatantState.counter` (a
  `CounterState`: `caster_id`, `mana_committed`, `declared_turn`), with a
  `status` event carrying `counter_declared`, `caster`, `mana` and
  `mana_left`; a defender short of the mana declares nothing.
- **The opposed roll.** When the caster casts, after its cost is known to
  be payable and before the casting roll, every defender that chose a
  counter against it and has not yet acted declares now, and each declared
  counter opposes: one `roll` event per side with purpose `counter`, each
  side rolling `opposed_dice` + its `opposed_attribute` + the bonus its mana
  buys (the caster's whole casting cost, pushed mana included, less the
  casting roll's injury and off-balance penalties; the defender's
  commitment, less its own injury band). The caster must beat the highest
  defender, ties by `ties_go_to_caster`. A `status` event carries
  `counter_result`, `spell`, `caster_total`, `caster_bonus`, `caster_roll`,
  `defender_totals` (`defender`, `total`, `mana`, `bonus`, `roll` each) and
  `countered`; since v0.9.22, and only with a familiarity bonus injected
  (`CounterspellRules.familiarity_per_level` above 0), also
  `caster_familiarity`, and `familiarity` and `familiarity_source` on each
  `defender_totals` entry (see "True Magic" below). Every declared counter is
  spent either way.
- **Countered.** The spell makes no casting roll (no tier, Control Roll or
  Runaway), and its whole mana is paid, borrowing included, with the debt
  roll after. A `status` event carries `spell_countered`, `spell`,
  `defenders`, `contest_turns`, `mana_left` and the cast's Push, Channel and
  Borrowing keys where those rules are injected. `CombatantState.contest` (a
  `ContestState`: `spell_key`, `target_id`, `defender_ids`, `turns`) stands
  on the caster.
- **Escalation.** A caster whose `contest` is set is offered its casts of
  that spell at that target flagged `escalate` (`"escalate"` in the payload)
  at a score of 0; the AI takes its next best option. Casting it again pays
  again and meets whatever counters the target chose this turn. The contest
  ends, with a `status` event carrying `contest_ended`, `spell`, `reason`
  and `turns`, when the caster chooses anything else (`another_action`, in
  phase 3), when the pressed cast meets no counter (`unopposed`; it then
  casts as an ordinary cast), when the caster gets through (`through`), or
  when the caster falls unconscious (`unconscious`, since v0.9.33).
- **Lapsed.** A counter no cast meets lapses at the end of the Actions
  phase, its mana spent: a `status` event carrying `counter_lapsed`,
  `caster` and `mana`.
- **Snapshot.** `counter`, `contest` and `chosen_counter` are written only
  when set, so a battle without Counterspell rules snapshots as it always
  has.

The readings on the page's silences are in `tarmar_engine.house_rulings`
(`counter_resolves_at_the_cast`, `counter_names_a_caster`,
`ai_neither_counters_nor_escalates`, `committed_mana_is_spent`,
`countered_cast_makes_no_casting_roll`, `contest_ends_on_any_other_action`),
each marked for Spencer.

## The casting roll's failure totals, numbers injected (v0.9.15)

Which natural totals fail a casting roll whatever the caster's attribute,
which failures still spend the spell's mana, and which total starts a
Runaway came from a DM-only page, so they are injected like every other
magic number (tarmar-engine #46). `MagicRules.casting_failure` takes a
`CastingFailureRules`: `fumble_floor` (natural totals at or above it fail
whatever the attribute; at least 1), `mana_lost_totals` (failing totals on
which the mana is spent anyway; default none) and `runaway_total` (the total
that starts a Runaway, `None` for none; it must be a failing total, at or
above the floor, and among the mana-losing totals, since a Runaway's first
drain is paid out of the casting's mana). Every mana-losing total must be at
or above the floor too, so whether a failure spends the mana never depends on
the caster's attribute. Every number is the caller's; the tests use invented
ones.

- **The verdict.** A casting roll succeeds at or under the caster's
  effective attribute and, with `casting_failure` injected, under
  `fumble_floor`. The success tiers, the Control Roll and the spell's
  effect follow a success only, as before.
- **The mana.** A success pays the cast; a failure pays it only on a total
  in `mana_lost_totals`, and borrows only then. Every other failure keeps
  the mana ("no mana spent" in the cast message).
- **The Runaway.** A failing cast whose natural total is `runaway_total`
  begins a Runaway, run on later turns when `MagicRules.runaway` is
  injected too.
- **The estimate (since v0.9.19).** The policy prices a cast by the same
  ceiling the engine judges the roll by (tarmar-engine #47):
  `choose_option(..., magic=rules)` estimates each cast's chance as 3d6 at
  most `magic.casting_success_ceiling(attribute, rules.casting_failure)`,
  the highest natural total that succeeds, and the rationale names the
  fumble floor where it lowers that ceiling.
  `policy.cast_success_chance(attribute, rules.casting_failure)` is that
  chance, for a caller showing a spell's odds to show the same number. The
  engine applies the ceiling to the effective attribute, less the injury
  band and any owed off-balance penalty, and since v0.9.20 so does the menu
  (tarmar-engine #56); a caller passes the effective attribute too.
- **Without it.** With `casting_failure=None`, or no `MagicRules` at all,
  the attribute alone judges the roll, no failure costs mana, and no cast
  starts a Runaway. **This changes the default profile:** before v0.9.15
  `TARMAR` failed the casting roll's top totals, spent the mana on some of
  them and started a Runaway on one, from constants in `engine.py` that are
  now gone. A caller that wants that behaviour injects the numbers from its
  own canon.

The `mana_on_failure` house ruling now states the structure without the
totals (`tarmar_engine.house_rulings`, marked for Spencer).

## A Game Master's lifted magic bounds (v0.9.17)

Spencer's ruling of 2026-10-14 on tarmar-studio #37: a Game Master may lift
Channel, Push's own cap and a counter's commitment bounds for one figure,
each separately, as a recorded ruling on the battle. The consuming game
keeps the record (who, when) and fills `CombatantState.lifted_magic_bounds`
from it, as it fills `hth_agreed_with`; the engine reads it through
`magic.bound_lifted(combatant, bound)`, which raises on a key outside
`magic.LIFTABLE_BOUNDS`. The keys are `magic.CHANNEL` (`"channel"`),
`magic.PUSH_CAP` (`"push_cap"`) and `magic.COUNTER_BOUNDS`
(`"counter_bounds"`). Empty, nothing changes, and `BattleState.to_dict`
writes it only when it lifts something; an older snapshot loads with it
empty.

- **Channel.** The lifted caster's menu keeps a cast past its Channel and
  offers pushes past it, and the AI may choose such a cast;
  `cast_spell` runs it. `ChannelRules.bound_for` is the Channel as the bound
  (`None` when lifted) and `MagicRules.channel_bound(caster, spell,
  borrowing=...)` the bound a casting is held to. A spell the Channel rules
  give no kind is still withheld and refused, lifted or not. A borrowing
  casting stays within the debt cap; where Borrowing has no cap, Channel
  bounds only the shortfall, so the casting may take the caster's mana plus
  its Channel (house reading `lifted_channel_bounds_the_shortfall`, marked
  for Spencer). The menu's push lines name the Channel, and say "past
  Channel N" where a push passes it, and likewise "past the push cap N".
- **Push's cap.** `PushRules.cap(cap_lifted=...)` is the cap a caster is
  held to (`None` when lifted), and `PushRules.within_cap(push_mana,
  cap_lifted=...)` the check `cast_spell` makes;
  `PushRules.push_room(..., cap_lifted=True)` ignores `max_push_mana`; the menu offers pushes up to the Channel (or the purse,
  with Channel lifted too) and `cast_spell` runs them.
- **Counter bounds.** `CounterspellRules.bounds(bounds_lifted=...)` is the
  least and most a defender is held to: lifted, `magic.LIFTED_COUNTER_MINIMUM`
  (0) to the whole purse. `CounterspellRules.commitments(mana,
  bounds_lifted=...)` offers every commitment within them and
  `CounterspellRules.allows(mana, bounds_lifted=...)` is the check
  `declare_counter` makes. A commitment of 0 buys no bonus but still gets a
  full opposed roll, so a lifted mage is offered a counter every turn, even
  with an empty purse (house reading `lifted_counter_minimum_is_zero`,
  marked for Spencer).
- **The flag.** A cast that went past a lifted bound carries
  `"lifted_bounds"` (`magic.LIFTED_BOUNDS_KEY`) in its payload, on the cast
  event and on a countered cast's `spell_countered` event, listing the bounds
  it actually exceeded (`push_cap` before `channel`); it still names its
  Channel (`channel`, `channel_kind`). A counter past its lifted bounds
  carries `"lifted_bounds": ["counter_bounds"]` on its `counter_declared`
  event. Within the bounds, lifted or not, no key is written (house reading
  `lifted_cast_names_its_channel`). The messages are unchanged: narrating the
  ruling is the consuming game's.
- **One answer, on the menu too (v0.9.18).** Which lifted bounds a casting
  or a counter goes past is computed in one place:
  `MagicRules.lifted_bounds_passed(caster, spell, push_mana=0)` for a cast
  (`push_cap` when the push is past Push's own cap, then `channel` when the
  casting's whole mana, `magic.casting_mana(spell, push_mana)`, is past the
  caster's Channel) and `CounterspellRules.lifted_bounds_passed(mana)` for a
  counter. The engine writes its payload from them, and every menu option
  carries the same answer as `Candidate.lifted_bounds` (a tuple, empty for
  every other option; `"lifted_bounds"` in `Candidate.to_payload()` only
  when non-empty), so a caller reads it instead of recomputing it.
- **The ruling is the caller's to word (since v0.9.19).** A menu line names
  the bound it goes past and its value ("past Channel 3", "past the push
  cap 3") and no longer adds "by a Game Master's ruling":
  `policy.PAST_BY_RULING` is gone (tarmar-engine #55). **A caller that
  imported `policy.PAST_BY_RULING` must stop.** As with the event
  messages, saying that a ruling allowed it is the consuming game's, from
  `Candidate.lifted_bounds`, so the engine and the game do not each print
  the fact in their own wording.

## Public answers, so callers need not restate the engine (v0.9.19)

A consuming game that must explain a menu (why a cast is withheld, where a
move ends, whom a charge strikes) asks the engine's own rule, not a copy of
it. Each helper below is what the engine and its policy call themselves.

- **Channel (tarmar-engine #41).** `MagicRules.cast_within_channel(caster,
  spell, push_mana=0, *, borrowing=False)` says whether Channel lets the
  casting's whole mana (`magic.casting_mana`) through: within
  `MagicRules.channel_bound`, so `True` with no Channel rules and for a
  caster a Game Master has lifted Channel for, except a borrowing casting
  where Borrowing has no debt cap, which is held to the caster's mana plus
  its Channel. The debt cap is the caller's own check
  (`BorrowingRules.borrowing_ceiling`; `cast_spell` refuses past it).
  It raises `ChannelUnclassifiedSpell` for a spell the rules give no kind,
  lifted or not, as `channel_for` does. `cast_spell` refuses by it and the
  menu withholds by it; it says nothing of the purse, Push's cap or the
  debt cap.
- **Where a move ends (tarmar-engine #50).**
  `movement.default_approach(state, combatant, option_key, target)` is the
  `Approach` (its `route`, empty for a move that stands, and its end
  `distance`) of the option's default move toward the target: the option
  key to its gait (`movement.option_gait`; MOVE runs, SPRINT sprints,
  CHARGE ATTACK and DODGE jog, a yielded key at its own option's gait), to
  the gait's allowance (`movement.option_allowance`), to
  `movement.approach_route`. `TurnRunner.move_towards_target` walks it and
  the policy prices MOVE, CHARGE ATTACK and DODGE by it. Each raises
  `ValueError` for an option that makes no move toward a target.
  `movement.charge_reaches(approach)` says whether a charge's approach ends
  within `movement.CHARGE_REACH` (1: beside its target), the reach the menu
  prices a charge by; an approach that ends there leaves the charger
  adjacent, which is what `TurnRunner.melee_attack` strikes.
- **Two changes to `TurnRunner.move_towards_target(combatant)` come with
  it.** It no longer takes a `gait` argument (it was only ever passed the
  chosen option's own gait); the gait is always the chosen option's. And it
  raises `ValueError` when the chosen option makes no move toward a target,
  where it used to jog the figure. The turn loop calls it only for a moving
  option, so no battle's events change.
- **Whom a classic attack strikes (tarmar-engine #54).**
  `classic.ai.attack_blow(game, figure)` is the attack
  `classic.ai.queue_attack_for` would declare from where the figure stands,
  without declaring it: an `ai.Blow` naming the `target` and its `kind`
  (`ai.BlowKind.MELEE`, `RANGED` or `HAND_TO_HAND`, the
  `GameState.attack_candidates` field each is drawn from), or `None`. The
  declaration itself now declares from it. `classic.ai.planned_blow(game,
  figure, plan)` asks it after a plan (a CHARGE ATTACK's, say) played on a
  copy of the game, so a pole's two-hex jab, a multi-hex foe reached through
  its footprint, a charge that ends beside a weaker foe and bare hands'
  grapple all come out as the combat phase will declare them; the live game
  is untouched and the target is its own figure. Only that figure's plan is
  played: figures moving later in the turn are where they stand now.

## A classic attack forecast (v0.9.19)

A classic turn menu can say what a blow faces without reading the engine's
private terms (tarmar-engine #23). `GameState.attack_forecast(attacker,
target, option)` returns an `AttackForecast` (`classic.combat`) for a weapon
attack from where both figures stand:

- **To hit.** `needed`, the adjDX `queue_attack` would declare the blow at
  (the same derivation, `_attack_terms`, now serves both: situational
  modifiers, the missile or thrown range penalty, the facing bonus, which a
  missile never takes), with its `to_hit_breakdown`; `dice_count`, 4 against
  a target dodging a missile or thrown weapon or defending against a melee
  blow; `hit_chance`, through `Ruleset.classify_roll` over every total
  (`Ruleset.hit_odds`), so a 3, 4 or 5 always hits and a 16 to 18 always
  misses; and `hit_multipliers`, the chance of a triple, double or plain hit.
- **A hit.** `expected_damage`, the average hits a hit takes off the target's
  ST (`Ruleset.expected_hit_damage`): the weapon's dice, the special totals'
  multipliers, a pole weapon's `extra_dice` in or against a charge (after the
  multiplier), a practice bout's halving, then `armour_stops` (armor, a
  frontal shield, protection, a ready main-gauche's parry), floored at 0 per
  roll.
- **The option.** `option` stands in for the attacker's `current_option`
  where the declaration reads it (a pole's charge terms, a parting shot's
  single arrow), so a menu can forecast an option not yet chosen. Everything
  else is the board's; a charge is forecast from where it ends by asking a
  rehearsed copy of the game (`to_dict`/`from_dict`).
- **Not covered.** Legality (`queue_attack` checks it), the off-hand
  main-gauche jab, a shot's random member of a hand-to-hand pile, and a
  blow that fails to land because its target moved away. A figure with no
  ready weapon, or off the field, raises `IllegalAction`.

The forecast draws no dice and changes nothing. Its tests compare it, for
every attack the existing classic boards declare, with the declared
`PendingAttack` and with `Ruleset.resolve_attack` rolled on every die face.
`classic.data.DIE_FACES` (6) and `tarmar_engine.dice.sum_distribution` are
public alongside it.

## Side labels in the classic narrative (v0.9.19)

A side key is an identifier, not a reader's word: a consumer may key a
teamless figure's side by its own uid, and the narrative printed that key as
if it were a team's name ("Yaria Hawkridge (743) advances", "The 743 hold the
field"; tarmar-engine #25). A figure now carries an optional
`Figure.side_label`, a `classic.figure.SideLabel(name, team)` the consuming
game supplies; give every figure on a side the same one.

- **A team** (`team=True`): a member reads "Ada (Red)" and the win "🏆 The
  Red hold the field — victory!".
- **A side of one** (`team=False`): the label stands for the figure, so it
  is the figure's own name, or whatever the game calls a nameless one ("Side
  3"): "Yaria Hawkridge swings…", "🏆 Yaria Hawkridge holds the field —
  victory!".
- **No label** (the default): every line reads exactly as before, the side
  key in the parens and in the win. The tests pin a duel's lines as v0.9.18
  wrote them.

`narrate_victory(side, label=None)` takes the label directly; the engine's
own victory line passes the winning side's, `GameState.side_label(side)`,
which raises `ValueError` when the side's figures disagree (a label on some
and not others, or two different labels). The label round-trips through
`to_dict`/`from_dict` (`"side_label"`, absent from an older snapshot, which
loads unlabelled). A label name that is blank or has spaces at an end raises
`ValueError`.

## A menu a person can read (v0.9.19)

- **Forecasts as fields** (#22). A menu option that forecasts damage
  carries the figures as `Candidate.forecast`, a frozen
  `policy.Forecast`: `hit_chance` (P(hit) for a d20 attack, P(land) for a
  cast), `damage_expression` (the dice, e.g. `2d6-1`), `armour_stops`,
  `expected_damage` per landed hit, and for a d20 attack `target_number`,
  `bonus` and `winning_faces` (of `resolution.DIE_FACES`; `None` for a cast,
  whose chance comes from 3d6 roll-unders). ATTACK, a CHARGE that reaches,
  MISSILE (a throw of the only hand weapon carried included, though the AI
  scores it 0), ONE LAST SHOT, an HTH strike and a damaging cast carry one,
  and so do the copies made of them (a yielded CHARGE, a borrowing cast, a
  cast in a grapple or in hand-to-hand); every other option carries `None`,
  a pushed cast too. `to_payload()` carries it under `"forecast"`
  (`policy.FORECAST_KEY`) only when present. Each figure is held at the
  precision the rationale prints, the rationale's working is
  `Forecast.working()`, and `Forecast.score` is the product of the printed
  factors, so the prose and the fields cannot disagree. An option's own
  score may be adjusted after its forecast, as its rationale says: a wounded
  beast's caution scales it, and the thrown last hand weapon, a borrowing
  cast and an escalated cast score 0 with their forecasts kept. The HTH
  strike's line now names its winning faces, as every other d20 forecast's
  does.
- **Breaking for callers of the private helpers.** `policy._melee_score`
  and `policy._missile_score` are gone, and `policy._attack_forecast` and
  `policy._hth_strike_forecast` now return `(Forecast, rationale)` rather
  than `(score, rationale)` (the score is `Forecast.score`). tarmar-studio's
  `battle/turn_menu.py` imported them to widen the menu itself; it moves to
  the public every-target menu below in the same bump.
- **Every legal target** (#21). `choose_option(state, actor, magic=...,
  every_target=True)` returns the same `Decision` with each aimed option
  also offered at every other enemy it may be aimed at, right after the AI's
  own target and priced by the same code (score, rationale and
  `forecast`): ATTACK (j) and ONE LAST SHOT (l) at each adjacent enemy
  (j the AI's best first, l lowest id first), CHARGE (b and `b_yield`) at
  each enemy its jog ends beside, MISSILE (f) at each active enemy, nearest
  first, an HTH strike (t, best first) and ATTEMPT HTH (o) at each enemy an
  entry condition admits (o not at one already held, #60), and each
  damaging cast at each active enemy, nearest first (a spell has no range),
  with its pushed, borrowing and escalated variants; a grappled or
  grappling mage's Spell Mastery 3 casts too. `chosen` is the AI's own
  choice, unchanged, and is one of the candidates (by identity), even
  where an option aimed elsewhere scores higher. Without the flag the menu
  is as before. The menu is built twice for it, once for the AI's choice.
  A player's pick at any target is resolved by the engine as always.
  `weapons.throw_leaves_no_hand_weapon` is the policy's own test for a
  MISSILE throw that would leave the figure bare-handed (scored 0 for the
  AI at every target), for a consumer to read rather than copy.

## The indefinite article in narration (v0.9.20)

`combat_math.with_article(word)` is a word with its indefinite article:
"an" before a vowel letter, "a" before any other, whatever the case ("an
Elven bow", "an elf", "a Lucky cast"), and `ValueError` for an empty word
(tarmar-engine #59). The first letter suffices for every weapon, armour,
race and tier name the engine's catalogs and the studio's default canon
held on 2026-10-21; a name opening on a silent "h" or a "you" or "w"
sound ("hour", "unit", "one") would take the wrong one, and so would a
leading digit ("a 8-hex", "an 11-hex"), whose spoken number decides:
that is `hex_span_text`'s numeric form. The second-shot
line ("for an Elven bow"), a casting tier ("is an uncanny cast"), the
classic race floor ("an elf's ST may not begin below 6") and the classic
narrative's weapon lines all read it; `hex_span_text` keeps the numeric
form. tarmar-studio's own `gm.engine._with_article` makes the same choice
and could read this one.

## The menu forecasts the roll the dice make (v0.9.20)

A figure's action rolls lose the injury band (-1 or -2) and an owed
off-balance -2 (the engine's one reading of them, #43), and the menu's
forecasts now take them off as well, so a hurt or off-balance figure is
shown the odds the dice will give rather than better ones (tarmar-engine
#56). **This changes the AI's scores, and some of its choices, wherever a
figure is hurt or off-balance, and wherever a strike in close is on the
menu (below).**

- **A d20 attack.** ATTACK, a CHARGE that reaches, MISSILE, ONE LAST SHOT
  and an HTH strike forecast the bonus the engine rolls with:
  `Forecast.bonus`, the printed `d20 +X`, P(hit) and the winning faces are
  all of the penalised roll, and the rationale names what came off ("to hit
  less 2 injury and 2 off-balance"). DEFEND's threat prices each adjacent
  enemy's swing less that enemy's own penalties.
- **A cast.** P(cast) is the chance under the penalised attribute ("3d6 ≤
  INT 14 less 2 injury and 2 off-balance = 10"), and a targeted spell's
  P(aim) under the penalised DEX less, at a dodging target, the dodge's 4,
  as the engine's aim roll takes it; `Forecast.hit_chance` is their
  product. `policy.action_roll_penalties(actor)` is that reading, public:
  `(injury, off_balance)`, each an amount to subtract, so a caller showing
  a spell's odds passes `cast_success_chance(attribute - injury -
  off_balance, casting_failure)` and shows the menu's number.
- **Breaking away.** DISENGAGE (v) from hand-to-hand prices next turn's
  blows less the injury band only: the break-away spends this turn's
  off-balance.
- **A strike's damage.** An HTH strike's expected damage now counts a
  natural 20's extra damage roll, as the engine rolls it and as every other
  attack's forecast already did: `combat_math.expected_landed_damage(
  expression, stops)`, which `expected_attack_damage` now reads too.
  **The AI strikes in close more often for it.** A strike's score rises (a
  STR 12 figure's bare hands, 1.000 to 1.100 in the test boards), so it
  now beats a defensive buff it lost to, and tarmar-engine #38's armoured
  swordsman at DEX 11, held by a lightly armoured archer, strikes in close
  (0.316) rather than breaking away (0.312) as it did on v0.9.19. Over 100
  seeds that pair stays in hand-to-hand 13.6 turns on average, where
  v0.9.19 broke away after 3.0: the break-away is priced over two turns
  although a figure once free stays free, so it is under-priced whenever
  the weapon outclasses bare hands (tarmar-engine #64; at DEX 10 the pair
  already stayed in on v0.9.19). v0.9.25 prices it over the whole fight it
  opens instead (see "Every offered option plays" below).

An unhurt figure that owes no off-balance reads as before, and scores as
before except for these: a strike in close's expected damage, the
break-away that prices it, and a targeted spell's aim at a dodging target,
which now takes the dodge's 4.

## The gaits' Fatigue costs live with movement (v0.9.20)

`movement.RUN_FATIGUE_COST` (1), `movement.SPRINT_FATIGUE_COST` (6) and
`movement.GAIT_FATIGUE_COSTS` (by gait; walk and jog are free in combat)
now sit beside `movement.MOVEMENT_GAITS` and `movement.gait_allowance`, so
the policy's SPRINT rationale ("for 6 Fatigue") reads the number rather
than restating it (tarmar-engine #58). `engine.py` re-exports all three
under their old names, so no caller changes and no battle's events do.

## The debt roll graded in bands (v0.9.21)

A failed debt roll now lands in a band by how far it missed, as the Control
Roll's failures do (tarmar-engine #74, Spencer's ruling of 2026-11-17).
**`BorrowingRules.failure` and `BorrowingFailure` are gone**:
`BorrowingRules.failure_bands` takes a tuple of `DebtBand`s (`key`, `label`,
`is_runaway`, `lowest_margin`, `highest_margin`, `cost_pool`,
`cost_per_debt`). Every number and label is still the caller's.

**tarmar-studio must move with this release.** It imports
`BorrowingFailure` and builds `BorrowingRules(failure=...)` from its canon,
so this engine's pin bump has to land together with the studio's loader
change and the canon's bands (smarks/tarmar-studio#190), not before them.

- **One band shape, one validator.** `MarginBand` holds what the two rolls'
  bands share (`key`, `label`, `is_runaway`, the margins, `covers`);
  `ControlBand` and `DebtBand` extend it. `magic.validate_margin_bands`
  (contiguous from margin 1, the last and only the last open-ended) and
  `magic.band_for_margin` serve `PushRules` and `BorrowingRules` alike, so
  the two cannot drift. Push behaves exactly as before; one message changes,
  "band ... ends before it starts" now naming the band's `key`.
- **The cost.** A band's `cost_pool` is `"fatigue"`, `"body"` or `None`
  (`CASTER_POOLS`, with `FATIGUE_POOL` and `BODY_POOL`, now declared in
  `tarmar_engine.state` and still importable from `tarmar_engine.magic`; it
  replaces `RUNAWAY_OVERFLOW_POOLS`), and it takes `cost_per_debt` times the
  debt owed at the roll, any refund already applied. It comes off through
  `TurnRunner.apply_pool_cost`, which replaces `apply_fatigue_cost` and
  takes a gait's or a debt band's cost (a gait's events are unchanged), so
  unconsciousness and the survival saves apply as for any other loss. A
  debt cost's roll becomes the caster's fatal chain, so a death that
  follows, even of a caster already down, cites the debt roll.
- **Automatic totals.** A natural total on `automatic_failure_totals` lands
  in the last, open-ended band whatever the margin.
- **Events.** The roll and the `debt_roll` status event are unchanged. A
  failure's second status event carries `debt_failure` (the band's key),
  `label`, `runaway`, and now `cost_pool` and `cost` (`None` and 0 when
  nothing is taken); its message adds ", costing N pool", and the cost
  path's own event follows ("spends N body on the failed debt for ...").
  A Runaway band starts a Runaway as the single failure did.

The reading is recorded as `house_rulings` `debt_roll_graded_bands`.

## Every element has a Missile, Ball and Bolt (v0.9.21)

Every Elemental element (water, fire, lightning, earth, wind) now has a
Missile, Ball and Bolt in the spell catalog, built from one per-tier table
(tarmar-engine #75, Spencer's ruling of 2026-11-17 that an element is
learned tier by tier). The three spells that were already there keep their
keys and stats.

- `spells.ELEMENTS` names the five; `Spell.element` names a spell's element,
  and an Elemental spell must name one while no other spell may.
- `spells.lower_tier(spell)` returns the rung below: `None` at tier 1 or for
  a spell with no element. A ladder with a missing or doubled rung is refused
  when the catalog is built.
- A spell's `damage_pool` is checked against `CASTER_POOLS`.
- `house_rulings` `spell_magnitudes` is stated per tier, and its value keys
  are now `missile`, `ball` and `bolt`.

## True Magic: workings and True casts, numbers injected (v0.9.22)

A caster with a level in the True skill may do two new things
(tarmar-engine #77): **True cast** a catalog spell, instantly, its Channel
derived from the True skill; and **craft a working** over several turns.
`MagicRules.true_magic` takes a `TrueMagicRules`: `channel_kind`,
`skill_label`, `school`, `effects`, `tiers_per_level`, `turns_per_tier`,
`roll_attribute`, `roll_bonus_per_level`, `interruption`, `drain_pool`,
`drain_per_mana` and `lost_drain_per_mana`. Every number, label and key is
the caller's, the True skill's own included; the tests use invented ones.
Without it nothing changes but the spell catalog, which gains five generic
counters (below).

- **What is injected.** `channel_kind` names a key of
  `ChannelRules.derivations` whose `source_skill` is the True skill, so the
  skill's key is written once, in that derivation; `MagicRules` refuses True
  Magic rules without Channel rules, or naming a kind with no derivation or
  one that derives per spell. `MagicRules.true_level(caster)` is the
  caster's level in it (`ChannelDerivation.skill_level`, read off
  `CombatantState.skill_levels`), 0 with no True Magic rules; "may this
  caster True cast or craft" is `true_level(caster) > 0`, asked no other
  way. Each of `effects` is a `WorkingEffect`: `key`, `label`, `kind`
  (`SpellEffectKind.DAMAGE` or `HEALING`, or `None` for an effect the
  engine reports and the Game Master describes), `dice_per_tier`, `pool`,
  `targeted`, `ignores_armour` and `needs_grant`; a narrated effect may be
  neither targeted nor armour-piercing. `interruption` is an
  `InterruptionRules`: `roll` (a `RollUnderRule`), `penalty_per_mana`,
  `failure_bands` (plain `MarginBand`s, checked by
  `validate_margin_bands`) and `automatic_runaway_totals`, which need a
  Runaway band. `lost_drain_per_mana` maps a `magic.CastingEnding`
  (`interrupted`, `abandoned`, `blocked`, `unpaid`, `unconscious`,
  `grappled`, `countered`, `failed`, `stopped`) to a drain per mana; an
  ending with no entry drains nothing, and a key that is no ending is
  refused. Beside them, `CounterspellRules.familiarity_per_level` (default
  0, below).
- **The Channel by kind.** `MagicRules.cast_kind(spell, *, true_cast=False)`
  is the True kind (`channel_kind`) for a True cast or a working and `None`,
  the spell's own kind, for any other casting. `ChannelRules.kind_for`,
  `ChannelRules.channel_for` and `bound_for`, and `MagicRules.channel_for`,
  `channel_bound`, `cast_within_channel` and `lifted_bounds_passed` take a
  `kind`; `None` is today's behaviour, except that on `MagicRules` a working
  takes the True kind unasked. House ruling
  `channel_kind_belongs_to_the_spell` now reads "per spell, unless the cast
  names a kind". `LIFTABLE_BOUNDS` is unchanged.
- **A working** is a `Spell` the rules build, not a catalog entry:
  `TrueMagicRules.working(effect_key, tier)`, keyed
  `working:<effect key>:<tier>` (`magic.WORKING_KEY_PREFIX` and
  `WORKING_KEY_SEPARATOR`; `magic.is_working_key` is the one test). Its
  name is "<label> (tier N)", its school `school`, its level the tier (so
  its mana is the tier plus any push), its roll under `roll_attribute`, and
  its dice `WorkingEffect.dice_at(tier)`, the per-tier dice with count and
  modifier times the tier (`1d4+1` per tier is `3d4+3` at tier 3); it never
  continues. `magic.spell_for(key, rules)` is the one lookup for a spell key
  read from state or a candidate, a working's included; with no True Magic
  rules a working's key raises `KeyError`. The highest tier a caster may
  craft is `tiers_per_level` x its True level (`MagicRules.tier_cap`,
  `None` when a Game Master has lifted Channel for it, which lifts the cap
  too; `unlifted_tier_cap`, `past_tier_cap`), and a tier past it is
  reported as `channel` by `lifted_bounds_passed`. A tier takes
  `turns_per_tier` x the tier craft turns (`TrueMagicRules.turns_for`). An
  effect with `needs_grant` may be crafted only at a key in
  `CombatantState.granted_workings`, which the consuming game fills from its
  record of a Game Master's grant and the engine reads through
  `MagicRules.granted`, raising for a listed key the rules do not build.
- **The craft.** `actions.CRAFT_OPTION` (`"craft"`, "CRAFT WORKING" in
  `MAGIC_ACTIONS`) is a whole action that stands still, run by
  `TurnRunner.craft_working`. Its candidate carries the working in
  `spell_key`, with `push_mana`, `borrow` and `target_id`.
  - *Begin.* A caster with no craft standing begins one. A craft the menu
    never offers raises `ValueError`: no True Magic rules or True level 0, a
    key the rules do not build, an ungranted `needs_grant` key, a tier past
    the cap, a push Push's rules or cap do not allow (a narrated working
    cannot be pushed), whole mana past Channel by the True kind, or a
    borrowing with no Borrowing rules or past the debt cap. Where a cast is
    blocked (a grapple, or hand-to-hand with a weapon in hand), or the pool
    cannot cover the whole working and the caster did not choose to borrow,
    the action is a logged no-op. Otherwise `CombatantState.crafting` takes a
    `CraftState` (`spell_key`, `push_mana`, `borrow`, `turns_done`,
    `borrowed`, `target_id`), and each spell the caster keeps up ends, with a
    `status` event apiece.
  - *Shares.* Each craft action, the first included, gathers one share of
    the whole mana: `TrueMagicRules.share_due(craft)`, where the mana
    gathered after k of n turns is the whole x k / n rounded down
    (`gathered_after`; `gathered(craft)`, never stored), so 5 mana over 3
    turns is 1, 2, 2. A share the pool cannot cover empties the pool and
    adds the rest to `debt` and `CraftState.borrowed` when the craft
    borrows; when it does not, nothing is taken and the working is lost,
    `unpaid`. No share emits a cost event of its own: the payment is in the
    craft's `action` event. A share of 0 is logged like any other, its
    action reading "no mana due".
  - *Continue.* While a craft stands, the only craft the menu offers is its
    continuation, the craft option again with the craft's working, push and
    borrowing (the mage's other options stay on offer, and choosing one ends
    the craft); a craft option that differs from the craft raises
    `ValueError` in phase 3, where the choice is recorded. Each craft action
    names the working's target anew. Neither a continuation nor the
    completion re-checks the True level, the grant, the tier cap or Channel,
    so a grant withdrawn while a craft is under way does not stop it; the
    completion does not re-check the cast guard either. A craft standing on
    a figure when no True Magic rules are injected raises `ValueError`, in
    the engine and on the menu.
  - *Endings.* A craft ends early through one path: a `status` event, a
    Runaway if one starts, one debt roll if any share was borrowed and the
    mage is still active, then the drain, `lost_drain_per_mana[ending]` x
    the mana gathered. Any other option chosen in phase 3 loses it
    `abandoned`, or `blocked` where the continuation was withheld (in
    hand-to-hand with a weapon in hand), and a craft action where no cast
    may be made loses it `blocked`. Damage that lands, at least 1 point
    after armour, on a crafting mage still active forces an interruption
    roll, purpose `concentration`, roll-under `interruption.roll` less
    `penalty_per_mana` x the mana gathered and less the injury band; a
    failure's band (or an automatic total's Runaway band) loses it
    `interrupted`, and a Runaway band also starts a Runaway costing the mana
    gathered, unless nothing has been gathered. A grapple that takes hold
    loses it `grappled`, and a fall into unconsciousness `unconscious`, with
    no roll; a fall prone does not end it. A mage whose craft is lost in
    phase 5 before its own slot has that turn's craft action as a logged
    no-op.
  - *Completion.* At the end of the Actions phase, after the last action and
    before unmet counters lapse, each active combatant whose craft has had
    every turn, in the phase's DEX order, completes its working. Its casting
    roll is under `roll_attribute` + `roll_bonus_per_level` x its True level,
    less the injury band, and names its attribute as
    "<attribute>+<skill label>" (`TrueMagicRules.roll_target` and
    `versus`). From there it runs the code a cast runs, in a cast's order:
    the counter, the roll, the success tier, a pushed working's one Control
    Roll, the aim, the effect, the debt roll. A damaging working lands as a
    damaging spell does; a healing one heals the caster or the living
    teammate its craft named (`BattleState.teammates_of`), conscious or not,
    and never an enemy; a narrated one rolls its dice (purpose `working
    magnitude`) and applies nothing. A failure on a total that keeps the mana
    hands every share back, to the pool and off the debt, and drains
    nothing; a total that loses the mana spends it.
  - *The drain* comes last: `drain_per_mana` x the working's whole mana,
    borrowed mana included, from `drain_pool`, through
    `TurnRunner.apply_pool_cost`. **The pool may go below 0**; the caster
    falls unconscious at 0 or below, and the survival saves apply, as for any
    other loss. The craft is off the caster before the roll, so a fall by its
    own drain or a debt band loses nothing a second time. A working a Control
    band stops, or that fails on a total that loses the mana, drains
    `lost_drain_per_mana` for `stopped` or `failed` instead.
- **True casts.** `Candidate.true_cast` (`"true_cast"` in its payload only
  when set) becomes `CombatantState.chosen_true_cast`.
  `MagicRules.true_castable(caster)` is each spell the caster knows, but a
  generic counter, in order, each followed by the same rung of every other
  element's ladder (`spells.element_siblings`), with no repeats; empty at
  True level 0. `cast_spell` raises `ValueError` for a True cast with no
  True Magic rules, at True level 0, or of a spell outside it, and for any
  cast of a working. A True cast is instant, derives its Channel by the True
  kind, and makes the spell's own casting roll with no True-skill bonus.
  Casting deeper is a push, with Push's Control Roll and bonus, and it
  drains `drain_per_mana` x the mana pushed, so an unpushed True cast drains
  nothing; countered, stopped by a Control band, or failed on a total that
  loses the mana, it drains `lost_drain_per_mana` for `countered`,
  `stopped` or `failed`.
- **Five generic counters.** The catalog gains `counter_1` to `counter_5`,
  "Counter 1" to "Counter 5", school `spells.PROTECTION_SCHOOL`, levels 1 to
  5, attribute WIS, flagged `Spell.generic_counter`: **learned, never
  cast.** `Spell` refuses one that is targeted, continuing or healing, or
  that sets `damage`, `tn_bonus`, `attacker_penalty` or `element`; the menu
  offers no cast of one, `true_castable` leaves them out and `cast_spell`
  raises `ValueError`. They stand on a ladder of their own,
  `spells.GENERIC_COUNTER_LADDER`, so `lower_tier` steps down it.
  `spells.generic_counter_level(spell_keys)` is the highest level known, 0
  for none. A figure whose only spells are generic counters has no cast
  letter and may still counter; with no True level it is not offered as a
  caster to counter. **A consumer that lists the catalog now lists these
  five.**
- **Familiarity on the opposed roll.** With `familiarity_per_level` above 0
  (`CounterspellRules.counts_familiarity`) each side adds
  `familiarity_bonus(level)`, the per-level bonus x a level.
  `caster_familiarity` is the caster's recorded level in the exact spell
  (`magic.spell_skill_level`, from `CombatantState.spell_skill_levels`), or
  its True level for a working and for a True cast of a spell it holds no
  level in. `defender_familiarity` is the highest, never the sum, of the
  defender's level in the exact spell, its True level, and its generic
  counter level when the spell's level (a working's tier) is no higher, with
  the `magic.FamiliaritySource` it rests on (`spell`, `true`, `generic`, the
  first of those on a tie, `None` at 0). The payload's familiarity keys
  carry these levels, not the bonuses they buy. A working is countered only
  when it goes off, with its whole mana as the caster's investment; a counter
  declared on an earlier craft turn meets no cast and lapses, and a
  countered working is lost, `countered`, and leaves no contest to press.
  At 0 neither side's familiarity is read.
- **The menu and AI.** `choose_option(..., magic=rules)` offers, wherever a
  cast is legal, a True mage's recipe casts, then its True casts under the
  same letter (named with `policy.TRUE_CAST_MARK`, score 0), then the
  crafts it may begin under `CRAFT_OPTION`: one per effect and tier, from 1
  up to the least of the tier cap (none with Channel lifted), the mana the
  working may take (the purse, or for borrowing variants the borrowing
  ceiling) and `WorkingEffect.highest_buildable_tier`, a `needs_grant`
  effect only at granted keys. A damaging working is aimed as a damaging
  cast is; a healing one is offered at the caster, and under `every_target`
  at each teammate; a narrated one names no figure, and under
  `every_target` each living one. A level in the True skill makes a mage
  (`_is_mage`): with no spell known, such a figure may counter, may be named
  by a counter, and may anchor another's Runaway, and a True mage with no
  recipe spell is offered its crafts and their borrowing variants. With no
  active enemy no new damaging craft is offered, as no damaging cast is,
  but a standing damaging craft's continuation still is, naming no figure,
  at score 0. A crafting mage is
  offered the continuation and no new craft, prone beside STAND UP too,
  withheld in hand-to-hand with a weapon in hand, with no pushed or
  borrowing variant, and named with "(PUSH N MANA)", "(BORROWING)" or both
  where its craft carries them. Pushed and borrowing variants keep
  `true_cast`, and a recipe cast and a True cast of one spell past Channel
  each keep their own withheld reason. The AI never True casts. It may
  begin a craft at any tier up to its cap, never pushed or borrowing, and
  scores a damaging working its forecast divided by the craft turns left,
  this one included; a working whose drain would take its pool to 0 or below
  scores 0, as healing, narrated, pushed and borrowing crafts do. It still
  neither counters nor escalates. A counter's rationale adds the defender's
  own familiarity bonus, against a cast not yet known its True level. The
  menu's helpers take `magic` as a keyword, and a `casting_failure` passed
  beside it that is not `magic.casting_failure` raises `ValueError`.
- **Events.** The new events and keys, each appearing only with True Magic
  or a familiarity bonus injected.

  | When | Event | Payload |
  |---|---|---|
  | Craft action | `action` | `craft` (`engine.CRAFT_BEGUN` `"begun"` or `CRAFT_CONTINUED` `"continued"`), `spell`, `tier`, `turn`, `turns`, `share`, `gathered`, `mana_total`, `mana_left`, and a cast's cost keys |
  | A spell kept up ends as a craft begins | `status` | `spell`, `ended: true`, `crafting: true` |
  | Interruption | `roll` (`concentration`), then `status` | `craft_interrupted`, `spell`, `gathered`, `target`, `natural`, `margin`, `held`, `band`, `runaway` |
  | Working lost | `status` | `craft_lost`, `ending`, `spell`, `mana_spent`, `drain`, and `defenders` when countered |
  | Completion | a cast's own events | the cast payload plus `working: true`, `tier`, `true_cast: true`; on a hand-back `mana_returned`, and `debt_returned` with Borrowing injected |
  | Healing a teammate | the heal's `status` | plus `target` |
  | Narrated effect | `roll` (`working magnitude`) if it has dice, then `status` | `working_effect`, `tier`, `narrated: true`, `target`, `magnitude` |
  | Drain | `apply_pool_cost`'s `status`, only above 0 | the pool, `cost`, `reason` (`engine.DRAIN_REASON`) |
  | True cast | a cast's own events, the countered one too | plus `true_cast: true` |
  | Opposed roll | `counter_result` | plus `caster_familiarity`, and `familiarity` and `familiarity_source` per defender |

- **Snapshot.** `crafting`, `granted_workings` and `chosen_true_cast` are
  written only when set, and `BattleState.from_dict` rebuilds `CraftState`,
  so a battle that uses none snapshots as it always has.
- **Public names added.** In `magic`: `TrueMagicRules`, `WorkingEffect`,
  `InterruptionRules`, `CastingEnding`, `FamiliaritySource`,
  `WORKING_KEY_PREFIX`, `WORKING_KEY_SEPARATOR`, `is_working_key`,
  `spell_for`, `runaway_band`, `failed_band`, `spell_skill_level`;
  `MagicRules.true_magic`, `true_level`,
  `true_castable`, `tier_cap`, `unlifted_tier_cap`, `past_tier_cap`,
  `granted`, `cast_kind`; `ChannelDerivation.skill_level`;
  `CounterspellRules.familiarity_per_level`,
  `counts_familiarity`, `familiarity_bonus`, `caster_familiarity`,
  `defender_familiarity`; and on `TrueMagicRules`, `working_key`,
  `effect_and_tier`, `working`, `working_from_key`, `tier_cap`,
  `turns_for`, `gathered_after`, `gathered`, `share_due`, `roll_target`,
  `versus`, `drained_mana`, `drain`, with `WorkingEffect.dice_at`,
  `highest_buildable_tier` and `check_tier`. In `state`: `CraftState`,
  `CombatantState.crafting`, `chosen_true_cast` and `granted_workings`,
  `BattleState.teammates_of`. In `spells`: `Spell.generic_counter`,
  `element_siblings`, `generic_counter_level`, `GENERIC_COUNTER_LADDER`,
  `PROTECTION_SCHOOL`. In `actions`: `CRAFT_OPTION`. In `engine`:
  `TurnRunner.craft_working`, `CASTING_DICE`, `DRAIN_REASON`,
  `CRAFT_BEGUN`, `CRAFT_CONTINUED`, `CRAFT_LOSS_REASONS`. In `policy`:
  `Candidate.true_cast`, `TRUE_CAST_MARK`.
- **Unchanged without it.** With `true_magic=None` and
  `familiarity_per_level=0`, every battle and every menu is byte-identical
  to v0.9.21. `tests/test_event_stream_regression.py` replays 22 seeded
  battles recorded on v0.9.21, under the default profile and with every
  v0.9.21 magic mechanic injected, and compares each event, decision menus
  included, and the state each battle ends in. The one change a caller sees
  without injecting anything is the catalog's five generic counters.

The readings the engine takes on the page's silences are in
`tarmar_engine.house_rulings` (`craft_gathers_even_shares`,
`working_mana_is_its_tier`, `crafting_ends_continuing_spells`,
`another_action_abandons_the_craft`, `craft_begins_where_a_cast_may`,
`working_aimed_by_its_last_craft_action`,
`craft_fixes_push_and_borrow_at_the_start`,
`craft_hit_is_damage_that_lands`, `interruption_takes_the_injury_band`,
`working_runaway_costs_the_mana_gathered`, `what_else_breaks_a_craft`,
`working_goes_off_after_the_actions`, `failed_working_keeps_its_mana`,
`drain_counts_the_whole_working`, `healing_working_names_its_figure`,
`narrated_working_rolls_its_tier`, `pushed_working_makes_one_control_roll`,
`craft_borrows_share_by_share`, `true_cast_rolls_the_spells_own_roll`,
`true_cast_familiarity`, `working_is_countered_when_it_goes_off`,
`channel_lift_lifts_the_tier_cap`, `grant_stands_until_withdrawn`,
`generic_counter_is_learned_never_cast`,
`generic_counter_level_is_the_highest_rung_known`,
`generic_counters_climb_one_ladder`, `generic_counter_reads_a_workings_tier`,
`ai_crafts_up_to_its_cap`, `ai_crafts_what_it_can_survive`), each marked
for Spencer.

## The schools page without Counter or True Magic (v0.9.23)

The vendored `spec/magic/schools-of-magic.md` no longer lists Counter or
Arcane/True Magic among the less common schools, and a line below that list
points to the True Magic page instead (tarmar-engine #81, following
smarks/tarmar-studio#208). Protection's Counter rungs are unchanged. It is a
spec-only release: no code, catalog entry or event changes, and the drift
guards read only the spell lists and the Elemental line, which stay as they
were.

## Channel may leave the cost out (v0.9.24)

Spencer's ruling of 2026-11-21 on tarmar-studio #196: a recipe spell's cost
always fits, and Channel limits only the mana pushed or borrowed past it
(tarmar-engine #83). The engine takes this per kind of magic, numbers still
injected.

- **The flag.** `ChannelDerivation` gains `counts_cost: bool = True`. `True`
  is the behaviour before v0.9.24: Channel bounds the casting's whole mana,
  cost and pushed mana together. `False`: the cost always fits, however it
  is paid, and Channel bounds only the mana past it, pushed from the purse
  or borrowed (house reading `channel_may_exclude_the_cost`, marked for
  Spencer). A spell whose cost is past the caster's Channel is then still
  offered and cast for its cost.
- **One answer.** `ChannelRules.counted_mana(spell, push_mana, kind=None)`
  is the mana a casting puts against Channel: `magic.casting_mana(spell,
  push_mana)` for a kind that counts the cost, `push_mana` for one that
  leaves it out. `casting_mana` keeps its meaning, the mana a casting takes
  from the purse. `MagicRules.past_channel(caster, spell, push_mana=0, *,
  kind=None)` says whether a casting puts more than the caster's Channel
  against it, lifted or not; `lifted_bounds_passed` and the menu's "past
  Channel N" read it.
- **The bound.** `MagicRules.channel_bound` is still the most mana the
  casting may take, cost and pushed mana together: the caster's Channel,
  plus the cost for a kind that leaves the cost out. `cast_within_channel`,
  `PushRules.push_room` (so the room is `min(mana - cost, Channel)`),
  `BorrowingRules.borrowing_ceiling` and the menu's pushes and borrowings
  all read it, so the menu offers exactly what `cast_spell` accepts. **A
  caller that shows `channel_bound` as the caster's Channel should show
  `channel_for` instead**: for a kind that leaves the cost out they differ by
  the cost. A debt cap, where one is injected, still bounds borrowing.
- **A lift never binds tighter.** With Channel lifted and no debt cap, a
  borrowing casting may take the caster's mana plus its Channel where the
  kind counts the cost (as before), and the greater of its mana and the
  spell's cost, plus its Channel, where it leaves the cost out (house
  reading `lifted_channel_bounds_the_shortfall`, amended and marked for
  Spencer).
- **True Magic counts the cost.** `MagicRules` refuses rules whose True
  Magic `channel_kind` derivation has `counts_cost=False`: a True cast still
  needs a True skill of at least its spell's level and its push, and a
  working's tier and push stay within it. Workings' Channel and tier cap
  are unchanged.
- **Wording.** A cast refused past Channel by a kind that leaves the cost
  out says "with N mana past its cost"; one that counts it says "with N
  mana", as before. The menu's withheld line ("it costs N mana, past …
  Channel") is only ever said of a kind that counts the cost: for one that
  leaves it out, an unpushed cast always fits.

## Every offered option plays (v0.9.25)

A pre-release pass on the menus: an option the engine offers must do what it
says when it is played, by a player or the AI, and a rule the engine holds on
one path holds on every path. The release also carries Spencer's role names of
2026-12-02 and a fix to how the AI values getting out of hand-to-hand.

- **Classic weapon switches play (#68, #69).** An engaged archer was offered
  CHANGE WEAPONS, and playing it raised "cannot ready a missile weapon while
  engaged"; a figure whose only weapon was already ready was offered CHANGE
  WEAPONS and READY WEAPON, which changed nothing. The menu now offers only
  switches that play, and never the weapon already in hand. A figure with
  nothing else to ready may still re-sling to bare hands (the decision
  recorded on #69): `plan_for(...).ready` is then `BARE_HANDS_CHOICE`, which a
  consuming game words. One method, `GameState.switch_choices`, answers what
  an option may ready, and the refusal it filters by is the one the verb
  raises. Neither profile offers trading a weapon for an identical spare.
- **Picking up follows the same rule (#72).** An engaged fighter could pick
  up a bow at its feet and end the turn with it ready, which CHANGE WEAPONS
  refused. One function, `classic.state.readying_refusal`, now says whether a
  figure may take a weapon into its hand, for READY, CHANGE WEAPONS, PICK UP
  and the weapon taken up after a throw. A refused PICK UP leaves the board as
  it was: the figure no longer turns or commits the option first. A greyed
  PICK UP row names the real refusal.
- **No move that goes nowhere (#73).** A classic MOVE, HALF MOVE or CRAWL that
  could not get nearer the foe played as standing still, so a downed figure
  beside its foe was offered CRAWL and did nothing. Spencer's ruling of
  2026-12-02: such a move is not offered. A caller that names its own path may
  still make it. The AI's boxed-in fallback is now a plain DO NOTHING, and a
  hold never turns the figure, whoever picks it, so a boxed-in AI figure no
  longer turns to face its foe.
- **No negative push (#78).** With Push rules injected, a cast given a push
  below 0 was accepted, and a 1-mana spell cast for nothing. A craft was
  already refused, but only as a side effect of a throwaway `gathered()` call.
  A cast and a craft now go through the same push check, which refuses a push
  below 0 first, whatever the rules and whatever a Game Master has lifted. A
  push of 0 is unchanged.
- **Counters only against a figure that could cast (#79).** The menu offered
  a counter against an enemy that knew no spell, had already chosen another
  action, had no mana and no debt room, was prone and could only stand, or
  was in a grapple without a spell known at Spell Mastery 3. Each such
  counter could only lapse with its mana spent; none is offered now. The
  grapple's Spell Mastery thresholds are each read from one place.
- **Breaking away from hand-to-hand (#64).** A figure held in hand-to-hand
  with a sword in hand would punch turn after turn rather than roll to get
  free: the AI priced breaking away over this turn and the next, halved,
  though a figure that gets free stays free. On the #38 board a swordsman held
  by an archer struck bare-handed 1,275 times over 100 seeded fights at DEX
  10, and 1,259 at DEX 11, as #64 measured them. The AI now prices the roll
  over the whole fight it opens: the turns it expects to spend rolling, taking
  every partner's blow meanwhile, then what each side's own menu would play
  once free, until one side falls. A weapon is credited only with what its
  holder would do with it, a partner the rules let close again is taken to
  come back, and a figure that would trade worse blows free than in close no
  longer leaves a fight it is winning for one it would only narrowly win free:
  it must fell its partner in half the turns it would stand
  (`BREAK_AWAY_WIN_MARGIN`). A fight in close forecast to drag on past
  `BREAK_AWAY_STALL_TURNS` (40) turns is left by a figure with a weapon worth
  twice its strike in close or more a turn
  (`BREAK_AWAY_BETTER_WEAPON_FACTOR`): a missile weapon is weighed at the rate
  it keeps up its shots, so a crossbow loaded every third turn counts a third
  of its shot, and a weapon slung or lying in reach counts only when the hand
  is empty or holds a missile weapon (a bow, sling or crossbow), the hands the
  AI rearms once free. A figure that would fall before it is free stays and
  strikes, and so does an archer held by a swordsman: its own menu would not
  shoot at a swordsman closing again, and its bow is not twice its fists. A
  partner close to falling is still struck rather than escaped. On that board
  the swordsman now rolls to break away at DEX 10 to 12, and over 100 seeded
  fights at DEX 10 and 11 never strikes bare-handed. Over 384 matchups with
  the AI on both sides, armed bare-handed strikes fell from 254,095 to 166,161
  and fights with a run of a dozen bare-handed strikes by an armed figure from
  4,253 to 3,137.
- **Role names.** The vendored `spec/combat/action-options/attack-rolls.md`
  and `spec/magic/casting-spells.md` now say "Game Master" where they said
  "GM" for the human who runs the game, under Spencer's names of 2026-12-02:
  the DM or Game Master for the human, the AI-DM or AI-Game Master for the AI.
  tarmar-studio's live rules change in step. The battle log's bleeding status
  after a severe critical now reads "for the Game Master to adjudicate" where
  it said "GM-adjudicated" (tarmar-studio #198).

## The break-away working reads as sentences (v0.9.26)

A wording patch to 0.9.25's break-away forecast (#64), whose working anyone
can open beside a battle's scoring. Nothing a battle does changes: no score,
no choice and no event.

- **A partner's plays.** Once free, a partner's plays read "Archer plays MOVE
  (0.000), then DEFEND (0.000 a turn)", where they read "Archer's plays".
- **The win margin in words.** A figure held to the fight in close "does not
  fell Archer within half the turns it stands", where it said "within 1 / 2
  of the turns it stands". The share is named from `BREAK_AWAY_WIN_MARGIN`:
  half, a third or a quarter, all for a margin of 1, and a percentage to
  three figures for any other ("12.5%"); a margin of 0 or less is refused
  with a ValueError naming the constant.
- **The better weapon in words.** A fight in close that stalls is left by a
  figure that "has a weapon worth twice its strike or more a turn", where it
  said "worth 2 of its strikes", which read as a count of strikes. The
  multiple is named from `BREAK_AWAY_BETTER_WEAPON_FACTOR`: twice, three
  times, or the number for any other factor ("2.5 times its strike").

## Menus that offer only what can happen (v0.9.27)

A second pass on the menus after 0.9.25: a row the engine offers now leads
somewhere, and the AI prices it by what the board lets the figures do. Some
AI scores and choices change, and so do a few words in the battle log; the
recorded event streams are re-recorded for both.

- **DISENGAGE needs a hex to step to (#85).** With no free hex beside it, a
  figure was offered DISENGAGE, which played as standing still; the Tarmar
  engine logged "has nowhere to disengage to", and the AI went on scoring the
  row (0.1, or 0.4 when hurt), so a cornered figure took it turn after turn.
  Tarmar's `legal_actions` takes a new `can_disengage` (default True) and
  offers n only when it is true; the policy passes whether any hex beside the
  figure is clear. The AI takes n only when `movement.step_away`, the step the
  engine makes with no hex named, finds one; when only hexes beside the enemy
  are clear the row is left for a player to place, scored 0. In classic,
  `GameState.free_adjacent_hexes` is the one free-hex test for the menu, the
  AI's plan and the step itself, which used to refuse an unconscious figure's
  hex that the plan counted as free.
- **A counter names only a caster that can cast (#87).** A counter lapses,
  its mana spent, unless the caster it names casts or completes a working
  this turn. The menu offered counters against casters whose Channel fits
  none of their spells, who can pay for none of them, or whose only castings
  are crafts that cannot go off this turn; over 60 seeded boards a third of
  the counter targets offered could only lapse. A caster is now named only
  when its own menu would offer it a cast it can make and pay for, or a craft
  action that sets a working off this turn: the last turn of the working it
  is crafting, with a share it can pay, or a new working that takes a single
  turn.
  `TrueMagicRules.turns_left` and `TrueMagicRules.share_payable` are the one
  reading of a craft's remaining turns and next share, for this check and
  the engine. A caller that relied on a counter's being offered against such
  a caster gets no counter row.
- **DRAW DAGGER in hand-to-hand (#86).** A figure held in hand-to-hand with
  a dagger carried was offered DRAW DAGGER, but the AI scored it 0 and
  punched until the fight ended: on the #38 board an archer carrying a
  dagger struck bare-handed 373 times over 100 seeded fights at DEX 10. The
  AI now prices the draw over the fight in close it opens, on the same
  arithmetic as breaking away, and that archer no longer strikes bare-handed
  with a dagger it could draw. Only a dagger is drawn, as the rules say.
  `weapons.dagger_to_draw` is the one reading of which dagger, and READY
  WEAPON, CHANGE WEAPON and PICK UP WEAPON each read one function the menu
  and the engine share (`weapons.carried_weapons`,
  `weapons.carried_hand_weapons`, `weapons.ground_weapons_in_reach`).
- **DEFEND and DODGE priced by the enemies' own menus (#90).** DEFEND was
  priced by the melee damage of every adjacent enemy "if all swing", which
  swung a bow or crossbow as a club, so two figures side by side, each
  holding one and neither able to land a blow, defended until the turn
  limit. DEFEND's threat is now the blow each adjacent enemy's own menu would
  aim at the figure, at that blow's forecast. DODGE counts only the enemies
  with a missile weapon in hand whose menus hold a shot at it; a hand weapon
  its holder may throw stays uncounted (#100). On the 384-matchup grid with
  the AI on both sides, unfinished fights fell from 837 to 115 and none ends
  in that stand-off.
- **A one-hex step named by compass point (#92).** The break-away, DISENGAGE
  and Struggle Free forecasts and the battle log's one-hex shift and
  hand-to-hand disengage named the hex as axial coordinates ("shifts one hex
  to (0, 1)"), a pair the board never prints. They now say "to the west" and
  the like: `hexes.DIRECTION_NAMES` holds the six words,
  `hexes.direction_name` reads them and refuses a hex that is not a
  neighbour, and `hexes.step_text` writes the phrase. A consumer that matched
  the old log text must match the new.
- **One home for One Last Shot (#71).** The menu and the engine each had a
  copy of the test for whether an engaged archer may take option l;
  `weapons.has_last_shot` is now the one. The private
  `TurnRunner._has_last_shot` is gone.
- **The survival save's dice exported (tarmar-studio #168).** The survival
  save rolls `engine.SURVIVAL_SAVE_DICE` ("3d6"), declared beside
  `CASTING_DICE`, so a consuming game can print the dice the engine rolls
  instead of writing them again.
- **Formatting checked in CI (#70).** The code is formatted with ruff and CI
  runs `ruff format --check`. No behaviour changed.

## STR adds to weapon damage, on one ladder with DEX (v0.9.28)

Spencer's ruling of 2026-12-06 (#112, tarmar-rules#4), on tarmar-rules
v0.4.0. **Damage, AI scores and some AI choices change**, and the battle log
rolls new dice.

- **One ladder for STR and DEX.** `tarmar_rules.attribute_bonus`: from 10 up
  `(score − 10) // 2`, 0 at 8 and 9, `(score − 8) // 2` below 8. DEX reads
  it for to-hit, the defender's dodge and initiative, one point kinder per
  band below 10 than `floor((DEX − 10) / 2)` and the same from 10 up.
- **STR adds to an armed blow's damage**: melee, thrown, bows and slings. A
  Piercing weapon (dagger, rapier) adds the larger of the STR and DEX values,
  DEX being combat DEX; a crossbow adds nothing. Bare hands keep their own
  STR table and a beast's natural attacks take nothing. A critical's extra
  dice do not repeat it (`critical_modifier_once` now says so).
- **One helper decides it.** `combat_math.blow_damage_bonus(attacker,
  weapon)` is the bonus a blow takes, read from the wielder at the moment
  of the blow and never stored on the weapon, and
  `combat_math.blow_damage_expression(attacker, weapon)` folds it into the
  weapon's dice (`2d6` at STR 12 is `2d6+1`) with `dice.with_added_modifier`.
  The engine's damage roll, every forecast (`Forecast.damage_expression`
  prints the combined dice) and `policy.best_weapon`'s ranking all read it,
  so they cannot disagree. `resolution` re-exports
  `tarmar_rules.weapon_damage_bonus`.
- **The AI sees the stronger blows.** On the test boards a STR 12 archer's
  Small Bow rolls `1d6`, so freed from hand-to-hand its menu looses One Last
  Shot where it defended, and a STR 12 swordsman in plate charges once free
  where it stepped away. A quick, weak figure may rank a dagger above a
  heavier blade. The break-away bound (`_has_a_better_weapon_to_free`)
  now credits a missile weapon in hand at the rate the break-away
  forecast's own plays keep it up (`shots_kept_up`), not a shot every turn:
  the STR 12 archer's stronger bow had crossed twice its strike and sent it
  rolling for one last shot. The break-away tests that pin a mechanism
  measured on the old dice say in their docstrings which figure or weapon
  they adjust.
- **Recordings.** The event streams of `tests/event_stream_scenarios.py` are
  re-recorded; with the STR term held at 0 every battle logs what it logged
  before. The v0.9.4 replay guards replay with that one term held at 0
  (`replay_scenarios.without_strength_damage`), and a test checks that,
  with it on, the first event to move in each is a damage roll carrying the
  bonus.

## The AI's flat scores are priced by what they buy (v0.9.29)

Four changes to the AI's prices and forecasts (#88, #115, #89, #65). **AI
scores and some AI choices change.** The rules resolve as they did: for the
same choices the battle log rolls the same dice. No spec page changed.

Measured with the policy on both sides, figures seated as tarmar-studio
seats a character (`probes/common_sense`, `probes/hold_or_leave`). Of the
23,040 fights of the seated grid, 603 stood unfinished at 1000 turns on
v0.9.28 and 1,962 ended with a figure felled by the Fatigue of its own run
(`probes/common_sense/results/grid_main_v_branch.txt`, its baseline, main
at 4c9bfb1). Now none does either: the whole grid, all 384 rows of 60
seeds, was played again at 097271e, the last change to the AI's choices
(`probes/hold_or_leave/results/grid_dodge_priced.txt`, its candidate).

- **MOVE and DISENGAGE stand for something (#88).** MOVE scores nothing
  where the menu's own CHARGE ATTACK reaches the enemy it would close on,
  and DISENGAGE, for a figure with a blow to give up for the step, is
  scaled by the melee threat DEFEND is scaled by (`policy.FULL_THREAT`, 2 a
  turn). Flat, both outranked a swing that forecast less, so a hurt
  swordsman in plate stepped away from a knife its armour turns and ran
  back, a Fatigue a run, until it fell. A figure with a bow, a sling or a
  crossbow in hand scores MOVE at nothing while its shot forecasts
  anything, loaded or being loaded; it keeps the flat score where the shot
  forecasts nothing, or a hand weapon it carries would swing for more.
- **A MOVE worth nothing loses its tie, and no figure runs on its last
  Fatigue (#88, #115).** MOVE is first on the menu, so it won every tie at
  0.000. A MOVE that scores nothing now comes after its equals
  (`Candidate.yields_ties`, which is no part of the payload), wherever the
  AI chooses or chooses again; with no enemy standing it keeps its place.
  A MOVE whose run would cost the figure its last Fatigue scores nothing.
- **A disarmed figure goes for a weapon or into its foe (#115).** With no
  missile threat to close on, the DODGE of a figure with no weapon in hand
  jogs to the nearest weapon on the ground, as far as the hex it can be
  picked up from (the candidate's `destination`), or with none at the
  nearest enemy it may fight in close, by the entry condition that holds in
  the hex the engine's own walk arrives in. Its MOVE goes where the jog
  goes, and keeps its score in two cases: for a weapon the jog does not
  get as near to, and for an enemy no jog is closing on (its DODGE is
  dodging another's shot) whom its strike in close can hurt. Two figures
  whose weapons had broken stood apart and dodged nothing
  for the rest of the fight, and a disarmed archer ran at a swordsman in
  plate. On #89's own board, an archer in plate held by a bare-handed
  partner, 85 fights in 200 stood at the 1000th turn that way; all end.
- **A hit carries the natural 20's whole share (#65).** A natural 20 is one
  face in twenty of the attacks, so 1 / (20 x P(hit)) of the hits, and a
  confirm roll makes it severe. `combat_math.expected_landed_damage` gave
  it one hit in twenty and left the severe critical out. Against armour,
  where the 20 is most of what a blow deals, that forecast far less than
  the fights measured: through plate, 0.015 a turn for bare hands that
  dealt about 0.083, under a fifth, and 0.027 for a dagger that dealt
  about 0.1, a little over a quarter. Every forecast reads it: a Broadsword's
  `2d6+1` less 3 stops at P(hit) 0.300 is 6.517 a hit where it was 5.350,
  and a dagger's strike in close through plate scores 0.138 where it
  scored 0.027. The expectation is worked in whole numbers and fractions
  (`dice.sum_ways`) and rounded to a float once, so it prints the same
  figure on every Python. As a sum of floats its last bit differed between
  3.11 and 3.12 or later, which turned an exact tie at the third decimal:
  a Small Bow's 4.1125 a hit printed 4.113 on one and 4.112 on the other.
- **The break-away forecast counts what the fights measure (#89).** A
  partner that would itself rather roll than strike is taken to roll; the
  turns a figure is free before it is taken back come from who moves
  first, and a figure whose play steps it back is caught only when its
  partner does; a weapon taken up once free is credited; and a course that
  deals more before the figure falls is worth no less a turn than the
  strike it is set against. Held by a knife fighter, a STR 12 archer wins
  142 fights in 200 where it won 87, and a dealt fighter held by a brawler
  38 where it won 29.
- **DODGE is priced by the shots it guards against (#89).** Each enemy with
  a shot at the figure counts by what its shots forecast, in full at
  `FULL_THREAT` and by its share under it, where it counted 0.300 whatever
  the shot could do. Two archers in plate dodged each other's arrows and
  never loosed. Hand-thrown weapons are still left out (#100).
- **One matchup the better forecasts turn.** A knife fighter quicker than a
  swordsman in plate now takes it back into hand-to-hand each time it gets
  free, where it stood off and defended on a strike forecast at a fifth of
  its worth. Begun in close, the sword wins 112 fights in 200 where it won
  172. With equal movement the dagger has no way in: begun five hexes
  apart the sword wins 95 fights in 100, where on v0.9.28 it won 90, lost
  7 and left 3 unfinished.
- **Recordings.** The event streams of `tests/event_stream_scenarios.py`
  are re-recorded for each change, and the module's docstring says by class
  what moved. One figure's choices changed: in standoff on seed 1 a Bowman
  whose bow has broken dodges where it stands, in five decisions, where it
  ran at a swordsman, and that battle plays out differently from the first
  of them. Every other change is to a candidate's score or working, with
  the choice, every other event and the final state as recorded. A test
  still proves the chain back to the recording before the STR bonus, with
  that term held at 0.

For a consuming game:

- **Two signatures changed.** `combat_math.expected_landed_damage(expression,
  stops_applied, hit_chance)` and `combat_math.expected_attack_damage(
  attacker, defender, hit_chance)` take the attack's chance to hit
  (`resolution.hit_probability`): a whole count of the d20's faces over
  20, from 0.05 to 1. Any other value raises `ValueError`; it is not
  rounded to the nearest face. tarmar-studio's
  `battle/tests/test_combat_math.py` calls the two-argument form.
- **Names added, none renamed.** `policy.FULL_THREAT`,
  `policy.INITIATIVE_DIE_SIDES`, `policy.REARM_OPTIONS`,
  `Candidate.yields_ties`, `movement.WALK_SLOW_OPTIONS`,
  `weapons.PICK_UP_REACH`, `dice.sum_ways`,
  `combat_math.HIT_CHANCE_TOLERANCE`, and
  `resolution.SEVERE_CRIT_DAMAGE_ROLLS` re-exported.
- **Payloads.** No key is new. A DODGE or a MOVE candidate may now carry
  `destination`, a disarmed figure's MOVE may name no target, and the
  rationales of MOVE, DODGE, DISENGAGE and the break-away read differently:
  a DODGE with a threat reads "1 missile threat(s): 0.300 base x 0.914
  threat scale (1.829 expected incoming damage from Archer / 2, capped at
  1.000)".

## A blow that lands only on a natural 20 says so (v0.9.30)

A rationale's wording, and nothing else (#119). **No score, choice, die or
printed number changes.**

A dagger through plate, 1d6 less 6 stops, gets nothing through on an
ordinary hit. Its 1.706 expected damage a hit is all a natural 20's
critical, and the studio's turn menu says "only on a natural 20" of it, but
the engine's rationale, which the studio prints under the menu and in the
battle log, did not. Now it does:

- **An attack's working.** Where no ordinary hit gets anything through the
  armour stops (`combat_math.expected_damage` of the dice less the stops is
  0), or the blow hits on one face of the d20 alone, the expected damage is
  followed by ", only on a natural 20": "d20 +1 vs TN 23 — P(hit) 0.050 (1
  of 20 faces) x 1.706 expected damage, only on a natural 20 (1d6 less 6
  armour stops) = 0.085". That covers ATTACK, CHARGE ATTACK, MISSILE
  ATTACK, ONE LAST SHOT and a strike in close. A cast rolls no d20 and never
  says it.
- **The threat lines.** DEFEND's and DISENGAGE's threat scale, and each of
  DODGE's, say so after the arithmetic when every blow or shot they count
  lands only on a natural 20: "0.050 threat scale (0.100 expected incoming
  damage / 2, capped at 1.000, that damage only on a natural 20)". A threat
  summed from two blows, one of which gets through on an ordinary hit, says
  nothing.
- **The fight forecasts.** Breaking away from hand-to-hand and drawing a
  dagger print rates a turn, and each says the same where every blow it is
  made of lands only on a natural 20: a play's damage and the rate it keeps
  up ("CHARGE ATTACK (0.085, only on a natural 20)"), the blows struck in
  close, the strike in close and the dagger's, what each side deals and
  takes a turn once the fight settles, and the fight's own rate ("40 damage
  over 401.350 turns = 0.100 a turn, only on a natural 20"). Where one
  clause prints two figures, the words name the one they are about, or say
  "both": "0.282 dealt and 0.098 taken a turn (the 0.098 only on a natural
  20)", "(0.100 for 0.068, both only on a natural 20)". A rate with an
  ordinary hit in it says nothing, and neither does a figure of 0. Totals
  over a stretch of turns and the score's own arithmetic are printed as
  they were.
- **Recordings.** No recorded battle holds such a blow, so the event
  streams are as recorded.

For a consuming game:

- **Names added, none renamed.** `policy.NATURAL_TWENTY_ONLY`, the words
  every line prints; `policy.natural_twenty_note`, which adds them; and
  `Forecast.natural_twenty_only`, read off the forecast's own figures.
- **Payloads.** No key is new. `Forecast.to_payload()` carries the fields it
  did; a caller that wants the flag reads the property.

## Hand-to-hand by the rulings, far hexes by bearing, saves by figure (v0.9.31)

Four changes, each a rules reading or a log line a consuming game reads.
A grapple's stale choice is refused and a held figure draws no dagger
(#102, #122). Hand-to-hand follows Spencer's seventeen rulings on #116:
it takes hands free or a dagger, a CHARGE ATTACK may end in it, a weapon
kept in close swings at range zero, a choice made before an enemy came in
plays out as ruled, and both figures' records always agree with the board.
A far hex is named by its bearing instead of its coordinates (#97). A
survival save names the figure it was rolled for (tarmar-studio #248).
**Scores, choices and dice change only where the #116 rulings change what
a figure may do;** #97 and #248 change wording and payloads alone.

For a consuming game:

- **A held figure draws no dagger (#102).** hand-to-hand-and-grappling.md
  gives a held figure no DRAW DAGGER, so it is no longer offered one:
  `actions.GRAPPLED_EXTRA_ACTIONS` is now `{"r": "CAST SPELL"}`. A held
  figure that chose to ready a weapon before the grapple took hold is
  refused when it acts (below).
- **A stale choice in a grapple is refused (#122).** A figure chooses in
  Initial Movement and acts in the Actions phase, so a grapple can take hold
  in between. Each side of a live grapple has one menu
  (hand-to-hand-and-grappling.md): the held figure Struggle Free, Strike
  Back or Hold still; the grappler Maintain, Squeeze or Release; either a
  cast, a counter or an anchor. Any other option a held figure or a
  grappler chose is refused when it acts, with one `info` event, and its
  turn is lost: an attack, a shot, a DEFEND or DODGE (so no "+4 TN" line
  for a held figure), a DROP or STAND UP, a weapon to ready, a craft. An
  option added later is refused by default. MOVE and SPRINT are not, since
  their movement is made before any grapple takes hold; nor is a craft the
  grapple ended that turn, whose "lost their craft" line already says the
  action is gone.
- **The refusal's payload.** `{"letter": <the option's key>,
  "stale_choice_refused": "held" | "holding"}`, the side being
  `actions.REFUSED_WHILE_HELD` or `actions.REFUSED_WHILE_HOLDING`, so the
  game can word the line itself, as it words `attempt_grapple`'s
  refusals. The engine's own line names no menu option: "Fighter 1 is held
  and cannot take the action chosen", "Fighter 2 is holding Fighter 1 and
  cannot take the action chosen", or "… cannot ready a new weapon" for
  READY WEAPON, CHANGE WEAPON, PICK UP WEAPON and DRAW DAGGER.
- **Names added.** `actions.HELD_MENU` and `actions.HOLDING_MENU`, each
  side's whole menu; `actions.GRAPPLE_MAGIC_OPTIONS`, the magic either side
  keeps; `actions.ANCHOR_OPTION`; `actions.REARM_OPTIONS` and
  `actions.NEW_WEAPON_OPTIONS`; `actions.REFUSED_WHILE_HELD` and
  `actions.REFUSED_WHILE_HOLDING`.
- **Names moved.** `policy.REARM_OPTIONS` (added in v0.9.29) is removed:
  read `actions.REARM_OPTIONS`. `policy.ANCHOR_OPTION` is still exported,
  now the same value as `actions.ANCHOR_OPTION`.
- **Hand-to-hand needs free hands or a dagger in hand (#116).** Spencer's
  rulings of 2026-12-08, which replace #19's reading (under which a figure
  entered upon kept its sword and punched beside it). ATTEMPT HTH (o), an
  HTH ATTACK (t) and the new CHARGE ATTACK into hand-to-hand (below) are
  offered to a figure holding any weapon, and a figure holding one that is
  no dagger drops it, free, the same turn, when it acts and the strike or
  grapple is not refused: one `status` event, "Fighter 1 drops the
  Broadsword to fight in close", with the payload `{"dropped_to_close":
  true, "weapon": <name>, "lands_at": [q, r]}` (`engine.DROPPED_TO_CLOSE`),
  and the weapon lies in its hex. A held figure's Strike Back (t) is made
  the same way (Spencer's ruling of 2026-12-08): a weapon in hand that is
  no dagger is dropped first, with the same line and payload, and the
  figure strikes back bare-handed at the HTH +4; a drawn dagger strikes as
  before. `weapons.holds_weapon_unusable_in_close` says whether a figure
  holds such a weapon. House reading `hand_to_hand_needs_free_hands`. Since
  v0.9.33 "no dagger" here and in the next point reads "not short".
- **A weapon kept in close swings at range zero, −4 (#116).** In
  hand-to-hand a figure holding a hand weapon that is no dagger (not a bow
  or crossbow) is offered ATTACK (j) at its partner, last on the HTH menu,
  and the swing is made at range zero, −4 to hit overall: the HTH +4 is for
  bare hands and a dagger and is not added (`hexes.RANGE_ZERO_TO_HIT`, the
  one constant; the studio's `test_rules_drift` guards it at the pin bump,
  and this package's guards it against dex-adjustments.md). Any melee
  attack a figure in hand-to-hand makes is made so, whoever it is aimed at:
  an ATTACK (j) or CHARGE ATTACK (b) chosen before an enemy's strike put the
  pair in close swings at range zero at its partner, and at a figure beside
  it that is no partner too. With a dagger in hand such an attack is a
  dagger strike at the HTH +4 instead (Spencer's rulings of 2026-12-08:
  the +4 is for bare hands and a dagger). Only at a figure beside it: a
  strike at a figure that has stepped away with DISENGAGE (n), made by a
  figure in hand-to-hand with another, is an ordinary melee attack, with
  no −4 and no HTH +4, and its line gives the distance, "at 2 hexes"
  (his ruling 16 of 2026-12-09; `combat_math.blow_lands_in_close`). A forecast reading
  the attacker's own record applies the same test. The attack's line says "range zero (-4 to hit)" where
  it said "1 hex", and its payload carries `"range_zero_to_hit": -4`
  (`engine.RANGE_ZERO_TO_HIT_KEY`), only at range zero, so other attack
  lines log as before. `legal_actions` takes `swings_in_close`; no `j` at a
  third enemy beside the figure; a held figure swings nothing (#122's menu
  stands). `combat_math.AttackNumbers` gains `at_range_zero`, and
  `combat_math.reach_text` words the reach. `combat_math.attack_numbers`
  takes `close` (is the attacker in hand-to-hand; the engine passes the
  board's reading, and `None`, the default, reads the attacker's
  `hth_with`, `combat_math.in_close`); `combat_math.swings_at_range_zero(
  attacker, *, close)` no longer takes the defender, and
  `combat_math.strikes_with_a_dagger_in_close(attacker, *, close)` is new
  (`strikes_short_in_close` since v0.9.33).
  House reading
  `weapon_kept_in_close_swings_at_range_zero`. A missile weapon gets no
  range-zero rule: the HTH menu offers no shot, and a shot chosen before the
  pair closed is refused (below).
- **A shot chosen before hand-to-hand is refused (#116).** Spencer's ruling
  of 2026-12-08: a MISSILE ATTACK (f) or ONE LAST SHOT (l), with a bow,
  sling or crossbow or a weapon thrown (`actions.SHOT_OPTIONS`; no other
  option looses one), whose shooter an enemy put in hand-to-hand before it
  acted is refused and the turn is lost. One `info` event, "Fighter 1 is in
  hand-to-hand and cannot take the shot chosen", with #122's payload shape,
  `{"letter": <the option's key>, "stale_choice_refused":
  "shot_in_hand_to_hand"}` (`actions.REFUSED_SHOT_IN_HAND_TO_HAND`), a third
  value beside "held" and "holding". Engaged but out of close, a MISSILE
  ATTACK still becomes One Last Shot where the weapon was ready (#776); a
  shooter held in a grapple is refused as held. The AI's break-away
  forecast counts a shot chosen as the pair close again as dealing nothing.
  `policy.SHOT_OPTIONS` is now the same value as `actions.SHOT_OPTIONS`.
  House reading `shot_chosen_before_hand_to_hand_is_refused`.
- **A weapon readied before hand-to-hand is taken up (#116).** Spencer's
  ruling of 2026-12-08: a READY WEAPON, CHANGE WEAPON or PICK UP WEAPON
  chosen before an enemy came into hand-to-hand with the figure is not
  refused (a held figure's is, #102): the figure takes the weapon up and
  may swing it at range zero or drop it, free, to strike on later turns.
  House reading `weapon_readied_before_hand_to_hand_is_taken_up`.
- **A disengage chosen before hand-to-hand is the hand-to-hand one (#116).**
  Spencer's ruling 17 of 2026-12-09: a DISENGAGE (n) chosen while engaged,
  before an enemy came into hand-to-hand with the figure, is made as the
  HTH DISENGAGE (v), 4d6 ≤ DEX. One `info` event says so first, "Fighter 2
  is in hand-to-hand and must break away to step clear", payload
  `{"letter": "n", "stale_choice_became": "v"}` (`engine.STALE_CHOICE_BECAME`;
  the letters are `actions.DISENGAGE_OPTION` and
  `actions.HTH_DISENGAGE_OPTION`, the one name for each); then
  v's own roll and lines: a success steps clear and leaves hand-to-hand with
  every partner, a failure stays in close. Like v it gives a slower figure
  no strike as it goes. Until now the step was made with no roll and left
  both figures recorded in hand-to-hand two hexes apart. House reading
  `disengage_chosen_before_hand_to_hand_is_the_hth_one`.
- **An ATTACK whose target moved off says so (#116).** An ATTACK (j) whose
  target is no longer beside its maker when it acts, as a partner that has
  broken away with DISENGAGE (v) is not (v gives no parting strike,
  `hth_disengage_leaves_every_partner`), logged "Fighter 1's charge fell
  short of Fighter 2", though a j is no charge. It now logs "Fighter 1
  could not reach Fighter 2 to attack", payload `{"attack_out_of_reach":
  true, "target": <id>}` (`engine.ATTACK_OUT_OF_REACH`). A CHARGE ATTACK's
  "charge fell short" line is unchanged.
- **Hand-to-hand records agree with the board (#116).** Under the same
  ruling, every move the turn makes parts a figure from a partner it
  leaves, on both `hth_with` records: a step or shift, a placed move, a
  walk-slow step, a DISENGAGE, a push and the pusher's advance, a turn of a
  body more than a hex long. One `status` event a figure moved, after the
  move's own line, "Fighter 2 is no longer in hand-to-hand with Fighter 1",
  payload `{"hth_ended": [<ids>]}` (`engine.HTH_ENDED`, the key v's
  movement line already carried). A push the pusher follows kept the pair
  together until v0.9.38. `TurnRunner.face_towards` takes `part`
  (default true), which a move that turns its figure at the end passes as
  false so that it parts after its own line. `retreat.force_retreat`
  (`MeleeStyleForcedRetreat`) parts the records the same way and writes no
  line, having no event sink. `BattleState.part_hand_to_hand_out_of_reach`
  does the parting and `BattleState.hand_to_hand_record_faults` lists any
  disagreement; the turn checks after each movement phase, each action and
  the Forced Retreat, and raises `engine.HandToHandRecordError` where the
  records disagree, an engine defect rather than a state to play on. A
  felled partner is neither parted nor reported: it may stay named until
  the next turn's start prunes it, as before, and nothing reads it
  meanwhile. No True Magic working moves a figure. House reading
  `hand_to_hand_records_agree_with_the_board`.
- **CHARGE ATTACK into hand-to-hand (#116).** action-options.md's row b,
  CHARGE ATTACK, is "Jog or less" ending in a "Melee attack, or CHARGE
  ATTACK (HTH): strike with bare hands or dagger": a strike under the entry
  conditions an HTH ATTACK (t) needs, not a grapple. It is a new key, `actions.CHARGE_HTH_OPTION`
  (`"charge_hth"`), named "CHARGE ATTACK (HTH)" in `actions.MOVE_VARIANTS` as
  "sprint" is, and yieldable (`"charge_hth_yield"`). It is offered to a
  figure out of an engagement, not a beast, when its jog ends beside an
  enemy and an entry condition holds from the hex the jog ends in. It jogs
  like b and takes no placed hex. In the Actions phase a charge that ended
  short logs "… charge fell short of …" with the payload
  `{"charge_fell_short": true, "target": <id>}`
  (`engine.CHARGE_FELL_SHORT`); b's own "charge fell short" line is
  unchanged and still carries no payload. One no condition admits from
  where it ended is refused with HTH ATTACK's "finds no way in close" line;
  else it strikes as t does, a weapon that is no dagger dropped first. An
  enemy that chose it at a figure agrees to hand-to-hand with it ("they
  close in too", `actions.CLOSING_INTO_HTH_OPTIONS`). `legal_actions` takes
  `can_charge_hth`; `actions.CHARGE_OPTIONS` names both endings.
- **The AI keeps its weapon out of close (#116).** Out of hand-to-hand the
  AI scores t and the charge into close 0.000 for a figure whose weapon
  they would drop, the rationale ending "but the Broadsword would be
  dropped, and out of hand-to-hand the AI keeps it"
  (`policy.AI_KEEPS_ITS_WEAPON_NOTE`); a player may still take them. In
  close it weighs the swing at range zero against dropping the weapon to
  strike, blow for blow, and its break-away forecast counts the swing as
  the blow in close, and as the blow a swing chosen as the pair close again
  makes (`combat_math.acts_before`, the Actions phase's order, which the
  engine now reads from `combat_math.action_order_key`). A figure that
  swings its weapon in close is not held by the stall bound
  (`policy.BREAK_AWAY_STALL_TURNS`), which guards against a weapon left idle
  while its holder punches. House reading `ai_keeps_its_weapon_out_of_close`,
  now Spencer's ruling of 2026-12-08 (the AI never drops a weapon that is no
  dagger to start hand-to-hand out of close), no longer an AI tactic marked
  for him. Long runs of swings at range zero in close are accepted (his
  ruling of the same day); the engine's own tests pin today's longest runs
  over seeded fights rather than none.
- **A crafting mage drops its weapon and crafts on (#116).** Spencer's
  ruling of 2026-12-08 on True Magic: an enemy in hand-to-hand with a
  crafting mage who has a weapon in hand no longer ends the working. Its
  craft action drops the weapon, free, into its hex (one `status` event,
  "… drops the Broadsword to craft on", payload `{"dropped_to_craft": true,
  "weapon": <name>, "lands_at": [q, r]}`, `engine.DROPPED_TO_CRAFT`), and
  the working goes on; the continuation stays on its menu in close. A
  grapple that takes hold still ends it. House reading
  `what_else_breaks_a_craft`, whose "hand-to-hand, weapon in hand" ending
  is now `None`.
- **Casting in close drops the weapon (#116).** Spencer's ruling of
  2026-12-08: the HTH table's CAST SPELL is now "Hands free (a weapon in
  hand drops, free) or no-gesture spell". A figure in hand-to-hand with a
  weapon in hand (a dagger too) that casts a spell it needs its hands for
  (known below mastery 2, `policy.HTH_NO_GESTURE_MASTERY`), with CAST SPELL
  (h or r) or a True Magic cast, drops the weapon, free, into its hex and
  casts: one `status` event, "Fighter 1 drops the Broadsword to cast",
  payload `{"dropped_to_cast": true, "weapon": <name>, "lands_at": [q, r]}`
  (`engine.DROPPED_TO_CAST`). Beginning a True Magic working does the same
  with `dropped_to_craft` ("… to craft"), as crafting on does ("… to craft
  on"). Every cast and working is offered in close, weapon in hand or not,
  and the AI's rationale for one that would drop the weapon begins "The
  Broadsword dropped first, free: " (`policy.WEAPON_DROPPED_TO_CAST_NOTE`).
  A cast refused in a grapple or not paid for drops nothing; a no-gesture
  cast keeps the weapon. `policy.casting_drops_the_weapon` says whether a
  cast would drop it. House reading `hth_casting_hands_free`.
- **SHEATHE WEAPON (#116).** Spencer's ruling of 2026-12-08: a new option,
  "Sling weapon in hand; hands free (takes turn)", `w` on the Engaged
  Figures table ("Shift/still", in `movement.SHIFT_OPTIONS`) and `x` on the
  Hand-to-Hand Combat table (`actions.SHEATHE_OPTIONS`), each last on its
  table and its menu. It is offered to a standing engaged figure or one in
  hand-to-hand with a weapon in hand, never to a figure in a hold (its menu
  is the hold's, and a `w` or `x` chosen before a hold took is refused as
  #122's are) and never out of an engagement. The weapon goes onto the
  figure, still carried at the skill it has with it, to be readied later
  (CHANGE WEAPON, READY WEAPON); its hands are free. One `action` event,
  "Fighter 1 sheathes the Broadsword", payload `{"letter": "w" | "x",
  "weapon": <name>, "sheathed": true}` (`engine.SHEATHED`). A `w` chosen
  while engaged sheathes as well if an enemy then came into hand-to-hand.
  `legal_actions` takes `can_sheathe`. The AI never sheathes: it offers the
  option at 0.000, the rationale saying "the AI does not, pricing no turn
  after this one" (`policy.AI_DOES_NOT_SHEATHE_NOTE`), since what keeping
  the weapon is worth on later turns is a price its one-turn scoring does
  not make. House readings `sheathe_weapon` and `ai_does_not_sheathe`,
  both Spencer's rulings.
- **Vendored spec pages.** action-options.md, dex-adjustments.md,
  hand-to-hand-and-grappling.md and special-combat-situations.md under
  `tarmar_engine/spec/combat/` match the studio's text for these rulings
  (row b's "Melee attack, or CHARGE ATTACK (HTH): strike with bare hands or
  dagger"; row o's "hands free or dagger"; row w, SHEATHE WEAPON; the
  Hand-to-Hand Combat table with row x, SHEATHE WEAPON, and CAST SPELL's
  "Hands free (a weapon in hand drops, free) or no-gesture spell", and no
  row for the swing, which is the figure's melee attack;
  "HTH combat, bare hands or dagger | +4 (both)"; "Melee attack in HTH with
  a weapon other than a dagger (range zero; no HTH +4) | −4", which
  `tests/test_rules_drift.py` reads against `hexes.RANGE_ZERO_TO_HIT`; and
  the new section "Hands Free or a Dagger" in
  hand-to-hand-and-grappling.md).
- **What the studio adds.** action-options.md's rows b, o and w, its
  Hand-to-Hand Combat table's rows x and CAST SPELL and its paragraph after
  the table, dex-adjustments.md, hand-to-hand-and-grappling.md and
  special-combat-situations.md, with the vendored copies here;
  `config/battle-rulings.toml` wording for the drop lines (to close, to
  cast, to craft), the sheathe line and the range-zero attack line, and
  `[battle_log.options]` lines for "CHARGE ATTACK (HTH)" and "SHEATHE
  WEAPON", which `log_lines`' wording test requires; `optionLetter` in
  `static/js/battle.js` showing `charge_hth` (and `charge_hth_yield`) as b,
  and `j` and `x` on the HTH menu; and `battle/turn_menu.py` lines for the
  charge into close, t and o for a figure holding a weapon (saying it
  drops), j in close, and w and x, with their wording in that file's
  `[turn_menu]` table; and its own words for a refusal whose
  `stale_choice_refused` is "shot_in_hand_to_hand", where it words "held"
  and "holding" now; and, if it words the engine's lines itself, the
  `attack_out_of_reach` line ("… could not reach … to attack"), the
  `hth_ended` status line ("… is no longer in hand-to-hand with …") and
  ruling 17's line for a DISENGAGE made as v ("… is in hand-to-hand and
  must break away to step clear", payload `stale_choice_became`). Its
  hand-to-hand-and-grappling.md and special-combat-situations.md take
  rulings 16 and 17 in the words of the vendored pages here, and its
  players' guide is rebuilt from them. The Games Master's prompt moves
  with them: `gm/engine.py`'s `section_combat` states the free hands, the
  range-zero −4 (from `hexes.RANGE_ZERO_TO_HIT`), the drop to cast and
  Strike Back's drop, and `gm/test_prompt_follows_the_rules.py` re-pins
  that section's hash and lists the −4 among the engine's numbers. The
  canon changes in the same window, for ruling 7 (a crafting mage drops
  its weapon and crafts on): `magic-rules.json`'s `rulings[56]` and
  `magic-mechanics/true-magic.md`, with its GM's guide rebuilt. Measured at
  the studio's 47f3eaf9, against #116's engine before rulings 16 and 17
  (not re-measured since) with the earlier rules patch applied, 7 of its
  tests and 24 subtests failed and need restating there: `test_log_lines`' option lines (the two missing
  `[battle_log.options]` lines above, in one test and 16 subtests);
  `test_turn_menu_wording`'s two board tests (8 subtests: each engaged
  board's menu now carries w, which has no `[turn_menu]` words);
  `GrappleAttemptTest`'s three natural-one tests in
  `battle/tests/test_engine.py`, which read the first `status` event and
  now find the drop line before the fumble's; `GrappleTurnChoicesTest`'s
  `test_strike_back_uses_bare_hands_with_the_hth_bonus`, which pins the
  held figure keeping its Broadsword, now dropped (ruling 11); and two
  True Magic tests (`test_true_magic_narration`'s
  `test_blocked_where_no_working_may_be_crafted` and
  `test_true_magic_stage`'s
  `test_a_continuation_the_menu_withholds_is_not_offered`) that pinned the
  working lost or refused for a weapon in hand in close.
- **A far hex is named by its bearing (#97).** The battle log and the
  move refusals named a hex more than a step away by axial coordinates,
  "(1, 0)", which the board never prints. It is now named by how far and
  which way it lies, from the compass table #92's one-hex steps use: "3
  hexes north-east". A hex off the six lines is named by the two legs that
  reach it, longer first, "3 hexes (2 north-east, 1 east)", never rounded to
  the nearer line; where the two legs are equal and run exactly at a
  compass point together, the hex is named by that point: "2 hexes north"
  and "2 hexes south" on the Tarmar board, "2 hexes east" and "2 hexes
  west" on classic's flat-top one (every such hex within six is tested on
  both). `hexes.bearing(origin, target)` is the one naming;
  `hexes.COMPASS_POINTS` is the one table, and `hexes.DIRECTION_NAMES` (same
  six words as before) is read from it.
- **One wording for distance on every counted move (#97).** Each line that
  counts a figure's steps writes the count as every other line does and
  then where the move ended, by its bearing from the start:
  - a placed move: "Fighter 1 jogs 9 hexes, ending 3 hexes north-east of its
    start" (was "jogs 9 hex(es) to (3, -3), ending 3 hex(es) from its
    start");
  - a move toward a target (the CHARGE's and every target-derived mover's):
    "Spear jogs 4 hexes toward Mage, ending 4 hexes south-west of its start"
    (was "jogs 4 hex(es) toward Mage, ending 4 hex(es) from its start");
  - a step back from the nearest enemy: "Aldo steps 1 hex back from Brin,
    ending 1 hex west of its start" (was "steps 1 hex(es) back from Brin,
    ending 1 hex(es) from its start");
  - a move that comes back to its start: ", ending where it started".
  Each of these three `movement` events gains `"bearing"` beside its
  unchanged `from`, `to`, `gait`, `hexes` and `net_hexes`. The one-hex
  moves count nothing and gain no bearing: a forced retreat ("forces X back
  a hex"), a shift ("shifts one hex east", its step named as #92 names
  one) and a disengage ("disengages one hex from X"). #116's charge goes through the same
  `move_towards_target`, so once it merges its approach prints in this
  form, "X jogs 4 hexes toward Y, ending 4 hexes east of its start" for
  example, with no change of its own; its `charge_fell_short` line names the target and is not touched.
- **Event streams re-recorded.** On the engine before #116,
  `tests/fixtures/event_streams/v0_9_21.json` changed for #97 in 42
  movement lines in 15 of its 22 battles (28 moves toward a target, 14
  steps back) and nowhere else: no decision, no other event, no final
  state, in either mode. Merged onto #116 the count is 45 lines in 15 of 23
  battles (see **Recordings**, below). `test_replay`'s v0.9.4
  baseline is not re-recorded: it sets the two new payload keys aside and
  reads the recorded side's "hex(es)" count and old ending through the new
  wording, so a changed decision still fails it.
- **Refusals carry a reason code (#97).** "Fighter 1 cannot move 3 hexes
  north-east: that hex is not clear" (was "cannot move to (3, -3): (3, -3)
  is not clear"). `movement.move_refusal(state, combatant, key, hex)`
  returns a `movement.MoveRefusal`: `code`, one of
  `movement.MOVE_REFUSAL_CODES` (`no_placed_move`, `not_next_to`,
  `not_clear`, `leaves_engagement`, `out_of_reach`), the option's `key`, its
  `placement` kind, the facts the reason uses (`gait` and `allowance` for
  `out_of_reach`; `instead_key`, DISENGAGE's `"n"`, for
  `leaves_engagement`) and `text`, the engine's own fallback words.
  `movement.refusal` still returns those words alone. The `info` event
  gains `"from"`, `"bearing"` and `"refusal"` (the `MoveRefusal` without its
  text) beside the unchanged `destination_refused` and `reason`, so a game
  can word every reason from its own configuration. "CHARGE ATTACK takes no
  placed move" keeps its words (#123 is open); its code is
  `no_placed_move` and its key `"b"`. Every option in `MOVEMENT_GAITS` and
  not in `PLACED_GAITS` gets the same code under its own key, which a test
  holds, so #116's `charge_hth` is refused as `no_placed_move` with key
  `"charge_hth"` once it merges.
- **The bearing's payload.** `{"distance": 3, "direction": "north-east",
  "direction_hexes": 2, "aside": "east", "aside_hexes": 1, "compass":
  null}`, the compass points as keys: `"aside": null` on a line,
  `"direction": null` for the same hex, and `"compass"` the point the hex
  lies exactly at when its two legs are equal and meet at one (the legs
  are still given, so the payload always says how to count the hex out).
- **Exception text** names a hex by its bearing and by its coordinates, for
  the developer who reads it: a forced retreat's hex the rules did not
  offer ("cannot be pushed 3 hexes east, to (9, 0)"), a placed move with no
  path, `hexes.direction_name` on a hex not next to the origin ("(2, 0)
  lies 2 hexes east from (0, 0), not next to it"), and classic's
  `IllegalAction`s for a path off the arena, a step not next to the one
  before, a hex occupied, an enemy front passed, a flyer's landing ("A
  cannot land 2 hexes north of its start (column 5, row 3): that hex is
  occupied") and a disengage. Classic reads its flat-top board's points
  through `classic.arena.Arena.bearing` (north, north-east, south-east,
  south, south-west, north-west; a pointy-top arena's lines are east,
  north-east, north-west, west, south-west and south-east, read from where
  the offset map draws each hex, since the comment on hexarena's
  `CUBE_DIRECTIONS` gives the pointy-top order one direction off). Its two
  move-budget refusals count as every other line does: "A moved 1 hex this
  turn — too far to attack with attack" and a cast's "moved 3 hexes this
  turn" (were "hex(es)"); no recorded stream holds either. tarmar-studio never shows an
  `IllegalAction`'s text to a player: `common/decorators.py`'s
  `internal_errors_logged` logs it and answers with its own configured
  `request_failed` refusal.
- **Names added.** `hexes.COMPASS_POINTS`, `hexes.compass_point`,
  `hexes.HexBearing`, `hexes.bearing`, `classic.arena.Arena.bearing`,
  `movement.MoveRefusal`, `movement.move_refusal`,
  `movement.MOVE_REFUSAL_CODES` and its five codes; a `leaves_engagement`
  refusal's `instead_key` is `actions.DISENGAGE_OPTION` (#116's name for
  n). `hexes.hexes_text` now lives in `hexes`;
  `combat_math.hexes_text` is the same function.
- **tarmar-studio's side.** These pin the old wording and move with this
  release (line numbers at studio main 4f99c467):
  - `e2e/battle-disarmed-move.spec.js:105`, the disarmed figure's run
    ("runs 3 hex(es) to (-3, 0), ending 3 hex(es) from its start");
  - `e2e/battle-hex-picker.spec.js:65`, the picker's "Moving to hex (q, r)."
    line, and `:85`, the placed run's log line;
  - the `hex\(es\)` patterns in four move lines of three more e2e specs:
    `e2e/battle-charge-reach.spec.js:126` ("jogs N hex(es) toward"),
    `e2e/battle-dodge-standing.spec.js:111` (the same), and
    `e2e/battle-new-menu-keys.spec.js:127` and `:152` ("sprints N hex(es)
    toward");
  - `static/js/__tests__/battle.test.js` 4778, 4787 and 4800, refusal
    messages mocked in the old form, and 4678, 4690 and 4719, which pin
    `hexLabel`, the picker's "Move to hex (q, r)" label and `moving_to`;
  - `battle/tests/test_stalemate.py`'s Tarmar golden seed
    (`test_tarmar_golden_seed_unchanged`, line 229), whose hash covers 11
    movement lines (6 toward a target, 5 steps back) that change in their
    wording and nothing else: no decision, die or other line moves, and it
    still ends at turn 23 in 529 lines (measured with #97 alone, before
    #116 was merged; #116's menus may move it further);
  - `battle/tests/test_lobby.py`'s menu-against-log check (line 498), which
    sets the menu's new `destination_bearings` aside as it does
    `destinations`.
  `scripts/test_gm_behaviour_check.py:2861` has a sample log line in the
  old form, "Gray Wolf jogs 7 hex(es) toward Gorn"; it need not change,
  since `log_dice_numbers` reads only the log's roll lines, but it no longer
  shows what the engine writes.
  The hex picker itself spells "(q, r)": `config/battle-rulings.toml`'s
  `[turn_panel] moving_to = "Moving to hex {hex}."`, filled by `hexLabel`
  in `static/js/battle.js`, and the label each hex button reads to a screen
  reader. Spencer's ruling changes it the same way: the menu payload gains
  `destination_bearings`, each listed hex's `hexes.bearing` from the figure,
  and `moving_to` and a new `move_hex` take `{bearing}`. No battle-rulings
  sentence quotes the engine's move lines or refusals; the refusal notice
  shows the engine's text as it is, and a page that words it itself reads
  the `refusal` and `bearing` payloads.
- **A survival save names its figure (tarmar-studio #248).** Every
  survival save's `roll` event, made or failed, and the `info` event of a
  save made ("… clings to life (survival save made)") carry the figure's
  `combatant_id` under `engine.SURVIVAL_SAVER_KEY` (`"saver"`) and the
  Fatigue and Body it rolled at under `state.FATIGUE_POOL` and
  `state.BODY_POOL`. A game can tell two figures of one name apart and
  record the pools a save was rolled at without inferring either from the
  state the turn ends in. The save that kills carries them too: it is the
  roll its `death` event's `fatal_chain` ends on. The messages are
  unchanged. `TurnRunner.roll` and `TurnRunner.emit_roll` take an optional
  `extra_payload`, the caller's keys added to the roll's payload; one the
  roll payload already has raises `ValueError`. On the engine before #116
  the recorded event streams changed for these payloads in 13 events in 5
  battles, nothing else; merged onto #116, 9 events in 4 battles.
- **Recordings.** `tests/fixtures/event_streams/v0_9_21.json` is
  re-recorded for #116 (its menus and the battles whose seeded draws they
  move, and teams-mages on seed 6 added for its anchor roll), then once
  more for #97 and #248 together on #116's engine: against #116's
  recording, 17 of the 23 battles change, in 45 movement lines (#97's
  wording and `bearing`) and 9 survival-save events (#248's payload keys),
  and in nothing else, with the STR term on and held at 0 alike.
  `RECORDING_BEFORE_STRENGTH_DAMAGE_SHA256` is re-measured and its comment
  chains each step. `tests/event_stream_scenarios.py`'s docstring says by
  battle what moved.

## The rules pages with every table (v0.9.32)

Eleven vendored `spec/` pages take the text tarmar-studio publishes with
its #370 and #372: the tables and numbers this engine rolls against are now
on pages a Game Master can run a fight from, except Ball, which waits for
#368, and the magic the Game Master settles, and the pages say what the
engine does where the two disagreed (Spencer's rulings of 2026-12-15 on
tarmar-studio #372). Being hurt counts against the rolls the injury page
lists instead of "all rolls", two figures in hand-to-hand or a grapple stand
side by side instead of sharing a hex, and a squeeze ignores every defence
the held figure has against being hit. It is a spec-only release: no code,
score, die, catalog entry or event changes. Two drift tests and the comments
that quoted the old wording quote the new.

## What changed since v0.9.32 (v0.9.33)

Each has its own section below.

- **Magic.** A damaging spell may be aimed at any hex. A Ball bursts over seven
  hexes and scatters on a miss. Heal and Shield go on a friend beside the
  caster, a Heal can wake one, and a Shield makes a spell harder to aim at it.
- **Fighting.** Every melee weapon is long, medium or short, which decides what
  it does in hand-to-hand, and a figure may STEP INSIDE a longer one. A Shift
  made with an option that needs its target beside the figure ends there. Weapon
  Parry adds to a Defend. A shield gives nothing beside a weapon that takes both
  hands, nor to a held figure, whose Dodge no longer helps against a spell. In
  the turn a hold ends, neither of its two figures forces a retreat or is forced
  into one.
- **The log.** The line that tells how a roll came out carries it as data, in a
  Tarmar battle and a Classic one.
- **Saved battles.** Those saved by v0.9.32 load and play on, and those saved by
  this release load in v0.9.31 and v0.9.32.
- **The rules pages.** Nine under `tarmar_engine/spec/` changed with the rules,
  for a game that shows them.

What a game has to do, beyond moving the pin:

| Do | Section |
|---|---|
| Send `WeaponState.length` and `two_handed` on every weapon | Weapon reach; A shield and a weapon that takes both hands |
| Send `shield_bonus`, `shield_stops` and `shield_dex_penalty` of the shield carried ready, whatever is in hand | A shield and a weapon that takes both hands |
| Send `weapon_parry_level` | Held figures, the turn a hold ends, and Weapon Parry |
| Read `CombatantState.adjusted_dexterity` where it shows or rolls against DEX | A shield and a weapon that takes both hands |
| Read a cast's `target_id` as whom the spell goes on, which may be a friend or the caster, and expect a row of Heal and of Shield for each of them | Heal and Shield on a friend |
| Have words for the option `y`, and for the new payloads it words itself | Weapon reach, and each section's account of its events |
| Pass the candidate's `target_id` when it asks for an option's hexes | A Shift ends beside its target |
| Keep a figure's entry in `figure_additions` with it, if it saves one figure by itself | Rolling back to v0.9.32 |

A field not sent keeps its default, under which a weapon is medium and
one-handed, and a figure has no Weapon Parry. One public name went:
`combat_math.strikes_with_a_dagger_in_close` is `strikes_short_in_close`.

## Spells aimed at a hex (v0.9.33)

A player may aim a damaging, targeted spell (every element's Missile, Ball
and Bolt) at any hex on the board in place of a figure (Spencer's ruling of
2026-12-15, tarmar-studio #365).

- **Choosing.** `Candidate.target_hex` is an axial `(q, r)` or `None`, and is
  in `to_payload()` as `"target_hex": [q, r]` only when one is named, so a
  candidate without one logs as before. A candidate aimed at a hex has no
  `target_id`; one with both raises `ValueError`. The menu lists casts at
  figures, as it did, and the AI names no hex. A caller takes a cast off the
  menu, plain, pushed, borrowing or True, and aims it with
  `policy.aimed_at_hex(state, actor, candidate, target_hex)`, the one way to
  make such a cast: it clears the figure, its forecast and its score, words
  the rationale for the hex, sets `escalate` from the contest's own hex, and
  raises `ValueError` for a hex the cast may not name. A hex is any pair of
  whole numbers, a list from JSON included, and is made a tuple; a
  `Candidate` given anything else raises `ValueError`.
- **Which hexes.** `policy.legal_aim_hexes(state, actor, spell_key)` is every
  hex such a cast may name, and `()` for a spell that takes none.
  `policy.aim_refusal` gives the reason for any other. The engine refuses it
  in an `info` event (`target_hex_refused`, `bearing`, `reason`, `spell`)
  before anything is rolled or spent, and casts at nobody else instead. An
  option that casts nothing and names a hex is refused in the same event, and
  its action is lost.
- **The step back.** The engine's own walk-slow step before a cast never
  takes the caster into the hex they aimed at, nor into a Ball's burst: they
  step elsewhere or stand. The turn to face that enemy swings no part of a
  large body into them either: the caster keeps its facing.
- **Landing.** The aim roll is the same, and its payload gains `target_hex`.
  A dodging figure in the hex takes its dodge off the roll as if it had been
  named, so aiming at the hex never gets round a dodge. A hit strikes the
  living figure in that hex, whoever it is; with nobody there an `info` event
  says so (`struck: []`). A caster it knocks out, aiming at their own hex,
  makes no debt roll; a True cast's drain is still taken.
- **Contests.** `ContestState.target_hex` keeps the aim of a countered cast.
  Casting the spell at the same hex again presses it; any other choice ends
  the contest. The menu names no hex, so it flags no cast `escalate` for
  such a contest; `aimed_at_hex` does.
- **True Magic.** A True cast of a catalog spell may be aimed at a hex. A
  working may not: the craft action is refused in the same event, gathers
  nothing, and a craft that stands goes on standing.
- **Snapshot.** `CombatantState.chosen_target_hex` and a contest's
  `target_hex` are written only when set, and beside the figures, as every
  field new in this release is ("Rolling back to v0.9.32"). A snapshot saved
  before this loads with `None`.

The readings are in `tarmar_engine.house_rulings`
(`spell_aimed_at_any_hex`, `spell_aimed_at_a_hex`,
`workings_are_aimed_at_figures`, `step_back_shuns_the_aim`,
`felled_by_their_own_spell`).

## The Ball's burst and scatter (v0.9.33)

Every element's Ball strikes an area (Spencer's ruling of 2026-12-15,
tarmar-studio #368): full damage in the hex it lands in and half in the six
around it, to everyone there, the caster and friends included. One that misses
goes wide and bursts there the same way.

- **The area is data.** `Spell.burst` is a `BurstRules` (`edge_divisor`,
  `edge_radius`, `scatter_dice`, `miss_bands`) on every Ball and `None` on any
  other spell, a working included. `tarmar_engine.burst` reads it against the
  board (`burst_at`, `center_on`, `scattered_center`), for the engine and for a
  caller drawing what a cast would cover.
- **The center.** The hex the cast names, or the hex the named figure stands in
  as it lands (of several, the one nearest the caster). An aim that missed by 1
  to 3 goes one hex wide, by 4 to 6 two, by 7 or more three, in the direction
  of a 1d6: 1 is east, then counter-clockwise (`hexes.DIRECTION_NAMES`). It may
  land off the board; only hexes on the board are struck.
- **Events.** After the aim roll (and the `info` line of a miss): a `roll` of
  purpose `"spell scatter"`, for a miss only; a `status` with `{"spell",
  "burst": true, "center", "hexes", "struck", "scattered"}`, the center first
  in `hexes` and `struck` in the order struck; one `"spell damage"` roll, if it
  struck anyone; and a `damage` event for each figure struck.
- **A share.** A halved share's line says so, "takes 2 damage (half of 9 is 4,
  less 2 stopped by armour; ...)", and its payload adds `rolled` (9) and
  `divisor` (2); `raw` is the share (4), so `raw - stopped == net` holds as it
  always has. A full share's line and payload are unchanged.
- **The AI's price.** It aims a Ball at its nearest enemy, as before, and
  scores it by everyone it would strike where it is aimed and where a miss may
  carry it: its own side against it, conscious or not, and an enemy already
  down for nothing. The rationale prints both parts. The candidate's `forecast`
  is still its target's alone.
- **At once.** Whom it strikes is settled as it lands, so a caster their own
  Ball fells still strikes everyone in it.

The readings are in `tarmar_engine.house_rulings` (`ball_burst` and the other
`ball_` entries, `workings_do_not_burst`).

## Heal and Shield on a friend (v0.9.33)

Heal and Shield work on the caster or a friend beside the caster (Spencer's
rulings of 2026-12-15, tarmar-studio #372). Heal restores 1d6 Fatigue as
before, and 1 Body too on a strong casting roll. Shield adds 1 to the Target
Number as before, and takes 1 off the DEX a spell is aimed at that figure on.

- **Which spells.** `Spell.friend_beside` marks them. `Spell.body_when_strong`
  is the Body a strong roll restores, `Spell.aim_penalty` what a Shield takes
  off an aim roll.
- **Choosing.** The menu lists one cast for each figure the spell may be put
  on, the caster first, `target_id` naming it: the caster's own id, or a
  friend's. It lists them whether or not `every_target` is set. A cast with no
  `target_id` is the caster's own, as in a save or a replay made before this.
  `policy.spell_recipients(state, caster, spell)` is that list, and
  `policy.recipient_refusal(state, caster, figure)` says why a figure is not on
  it.
- **A friend** is a living teammate, conscious or not, in a hex next to the
  caster when the spell is cast. One who has died or walked off by then is
  refused in an `info` event (`spell`, `target_refused`, `reason`) before
  anything is rolled or spent, and the spell goes on nobody instead.
- **Moving.** The engine's step back before the cast, and the turn that ends
  it, keep the caster beside the friend they named. The caster does not turn to
  face them.
- **The event.** The `healed` status is as it was, with the friend's id under
  `target`. When a strong roll gave Body back it adds `body_healed` and `body`:
  "Ada heals 9 fatigue for Brin (29/40) and 1 body (21/27)".
- **A strong roll** is one whose success tier, in the injected magic rules,
  gives an effect bonus. With no magic rules there is none.
- **A friend's Shield** is kept on the friend, in
  `CombatantState.friend_spells`, a list of `FriendSpell` (`spell_key`,
  `caster_id`); `active_spells` is still a figure's own spells on itself.
  `combat_math.spells_on(figure)` is every continuing spell up on a figure,
  each counted once however many keep it up, and every Target Number, aim roll
  and forecast reads it. `BattleState.spells_kept_by(caster)` is every one a
  caster keeps up, with the figure it is on.
- **Against spells.** The 1 comes off any aim roll made at a shielded figure:
  a cast that names them or the hex they stand in, and a Ball's. It is off
  for a figure that is down too, where a dodge is lost. It changes nothing
  else a spell does.
- **Renewing.** The caster pays for each in phase 2, their own first. The
  events are as they were, and for a friend's the line names the friend and the
  payload adds `target`: "Ada renews Shield on Brin (1 mana, 8 left)". The
  cast's own event does too: "Shield shimmers around Brin". A friend who walks
  away, or falls, keeps it.
- **Ending.** It ends as any continuing spell does: unpaid, in a grapple
  without the mastery, or when its caster begins a craft. It also ends at once
  when the caster falls or dies or the friend dies, in a `status` event
  (`spell`, `target`, `ended`). Phase 2 ends one whose caster or friend a Game
  Master has struck down or removed between turns, or moved to another side,
  before the caster pays for it: "Shield on Brin ends: Brin and Ada are no
  longer friends".
- **Runaways.** `RunawayState.target_id` is the friend a Shield that ran away
  was cast on. Anchored, it stays on that friend, the anchorer's to renew, and
  the anchor's payload adds `friend`, since its `target` is the roll's number;
  with the friend dead or gone it stops.
- **Contests.** A countered Heal or Shield is pressed by casting it on the same
  figure.
- **Waking.** A healing spell, Heal or a working, wakes an unconscious figure
  when it leaves nothing that keeps it down: Fatigue and Body both above 0, and
  no mana emptied by a Runaway (`CombatantState.emptied_by_runaway`). A figure
  a Game Master put down with both above 0 is not woken, nor are the dead. After
  the `healed` status comes another, payload `woken` and `healer` (the caster's
  id): "Brin wakes, lying where it fell, and can act from the next turn".
  One that stays down gets a `status` that says why, payload `kept_down_by` (a
  list of `fatigue`, `body`, `mana` and `game_master`, all that hold) and
  `healer`: "Brin stays unconscious: its Body is still 0 or below".
  `CombatantState.woke_this_turn` holds the woken to that: it takes no action,
  counter or forced retreat until then, though it is `active` at once, for who
  is still in the fight and for whom an enemy may strike. What the fall ended
  stays ended. Its own continuing spells end in the phase 2 after a fall, so
  one woken by then may renew them.
- **The AI** prices a friend as it prices itself, and waking one above that, by
  the chance that the roll does it. It leaves to a player a friend whom more
  than lost Fatigue keeps down, and a Shield on any who is down. It puts no
  second Shield on a figure.
- **Workings** that heal are as they were: any living teammate, at any
  distance, and no Body.
- **Snapshot.** `friend_spells` and a Runaway's `target_id` are written only
  when set, beside the figures ("Rolling back to v0.9.32").

The readings are in `tarmar_engine.house_rulings` (`heal_on_a_friend`,
`healing_wakes`, `healing_wakes_when_nothing_else_keeps_it_down`,
`woken_figure_acts_next_turn`, `heal_strong_roll`, `spell_on_a_friend_beside`, `step_back_stays_by_the_friend`,
`shield_on_a_friend`, `shield_against_spells`, `two_shields_count_once`,
`friend_spell_ends_with_either`, `anchored_spell_stays_on_the_friend`,
`ai_weighs_a_friend_as_itself`).

## Classic log lines carry their outcome (v0.9.33)

A Classic log line that tells of a to-hit, cast, save or escape roll carries
how it came out (tarmar-studio #371), so an app can mark it without reading the
sentence:

```python
outcome = getattr(line, "outcome", None)  # any other line is a plain str
```

- **A line is still its sentence.** `classic.log_line.LogLine` is a `str`: it
  compares, prints, joins and goes to JSON as it always did, and no sentence
  changed. Copying and pickling keep the outcome. Text built from a line (a
  slice, an f-string, `line + "..."`, `str(line)`) has none.
- **The words.** A weapon's to-hit roll, a fumble's and a shield rush's:
  `"hits"` or `"misses"`. A cast: `"success"` or `"failure"`; but a missile
  spell that strikes someone other than its target `"hits"`, and one that dies
  against a figure in its path is a `"failure"`. A shot or a thrown weapon that
  strikes whoever it meets on its way, or after a miss, `"hits"` too: the flight
  rolled at them, though the line calls the hit unavoidable. A save against
  being tripped, a defence that throws a grapple off and an attempt to break
  out of one: `"success"` or `"failure"`, for the figure that rolled.
- **No outcome.** A line that tells of no roll: moves, passes and turns; what a
  spell or a blow then did; a blow with nothing in reach, the free hit a
  defender gets in a grapple, a cast lost before it was rolled, a foe too heavy
  to rush, a figure joining a brawl. Nor does a grapple that takes hold, whose
  line is about the attacker, who rolled nothing.
- **Snapshots.** `state_to_json` writes `log` as before and adds
  `log_outcomes`, one entry to a line, `null` for none. A snapshot without it,
  or with a count that does not match its log, loads with plain lines, and so
  does a line whose entry is none of the four words. Nothing else is compared:
  a log edited to the same number of lines keeps the outcomes where they were.

## Tarmar log lines carry their outcome (v0.9.33)

A Tarmar `roll` event has always carried what the roll was for and how it came
out, as `purpose` and `outcome`. The line after it that says so in words now
carries both too, so an app can mark that line with the dice hidden
(tarmar-studio #363). Only payloads changed: no sentence, roll or order.

- **In the roll's own words:** a retreat save, a survival save made, an escape
  from a hold or from hand-to-hand, drawing a dagger in close, keeping a craft
  through a hit, a Control Roll, a debt roll, an anchor roll, and a counter,
  whose line tells the caster's roll.
- **In an attack's words:** a spell's aim, `"attack"` with `"hit"` or `"miss"`,
  on the line of a miss, of a spell that lands in an empty hex, and of a Ball
  that bursts on its mark. One that strikes its target has no line but the
  damage it does, which is not marked.
- **Once to a roll.** A later line about what it led to does not repeat it: the
  cost of a failed debt, a craft lost, where a Ball that missed then burst.
- **Already there, and left alone:** a blow's and a grapple's line keep
  `outcome` beside `attack_roll`, and a cast's keeps `success`. None of them
  carries a `purpose`. A failed survival save is told by the `death` event.

## Held figures, the turn a hold ends, and Weapon Parry (v0.9.33)

Spencer's rulings of 2026-12-15 (tarmar-studio #372, tarmar-engine #127).
The house rulings record has an entry for each.

- **A held figure's Dodge and a spell (#127).** A figure that dodged and was
  then taken hold of got its -4 on the aim roll of a spell cast at it, where
  a missile at the same figure already found no Dodge. Now neither does.
  `combat_math.dodge_counts(figure)` is the one reading of whether a Dodge
  counts; the d20 attack, the aim roll and the forecasts of both ask it, and
  `combat_math.is_held(figure)` says whether a figure is held.
- **A held figure's shield (#372, D10).** It already added nothing to the
  Target Number; now it stops no damage either. What the figure wears still
  does, and the figure holding it keeps its own shield.
  `combat_math.stops_counted(figure)` is the one reading of what comes off a
  blow, a squeeze, a missile or a spell, the engine's and the forecast's.
  The engine is sent one figure for armour and shield together, so
  `CombatantState` gains `shield_stops`, the shield's part of it:

  | Field | What the game sends |
  |---|---|
  | `stops` | as before: the Stops of everything worn **and** of the shield carried ready |
  | `shield_stops` | the Stops of the shield carried ready, exactly as counted in `stops`; 0 with none, and for a beast |

  It defaults to 0, and is in a snapshot only when set, so a battle saved
  before it plays on as it did, the held figure keeping the stops. A value
  below 0 or above `stops` raises `ValueError`.
- **No forced retreat in the turn a hold ends (#372, D13).** Neither figure
  of a grapple that ended this turn forces a retreat or is forced into one,
  whichever way it ended; both may the next turn. Where a retreat would
  otherwise have been forced an `info` event says so: "Brana cannot force
  Corin back a hex: both of them were in a grapple that ended this turn", its
  payload `retreat_barred_by_a_hold` (the ids of those who were)
  and `victim`. The retreat chooser is not asked and no save is rolled.
  `CombatantState.hold_ended_this_turn` carries it through a turn played a
  phase at a time; it is in a snapshot only when set, and the next turn's
  start clears it. A `ForcedRetreatRules` of a game's own gets no such wait
  unless it defines `fresh_from_a_hold`.
- **What a Dodge says.** The log's line and the menu's DODGE now name all it
  gives: "Corin dodges (+4 TN vs missiles and thrown weapons, -4 DEX to aim a
  spell at it, this turn)". They said "+4 TN vs missiles". The rule is as it
  was, and so is the payload. `combat_math.DODGE_TEXT` holds the words.
- **Weapon Parry (#372, D14).** A figure that Defends with a melee weapon in
  hand adds 1 to its Target Number for each level of Weapon Parry, to a most
  of 3, on top of Defend's 4. Bare hands and a missile weapon in hand add
  nothing, nor does a beast, a held figure or a Dodge. The game sends the
  level:

  | Field | What the game sends |
  |---|---|
  | `weapon_parry_level` | the figure's level in the Weapon Parry skill, not capped, whatever weapon it holds; 0 without the skill, and for a beast |

  It defaults to 0 and is in a snapshot only when set. The log reads "Corin
  defends (+6 TN vs melee this turn: +4 Defend, +2 Weapon Parry)", with
  `weapon_parry: 2` in the payload, and the menu's DEFEND "+6 TN vs melee (+4
  Defend, +2 Weapon Parry); 0.300 base x ...". The AI reckons its blows at a
  figure that has defended against the whole bonus, and scores its own DEFEND
  the same with the skill as without. Without the skill each line and payload
  is as it was. `combat_math.defend_bonus(figure)` is
  the one reading of what a Defend adds, the d20 attack's, the log's and the
  forecast's.

## A shield and a weapon that takes both hands (v0.9.33)

Beside a weapon that takes both hands a shield gives nothing
(armor-and-shields.md; Spencer's direction of 2026-12-15, tarmar-engine #128,
tarmar-studio #373). A figure that changed to one during a fight kept its
shield. Now the Target Number bonus, the stops and the DEX penalty count
together or not at all, by the weapon in hand at that moment.

| Field | What the game sends |
|---|---|
| `WeaponState.two_handed` | does the weapon take both hands? On every weapon: in hand, spare or on the ground |
| `shield_bonus`, `shield_stops` | those of the shield carried ready, **whatever is in hand** |
| `shield_dex_penalty` | that shield's DEX penalty, 0 or less, exactly as counted in `dexterity`; 0 with none |

`stops` and `dexterity` include the shield's, always. The new fields default to
`False` and 0, so a battle saved before them plays on as it did. A
`shield_dex_penalty` above 0 raises `ValueError`.

- **Reading DEX.** `CombatantState.adjusted_dexterity` is the figure's DEX now;
  `dexterity_with(weapon)` is its DEX with another weapon in hand. A caller
  that shows or rolls against a figure's DEX reads these and not `dexterity`.
  `shield_counts` says whether the shield counts, `combat_math.shield_protects`
  whether it protects too: a held figure's does not, though its DEX penalty
  stays.
- **The log.** After the line that tells of the change, a `status` with payload
  `shield_counts`: "Brin's shield (+2 TN, 1 stop, -1 DEX) is out of use: the
  Great Hammer takes both hands", or "... is back in use". It follows every way
  a weapon is taken up or leaves the hand: READY, CHANGE, PICK UP, SHEATHE, a
  dagger drawn, a throw, a fumble, a break, and a weapon dropped to close, cast
  or craft. The menu's READY, CHANGE, PICK UP and SHEATHE say it beforehand.
- **The AI** adds to the score of READY, CHANGE and PICK UP WEAPON what the
  change keeps off, or takes off what it lets through
  (`ai_counts_the_shield_a_weapon_costs`). Which weapon it takes up is still
  the one it is best with.

The other readings are `shield_beside_a_two_handed_weapon` and
`shield_back_in_use_is_free` in `tarmar_engine.house_rulings`. Classic has no
such field.

## Weapon reach and STEP INSIDE (v0.9.33)

Every melee weapon is long, medium or short, and the length decides what it can
do inside an enemy's reach, which is hand-to-hand (Spencer's direction of
2026-12-15, tarmar-studio #369). At weapon's length nothing changes.

| Field | What the game sends |
|---|---|
| `WeaponState.length` | `"long"`, `"medium"` or `"short"`, weapons.md's Length column, on every weapon: in hand, spare or on the ground |

It defaults to medium, so a battle saved before it plays on as it did. A dagger
(`hth_usable`) is short whatever it sends. Bare hands are short; a bow in hand
and a beast have no length. Any other value raises `ValueError`.

| Inside | Strikes | Weapon Parry |
|---|---|---|
| long | nobody | none |
| medium | at -4 to hit, as before | as before |
| short (dagger, cestus), or bare hands | at +4, as before | as before |

- **A long weapon inside.** The menu has no ATTACK for it. One chosen before the
  enemy came in is lost: an `info` with payload `{"letter": ...,
  "stale_choice_refused": "long_weapon_in_hand_to_hand"}`. That holds whoever
  it was aimed at, an enemy stepping away with DISENGAGE included.
- **A cestus** is never dropped to close and needs no drawing. A dagger drawn or
  a spell that needs the hands still drops it.
- **STEP INSIDE (`y`, `actions.STEP_INSIDE_OPTION`)** is on an engaged figure's
  menu for each enemy beside it with a longer weapon. It may Shift first. The
  enemy makes one free attack, an ordinary blow; if that does damage the figure
  is stopped at weapon's length, and otherwise the pair are in hand-to-hand.
  `movement.why_no_free_strike(state, enemy, stepper, anchor=None)` says why an
  enemy would make none, for the stepper where it stands or at another hex, or
  `None` where it would.
- **Where it may Shift.** Only to a hex beside that enemy, as for an ATTACK or
  an ATTEMPT HTH ("A Shift ends beside its target").
- **The log.**

  | Payload key | On |
  |---|---|
  | `free_strike`, `target` | the line before the free attack |
  | `stepped_inside`, `target` | the step's outcome, true or false |
  | `no_free_strike` | the same line, with the reason when there was no free attack |
  | `step_inside_refused` | a step lost because the board changed: `no_target`, `out_of_reach`, `already_inside` or `not_longer` |
  | `stale_choice_refused: "weapon_lost"` | an ATTACK or CHARGE ATTACK lost with the weapon the figure's own free attack fumbled away or broke |

- **The AI** scores STEP INSIDE by the fight it opens, and expects a figure with
  the shorter weapon to step back inside one that breaks away.
- **Renamed.** `combat_math.strikes_with_a_dagger_in_close` is
  `strikes_short_in_close`. `weapons.has_short_weapon(figure)` says whether a
  short weapon is in hand, and is what a game's menu should ask where it asked
  for a dagger.

The readings are in `tarmar_engine.house_rulings`, from
`weapon_length_decides_in_close` to `ai_steps_inside`. Classic has no such
field or option.

## A Shift ends beside its target (v0.9.33)

An ATTACK or ATTEMPT HTH could be given a Shift to a hex not beside its target,
when the target faced away or was down and so engaged nobody. The figure then
reached no one and its turn was lost (tarmar-engine #132).

- `movement.legal_destinations`, `move_refusal` and `refusal` take `target_id`.
  With one, ATTACK, ATTEMPT HTH and STEP INSIDE
  (`movement.BESIDE_TARGET_OPTIONS`) have only the hexes beside that enemy, and
  CAST SPELL on a friend only those beside the friend. Pass the candidate's
  `target_id` whatever the option: every other option has the same hexes with
  one as without.
- Any other hex is refused as `"leaves_target"`, "that hex is not beside Brin",
  and the option is done from where the figure stands. With no hex left there is
  no Shift to offer.
- A caller that passes no `target_id` gets the hexes it did, but the engine
  checks the hex against the target when the option is chosen and again when it
  moves.

## Rolling back to v0.9.32 (v0.9.33)

A battle saved by this release loads in v0.9.31 and v0.9.32 and plays on there
by their rules, so an app can go back to either (tarmar-studio #365).

- **How.** Those releases refuse a figure, a weapon or a state it holds that
  has a field they do not know, and pass over a key they do not know at the top
  of the snapshot. So `BattleState.to_dict` writes a field new since v0.9.32,
  when set, under `"figure_additions"`, by combatant id, or for a weapon on the
  ground under `"ground_weapon_additions"`, by its place in the list.
  `from_dict` puts each back.
- **A later field** needs nothing more: one that
  `snapshot_baseline.FIELDS_BEFORE_ADDITIONS`, the record of what v0.9.32 has,
  does not name is saved apart. One on the battle itself stays at the top,
  which those releases pass over, and is written when set. (From v0.9.39 a
  field v0.9.38 lacks too goes under `"later_additions"` instead: "A weapon's
  own modifier to hit".)
- **What a rollback loses** is what is under those keys. A battle that comes
  back up after it loads without them: no hex aimed at, no friend shielded, no
  shield's share of the stops, no level of Weapon Parry, no weapon that takes
  both hands, so a shield counts beside any, and no length, so every weapon but
  a dagger swings in hand-to-hand at -4. v0.9.32 has no STEP INSIDE.
- **For an app that saves one figure.** `asdict` writes every field in place,
  which those releases refuse. `to_dict()["combatants"][0]` loads in them, but
  leaves out what is in `to_dict().get("figure_additions")`: keep that too, and
  give it back to `from_dict` under the same key.

## A figure is "they" in every line (v0.9.34)

Some lines and refusals called a figure "it", beside others that said "they".
Every one now says "they", "them" and "their", in a Tarmar battle and a Classic
one: "Brin wakes, lying where they fell", "Brin stays unconscious: their Fatigue
is still 0 or below", "Spear jogs 4 hexes toward Mage, ending 4 hexes south-west
of their start", "Orc staggers under the blow but keeps their feet". "It" is
left for a weapon, a spell and a hex.

Only words changed. No rule, roll, score, event, payload key or saved field did.
A candidate's `rationale` in a `decision` payload is one of the texts reworded,
and so is the `reason` of a refusal. An app that looks for one of these
sentences has to look for the new words, and for the old ones too if it shows
battles logged before this. Earlier sections here quote the old ones.

## Where they will stand, and names joined with "and" (v0.9.35)

A turn's decisions are logged before anyone moves. A cast aimed at a hex with a
Shift chosen is made after the Shift, so its rationale now counts from where the
caster "will stand": "Aimed 2 hexes north of where they will stand", or "Aimed
at the hex they will stand in". `policy.aimed_at_hex` says so when the `actor`
it is given stands in the candidate's `destination`, so a caller passes the
board with the Shift already made, as it has to for the bearing to be right.
With no Shift it says "where they stand", as the lines of the cast itself do.

Names in a sentence are joined as "Ada and Bram", or "Ada, Bram and Cy"
(`combat_math.listed_text`): whom a Ball strikes, who countered a spell or a
craft, whom a figure left hand-to-hand with, and the partners a break-away
forecast names. "Movement order: Ada, Bram" keeps its commas, being a sequence.

Only words changed, as in v0.9.34.

## Armour is no help against a Ball (v0.9.36)

Whether armour helps against a spell goes by how the spell reaches a figure
(Spencer's ruling of 2026-12-16, tarmar-studio #403). A Ball is all round them
at once, so neither armour nor a shield takes anything off it, whatever its
element, in the hex it lands in or beside it. Beside it is still half, rounded
down.

| How it reaches them | Spells | Armour and shield stops |
| --- | --- | --- |
| Thrown at them | Missile, Bolt | come off, as before |
| All round them at once | Ball | no help (new) |
| On the body or mind directly | Fatigue, Wound | no help, as before |

- **The field.** `Spell.ignores_armour` is now `True` on every element's Ball.
  `combat_math.stops_against_spell` reads it, as it did for Fatigue and Wound,
  for the damage dealt and for the AI's forecasts alike.
- **What an app sees.** A Ball's `damage` events have `stopped` 0 and `net`
  equal to `raw`. Its forecast has `armour_stops` 0. The AI rates a Ball at
  armoured enemies higher than it did, and at armoured friends, and itself,
  worse.
- **The log's line.** A spell that skips armour now says so: "takes 9 damage (9
  rolled, armour no help; ...)" where it said "less 0 stopped by armour". That
  is a Ball, Fatigue, Wound and any True Magic working with `ignores_armour`.
  Its forecast on the menu and in the log says the same, "(2d6, armour no help)"
  for "(2d6 less 0 armour stops)". The payloads are the same, and so is the line
  of every other blow, one at a figure in no armour included.
- **In the v0.9.33 section above,** the example "half of 9 is 4, less 2 stopped
  by armour" was a Ball's line then. The payload keys are the same.

The reading is `spell_damage_armour` in `tarmar_engine.house_rulings`.

## A charge at an archer who will step back (v0.9.37)

An archer who shoots, and a caster who casts, steps back up to two hexes in
Final Movement. A plain CHARGE ATTACK jogs before that step, so it ended beside
an archer who then stepped away from it, and fell short. The AI did this turn
after turn: the charge held for Final Movement scored exactly the same, and a
tie goes to the option listed first (tarmar-engine #140).

Each charge is now priced by whether the enemy is still there to strike:

| The enemy | Plain charge | Held for Final Movement |
| --- | --- | --- |
| has chosen to shoot or cast, and will step away | 0.000 | the blow |
| has chosen to, and has nowhere to step | the blow, if it needs no way in close that their turn to face it shuts | the same |
| has not chosen yet | the blow, and first of the two | the blow |

The last row is why a plain charge is still right for a figure that moves
first: it engages the archer, who may then not step away.

Every step back owed is taken on the board each charge is judged by, not the
target's alone: a figure behind the target may step first and leave it room, or
step into the charge's way. The AI passes over a nearer enemy whom neither
charge will strike for one that a charge will.

- **What an app sees.** A charge that will not land has a score of 0, no
  `forecast`, and a rationale that ends with the reason: "but Bowman steps back
  in Final Movement, 3 hexes from where the jog ends, so the charge falls short
  = 0.000". The AI's CHARGE ATTACK may name another target than before, when the
  nearest enemy is one that no charge will strike; its rationale says so. Only
  the two CHARGE ATTACK options and their held copies change, and a MOVE, which
  now gives way to a charge only where one of them lands.
- **`tarmar_engine.step_back`** is the step itself, moved out of the engine's
  turn runner so that the engine and the forecast take the same one.
  `PREFERRED_STANDOFF` and `WALK_SLOW_MAX` moved there with it.

## A push is the pusher's choice, and ends hand-to-hand (v0.9.38)

special-combat-situations.md lets a figure that hurt an enemy and came through
unhurt push that enemy back. The engine now asks whether to, and a push always
puts the two back at weapon's length (Spencer's rulings of 2026-12-16,
tarmar-studio #385).

- **The chooser may decline.** `policy.RetreatChoice` has a third field, `push`
  (default true). `RetreatChoice(destination=None, advance=False, push=False)`
  leaves the enemy where it is, with one `info` event, "Fighter 1 does not push
  Fighter 2 back", payload `{"retreat_not_forced": true, "victim": <id>}`
  (`engine.RETREAT_NOT_FORCED`).
- **The chooser is asked about an enemy with nowhere to go too**, who saves or
  falls if pushed. `hexes` is then empty, so a chooser that takes `hexes[0]`
  must look first; answer with `destination=None`. An enemy who is not moved
  stays in hand-to-hand.
- **The chooser's last argument is `may_follow`, a list, where it was the
  boolean `may_advance`:** those of `hexes` a push to which the pusher may
  follow. An enemy larger than a hex may still cover the hex it stood in, and
  the engine dropped an advance into it without a word. An advance outside the
  list is now refused with a `ValueError`, as a hex outside `hexes` is. Nor does
  a pusher beside such an enemy's flank follow to where its head was, two hexes
  off. `retreat.hexes_to_follow` is the rule.
- **A chooser may answer `None`**, for a push its player was never asked about:
  nobody is pushed, and no line says they declined.
- **A push ends hand-to-hand between the two, even if the pusher follows.**
  Both records are parted, with the `hth_ended` line after the push's own. The
  pusher stays in hand-to-hand with another partner its advance leaves it
  beside.
- **The AI still pushes straight back** where that is clear, and follows unless
  it holds a missile weapon. With a dagger in hand it now stays in
  hand-to-hand instead when the enemy has a longer weapon in hand, slung or
  lying within reach, unless the enemy has nowhere to go: a nimbler figure with
  a dagger won 767 of 1000 fights against a pike this way, and 592 by always
  pushing.

The vendored `spec/combat/action-options/special-combat-situations.md` says that
a push is optional and that one made from hand-to-hand ends it.

The readings are `forced_retreat_choice` and `a_push_ends_hand_to_hand` in
`tarmar_engine.house_rulings`. The classic profile's force retreat is another
game's rule and is unchanged.

## A weapon's own modifier to hit (v0.9.39)

A weapon may carry a modifier to hit of its own, a magic or granted bonus the
item has (tarmar-studio #431). `WeaponState.to_hit_modifier` (default 0)
holds it.

- **Where it counts.** `combat_math.attack_numbers` adds it to `bonus` for
  the weapon in hand wherever the striker's skill counts: a swing at weapon's
  length or at range zero, a dagger's swing or strike in close, a free strike,
  a missile, a thrown weapon, a strike back with a dagger. The AI's forecasts
  are built from the same numbers, so the menu gives the bonus the dice are
  rolled with.
- **Where it does not.** A blow made with `ignore_attacker_skill`, which no
  weapon skill reaches: a strike made bare-handed with the weapon dropped
  first, the grapple attempt and the Squeeze.
- **It travels with the weapon,** slung, thrown, dropped and picked up.
- **Damage and armour need nothing here.** A weapon's own damage modifier is
  the game's to fold into `damage`, and an armour's into what it sends for
  the figure's stops and DEX.
- **Saved battles load in every release back to v0.9.31.** v0.9.33 to v0.9.38
  put back what is under `figure_additions` and `ground_weapon_additions` and
  build each figure and weapon from the whole, so a field there they have no
  name for refuses the battle, as one on the figure does in v0.9.31 and
  v0.9.32. So `to_dict` writes a field v0.9.38 lacks, when set, under
  `"later_additions"`: the figures' under `"figures"` by combatant id, the
  ground's weapons' under `"ground_weapons"` by place, as the older keys hold
  theirs. Every release before this one passes over that key.
- **Every later field goes there too,** with nothing more to do: one that
  `snapshot_baseline.FIELDS_BEFORE_LATER_ADDITIONS`, the record of what
  v0.9.38 has, does not name. `from_dict` reads that key leaving out any
  field it has no name for, at any depth under `later_additions`, so a battle
  from a later release loads in this one without what it lacks there. A field
  it has no name for on the figure itself, or under `figure_additions` or
  `ground_weapon_additions`, still refuses the battle, as before.
- **What a rollback loses** is the modifier, once the older release saves the
  battle: a turn played there writes it back without `later_additions`, and
  rolled forward again every weapon in it has modifier 0 for good, as one
  saved before the field does. Only a battle the older release never saved
  still has the key, and gets its modifiers back. Back to v0.9.33 to v0.9.38
  a saved battle keeps what is beside the figures; back to v0.9.32 it loses
  that too ("Rolling back to v0.9.32").

What a game has to do: send `to_hit_modifier` on each weapon that has one.
A weapon sent without it strikes as it did. A game that saves one figure by
itself keeps the figure's entry under `later_additions["figures"]` with it, as
it keeps the one in `figure_additions`.

## The start-of-turn missile step, public (v0.9.40)

`TurnRunner.start_of_turn_missile_state()` was private
(`_start_of_turn_missile_state`). It is the last of the steps a whole turn
takes before initiative, after the turn count goes up and every figure's
`reset_for_turn()`: the crossbow in hand comes a turn closer to loaded, an
active figure that starts the turn disengaged has its One Last Shot back, and
hand-to-hand ends, with no event, for a pair no longer adjacent and fighting.
A host that counts turns and resolves one action at a time, without running
whole turns, calls it at the start of each turn so reloading and the last shot
follow the engine's rules (tarmar-studio #427). It clears no per-turn flag:
the host still calls `reset_for_turn()` on each figure itself. Nothing else changed: the step does what it did, and
`run_turn` calls it where it did.

What a game has to do: nothing, unless it called the private name, which is
gone.

## What it sits on

- **hexarena** — hex geometry: coordinates, facing arcs, range bands,
  reachability (`tarmar_engine.hexes` is the engine-flavoured layer over it).
- **tarmar-rules** — the drift-guarded d20 resolution core
  (`tarmar_engine.resolution` is the engine's face of it, plus the §8
  Hybrid-armour decomposition helpers).

Both are tag-pinned git dependencies in `pyproject.toml`; bump a pin by
editing the `@vX.Y.Z` ref in a commit CI tests.

## The boundary

The engine never imports Django. A consuming game adapts its models to the
`state` dataclasses at its own boundary (tarmar-studio: `battle/adaptation.py`),
injects a roller with the `common.rolling.Roller` interface, and receives
every event — per action, per roll — through a sink callback. Weapon and
armour data arrive as `weapon_class`/`armour_tier` strings; catalogs stay in
the games.

## Spec snapshot

`tarmar_engine/spec/` vendors the rules markdown the mechanics are
drift-guarded against (source of truth:
`tarmar-studio/reference/content/public-rules/`). This package's
`tests/test_rules_drift.py` guards code against the snapshot; tarmar-studio
guards the snapshot against its live rules text, so an edit to either side
without the other fails loudly somewhere.

## Development

```bash
uv sync          # installs the tag-pinned deps + dev group
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pyright
```

Releases are tags: bump `[project] version`, tag `vX.Y.Z` on the same commit
(the tag-version-guard workflow rejects a mismatch), and consumers bump their
pin.
