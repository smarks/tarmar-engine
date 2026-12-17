"""Seeded battles recorded on tarmar-engine v0.9.21, for the True Magic work
(tarmar-engine #77).

That work moves the whole of a cast (the counter, the casting roll, the
payment, the Control Roll, the aim, the effect, the debt roll) into pieces a
working will share. Nothing a v0.9.21 battle can do may change on the way, so
``tests/fixtures/event_streams/v0_9_21.json`` holds what each battle below
logged on the v0.9.21 engine (commit e09b045), and
``test_event_stream_regression`` runs each on the current engine and compares
event for event, and the state the battle ended in.

Re-recorded for tarmar-engine #79, which offers a counter only against an
enemy that could cast this turn. Thirteen of the 22 battles changed, all of
them battles where figures draw from their menus. In each, the first event
to differ from the v0.9.21 recording was a decision whose menu had lost
counter candidates and nothing else, the rest in the same order, and, in two
of them, a choice the seeded draw then landed on differently. The other nine
battles replay as v0.9.21 logged them.

Re-recorded for tarmar-engine #92, which names a step away by compass point
("Step away to the west") where it printed axial coordinates ("Step away
toward (-1, 0)"), and the log's one-hex shift and hand-to-hand disengage
the same way. 112 decisions changed, every one a decision whose menu holds
a DISENGAGE, Break Away or Struggle Free with a step to name; none of these
battles shifts or disengages from hand-to-hand, no other event and no final
state changed. Run on the engine before and after, every battle's events
and final state are equal but for those words.

Re-recorded again for tarmar-engine #90, which prices DEFEND by the melee
blows the adjacent enemies' own menus would aim at the figure, and DODGE by
the shots the menus of enemies with a missile weapon in hand would. Five of
the 22 battles changed, in sixteen decisions between them, each in the one
candidate named here:

* skirmish on seeds 1 and 2 and standoff-mages on seed 2, twelve decisions:
  a figure beside an archer carries DEFEND at 0.000 where it carried a score
  for the bow swung as a club;
* standoff on seed 1, three decisions: Blade's DEFEND counts the Caster's
  swing alone (2.940, then 2.572) where it added a swing for the Bowman,
  who has lost its bow and, bare-handed with no way into hand-to-hand, has
  no strike on its menu. The score stays at its cap, 0.300;
* skirmish-mages on seed 3, one decision: the Mage's DODGE, and the yielded
  copy of it, score 0.000 with nobody to close on where they scored 0.300
  against an Archer ten hexes off that is engaged, and so has only a One
  Last Shot at the enemies beside it.

No other candidate changed, no choice, no other event and no final state.
The other 17 battles replay as they were recorded for #92.

Re-recorded for tarmar-rules#4 (engine v0.9.28), which adds the wielder's
STR ladder value to an armed blow's damage, a Piercing weapon the larger of
STR and DEX. Every figure here is STR 12, +1, so all 22 battles changed:
every weapon's forecast on a menu now carries the bonus (``2d6+1``), and
every armed hit rolls it. In the 18 battles of mages drawing from their
menus only the menus changed, but for two (teams-mages on seed 4,
standoff-mages on seed 2) where an armed blow landed with the bonus. Six
battles end in a different state: skirmish on seeds 1 and 2,
standoff on seeds 1 and 2, and those two. Run with the STR term held at 0
(``replay_scenarios.without_strength_damage``), every battle logged what the
#90 recording held, event for event, and ended in the same state.

Re-recorded again for tarmar-engine #88, which scores MOVE at nothing where
the menu's own CHARGE ATTACK reaches the enemy the move would close on, and
scales DISENGAGE by the melee threat DEFEND is scaled by for a figure with a
blow of its own to give up for the step. All 22 battles changed, in 254
decisions between them, each in the candidates named here and nowhere else:

* MOVE and its yielded copy, 162 decisions in 19 battles: 0.000, "a CHARGE
  ATTACK jogs to [the enemy] and strikes this turn, so moving gains nothing
  over it", where they scored 0.500 (160 decisions) or 1.000 (2) for
  closing on an enemy the figure's charge reached;
* DISENGAGE, 92 decisions in 11 battles: its working gains the threat scale
  DEFEND prints beside it. In 51 of them the threat is 2 or more a turn
  (2.087 to 3.757), the scale is 1.000 and the score is what it was (0.100,
  or 0.400 for a hurt figure); in the other 41 it is less (0.100 becomes
  0.000 to 0.094, 0.400 becomes 0.000 to 0.374).

No other candidate changed. No choice changed either: in the four battles
the AI plays (71 of the 254 decisions) the option it chose is in every one
a candidate that did not change, and in the 18 drawn from the menu the draw
does not read the scores, so it lands on the option it landed on (six times
a MOVE or DISENGAGE with a changed score). No other event and no final
state changed.

Those counts are against the recording for tarmar-rules#4, the STR term on.
With the term held at 0 the same change is 257 decisions against the #90
recording (MOVE in 162, DISENGAGE in 95, the threats without the bonus),
again with no choice, no other event and no final state changed. #88
recorded that on the engine before the bonus, and
``test_event_stream_regression`` checks every battle, run with the term at
0, against that recording's hash. So the chain to the #90 recording holds
through both re-records: these two scores alone on one side, the STR term
alone on the other.

Re-recorded a second time for tarmar-engine #88, which scores MOVE at
nothing for a figure with a bow, a sling or a crossbow in hand where the
weapon strikes from where it stands and closing sets up no better blow. 54
decisions changed in 11 battles (skirmish on seed 1, standoff on seeds 1
and 2, and all eight of their mage battles), every one an archer free with
its bow loaded, the Archer of skirmish or the Bowman of standoff, and each
in the one candidate named here and its yielded copy:

* MOVE: 0.000, "a MISSILE ATTACK shoots [the enemy] from here, and closing
  sets up no better blow, so moving gains nothing over it", where it scored
  0.500 for closing within a jog (33 decisions) or 1.000 from beyond one
  (21).

No other candidate changed, and no choice: in the three battles the AI
plays (11 of the 54 decisions) the archer already took its shot, and the
draws of the other eight do not read the scores and landed on no MOVE. No
other event and no final state changed. No recorded decision is one the
tie rule that came with the price decides, a MOVE scored at nothing coming
after its equals. The same 54 decisions, and nothing else, change with the
STR term held at 0.

Re-recorded for tarmar-engine #115, which prices the MOVE of a figure with
no weapon in hand by what the run carries it to: a weapon lying on the
ground, or an enemy it may fight in close. Two battles changed, each in one
figure whose weapon a fumble had taken and whose MOVE scored 0.500 for
closing within a jog on a swordsman it may not take into hand-to-hand. It
now reads "No weapon in hand: no run gets nearer to a weapon lying on the
ground or to an enemy it may fight in close, so moving gains nothing",
scores 0.000 and names no enemy:

* skirmish on seed 1, turn 6: the Sword, its Broadsword dropped beside it.
  One decision, in the MOVE and its yielded copy. It chose PICK UP WEAPON
  and still does; no other event and no final state changed.
* standoff on seed 1, turn 4: the Bowman, whose Small Bow broke on its
  second fumble the turn before, three hexes from the Blade with nothing on
  the ground. Every option on its menu then scored less than the MOVE's
  half, so it ran two hexes at the Blade for a Fatigue, and ran again. With
  every option at 0.000 the MOVE is still the first of them, but it names
  nowhere to go and the Bowman stands. From that decision the battle is
  another one: 171 events where 177 were recorded, and the Bowman ends it
  with the 2 Fatigue it had spent running.

The DODGE of a figure with no weapon in hand, which #115 also gave a jog
to a weapon or into a foe, changes no recorded decision. With the STR term
held at 0 the Sword is never disarmed, so skirmish on seed 1 is as it was
and standoff on seed 1 changes in the same decision and the same way.

Re-recorded once more for #115's last two rules for MOVE. Two battles
changed, one for each rule:

* A MOVE that scores nothing comes after its equals, whatever its reason
  (it did so only where a charge or a shot did its work). standoff on seed
  1: the Bowman above, in the five decisions from turn 4 on in which every
  option scores 0.000, takes the DODGE where it took the MOVE and stood,
  and each is followed by the DODGE's own line, "Bowman dodges (+4 TN vs
  missiles this turn)". 176 events where 171 were recorded; no other
  event's wording changed, and the final state differs in the Bowman's
  last choice and its dodging, and in the sequence numbers after them.
* A MOVE whose run would cost the figure its last Fatigue scores nothing.
  skirmish-mages on seed 3: the Mage, down to 1 Fatigue ten hexes from the
  Sword, in the four decisions of turns 4 to 7. Its MOVE and the yielded
  copy go from 1.000 to 0.000, "it has 1 Fatigue left and the run costs 1,
  which would fell it, so moving gains nothing". The battle is drawn from
  the menu and the draws landed on no MOVE, so no choice, no other event
  and no final state changed.

The first rule leaves one MOVE alone: with no enemy standing ("No enemies
remain to close on") the choice is idle and the MOVE keeps its place in the
tie, so the recorded decisions that end a battle on it are as they were.
Both battles change in the same
decisions and the same way with the STR term held at 0.

Re-recorded for tarmar-engine #65, fixed with #89: what a hit is forecast to
deal counts the natural 20 for its whole share of the hits, one in 20 x
P(hit) where it was counted as one in twenty, and counts the severe
critical that 20 becomes when it is confirmed. All 22 battles changed, in
323 of their 430 decisions, each in what a blow is forecast to deal and
nowhere else:

* CHARGE ATTACK (162 decisions in 19 battles), ATTACK (92 in 11), MISSILE
  ATTACK (54 in 11) and ONE LAST SHOT (4 in 2), with their yielded copies:
  the expected damage of a hit goes up, and the score it is multiplied
  into, by 6% to 68% (a Broadsword's 2d6+1 less 3 armour stops at P(hit)
  0.300 is 6.517 where it was 5.350, and scores 1.955 where it scored
  1.605). P(hit), the target number and the winning faces are as they
  were.
* DEFEND (96 decisions in 11 battles) and DISENGAGE (81 in 10): the threat
  each is scaled by is those same blows aimed at the figure, so the
  incoming damage printed in its working goes up. In 30 decisions of each
  the threat is under 2 a turn and the score goes up with it; in the rest
  the scale is at its cap and the score is what it was.

No other candidate changed, and no choice: in the four battles the AI plays
(96 of the 323 decisions) it chose the option it chose before, and the
draws of the other 18 do not read the scores. No other event and no final
state changed. No recorded decision is made in hand-to-hand with a break
away on its menu, so nothing #89 changed in that forecast (the partner's
own roll, the free turns before it is taken back, a weapon taken up, the
rate a figure that gets further is scored at) shows in these battles.

With the STR term held at 0 the same change is 327 of 431 decisions (CHARGE
ATTACK in 162, ATTACK in 94, MISSILE ATTACK in 55, ONE LAST SHOT in 4,
DEFEND in 98 and DISENGAGE in 83, and one HTH ATTACK offered on an archer
with its back to the wall), again with no choice, no other event and no
final state changed.

Re-recorded for tarmar-studio #248, which names the figure a survival save
was rolled for by its ``combatant_id``, and gives the Fatigue and Body it
rolled at, in the payload of the save's ``roll`` event and of the ``info``
event of a save made (``engine.SURVIVAL_SAVER_KEY``,
``state.FATIGUE_POOL``, ``state.BODY_POOL``). Thirteen events changed in
five battles (duel-mages on seed 2, teams-mages on seeds 2 and 4,
teams-mages-lifted on seeds 1 and 2): nine survival rolls, five of them
fatal, and the four "clings to life" lines of the saves made. Each changed
in its payload alone, by those three keys: with them taken out, every
battle logs what the recording before it holds, event for event, and ends
in the same state, with the STR term on and held at 0 alike.

Re-recorded for tarmar-engine #89's price for DODGE, which counts each
enemy with a shot at the figure by what its shots forecast, in full at 2 a
turn and by its share under that, where it counted 0.300 for each whatever
its shot could do. 82 decisions changed in 12 battles (skirmish and
standoff on seeds 1 and 2, and all eight of their mage battles), each in
the DODGE of a figure one archer has a shot at, the Archer of skirmish or
the Bowman of standoff, and in its yielded copy:

* DODGE: "1 missile threat(s): 0.300 base x [scale] threat scale ([shot]
  expected incoming damage from [the archer] / 2, capped at 1.000)", where
  it read "1 missile threat(s) x 0.300 each". The score is 0.274 in 29
  decisions (the arrow forecasts 1.829), 0.247 in 29 (1.645), 0.219 in 3
  (1.461), and 0.058 to 0.076 in the Spear's 16 (0.386 to 0.503). In the
  other 5 the shot forecasts 2.013, over the 2 a turn that counts in full,
  and the score is the 0.300 it was.

No other candidate changed, and no choice: in the four battles the AI plays
(10 of the 82 decisions) it chose the option it chose before, and the draws
of the other eight do not read the scores. No other event and no final
state changed. With the STR term held at 0 the same change is 81 decisions
in the same 12 battles (the arrow forecasts less without the bonus, so the
scores are 0.207, 0.187 and under).

Re-recorded for the expected damage of a hit worked exactly
(``combat_math._exact_expected_damage``; tarmar-engine #65). It was a sum of
floats whose last bit depended on the interpreter: Python 3.12 changed how
``sum`` adds them, so three d6 came to 10.500000000000002 on 3.11 and 10.5
on 3.14, and a figure that is an exact tie at the third decimal printed one
way on the one and the other way on the other. The recording, made on 3.14,
did not replay on 3.11. Worked in whole numbers and fractions, a tie is
settled by the one float nearest it, on every interpreter. One class of
recorded figure is such a tie and moved: the Spear's 1d6+1 at P(hit) 0.400
is 5.1125 a hit and prints 5.112 where it printed 5.113, in the Spear's
CHARGE ATTACK and ATTACK, 22 decisions in 6 battles (skirmish on seeds 1
and 2 and its four mage battles). The score it is multiplied into, 2.045,
is what it was, and no choice, other event or final state changed. With the
STR term held at 0 the tie is the bows' 1d6-1 at P(hit) 0.400, 3.112 where
it printed 3.113, in the MISSILE ATTACK of 27 decisions in 10 battles, and
``test_event_stream_regression`` holds every battle run with the term at 0
to the hash of that recording.

Re-recorded for tarmar-engine #116 (Spencer's rulings of 2026-12-08). A
CHARGE ATTACK may end in hand-to-hand (``actions.CHARGE_HTH_OPTION``), a
strike under the entry conditions an HTH ATTACK (t) needs; and hand-to-hand
needs free hands or a dagger in hand, so a figure holding any other weapon
is offered that charge and t as dropping the weapon (free) first, which out
of close the AI scores 0.000, keeping its weapon
(``ai_keeps_its_weapon_out_of_close``). Eight of the 22 battles changed. In
the two the AI plays that changed, skirmish on seeds 1 and 2, only menus
did, in 4 and 2 decisions: in turn 1 the Spear and the Sword are offered the
charge into close and its yielded copy at 0.000, and later, engaged, the
Sword the strike; on seed 1, turn 6, the Sword, its Broadsword dropped
beside it, is offered the charge at the Archer and scores it 0.000, since
the Broadsword is there to take up, and chooses PICK UP WEAPON as it did.
No choice, other event or final state changed. In six battles where figures
draw from their menus (skirmish-mages on seeds 1 to 4, standoff-mages on
seeds 1 and 4), the first event to differ is a decision whose menu gained
the charge and its yielded copy and nothing else, and the seeded draw then
landed differently; four of them end in a different state (skirmish-mages
on seeds 2 to 4, standoff-mages on seed 1). The one anchor roll the battles
made, in skirmish-mages on seed 2, went with its draws, so teams-mages on
seed 6, which makes one, joins the fixture. No recorded battle puts a
figure holding such a weapon in hand-to-hand, so none swings at range zero
or drops a weapon to close. With the STR term held at 0 the same eight
battles change the same way.

Re-recorded again for Spencer's rulings 10 to 14 of 2026-12-08 on
tarmar-engine #116. SHEATHE WEAPON is offered to a standing engaged figure
(w) or one in hand-to-hand (x) with a weapon in hand, and the AI scores it
0.000, never sheathing (``ai_does_not_sheathe``). Fourteen of the 23
battles changed, against the recording above, and each first differs in a
decision whose menu gained w and nothing else. In the four the AI plays
(skirmish and standoff on seeds 1 and 2) only menus did, in 24, 30, 13 and
9 decisions; no choice, other event or final state changed. In the ten
where figures draw from their menus (duel-mages on seeds 1 to 4,
skirmish-mages on seeds 2 and 4, teams-mages on seeds 1 and 6,
standoff-mages on seeds 1 and 2) the seeded draw then landed differently
and the battle ends in a different state: skirmish-mages on seed 2 draws a
sheathe, and standoff-mages on seed 1 a cast in close that drops the
weapon. The other rulings (Strike Back drops the weapon, casting in close
drops it, a melee attack in close at range zero whoever it is aimed at, a
dagger's at the HTH +4) change no recorded AI battle: none puts a figure
holding a weapon in hand-to-hand. With the STR term held at 0 the same 14
battles change the same way.

Re-recorded for tarmar-engine #97, which names where a move ended by its
bearing from the start, as every far hex is now named, and counts its steps
as every distance is counted: "Spear jogs 4 hexes toward Mage, ending 4
hexes south-west of its start" where it logged "Spear jogs 4 hex(es) toward
Mage, ending 4 hex(es) from its start", and each such line's payload gains
the ``bearing`` it names. 42 movement lines changed in 15 of the 22 battles,
28 moves toward a target and 14 steps back from one; four of them end off
the six lines and name both legs, and none ends at a compass point between
two equal legs, so every recorded ``compass`` is null. No other event, no
decision and no final state changed, and with the STR term held at 0 the
same 42 lines change in the same battles and nothing else does. Each new
bearing is ``hexes.bearing`` of the line's own ``from`` and ``to``.

Re-recorded once more when #97 and tarmar-studio #248 were merged onto
#116's engine for v0.9.31. Each had been recorded on the engine before
#116, and #116 had moved where battles go, so their counts above no longer
hold; this recording takes both onto #116's. Against #116's recording, 17
of the 23 battles changed, and only in #97's movement lines and #248's
survival-save payloads: 45 movement lines in 15 battles (32 moves toward a
target, 13 steps back from one, 5 of them ending off the six lines and
naming both legs), and 9 survival-save events in 4 battles (7 rolls and 2
"clings to life" lines; teams-mages on seeds 2 and 4, teams-mages-lifted
on seeds 1 and 2). No event of another kind, no decision, no event count
and no final state changed, and with the STR term held at 0 the same
events change in the same battles and nothing else does.

Re-recorded for tarmar-studio #368, the Ball's burst and scatter. Eleven of
the 23 battles changed, every one of them drawn from its menus by mages who
know Fire Ball, and each is as it was, every menu included, up to the moment
a Fire Ball lands:

* one that hit, where the line saying where it bursts and whom it strikes
  comes between the aim and the damage roll: duel-mages on seeds 2 and 4 and
  standoff-mages on seed 2, where the caster stood beside its target and took
  half; teams-mages on seeds 3 and 4, where it caught a second figure; and
  skirmish-mages on seed 2 and standoff-mages on seed 1, where it struck its
  target alone, as before;
* one that missed, where the roll for its direction comes after the line
  saying so: skirmish-mages on seeds 1 and 4, standoff-mages on seed 4 and
  teams-mages on seed 6.

From there the dice and the draws fall differently and the battle is another
one, ending in a different state. The other twelve, the four the AI plays
among them, replay event for event. The one anchor roll the battles made, in
teams-mages on seed 6, went with its draws, so teams-mages on seed 14, which
makes one, joins the fixture; no Ball lands in it, and the engine before the
change logs the same battle. With the STR term held at 0 the same eleven
battles change from the same event.

Re-recorded again for #368's price for a Ball, which counts everyone its
burst would strike, where it is aimed and where a miss may carry it. The 20
battles of mages changed, in 343 decisions, and nothing but a menu did:

* CAST SPELL Fire Ball and its borrowing copies, 342 decisions: the target's
  own forecast as before, then the burst's working after it and the score
  that comes to. Of the 567 such candidates the score went up in 444 (a miss
  still does some damage, or a second enemy is in the burst), down in 89
  (the caster or a friend is in it) and nowhere in 34;
* standoff-mages on seed 1, one decision of the Caster's in hand-to-hand: the
  working of its DISENGAGE reads what the Blade's own menu would play once the
  Caster is free and two hexes off, now a Fire Ball at it where it was
  Fatigue. It is struck 1.174 a turn where it read 1.179, and the score is
  the 0.000 it was.

No choice, other event or final state changed: these figures draw from their
menus, and the draws do not read the scores. With the STR term held at 0 the
same 343 decisions change.

Re-recorded for tarmar-studio #372, Heal on the caster or a friend beside
them. 22 of the 24 battles changed. Every Heal on a menu now names the figure
it would go to, the caster by their own id where the candidate named nobody:

* in the 14 battles with no teams that cast anything, 239 decisions changed,
  and in their Heal candidates' ``target_id`` alone. Three of them (standoff
  on seed 2, duel-mages on seed 1, standoff-mages on seed 3) end with a figure
  whose last choice was a Heal, so the state they end in names it too. Two
  more hold a Heal whose casting roll was strong, which restored 1 Body as
  well: skirmish-mages on seed 4, where the next line about that figure
  carries the Body it now has, and standoff-mages on seed 4;
* the 8 battles of teams offer a Heal on each friend beside the caster, so
  the seeded draw lands elsewhere from the first decision and each is another
  battle, ending in a different state.

The anchor roll of teams-mages on seed 14 went with its draws, so
standoff-mages on seed 14, which makes one, joins the fixture. With the STR
term held at 0 the same 22 battles change, in the same 239 decisions outside
the teams.

Re-recorded for #372 again, Shield on the same figures and against aimed
spells. All 25 battles changed:

* in the 17 with no teams, 271 decisions changed. In 269 only their Shield
  candidates' ``target_id`` did, the caster's own id where it was nobody
  (duel-mages on seed 3 ends with a figure whose last choice was one). The
  other two, one in duel-mages on seed 4 and one in standoff-mages on seed 4,
  weigh spells at an enemy under a Shield, whose aim is now worked on a DEX 1
  lower, and the aim roll that follows each is made against it: the same dice
  and the same outcome;
* the 8 battles of teams offer a Shield on each friend beside the caster, so
  the seeded draw lands elsewhere from the first decision and each is another
  battle, ending in a different state.

teams-mages on seed 38, in which one friend keeps a Shield up on another until
that other dies, joins the fixture. With the STR term held at 0 the same 25
battles change, in the same 271 decisions outside the teams.

Re-recorded for tarmar-studio #363's sign of how a roll came out, which the
line after the roll now carries in its payload as ``purpose`` and ``outcome``.
23 of the 26 battles changed, in 225 such lines between them and in nothing
but the two keys: 111 after a Control Roll, 39 after a counter, 35 after a
debt roll, 32 after a spell's aim, 4 after an anchor roll and 4 after a
survival save. No message, roll or order changed, and no final state. Skirmish
on seeds 1 and 2 and standoff on seed 2 roll nothing so told, and replay as
they were. With the STR term held at 0 it is 223 lines in the same 23 battles.

Re-recorded for v0.9.33's fuller words for a DODGE, "+4 TN vs missiles and
thrown weapons, -4 DEX to aim a spell at it" where they said "+4 TN vs
missiles", on the menu and in the log's "Bowman dodges" line. 25 of the 26
battles changed, all but duel-mages on seed 4, which offers no DODGE: 364
decisions whose menu does, and 30 lines of a figure that dodged, in 17 battles.
With the old words put back every event and final state is equal to the
recording before. With the STR term held at 0 it is 366 decisions and the same
30 lines. The rules for a held figure and for Weapon Parry that the release
also has change nothing recorded here: run with them and without, every event
and final state is equal.

Re-recorded for #372's Heal that wakes a friend. Nobody wakes in the 26 battles
above: every friend in them who is down and whom a Heal is offered on is kept
down by more than lost Fatigue. So no event but a decision changed, no choice and no
score, and no final state but for the mark that a Runaway emptied a figure's
mana:

* 28 decisions in 6 battles of teams word a Heal on such a friend anew: "and
  more than lost Fatigue keeps them unconscious" where they said that healing
  wakes no one;
* 21 battles end with the mark on one figure or more.

Two battles join the fixture: teams-mages on seed 166, run for twelve turns,
where a Heal drawn from the menu wakes a friend in turn 8 who stands and fights
on; and the same board played by the computer's own choices on seed 185, where
it wakes one in turn 6. With the STR term held at 0 the same battles change, in
the same 28 decisions.

Re-recorded for tarmar-studio #369, weapon lengths and STEP INSIDE. Every
figure above fights with a broadsword, a spear, a bow or bare hands, so nobody
has a long weapon, and one battle of the 28 changed: in teams-mages-lifted on
seed 2 a figure whose sword a fumble took is offered STEP INSIDE at a
swordsman, and the seeded draw then lands elsewhere and it is another battle.
With the STR term held at 0 the same battle changes from the same menu.

Two battles join the fixture, a dagger against a pike, both played by the
computer: on seed 5 the dagger is let in, stopped and let in, and on seed 14
stopped, let in and later let in again. The pike's chosen attack is lost with
the enemy inside in both.

Re-recorded for the words that say where a Ball bursts, "bursts 1 hex east of
where they stand" or "bursts 3 hexes from where they stand (2 north-east, 1
east)" where they said "bursts in the hex 1 hex east". 25 such lines changed, in
14 battles. With the old words put back every event and final state
is equal to the recording before, and the same is so with the STR term held at
0.

Re-recorded for v0.9.34, whose lines call a figure "they" where some said "it".
All 30 battles were run on the engine before and after, with the STR
term on and held at 0, and compared value by value, menus and final states
included: only the words "it" and "its" and the verbs that go with them differ,
and one forecast names the figure where it said "it".

Re-recorded for v0.9.35, whose lines join names with "and": "strikes Aldo and
Brin" where they said "strikes Aldo, Brin". 16 lines changed, in 9 battles.
Compared as for v0.9.34, nothing else differs.

Re-recorded for v0.9.36, where no armour helps against a Ball (tarmar-studio
#403). 15 of the 30 battles changed. In 8 only the numbers on the menus did: no
choice, roll or final state. In the other 7 a forecast printed or a damage
differs, and 5 of those end in a different state. The line of any spell that
ignores armour also says "9 rolled, armour no help" where it said "9 rolled less
0 stopped by armour", and its forecast, on the menu too, "2d6, armour no help"
where it said "2d6 less 0 armour stops". With ``ignores_armour`` put back to
False on the five Balls, and the old words put back on Fatigue, Wound and the
workings, every event and final state is equal to the recording before, and the
same is so with the STR term held at 0.

In the two battles that had joined for a Heal that wakes a friend nobody wakes
now, so two more join the fixture: teams-mages on seed 289, where one drawn from
the menu wakes a friend in turn 9, and the same board played by the computer on
seed 10, where it wakes one in turn 8. Each friend stands up and acts again.

Re-recorded for v0.9.37, where a charge at a figure about to step back is
priced by whether it lands (tarmar-engine #140). 23 of the 32 battles changed.
In 22 only a menu did, in the plain CHARGE ATTACK (b) and no other candidate:
it scores 0.000 and says why, where it scored the blow. No choice, roll or
final state of those differs. In skirmish on seed 1, played by the computer,
the Sword then holds its charge for Final Movement where it charged and fell
short, and the battle goes another way from there. With the pricing taken out
(``policy._StepsBackAhead`` handing back the charges it is given and finding
that each lands), every battle logs the recording before, event for event, so
moving the step back into ``step_back`` changed nothing.

Re-recorded for v0.9.38, where a push ends hand-to-hand though the pusher
follow (tarmar-studio #385), so the AI with a dagger lets an enemy with a longer
weapon be. Two of the 32 battles changed, reach on seeds 5 and 14: Dirk, dagger
in hand and in hand-to-hand with Piker, forced them back; now "Dirk does not
push Piker back", and the battle goes another way from there.

The battles are the replay guards' own (``replay_scenarios``), but for the
dagger and the pike, run two ways:

* as they stand, under the default profile, every figure taking the AI's
  choice;
* with every figure made a mage and every magic mechanic v0.9.21 has
  injected at once, each figure taking a seeded draw from its whole menu, as a
  person might, so pushed, borrowing, countering, pressing and anchoring
  casts are all made. The AI makes none of those.

The magic numbers are the tests' invented ones, never the rulebook's.

A fixture stores a digest of each event, with its type and message so a
divergence can be read; the digest covers the whole event, a decision's
menu included. To record again on some other engine, put that engine's
``tarmar_engine`` and its ``tests`` package on the path with this module
beside them and call :func:`write_fixture`.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from tarmar_engine import engine, policy
from tarmar_engine.magic import CHANNEL, COUNTER_BOUNDS, PUSH_CAP, MagicRules
from tarmar_engine.profile import TarmarProfile
from tarmar_engine.state import (
    BattleState,
    CombatantState,
    WeaponLength,
    WeaponState,
)

from . import replay_scenarios
from .replay_scenarios import _figure
from .test_borrowing import example_borrowing_rules
from .test_channel import example_channel_rules
from .test_counterspell import example_counterspell_rules
from .test_engine import SeededStubRoller
from .test_magic import example_casting_failure_rules, example_magic_rules
from .test_runaway import example_runaway_rules

FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "event_streams" / "v0_9_21.json"
)

#: The spells every mage in an armed battle knows: a damaging rung of two
#: elements, both direct-damage spells, the healing spell and both
#: continuing ones.
MAGE_SPELLS: tuple[str, ...] = (
    "fire_missile",
    "fire_ball",
    "lightning_bolt",
    "fatigue",
    "wound",
    "heal",
    "shield",
    "blur",
)
#: Each mage's recorded level in every spell it knows, and in the general
#: skill the example Channel rules read for one kind of magic.
MAGE_SPELL_LEVEL = 3
MAGE_GENERAL_SKILL_LEVEL = 4
MAGE_MANA = 14
#: A seeded draw from the menu differs from the dice's by this much, so the
#: two never share a sequence.
MENU_SEED_OFFSET = 1000


def every_mechanic() -> MagicRules:
    """The tests' invented magic rules with every mechanic v0.9.21 has
    injected at once. Not Tarmar's numbers."""
    return replace(
        example_magic_rules(),
        channel=example_channel_rules(),
        borrowing=example_borrowing_rules(),
        runaway=example_runaway_rules(),
        counterspell=example_counterspell_rules(),
        casting_failure=example_casting_failure_rules(),
    )


def armed(
    build: Callable[[], BattleState], lifted_for: int | None = None
) -> Callable[[], BattleState]:
    """A battle's builder with every figure made a mage.

    Args:
        build: The battle to arm.
        lifted_for: The combatant a Game Master has lifted every magic bound
            for, or ``None`` for nobody.

    Returns:
        A builder of the armed battle's starting state.
    """

    def build_armed() -> BattleState:
        state = build()
        general_skills = {
            derivation.source_skill: MAGE_GENERAL_SKILL_LEVEL
            for derivation in example_channel_rules().derivations.values()
            if derivation.source_skill is not None
        }
        for figure in state.combatants:
            figure.intelligence = 13 + figure.combatant_id % 3
            figure.wisdom = 12 + figure.combatant_id % 2
            figure.max_mana = MAGE_MANA
            figure.mana = MAGE_MANA
            figure.spells = list(MAGE_SPELLS)
            figure.spell_skill_levels = dict.fromkeys(MAGE_SPELLS, MAGE_SPELL_LEVEL)
            figure.skill_levels = dict(general_skills)
        if lifted_for is not None:
            state.by_id(lifted_for).lifted_magic_bounds = [
                CHANNEL,
                PUSH_CAP,
                COUNTER_BOUNDS,
            ]
        return state

    return build_armed


class MenuDraw:
    """Chooses as a person at the menu might: any option on it, by a seeded
    draw. The menu is the one a person is shown, every target included."""

    def __init__(self, magic: MagicRules | None, seed: int) -> None:
        self.magic = magic
        self.random = random.Random(seed)

    def __call__(self, state: BattleState, actor: CombatantState) -> policy.Decision:
        decision = policy.choose_option(state, actor, self.magic, every_target=True)
        drawn = self.random.randrange(len(decision.candidates))
        decision.chosen = decision.candidates[drawn]
        return decision


@dataclass(frozen=True)
class RecordedBattle:
    """One battle of the fixture.

    Attributes:
        name: The battle's name in the fixture, its seed aside.
        build: Builds its starting state.
        magic: The magic rules its profile injects, or ``None`` for the
            default profile.
        menu_draw: Does every figure take a seeded draw from its whole menu?
            Otherwise each takes the AI's own choice.
        seed: Seeds the dice, and the menu draws with them.
        turns: How many turns are run.
    """

    name: str
    build: Callable[[], BattleState]
    magic: MagicRules | None
    menu_draw: bool
    seed: int
    turns: int

    @property
    def key(self) -> str:
        """The battle's key in the fixture."""
        return f"{self.name}-seed{self.seed}"


def dagger_against_pike() -> BattleState:
    """Two fighters a charge apart, one with the shortest weapon and one with
    a long one, armoured so that a free attack does not always tell."""
    dagger = WeaponState(
        item_id="dagger",
        name="Dagger",
        weapon_class="Piercing",
        damage="1d6-1",
        hth_usable=True,
        length=WeaponLength.SHORT,
    )
    pike = WeaponState(
        item_id="pike",
        name="Pike",
        weapon_class="Heavy Thrusting",
        damage="2d6+1",
        str_req=12,
        two_handed=True,
        length=WeaponLength.LONG,
    )
    fighters = [
        _figure(1, name="Dirk", q=-2, r=0, facing=0, dexterity=13, weapon=dagger),
        _figure(2, name="Piker", q=2, r=0, facing=3, dexterity=11, weapon=pike),
    ]
    for fighter in fighters:
        fighter.stops = 3
        fighter.fatigue = fighter.max_fatigue = 14
    return BattleState(arena_radius=6, combatants=fighters)


def _battles() -> list[RecordedBattle]:
    scenarios = replay_scenarios.SCENARIOS
    # The two replay battles with a caster in them; the others cast nothing.
    plain = [
        RecordedBattle(name, scenarios[name], None, False, seed, 8)
        for name in ("skirmish", "standoff")
        for seed in (1, 2)
    ]
    magic = every_mechanic()
    mages = [
        RecordedBattle(f"{name}-mages", armed(scenarios[name]), magic, True, seed, 8)
        for name in ("duel", "skirmish", "teams", "standoff")
        for seed in (1, 2, 3, 4)
    ]
    lifted = [
        RecordedBattle(
            "teams-mages-lifted",
            armed(scenarios["teams"], lifted_for=1),
            magic,
            True,
            seed,
            8,
        )
        for seed in (1, 2)
    ]
    # tarmar-engine #116 grew the menus a seeded draw lands on, and the one
    # anchor roll the battles above made (skirmish-mages on seed 2) went with
    # it: seed 6 made one, until the Ball's burst (tarmar-studio #368) moved
    # its dice too, and seed 14 until Heal on a friend (tarmar-studio #372)
    # lengthened the menus of teams. Standoff on seed 14 makes one, so the
    # guard still covers anchoring, and has no teams to lengthen its menus.
    anchored = [
        RecordedBattle(f"{name}-mages", armed(scenarios[name]), magic, True, seed, 8)
        for name, seed in (("teams", 6), ("teams", 14), ("standoff", 14))
    ]
    # One friend keeps a Shield up on another for three turns, until that
    # other dies (tarmar-studio #372).
    shielded = [
        RecordedBattle("teams-mages", armed(scenarios["teams"]), magic, True, 38, 8)
    ]
    # A Heal wakes a friend (tarmar-studio #372), who then stands up: drawn
    # from the menu on seed 289, in turn 9, and chosen by the computer, playing
    # every figure, on seed 10, in turn 8. Seeds 166 and 185 had one each until
    # armour stopped helping against a Ball (tarmar-studio #403).
    woken = [
        RecordedBattle(name, armed(scenarios["teams"]), magic, draw, seed, turns)
        for name, draw, seed, turns in (
            ("teams-mages", True, 166, 12),
            ("teams-mages-played", False, 185, 10),
            ("teams-mages", True, 289, 12),
            ("teams-mages-played", False, 10, 10),
        )
    ]
    # STEP INSIDE, stopped by the free attack and not (tarmar-studio #369).
    stepped = [
        RecordedBattle("reach", dagger_against_pike, None, False, seed, 8)
        for seed in (5, 14)
    ]
    return plain + mages + lifted + anchored + shielded + woken + stepped


#: Every battle of the fixture.
BATTLES: tuple[RecordedBattle, ...] = tuple(_battles())


def run(battle: RecordedBattle) -> tuple[list[dict], dict]:
    """Run a battle on the engine in hand.

    Returns:
        Every event it logged, as JSON holds it, and the state it ended in.
    """
    state = battle.build()
    roller = SeededStubRoller(battle.seed)
    choose = (
        MenuDraw(battle.magic, battle.seed + MENU_SEED_OFFSET)
        if battle.menu_draw
        else policy.choose_option
    )
    profile = None if battle.magic is None else TarmarProfile(magic=battle.magic)
    events: list[dict] = []
    for _turn in range(battle.turns):
        engine.run_turn(state, roller, events.append, choose, profile=profile)
    return json.loads(json.dumps(events)), json.loads(json.dumps(state.to_dict()))


def digest(value: object) -> str:
    """A short digest of a JSON value, whatever order its keys were written
    in."""
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def recording(battle: RecordedBattle) -> dict:
    """A battle as the fixture stores it: each event's type, message and
    digest, and the digest of the state it ended in."""
    events, final_state = run(battle)
    return {
        "events": [
            [event["event_type"], event["message"], digest(event)] for event in events
        ],
        "final_state": digest(final_state),
    }


def write_fixture() -> None:
    """Record every battle on the engine in hand and store the fixture, an
    event to a line."""
    battles = []
    for battle in BATTLES:
        recorded = recording(battle)
        events = ",\n".join(json.dumps(event) for event in recorded["events"])
        battles.append(
            f"{json.dumps(battle.key)}: "
            f'{{"final_state": {json.dumps(recorded["final_state"])}, '
            f'"events": [\n{events}\n]}}'
        )
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text("{\n" + ",\n".join(battles) + "\n}\n")
