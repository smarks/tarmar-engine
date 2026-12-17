"""Numbers and readings the engine uses that no rules page states.

tarmar-studio #826 asked, for each figure the battle engine uses with no
page behind it, for "Spencer's ruling or a line on the rules page, and then
a drift test". This module is the engine's record of those: each entry says
what the engine does, where, and on what authority — a page the pass found,
or a ruling made under the standing rule (the page as written governs;
where it is silent, the reading closest to it) and **marked for Spencer**,
who may overrule any of them. ``tests/test_house_rulings.py`` pins every
value here to the code that uses it, so a change to either side fails.

The 2026-09-29 pass's own rulings (#776, #779, #813, #814, #816, #821,
#824) are recorded here too, so every reading the engine makes on the
pages' silences sits in one place.

The Tarmar-studio adapter's numbers (a beast's 4:7:12 gaits, the one-hex
floor on a gait, the 50-turn stalemate) live in that repository and are not
recorded here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .spells import DODGE_DEX_CHECK_PENALTY

#: Authority for an entry.
PAGE = "page"
RULING = "ruling — marked for Spencer"
TACTIC = "AI tactic, not a rule — marked for Spencer"
SPENCER = "Spencer's ruling"

#: What each reading on the generic counters rests on (tarmar-engine #77).
_WHILE_COUNTERS_ARE_FIVE_SPELLS = (
    " It stands only while the consuming game holds the Counter rungs as five spells."
)


@dataclass(frozen=True)
class HouseRuling:
    """One number or reading, with where it lives and why."""

    key: str
    reading: str
    value: Any
    where: str
    authority: str
    issue: str


HOUSE_RULINGS: tuple[HouseRuling, ...] = (
    HouseRuling(
        "spell_magnitudes",
        "Spell effects: every element's Missile 1d6, Ball 2d6 in the hex it "
        "lands in (ball_burst gives the area) and Bolt 3d6, Heal 1d6 "
        "Fatigue (heal_on_a_friend says to whom), Fatigue 1d6+1, Wound 1d6 to Body, "
        "Shield +1 TN and 1 off a spell's aim (shield_on_a_friend), Blur -2 "
        "to hit. schools-of-magic.md names the spells "
        "and levels; no page gives these numbers.",
        {
            "missile": "1d6",
            "ball": "2d6",
            "bolt": "3d6",
            "heal": "1d6",
            "fatigue": "1d6+1",
            "wound": "1d6",
            "shield_tn_bonus": 1,
            "shield_aim_penalty": 1,
            "blur_attacker_penalty": 2,
        },
        "tarmar_engine/spells.py SPELLS",
        RULING,
        "#826",
    ),
    HouseRuling(
        "heal_on_a_friend",
        "Heal works on the caster or a friend beside the caster: 1d6 Fatigue, "
        "and 1 Body too on a strong casting roll.",
        {"body_when_strong": 1},
        "tarmar_engine/spells.py SPELLS; tarmar_engine/engine.py "
        "_resolve_cast (_roll_and_resolve)",
        SPENCER,
        "#372",
    ),
    HouseRuling(
        "healing_wakes",
        "Heal wakes an unconscious friend.",
        True,
        "tarmar_engine/engine.py _resolve_cast (_roll_and_resolve), _wake",
        SPENCER,
        "#372",
    ),
    HouseRuling(
        "healing_wakes_when_nothing_else_keeps_it_down",
        "An unconscious figure wakes when a healing spell, Heal or a working, "
        "leaves nothing that keeps it down: Fatigue and Body both above 0, and "
        "no mana emptied by a Runaway. Until then it is healed and stays "
        "down, and the log says why. So a figure whose Fatigue ran out wakes "
        "as its Fatigue passes 0, and one with no Body left too wakes only "
        "once a strong roll has given it some. Emptied mana keeps a figure "
        "down after the Runaway is anchored, for nothing in a battle gives it "
        "back. One a Game Master put down with its Fatigue and Body above 0 is "
        "not woken, and the dead never are.",
        "nothing left that keeps it down",
        "tarmar_engine/reactions.py cause_is_known, "
        "what_keeps_down "
        "(_resolve_cast, policy.py _chance_to_wake); "
        "CombatantState.emptied_by_runaway (engine.py _feed_runaway)",
        RULING,
        "#372",
    ),
    HouseRuling(
        "woken_figure_acts_next_turn",
        "A woken figure lies where it fell, facing as it faced, with what it "
        "has in hand. It takes no action that turn, nor a counter or a forced "
        "retreat, whether or not it had acted before it fell, and has its "
        "place in the order from the next turn's initiative. What the fall "
        "ended stays ended: its hold, its craft, a contest over a countered "
        "spell and the spells it kept up on friends, and its Dodge or Defend "
        "and any hand-to-hand too. Its own "
        "continuing spells end in the phase 2 after a fall, as the page says, "
        "so one that has woken by then may renew them.",
        "the next turn",
        "tarmar_engine/state.py CombatantState.may_act (phase_actions, "
        "phase_forced_retreat, _oppose_cast); tarmar_engine/engine.py _wake",
        RULING,
        "#372",
    ),
    HouseRuling(
        "heal_strong_roll",
        "A casting roll is strong for a Heal when its success tier, in the "
        "injected magic rules, gives an effect bonus. With no magic rules, or "
        "a tier that gives none, there is no Body. Mana pushed into the spell "
        "makes no roll strong. Neither pool goes above its full value, and "
        "the log names the Body only when some came back.",
        "a tier with an effect bonus",
        "tarmar_engine/engine.py _resolve_cast (_roll_and_resolve), _restore",
        RULING,
        "#372",
    ),
    HouseRuling(
        "spell_on_a_friend_beside",
        "A friend is a living teammate, conscious or not, in a hex next to "
        "the caster when the spell is cast: next to any hex of either's body. "
        "A figure of no team has none. A cast that names a figure who has "
        "died, is no friend or is not beside the caster by then is refused in "
        "the log before anything is rolled or spent. The action is lost, and "
        "the spell falls back on nobody, the caster included. A cast that "
        "names no one is the caster's own. The caster does not turn to face "
        "the friend.",
        "a living teammate in the next hex",
        "tarmar_engine/policy.py recipient_refusal, spell_recipients; "
        "tarmar_engine/engine.py _recipient_refused (cast_spell), "
        "_face_chosen_target; tarmar_engine/step_back.py recipient_named",
        RULING,
        "#372",
    ),
    HouseRuling(
        "step_back_stays_by_the_friend",
        "The walk-slow step a cast takes back from the nearest enemy, and the "
        "turn that ends it, never take a caster away from a friend beside "
        "them whom the cast names, for the spell could then not be cast. They "
        "step to another hex farther from that enemy, or with no other they "
        "stand. The friend's own moves are the friend's: a Shield stays on "
        "one who walks away.",
        "steps elsewhere or stands",
        "tarmar_engine/step_back.py take",
        RULING,
        "#372",
    ),
    HouseRuling(
        "ai_weighs_a_friend_as_itself",
        "The AI prices a Heal or a Shield on a friend beside it as it prices "
        "one on itself, a Heal by the Fatigue it expects to restore and a "
        "Shield at the flat value of a buff, and takes itself first when the "
        "two are worth the same. Waking a friend is worth more: the chance "
        "that the Heal's roll does it, at a value of its own, on top of the "
        "Fatigue. A friend whom more than lost Fatigue keeps down it leaves to "
        "a player, as it does a Shield on any friend who is down. A Shield on "
        "a figure someone else shields already is worth nothing to it. It does "
        "not price the Body a strong roll restores, the mana each turn's "
        "renewal will take, nor the chance that the friend walks off before "
        "the spell is cast.",
        "as on itself",
        "tarmar_engine/policy.py _healing_cast, _buff_cast (_casts_of), "
        "_chance_to_wake, WAKE_SCORE (_healing_cast)",
        TACTIC,
        "#372",
    ),
    HouseRuling(
        "shield_on_a_friend",
        "Shield works on the caster or a friend beside the caster. It adds 1 "
        "to the figure's Target Number and takes 1 off the DEX a spell is "
        "aimed at them on. The caster pays its renewal.",
        {"tn_bonus": 1, "aim_penalty": 1},
        "tarmar_engine/spells.py SPELLS; tarmar_engine/combat_math.py "
        "spell_tn_bonus (attack_numbers), spell_aim_penalty (_aim_misses_by, "
        "policy.py _aim_roll); tarmar_engine/engine.py phase_renew_spells",
        SPENCER,
        "#372",
    ),
    HouseRuling(
        "shield_against_spells",
        "The 1 comes off every aim roll made at a shielded figure: one that "
        "names them, or names the hex they stand in, and a Ball's as any "
        "other. A figure that is down is shielded still, where a dodge would "
        "be lost. It takes nothing off what a spell then does, off another "
        "figure's share of a burst, or off a spell that makes no aim roll.",
        "off the aim roll alone",
        "tarmar_engine/combat_math.py spell_aim_penalty (_aim_misses_by, "
        "policy.py _aim_roll)",
        RULING,
        "#372",
    ),
    HouseRuling(
        "two_shields_count_once",
        "A continuing spell counts once on a figure however many keep it up, "
        "each paying for their own. One caster keeps it up on a figure once: "
        "casting it there again spends the mana and changes nothing, and the "
        "menu does not offer it.",
        "once",
        "tarmar_engine/combat_math.py spells_on; tarmar_engine/engine.py "
        "_put_spell; tarmar_engine/policy.py _open_to, _buff_cast",
        RULING,
        "#372",
    ),
    HouseRuling(
        "friend_spell_ends_with_either",
        "A spell kept up on a friend ends as any other does when its caster "
        "cannot renew it (no mana, a grapple without the mastery, a craft "
        "begun), and at once when the caster falls unconscious or dies or the "
        "friend dies. A friend who falls keeps it. One whose caster or friend "
        "a Game Master has struck down or taken out of the battle between "
        "turns ends as phase 2 begins, as does one whose two are no longer on "
        "the same side. A caster's spell on themselves ends as "
        "it always has, in phase 2.",
        "at once",
        "tarmar_engine/engine.py _end_cut_off_spells (_fall_unconscious, "
        "_die, phase_renew_spells)",
        RULING,
        "#372",
    ),
    HouseRuling(
        "anchored_spell_stays_on_the_friend",
        "The Runaway of a Shield cast on a friend remembers the friend. "
        "Anchored, the spell is on that friend and the anchorer's to renew, "
        "whoever anchors it (their own, if the friend does), and the first "
        "caster no longer keeps it up there. A helper caught by it feeds the "
        "same one. With the friend dead or out of the battle, anchoring it "
        "simply ends the Runaway.",
        "RunawayState.target_id",
        "tarmar_engine/engine.py _begin_runaway, anchor_runaway",
        RULING,
        "#372",
    ),
    HouseRuling(
        "spell_damage_armour",
        "Whether armour helps against a spell goes by how the spell reaches a "
        "figure. One thrown at them (Missile, Bolt) has their armour stops "
        "taken off its damage, as a weapon's blow has. One that is all round "
        "them at once (every element's Ball, in the hex it lands in or beside "
        "it) or works on the body or mind directly (Fatigue, Wound) is not "
        "stopped by armour, nor by a shield.",
        {"armour_stops": ("missile", "bolt"), "ignores": ("ball", "fatigue", "wound")},
        "tarmar_engine/spells.py Spell.ignores_armour; "
        "tarmar_engine/combat_math.py stops_against_spell (engine.py "
        "_land_spell, policy.py _aimed_casting, _BurstWorths)",
        SPENCER + " (2026-12-16)",
        "#403",
    ),
    HouseRuling(
        "ball_burst",
        "Every element's Ball strikes an area: its full damage in the hex it "
        "lands in and half in the six hexes around it, to everyone there, the "
        "caster and friends included. One that misses lands off target and "
        "bursts there the same way: 1d6 gives the direction, and it goes one "
        "hex wide for an aim missed by 1 to 3, two by 4 to 6 and three by 7 "
        "or more. Missile and Bolt strike one figure.",
        {
            "edge_divisor": 2,
            "edge_radius": 1,
            "scatter_dice": "1d6",
            "miss_bands": {1: 1, 4: 2, 7: 3},
        },
        "tarmar_engine/spells.py _ELEMENTAL_TIERS; tarmar_engine/burst.py "
        "burst_at; tarmar_engine/engine.py _burst_strikes (_land_spell)",
        SPENCER,
        "#368",
    ),
    HouseRuling(
        "ball_missed_by",
        "A Ball's aim missed by the aim roll's total less the DEX it was "
        "rolled against, after the caster's penalties and the target's dodge.",
        "total - effective DEX",
        "tarmar_engine/engine.py _aim_misses_by (_land_spell)",
        RULING,
        "#368",
    ),
    HouseRuling(
        "ball_damage_shares",
        "A Ball's damage is rolled once for everyone it strikes, anything the "
        "casting adds to it included. The half around it rounds down. No "
        "armour comes off either share (spell_damage_armour).",
        {"rolls": 1, "half_of_9": 4},
        "tarmar_engine/engine.py _land_spell, apply_damage",
        RULING,
        "#368",
    ),
    HouseRuling(
        "ball_strikes_at_once",
        "A Ball's burst is one moment. Everyone it strikes is settled from the "
        "board as it lands: each living figure in it, conscious or not, and "
        "none that is dead. A figure it fells, the caster included, saves "
        "nobody struck after it. They are struck, and make any roll their "
        "share forces, in the order of the hexes, the center first and then "
        "round it, and in one hex by combatant id. A figure covering several "
        "hexes is struck once, at full if any of it is in the center.",
        {"order": "center, then around it", "strikes_per_figure": 1},
        "tarmar_engine/burst.py burst_at; tarmar_engine/engine.py _land_spell",
        RULING,
        "#368",
    ),
    HouseRuling(
        "ball_centered_on_a_figure",
        "A Ball aimed at a figure is centered on the hex that figure stands in "
        "when it lands, or for a figure of several hexes on the one nearest "
        "the caster, and of two as near the first in the body's own order, "
        "its head before the rest.",
        "the figure's hex nearest the caster",
        "tarmar_engine/burst.py center_on",
        RULING,
        "#368",
    ),
    HouseRuling(
        "ball_scatter_directions",
        "A missed Ball's 1d6 reads the six hex directions in the order the "
        "engine numbers them everywhere: 1 east, then counter-clockwise, 2 "
        "north-east, 3 north-west, 4 west, 5 south-west and 6 south-east. It "
        "goes straight that way from the hex it was aimed at and may land off "
        "the board, where only the hexes of the burst on the board are struck.",
        (
            "east",
            "north-east",
            "north-west",
            "west",
            "south-west",
            "south-east",
        ),
        "tarmar_engine/engine.py _burst_strikes; tarmar_engine/burst.py "
        "scattered_center, burst_at",
        RULING,
        "#368",
    ),
    HouseRuling(
        "ball_priced_by_everyone_struck",
        "The AI aims a Ball at its nearest enemy, as it aims any spell, and "
        "prices it by everyone it would strike: an enemy still up counts for "
        "it, and the caster and their friends, conscious or not, against it, "
        "each at the damage the burst is expected to deal them, whatever armour "
        "they wear. An enemy already down counts for nothing. Where a miss "
        "would burst counts the same way, each distance and direction by its "
        "chance, with the board as it stands when the cast is chosen. So a "
        "caster standing in their own burst is charged for it, though they will "
        "step back out of it before it lands (step_back_shuns_the_aim), and the "
        "AI may pass up a Ball that would not have touched it. One that would "
        "hurt its own side more scores under 0.",
        {"enemies": 1, "own_side": -1, "enemies_already_down": 0},
        "tarmar_engine/policy.py _BurstWorths, _burst_score (_casts_of)",
        TACTIC,
        "#368",
    ),
    HouseRuling(
        "workings_do_not_burst",
        "A working of True Magic strikes the figure it is aimed at and no "
        "area. A True cast of a Ball is that Ball, and bursts.",
        False,
        "tarmar_engine/magic.py working; tarmar_engine/spells.py BurstRules",
        RULING,
        "#368",
    ),
    HouseRuling(
        "spell_aimed_at_any_hex",
        "A player may aim a damaging spell that makes an aim roll at any hex "
        "on the board, the caster's own and an empty one included, in place "
        "of a figure. The cast costs and rolls what it would at a figure, "
        "and a counterspell keeps the hex: pressing the spell again means "
        "the same hex.",
        "any hex on the board",
        "tarmar_engine/policy.py legal_aim_hexes, aim_refusal; "
        "tarmar_engine/engine.py _aim_refused (cast_spell)",
        SPENCER,
        "#365",
    ),
    HouseRuling(
        "spell_aimed_at_a_hex",
        "A spell aimed at a hex makes the same aim roll as one aimed at a "
        "figure. A figure in that hex that is dodging takes its dodge off "
        "the roll as it would had it been named, so aiming at the hex never "
        "gets round a dodge; one that has fallen unconscious dodges nothing. "
        "A Missile or Bolt strikes whoever is in that hex when it lands, "
        "friend, enemy, the caster or a living figure down unconscious, or "
        "nobody. A hex the cast may not name is refused "
        "before anything is rolled or spent, and the cast falls back on no "
        "other target. So is any hex that an option which casts nothing "
        "names, and its action is lost.",
        {
            "dodge_penalty": DODGE_DEX_CHECK_PENALTY,
            "strikes": "the living figure in the hex",
        },
        "tarmar_engine/engine.py _aim_misses_by, _land_spell "
        "(_resolve_cast), _aim_refused (cast_spell, _execute_option); "
        "tarmar_engine/state.py figures_in",
        RULING,
        "#365",
    ),
    HouseRuling(
        "step_back_shuns_the_aim",
        "The walk-slow step a cast takes back from the nearest enemy is the "
        "engine's and not the player's, so it never takes a caster into the "
        "hex their spell is aimed at, nor into any hex a Ball would burst in "
        "if it landed there, aimed at a hex or at a figure. They step to "
        "another hex farther from that enemy, or with no other they stand. "
        "The turn to face that enemy, which ends the step or stands in for "
        "it, is the engine's too: a caster whose body it would swing into "
        "those hexes keeps the facing they have.",
        "steps elsewhere or stands",
        "tarmar_engine/step_back.py hexes_aimed_at (take)",
        RULING,
        "#365, #368",
    ),
    HouseRuling(
        "felled_by_their_own_spell",
        "A caster their own spell knocks out, aimed at the hex they stand "
        "in or bursting over them, makes no debt roll for what it borrowed, "
        "as a felled caster's lost craft makes none. The debt stands, and a "
        "True cast's drain is still taken.",
        {"debt_roll": False, "drain": True},
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, _complete_working)",
        RULING,
        "#365, #368",
    ),
    HouseRuling(
        "workings_are_aimed_at_figures",
        "A working of True Magic is aimed at a figure, never at a hex: a "
        "craft action that names a hex is refused, gathers nothing and "
        "leaves a craft that stands as it was. A True cast of a catalog "
        "spell is that spell, and may be aimed at a hex as it may.",
        "figures only",
        "tarmar_engine/policy.py aim_refusal; tarmar_engine/engine.py "
        "_aim_refused (craft_working)",
        RULING,
        "#365",
    ),
    HouseRuling(
        "megahex_step",
        "One megahex of missile range spans 3 hexes centre to centre "
        "(movement.md defines the 7-hex megahex, not the step).",
        3,
        "tarmar_engine/hexes.py HEXES_PER_MEGAHEX_STEP",
        RULING,
        "#826",
    ),
    HouseRuling(
        "walk_slow_step",
        "The phase-4 step of a disengaged missile or cast option (f, h) is at "
        "most 2 hexes; the engaged cast (r) is 'Shift/still' and takes none (#34).",
        2,
        "tarmar_engine/step_back.py WALK_SLOW_MAX",
        PAGE + ": movement.md, 'Walk (slow) | Up to 2 hex'",
        "#826",
    ),
    HouseRuling(
        "preferred_standoff",
        "An archer or caster uses its phase-4 step to open the range to 3 "
        "hexes from the nearest enemy.",
        3,
        "tarmar_engine/step_back.py PREFERRED_STANDOFF",
        TACTIC,
        "#826",
    ),
    HouseRuling(
        "plate_cracking_rounding",
        "Plate-cracking's 'ignores **half** the armour's stops' rounds the "
        "stops that still apply down (stops // 2), in the attacker's favour.",
        "stops // 2",
        "tarmar_rules damage_after_armour; tarmar_engine/resolution.py",
        RULING,
        "#826",
    ),
    HouseRuling(
        "forced_retreat_physical_hits",
        "Forced retreat needs physical hits dealt and none taken: a weapon or "
        "bare-handed blow that gets damage past the armour. A blow the armour "
        "stops entirely is not one, and spells never are (derived-pools.md "
        "'normal hits reduce Fatigue'; turn-sequence.md 'dealt damage').",
        ("dealt_physical_hit_this_turn", "took_physical_hit_this_turn"),
        "tarmar_engine/retreat.py TarmarForcedRetreat.pusher_eligible",
        RULING,
        "#813",
    ),
    HouseRuling(
        "forced_retreat_after_a_hold",
        "No figure forces a retreat, or is forced into one, in the turn a "
        "grapple it was in ended, the one holding and the one held alike and "
        "whichever way it ended: struggled free, released, or one of the two "
        "felled. It is possible again the next turn "
        "(hand-to-hand-and-grappling.md: 'Retreat becomes available again the "
        "turn after the grapple ends').",
        "hold_ended_this_turn",
        "tarmar_engine/retreat.py TarmarForcedRetreat.fresh_from_a_hold; "
        "engine.py phase_forced_retreat, _end_grapple",
        SPENCER + " (2026-12-15); " + PAGE,
        "#372",
    ),
    HouseRuling(
        "forced_retreat_choice",
        "The pusher chooses whether to push at all, the hex ('any direction') "
        "and whether to advance; the AI pushes straight back when that hex is "
        "clear, and advances unless it holds a missile weapon, but with a "
        "dagger in hand it stays in hand-to-hand with an enemy who has a "
        "longer weapon in hand, slung or lying within reach, and somewhere to "
        "be pushed to. The "
        "pusher may advance only into the hex the enemy stood in (the head's, "
        "of one larger than a hex), from beside it, when the push leaves it "
        "clear; a pusher larger than a hex never advances. A pusher "
        "that declines moves nobody and an enemy with nowhere to go makes no "
        "save; the log says so, payload {retreat_not_forced: true}.",
        "policy.choose_retreat",
        "tarmar_engine/policy.py choose_retreat",
        PAGE
        + " (the choice); "
        + RULING
        + " (which vacated hex a larger enemy leaves to advance into); "
        + TACTIC
        + " (the AI's pick)",
        "#779",
    ),
    HouseRuling(
        "a_push_ends_hand_to_hand",
        "A Forced Retreat ends hand-to-hand between the two, on both records, "
        "though the pusher advance and stand beside the enemy still "
        "(special-combat-situations.md: 'Whatever moves the two of you apart "
        "puts you back at weapon's length'). Either one's other partners stay "
        "in hand-to-hand with it if it ends beside them. An enemy with "
        "nowhere to go saves or falls and stays in hand-to-hand ('An enemy "
        "with no retreat hex isn't moved'), the engine's reading until the "
        "page took it up with this ruling.",
        "driven_from",
        "tarmar_engine/state.py BattleState.part_hand_to_hand_out_of_reach; "
        "engine.py push_back, _part_those_left_behind",
        SPENCER + " (2026-12-16); " + PAGE + " (an enemy with nowhere to go)",
        "#385",
    ),
    HouseRuling(
        "unconscious_caster_spells_end",
        "An unconscious caster renews nothing, so its continuing spells end "
        "(read from casting-spells.md's 'Unrenewed spells end immediately.'; "
        "no page speaks of an unconscious caster).",
        True,
        "tarmar_engine/engine.py phase_renew_spells",
        RULING,
        "#826",
    ),
    HouseRuling(
        "squeeze_defences",
        "Squeeze ignores every defence of the held target: its shield, "
        "Defend stance, DEX dodge modifier, Shield spell and Blur "
        "(hand-to-hand-and-grappling.md says only 'no Dodge/Defend bonus'). A "
        "third party's blow on a held figure still meets the DEX dodge, the "
        "Shield spell and Blur. What the shield stops is lost to both "
        "(held_figure_shield_stops).",
        ("shield", "defend stance", "dex dodge", "shield spell", "blur"),
        "tarmar_engine/engine.py grapple_squeeze; combat_math.attack_numbers",
        SPENCER + " (2026-12-15)",
        "#826, #372",
    ),
    HouseRuling(
        "held_figure_dodge_and_spells",
        "A held figure's Dodge counts for nothing against a spell aimed at it, "
        "as it counts for nothing against a weapon "
        "(hand-to-hand-and-grappling.md: a held figure cannot 'gain any benefit "
        "from a shield, or Dodge/Defend'). The caster aims against their full "
        "DEX, less their own penalties. A figure can dodge and be held in one "
        "turn: it dodges, and a slower enemy then takes hold of it.",
        0,
        "tarmar_engine/combat_math.py dodge_counts (dodge_against_spell); "
        "engine.py _aim_misses_by; policy.py _aim_roll",
        SPENCER + " (2026-12-15)",
        "#127 (tarmar-engine), #372",
    ),
    HouseRuling(
        "held_figure_shield_stops",
        "A held figure gets nothing from its shield: no Target Number bonus, "
        "and none of the shield's Stops off a blow, a squeeze, a missile or a "
        "spell. What it wears still stops damage, and the figure holding it "
        "keeps its own shield. A main-gauche is in the shield table and "
        "counts as one, and a Heavy Striking weapon against Heavy armour "
        "halves what is left after the shield's share is gone (no page says "
        "either; Spencer may overrule).",
        "stops - shield_stops",
        "tarmar_engine/combat_math.py shield_protects (stops_counted, "
        "attack_numbers); state.py CombatantState.shield_stops",
        SPENCER + " (2026-12-15); the last two readings " + RULING,
        "#372",
    ),
    HouseRuling(
        "shield_beside_a_two_handed_weapon",
        "Beside a weapon that takes both hands a shield gives nothing: no "
        "Target Number bonus, no Stops and no DEX penalty, all three together. "
        "It is read from what is in hand at that moment, so it changes with "
        "every way a weapon is taken up or leaves the hand, and the log says "
        "so.",
        "not weapon.two_handed",
        "tarmar_engine/state.py CombatantState.shield_counts_beside "
        "(shield_counts, dexterity_with, adjusted_dexterity); combat_math.py "
        "shield_protects; engine.py _tell_of_the_shield",
        PAGE + ": armor-and-shields.md; " + SPENCER + " (2026-12-15)",
        "#128 (tarmar-engine), #373",
    ),
    HouseRuling(
        "shield_back_in_use_is_free",
        "Empty hands let a shield count. Taking it up again costs no action. A "
        "main-gauche is in the shield table and follows the same rule. A held "
        "figure's shield gives nothing, and its DEX penalty stays, for it is "
        "still on the arm.",
        "no action",
        "tarmar_engine/state.py CombatantState.shield_counts_beside; "
        "combat_math.py shield_protects",
        RULING,
        "#128 (tarmar-engine), #373",
    ),
    HouseRuling(
        "ai_counts_the_shield_a_weapon_costs",
        "Where READY, CHANGE or PICK UP WEAPON would put the AI's shield out of "
        "use or back in, its score takes in the expected damage a turn that "
        "lets through or keeps off, from the enemies who could strike or shoot "
        "it where everyone stands. With bare hands, or a bow once engaged, the "
        "score falls no lower than the least here, so that it does not stand "
        "unarmed behind a shield. With a hand weapon in hand it changes for the "
        "shield's sake only when that keeps off more than its blows lose and "
        "than any other option is worth. Which weapon it takes up is still the "
        "one it is best with.",
        1.1,
        "tarmar_engine/policy.py _rearm_candidate (_incoming_damage, "
        "_blow_given_up), REARM_LEAST_SCORE",
        TACTIC,
        "#128 (tarmar-engine)",
    ),
    HouseRuling(
        "weapon_parry",
        "Defending with a melee weapon in hand, each level of Weapon Parry "
        "adds 1 to the Target Number on top of Defend's 4, to a most of 3 "
        "(skills-glossary.md: 'Adds to your defense roll when parrying a "
        "melee attack with a weapon'). Not bare-handed, not with a missile "
        "weapon in hand, not for a beast, not while held, and not on a Dodge.",
        {"per level": 1, "most": 3},
        "tarmar_engine/combat_math.py weapon_parry_bonus, defend_bonus; "
        "state.py CombatantState.weapon_parry_level",
        SPENCER + " (2026-12-15)",
        "#372",
    ),
    HouseRuling(
        "weapon_parry_reach",
        "Weapon Parry counts against whatever Defend's 4 counts against: a "
        "weapon's blow, a bare-handed strike in close and a grapple attempt. "
        "A melee weapon is one ATTACK can be made with, so a dagger, a spear "
        "or a net that can also be thrown parries and a boomerang does not, "
        "and the weapon is the one in hand when the blow comes. No page says.",
        "weapons.has_melee_weapon",
        "tarmar_engine/combat_math.py weapon_parry_bonus, attack_numbers",
        RULING,
        "#372",
    ),
    HouseRuling(
        "weapon_parry_leaves_defend_score",
        "The AI scores its own DEFEND the same with Weapon Parry as without. "
        "Scored in proportion to the bonus, in 800 three-a-side fights the "
        "side with the skill defended five times as often and won no more "
        "(389, against 393). The menu still shows the bonus, and a blow at a "
        "figure that has defended is still reckoned against it.",
        0,
        "tarmar_engine/policy.py _score_options",
        TACTIC,
        "#372",
    ),
    HouseRuling(
        "one_last_shot_per_engagement",
        "ONE LAST SHOT is one shot per engagement: taken, it returns only "
        "after the figure starts a turn disengaged.",
        1,
        "tarmar_engine/engine.py missile_attack, _start_of_turn_missile_state",
        RULING,
        "#776",
    ),
    HouseRuling(
        "critical_modifier_once",
        "A critical rolls the damage dice twice and adds the modifier once; "
        "a confirmed severe critical's 'triple damage' rolls the dice three "
        "times, modifier once. The modifier is the weapon's own with the "
        "wielder's STR or finesse bonus folded in (tarmar-rules#4), so that "
        "bonus is added once too; attack-rolls.md now says so for the bonus.",
        {
            "critical_dice_rolls": 2,
            "severe_dice_rolls": 3,
            "modifier_counts": 1,
            "strength_bonus_counts": 1,
        },
        "tarmar_engine/engine.py resolve_attack; combat_math.expected_damage, "
        "blow_damage_expression",
        RULING,
        "#824",
    ),
    HouseRuling(
        "stressed_weapon_second_fumble",
        "A stressed weapon breaks on any second fumble; an off-balance result "
        "on that fumble applies as well.",
        True,
        "tarmar_engine/engine.py apply_fumble",
        RULING,
        "#814",
    ),
    HouseRuling(
        "mana_on_failure",
        "A spell's mana is spent on success and on the failing natural totals "
        "the injected casting failure rules name "
        "(CastingFailureRules.mana_lost_totals); every other failure keeps it. "
        "The Runaway total is among them, because a Runaway's first effect, "
        "the drain, is paid at once out of the casting's mana.",
        True,
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, _complete_working)",
        RULING,
        "#816",
    ),
    HouseRuling(
        "grappled_casting_mastery",
        "In a grapple, holder and held alike, a spell is cast only at Spell "
        "Mastery 3 (no gestures and no words) and renewed at 2 or better; "
        "either side is offered its Mastery 3 casts.",
        {"cast": 3, "renew": 2},
        "tarmar_engine/engine.py _cast_blocked (cast_spell, craft_working, "
        "_begin_craft, _settle_craft_choice), phase_renew_spells",
        RULING + " (cast: the grappling page's 'no hand gestures and no "
        "verbal component'; the HTH table's 'no-gesture spell' would allow 2)",
        "#821",
    ),
    HouseRuling(
        "engagers_are_armed_standing",
        "Only an armed, standing enemy engages: a held weapon or a beast's "
        "natural ones, any weapon including a bow.",
        True,
        "tarmar_engine/combat_math.py engages",
        PAGE + ": movement.md 'armed enemy'; " + RULING + " (beasts are armed)",
        "#820",
    ),
    HouseRuling(
        "pick_up_when_disengaged",
        "PICK UP WEAPON is offered disengaged as well as engaged.",
        True,
        "tarmar_engine/actions.py legal_actions",
        PAGE + ": movement.md Stand Still row lists 'Pick Up Weapon'",
        "#780",
    ),
    HouseRuling(
        "thrown_weapon_lands",
        "A thrown weapon lands in its target's hex, hit or miss.",
        "target hex",
        "tarmar_engine/engine.py missile_attack",
        RULING,
        "#812",
    ),
    HouseRuling(
        "reload_alongside_other_options",
        "A crossbow reloads over the turns its note names while the figure "
        "takes other options.",
        True,
        "tarmar_engine/engine.py _start_of_turn_missile_state",
        RULING,
        "#781",
    ),
    HouseRuling(
        "slower_enemy_strikes_disengager",
        "A slower enemy that was adjacent when a figure disengaged, and that "
        "chose to attack it, strikes it a hex away at the adjDEX gap.",
        "target.adjusted_dexterity - attacker.adjusted_dexterity",
        "tarmar_engine/engine.py _strike_at_disengager",
        PAGE + ": special-combat-situations.md; " + RULING + " (who qualifies)",
        "#777",
    ),
)


HOUSE_RULINGS += (
    HouseRuling(
        "dodge_closes_on_missile_threat",
        "DODGE's 'Jog or less' is spent closing on the nearest enemy holding "
        "a missile weapon; with none, the dodger stands.",
        "nearest missile threat",
        "tarmar_engine/policy.py choose_option (letter c)",
        TACTIC,
        "#819",
    ),
    HouseRuling(
        "arena_edge_is_a_wall",
        "The open arena's edge is the only wall: a target whose rear hex lies "
        "outside the arena has its back to the wall for HTH entry.",
        "rear hex outside the arena",
        "tarmar_engine/combat_math.py hth_entry_reason",
        RULING,
        "#823",
    ),
    HouseRuling(
        "hth_by_agreement",
        "'or they simply agree' is read off the board: an enemy that has "
        "itself chosen ATTEMPT HTH, an HTH strike or a CHARGE ATTACK into "
        "hand-to-hand at the actor this turn, or two bare-handed figures, "
        "enter hand-to-hand; bare hands against "
        "an armed figure keep the entry conditions. Once in, the pair need no "
        "condition until they part, and both strike (t) at the HTH +4. "
        "Agreement beyond these two cases is a Game Master's call, made in the "
        "consuming game (Spencer's ruling of 2026-10-09 on tarmar-studio "
        "#867) and read as hth_agreement_by_game_master.",
        ("they close in too", "both bare-handed"),
        "tarmar_engine/combat_math.py hth_entry_reason; engine.py _enter_hth",
        RULING,
        "#867",
    ),
    HouseRuling(
        "charge_ends_in_hth_strike",
        "CHARGE ATTACK (b) is 'Jog or less' ending in a 'Melee attack, or "
        "CHARGE ATTACK (HTH): strike with bare hands or dagger'. "
        "The HTH ending is its own option, CHARGE ATTACK (HTH), shown under "
        "b: a jog at the target, then a strike with bare hands or a short "
        "weapon in hand (weapon_length_decides_in_close) under the entry "
        "conditions an HTH ATTACK (t) needs, not a "
        "grapple; a weapon in hand that is not short is dropped first, free "
        "(hand_to_hand_needs_free_hands). It is offered to a figure with "
        "hands when the jog ends beside an enemy and a condition holds from "
        "the hex it ends in, and checked again when the figure acts: a charge "
        "that ends short says so, and one no condition admits finds no way "
        "in close. It makes no strike at a disengaging figure, which is a "
        "melee attack's.",
        ("b", "charge_hth"),
        "tarmar_engine/actions.py CHARGE_HTH_OPTION; engine.py "
        "charge_into_hand_to_hand; policy.py _charges_into_hand_to_hand",
        PAGE + ": action-options.md, row b (Spencer's ruling of 2026-12-08 on "
        "tarmar-engine #116); "
        + RULING
        + " (no strike at a disengaging figure: a reading under "
        "the standing rule)",
        "#116",
    ),
    HouseRuling(
        "hand_to_hand_needs_free_hands",
        "Hand-to-hand needs free hands or a short weapon in hand, a dagger "
        "or since tarmar-studio #369 a cestus. ATTEMPT HTH (o), "
        "an HTH ATTACK (t) and a CHARGE ATTACK into hand-to-hand are offered "
        "to a figure holding any other weapon too, as dropping it, free, the "
        "same turn, then closing: the weapon falls to the figure's hex when "
        "the figure acts and the strike or grapple is not refused, and the "
        "line's payload says so (dropped_to_close). This replaces #19's "
        "reading, under which a figure entered upon kept its sword and "
        "punched beside it. A held figure's Strike Back (t) is made the same "
        "way: a weapon in hand that is not short is dropped, free, and the "
        "figure strikes bare-handed at the HTH +4 (ruling 11); the menu's "
        "rationale says the weapon would be dropped.",
        ("o", "t", "charge_hth"),
        "tarmar_engine/weapons.py holds_weapon_unusable_in_close; engine.py "
        "_free_hands_to_close (hth_strike, attempt_grapple, "
        "charge_into_hand_to_hand, grapple_strike_back); policy.py "
        "_attack_facts, _charges_into_hand_to_hand, _hth_strike_forecast, "
        "_grappled_decision",
        PAGE + ": action-options.md, Hand-to-Hand Combat 'Bare hands or "
        "dagger' (" + SPENCER + "s of 2026-12-08 on tarmar-engine #116, "
        "rulings 1 and 11)",
        "#116",
    ),
    HouseRuling(
        "weapon_kept_in_close_swings_at_range_zero",
        "A medium weapon kept in hand-to-hand "
        "(weapon_length_decides_in_close) swings at the "
        "figure's partner at range zero, -4 to hit overall: the HTH +4 is "
        "for bare hands and a short weapon and is not added to the swing. In close "
        "a figure holding such a weapon chooses between ATTACK (j) at range "
        "zero and dropping it to strike (t). Any melee attack a figure in "
        "hand-to-hand makes is made so, whoever it is aimed at: an ATTACK or "
        "CHARGE ATTACK chosen before an enemy's strike put the pair in close "
        "swings at range zero at its partner or at a figure beside it that is "
        "no partner, and with a short weapon in hand it is a strike at the "
        "HTH +4. A long weapon's is lost "
        "(long_weapon_in_close_strikes_nobody). Not at a figure no longer "
        "beside it: a strike at a figure that has stepped away with "
        "DISENGAGE, made by a figure in hand-to-hand with another, is an "
        "ordinary melee attack with a medium or short weapon, with no -4 "
        "and no HTH +4, and its line gives the distance (ruling 16). The log "
        "line says 'range zero (-4 to hit)' and its payload "
        "carries range_zero_to_hit. A held figure swings nothing; its menu is "
        "the hold's (#122).",
        -4,
        "tarmar_engine/hexes.py RANGE_ZERO_TO_HIT; combat_math.py in_close, "
        "blow_lands_in_close, swings_at_range_zero, "
        "strikes_short_in_close "
        "(attack_numbers); actions.py legal_actions (swings_in_close); "
        "engine.py resolve_attack, _blow_lands_in_close, "
        "_melee_bonus_in_close (melee_attack, "
        "_strike_at_disengager); policy.py _blow_in_close, _made_in_close",
        PAGE + ": Spencer's rulings of 2026-12-08 on tarmar-engine #116, and "
        "his ruling 16 of 2026-12-09 for the strike at a disengaging figure",
        "#116",
    ),
    HouseRuling(
        "weapon_length_decides_in_close",
        "Fighters next to each other are at weapon's length or inside it, and "
        "inside is hand-to-hand. At weapon's length every weapon strikes as "
        "it did. Inside, a long one strikes nobody, a medium one swings at -4 "
        "to hit and a short one, or bare hands, strikes at +4. The game sends "
        "each weapon's length, medium where it sends none; a dagger is short "
        "whatever it sends, and a beast's natural weapons and a bow have none.",
        {"long": None, "medium": -4, "short": 4},
        "tarmar_engine/state.py WeaponLength, WeaponState.length; weapons.py "
        "length_in_hand, fits_in_close, swings_in_close, too_long_in_close; "
        "combat_math.py swings_at_range_zero, strikes_short_in_close",
        SPENCER + " (2026-12-15); which weapon has which length " + RULING,
        "#369",
    ),
    HouseRuling(
        "long_weapon_in_close_strikes_nobody",
        "A figure with a long weapon in hand and an enemy inside it strikes "
        "nobody with it: not its partner, not a figure beside the pair, and "
        "not a third enemy stepping away with DISENGAGE, which narrows ruling "
        "16 of 2026-12-09 (weapon_kept_in_close_swings_at_range_zero) to the "
        "other lengths. An ATTACK or CHARGE ATTACK chosen before the enemy came "
        "in is lost and the log says so. The figure may drop the weapon, free, "
        "and strike, draw a dagger, sheathe or disengage.",
        ("j", "b"),
        "tarmar_engine/actions.py SWING_OPTIONS, "
        "REFUSED_LONG_WEAPON_IN_HAND_TO_HAND; engine.py "
        "_long_weapon_refused_in_hand_to_hand; weapons.py too_long_in_close",
        SPENCER + " (2026-12-15): inside, long cannot strike; the figure "
        "beside the pair and the one disengaging " + RULING,
        "#369",
    ),
    HouseRuling(
        "long_weapon_in_close_parries_nothing",
        "Weapon Parry needs a weapon its holder could attack with there, so a "
        "long one adds nothing to a Defend with an enemy inside. A strike, a "
        "charge into hand-to-hand and a grapple attempt come inside before "
        "they are rolled, so it parries none of those either.",
        0,
        "tarmar_engine/combat_math.py weapon_parry_bonus, defend_bonus, "
        "attack_numbers (defender_close); engine.py hth_strike, "
        "attempt_grapple",
        RULING,
        "#369",
    ),
    HouseRuling(
        "cestus_is_short",
        "A cestus goes for a dagger in hand-to-hand: the +4, no drop to close, "
        "the same entry conditions. It is still a weapon in hand, though it is "
        "worn on the fist: drawing a dagger or casting a spell that needs the "
        "hands drops it to the figure's hex, as it would a dagger.",
        "short",
        "tarmar_engine/weapons.py has_short_weapon, dagger_to_draw; engine.py "
        "draw_dagger, _free_hands_to_cast",
        RULING,
        "#369",
    ),
    HouseRuling(
        "step_inside",
        "STEP INSIDE (y) is for an engaged figure beside an enemy whose weapon "
        "is longer than its own. It takes the action, makes no attack and needs "
        "none of hand-to-hand's entry conditions. The enemy makes one free "
        "attack first (step_inside_free_attack). If that does damage the figure "
        "is stopped at weapon's length, and otherwise the pair are in "
        "hand-to-hand. The other ways in are unchanged and draw no free attack. "
        "A figure with a bow in hand cannot step inside. The choice is checked "
        "again when the figure acts, and an enemy dead, out of reach or with no "
        "longer weapon by then leaves the action lost; one fallen unconscious "
        "is stepped inside all the same. Choosing it counts as agreeing to "
        "hand-to-hand. One drawn into hand-to-hand with somebody else meanwhile "
        "still steps inside. It turns to face the enemy, unless a body more than "
        "a hex long would swing out of reach.",
        "y",
        "tarmar_engine/actions.py STEP_INSIDE_OPTION, legal_actions "
        "(can_step_inside); weapons.py is_longer; engine.py step_inside, "
        "_step_inside_refusal; combat_math.py hth_entry_reason",
        SPENCER + " (2026-12-15): a shorter weapon may try to step inside, the "
        "longer striking first; the rest " + RULING,
        "#369",
    ),
    HouseRuling(
        "step_inside_free_attack",
        "The free attack at a figure stepping inside is an ordinary blow at "
        "weapon's length: no -4 and no +4, its damage counting for a forced "
        "retreat, a fumble a fumble. A figure makes one a turn. It makes none "
        "while down, unconscious, held or in hand-to-hand with somebody else, "
        "nor at a figure not in front of it. It takes nothing from the "
        "striker's turn: an off-balance -2 it owes is neither counted nor "
        "spent, and its chosen target stays.",
        1,
        "tarmar_engine/movement.py why_no_free_strike; engine.py _free_strike; "
        "state.py CombatantState.free_strike_made_this_turn",
        RULING,
        "#369",
    ),
    HouseRuling(
        "attack_lost_with_its_weapon",
        "An ATTACK or CHARGE ATTACK is lost when the figure's free attack at an "
        "enemy stepping inside has since fumbled the weapon away or broken it, "
        "and the log says why. Bare hands make no ATTACK, and a +4 punch "
        "instead would leave the fumble better off than no fumble.",
        ("j", "b"),
        "tarmar_engine/engine.py _swing_lost_with_its_weapon, _free_strike; "
        "state.py CombatantState.weapon_lost_this_turn; actions.py "
        "REFUSED_WEAPON_LOST",
        RULING,
        "#369",
    ),
    HouseRuling(
        "shift_ends_beside_its_target",
        "The Shift before an ATTACK, an ATTEMPT HTH or a STEP INSIDE must leave "
        "the figure beside the enemy it is aimed at, whether or not that enemy "
        "engages it, and the Shift before a spell put on a friend beside the "
        "friend. Any other hex is refused and the option done from where the "
        "figure stands; with no such hex there is no Shift.",
        ("j", "o", "y"),
        "tarmar_engine/movement.py BESIDE_TARGET_OPTIONS, _needs_beside, "
        "legal_destinations, move_refusal",
        SPENCER + " of 2026-12-15 on tarmar-engine #132, for an ATTACK and an "
        "ATTEMPT HTH; the spell on a friend " + RULING,
        "#132",
    ),
    HouseRuling(
        "ai_steps_inside",
        "The AI scores STEP INSIDE by the fight it opens, as it does breaking "
        "away: the turns to get past the free attack, then the blows each side "
        "has inside, against the fight at weapon's length. The enemy is taken "
        "to strike there or to break away, whichever leaves the step worth "
        "less. At an enemy it may strike in close already it scores 0, since "
        "HTH ATTACK gets it inside with a blow and draws no free attack. A "
        "figure weighing a break away expects a partner with the shorter weapon "
        "to step back inside.",
        "forecast",
        "tarmar_engine/policy.py _forecast_step_inside, _StepInsideForecast, "
        "AI_STRIKES_ITS_WAY_IN_NOTE (_score_options), "
        "_free_before_stepped_inside (_forecast_break_away)",
        TACTIC,
        "#369",
    ),
    HouseRuling(
        "shot_chosen_before_hand_to_hand_is_refused",
        "A MISSILE ATTACK (f) or ONE LAST SHOT (l), with a bow, sling or "
        "crossbow or a weapon thrown, chosen before an enemy came into "
        "hand-to-hand with the shooter is refused when it acts, and the turn "
        "is lost: one info line, its payload {letter, stale_choice_refused: "
        "'shot_in_hand_to_hand'}, the shape a grapple's refusal has (#122) "
        "with a reason of its own. Engaged but out of close, a MISSILE ATTACK "
        "still becomes One Last Shot where the weapon was ready (#776). A "
        "shooter held in a grapple is refused as held. The AI's break-away "
        "forecast counts a shot chosen as the pair close again as dealing "
        "nothing.",
        ("f", "l"),
        "tarmar_engine/actions.py SHOT_OPTIONS, REFUSED_SHOT_IN_HAND_TO_HAND; "
        "engine.py _shot_refused_in_hand_to_hand (_execute_option); "
        "policy.py _menu_play (refused_in_close)",
        PAGE + ": Spencer's ruling of 2026-12-08 on tarmar-engine #116",
        "#116",
    ),
    HouseRuling(
        "weapon_readied_before_hand_to_hand_is_taken_up",
        "A READY WEAPON (e), CHANGE WEAPON (m) or PICK UP WEAPON (q) chosen "
        "before an enemy came into hand-to-hand with the figure (not a "
        "grapple, whose held side may ready nothing, #102) is not refused: the "
        "figure takes the weapon up, and on later turns may swing it at range "
        "zero (weapon_kept_in_close_swings_at_range_zero) or drop it, free, "
        "to strike (hand_to_hand_needs_free_hands).",
        ("e", "m", "q"),
        "tarmar_engine/engine.py ready_weapon, change_weapon, pick_up_weapon",
        PAGE + ": Spencer's ruling of 2026-12-08 on tarmar-engine #116",
        "#116",
    ),
    HouseRuling(
        "disengage_chosen_before_hand_to_hand_is_the_hth_one",
        "A DISENGAGE (n) chosen while engaged, before an enemy came into "
        "hand-to-hand with the figure, is made as the HTH DISENGAGE (v): 4d6 "
        "<= DEX, stepping clear and out of hand-to-hand with every partner on "
        "a success, staying in close on a failure. One info line says so "
        "first, its payload {letter: 'n', stale_choice_became: 'v'}. Like v it "
        "gives a slower figure no strike as it goes. Before this ruling the "
        "step was made with no roll and left both records naming each other.",
        "v",
        "tarmar_engine/engine.py disengage_step, hth_disengage, STALE_CHOICE_BECAME",
        SPENCER + " of 2026-12-09 on tarmar-engine #116 (ruling 17)",
        "#116",
    ),
    HouseRuling(
        "hand_to_hand_records_agree_with_the_board",
        "Two figures' hand-to-hand records (hth_with) always name each other "
        "and only a partner beside the figure. Every move the turn makes parts "
        "a figure from a partner it leaves, on both records, with one status "
        "line after the move's own line, its payload {hth_ended: [ids]}: a "
        "step or shift, a placed move, a walk-slow step, a DISENGAGE, a push "
        "(which parts the two it is between even side by side, "
        "a_push_ends_hand_to_hand) and the pusher's advance, a turn of a body "
        "more than a hex long. The "
        "retreat helper's push (retreat.force_retreat) parts the records the "
        "same way but writes no line, having no event sink. The turn "
        "checks the records after each movement phase, each action and the "
        "Forced Retreat, and raises HandToHandRecordError where they "
        "disagree. A felled partner is neither parted nor reported: it may "
        "stay named until the next turn's start prunes it, and nothing reads "
        "it meanwhile. No True Magic working moves a figure.",
        "hth_ended",
        "tarmar_engine/state.py BattleState.part_hand_to_hand_out_of_reach, "
        "hand_to_hand_record_faults; engine.py _part_those_left_behind, "
        "_check_hand_to_hand_records, HandToHandRecordError; retreat.py "
        "force_retreat",
        SPENCER + " of 2026-12-09 on tarmar-engine #116 (ruling 17)",
        "#116",
    ),
    HouseRuling(
        "ai_keeps_its_weapon_out_of_close",
        "The AI never drops a weapon that is not short to start hand-to-hand "
        "out of close. It does not take an HTH ATTACK (t) or a CHARGE ATTACK "
        "into hand-to-hand that would drop the weapon in its hand "
        "(hand_to_hand_needs_free_hands): both are offered and scored 0, the "
        "rationale saying the AI keeps the weapon, and a player may still take "
        "them. ATTEMPT HTH (o) the AI scores 0 whatever it holds. In close the "
        "AI weighs the strike against the swing at range zero "
        "(weapon_kept_in_close_swings_at_range_zero) blow for blow.",
        ("t", "charge_hth"),
        "tarmar_engine/policy.py _ai_keeps_its_weapon, AI_KEEPS_ITS_WEAPON_NOTE",
        SPENCER + " of 2026-12-08 on tarmar-engine #116 (ruling 10)",
        "#116",
    ),
    HouseRuling(
        "sheathe_weapon",
        "SHEATHE WEAPON slings the weapon in hand: it stays carried, at the "
        "skill the figure has with it, to be readied later, the figure's hands "
        "are free, and the option takes the action. It is w on the Engaged "
        "Figures table (Shift/still) and x on the Hand-to-Hand Combat table, "
        "offered to a figure standing engaged or in hand-to-hand with a weapon "
        "in hand, and never to one in a hold, whose menu is the hold's (#122). "
        "A w chosen engaged sheathes as well when an enemy has since come into "
        "hand-to-hand with the figure. The line's payload carries the letter, "
        "the weapon and sheathed.",
        ("w", "x"),
        "tarmar_engine/actions.py SHEATHE_OPTIONS, legal_actions (can_sheathe); "
        "movement.py SHIFT_OPTIONS; engine.py sheathe_weapon, SHEATHED",
        SPENCER
        + " of 2026-12-08 on tarmar-engine #116 (ruling 14); "
        + PAGE
        + ": action-options.md, rows w and x",
        "#116",
    ),
    HouseRuling(
        "ai_does_not_sheathe",
        "The AI never sheathes (Spencer's ruling 15): SHEATHE WEAPON is "
        "offered and scored 0, the rationale saying so. What it buys, hands "
        "free for a strike or a cast on a later turn, is a price the AI's "
        "one-turn scoring does not make, and the strike and the cast already "
        "drop the weapon free when they need the hands. A player may "
        "sheathe.",
        ("w", "x"),
        "tarmar_engine/policy.py AI_DOES_NOT_SHEATHE_NOTE (_menu)",
        SPENCER + " of 2026-12-08 on tarmar-engine #116 (ruling 15)",
        "#116",
    ),
    HouseRuling(
        "hth_agreement_by_game_master",
        "A pair a Game Master has ruled agree may enter hand-to-hand: when "
        "either figure lists the other in CombatantState.hth_agreed_with, "
        "that is an entry condition for both, checked after the two "
        "agreements read off the board. Empty, nothing changes. Spencer, "
        "2026-10-09: 'a Game Master marks a battle, or a "
        'pair, as "HTH by agreement"; players alone still need the '
        "engine's entry condition.'",
        "a Game Master rules they agree",
        "tarmar_engine/combat_math.py hth_entry_reason (GAME_MASTER_AGREEMENT)",
        PAGE + ": hand-to-hand-and-grappling.md 'or they simply agree'; "
        "Spencer's ruling of 2026-10-09 on tarmar-studio #867",
        "#867",
    ),
    HouseRuling(
        "hth_table_is_the_menu",
        "A figure in hand-to-hand is offered the Hand-to-Hand Combat table and "
        "nothing else, standing or down: t (bare hands, or the short weapon in "
        "hand; any other weapon dropped first, hand_to_hand_needs_free_hands), "
        "u (a carried dagger not in hand), v DISENGAGE, the casts "
        "the table allows, and for a figure holding a medium weapon "
        "j at a partner at range zero "
        "(weapon_kept_in_close_swings_at_range_zero). It has no j against a "
        "third enemy beside it it is not in hand-to-hand with. The menu is "
        "fixed when the option is chosen: a figure drawn into hand-to-hand "
        "later in the turn takes the action it chose, a swing at its partner "
        "made at range zero, and a cast is checked again when it is cast, as "
        "a grappled cast is. A beast, with no hands, keeps its own menu.",
        ("t", "u", "v", "r", "j"),
        "tarmar_engine/actions.py legal_actions (in_hth); policy.py _score_options",
        PAGE + ": action-options.md, Hand-to-Hand Combat (Spencer's ruling of "
        "2026-10-09 on tarmar-studio #867, and of 2026-12-08 on "
        "tarmar-engine #116); "
        + RULING
        + " (the third enemy, a figure down, the menu fixed at the choice: "
        "coordinator's ruling under the standing rule)",
        "#19",
    ),
    HouseRuling(
        "hth_casting_hands_free",
        "The table's 'Hands free (a weapon in hand drops, free) or "
        "no-gesture spell': hands are free with "
        "no weapon in hand (a dagger is a weapon; a shield is no weapon in "
        "hand); a no-gesture spell is one known "
        "at Spell Mastery 2. Spencer's ruling of 2026-12-08 (tarmar-engine "
        "#116): in hand-to-hand a figure with a weapon in hand that casts a "
        "spell needing its hands, begins a working or crafts on drops the "
        "weapon, free, to its hex, and casts; the line's payload says "
        "dropped_to_cast (dropped_to_craft for a working), and the menu's "
        "rationale begins 'The <weapon> dropped first, free:'. Nothing in "
        "hand-to-hand refuses a cast; a grapple still does (#821). A cast "
        "refused or not paid for drops nothing.",
        2,
        "tarmar_engine/policy.py casting_drops_the_weapon, "
        "_note_the_weapon_dropped_to_cast (_menu); engine.py "
        "_free_hands_to_cast (cast_spell, _begin_craft, craft_working)",
        SPENCER
        + " of 2026-12-08 on tarmar-engine #116 (ruling 13); "
        + PAGE
        + ": action-options.md, Hand-to-Hand Combat, CAST SPELL",
        "#19, #116",
    ),
    HouseRuling(
        "hth_disengage_leaves_every_partner",
        "A successful v DISENGAGE, or a Struggle Free ('the same roll as a "
        "plain HTH Disengage'), leaves hand-to-hand with every partner, even "
        "with no clear hex to step to; a slower partner gets no parting strike "
        "(the page gives v none, unlike n). A partner's ATTACK (j) chosen at "
        "the figure finds it out of reach and says so, 'could not reach ... "
        "to attack', payload attack_out_of_reach; a j is no charge, so it is "
        "not said to fall short.",
        True,
        "tarmar_engine/engine.py _leave_hand_to_hand (hth_disengage, "
        "grapple_struggle_free), _attack_out_of_reach (melee_attack)",
        RULING,
        "#19",
    ),
    HouseRuling(
        "ai_destinations",
        "The AI names no hex. Its engaged options stand still, its DROP drops "
        "in place, its MOVE, CHARGE and DODGE close on their target, and its "
        "DISENGAGE (n, v) and Struggle Free leave the step to the engine when "
        "the figure acts (straight back, then either flank); the forecast "
        "prints the step it expects. A refused hex leaves the option's move as "
        "it is with none.",
        "stand still",
        "tarmar_engine/policy.py _score_options; movement.py step_away, step_away_hex",
        TACTIC,
        "#20",
    ),
    HouseRuling(
        "shift_keeps_engagement",
        "A Shift ('Shift 1 hex or stand still during movement') leaves the "
        "figure engaged with every enemy it was engaged with; a hex that would "
        "take it out of one is refused, since leaving an engagement is "
        "DISENGAGE's (n), with its strike from a slower enemy.",
        True,
        "tarmar_engine/movement.py keeps_engagement",
        RULING,
        "#20",
    ),
)


# The magic mechanics' readings (tarmar-studio #825, split into tarmar-engine
# #26-#31). Structural readings only: every number those mechanics use is
# injected through tarmar_engine.magic.MagicRules, and none is recorded here.
HOUSE_RULINGS += (
    HouseRuling(
        "success_tier_needs_a_success",
        "A casting success tier applies only to a roll that already succeeds; "
        "it never turns a failure into a success.",
        "success first",
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, "
        "_complete_working), _resolve_cast (_roll_and_resolve)",
        "Spencer's ruling on tarmar-studio #292's scope (" + RULING + ")",
        "#825 (tarmar-engine #26)",
    ),
    HouseRuling(
        "magic_bonus_on_rolled_effect",
        "A tier's and a held push's effect bonuses add to the spell's rolled "
        "damage or healing, before armour, at the injected rate for that kind "
        "of effect. A spell with no rolled effect (a continuing one) takes no "
        "tier bonus and cannot be pushed, and a kind the rules give no push "
        "bonus cannot be pushed either. No page gives the size of either "
        "bonus; both are injected.",
        ("damage", "healing"),
        "tarmar_engine/engine.py _resolve_cast (_roll_and_resolve), _check_push "
        "(cast_spell, _begin_craft)",
        RULING,
        "#825 (tarmar-engine #26/#27)",
    ),
    HouseRuling(
        "push_control_after_casting",
        "The Control Roll is rolled only after a successful casting roll, "
        "before the spell's aim and effect, and takes the casting roll's "
        "injury band and off-balance penalty.",
        ("casting", "control", "spell aim"),
        "tarmar_engine/engine.py _push_control_roll",
        RULING,
        "#825 (tarmar-engine #27)",
    ),
    HouseRuling(
        "pushed_mana_paid_with_cost",
        "Pushed mana is paid with the spell's cost whenever the cast pays: on "
        "a success, and on the failures that lose mana (#816).",
        "with the cost",
        "tarmar_engine/engine.py _pay_cast (_roll_and_resolve)",
        RULING,
        "#825 (tarmar-engine #27)",
    ),
    HouseRuling(
        "tier_refund_before_control",
        "A tier's mana refund is paid as soon as the casting roll succeeds, "
        "before a pushed spell's Control Roll, and a Runaway on that roll "
        "does not take it back.",
        "before the Control Roll",
        "tarmar_engine/engine.py _casting_success_tier",
        RULING,
        "#825 (tarmar-engine #26/#27)",
    ),
    HouseRuling(
        "tier_refund_cap_includes_push",
        "A tier's mana refund is capped at what the cast cost, pushed mana included.",
        "spell cost + pushed mana",
        "tarmar_engine/engine.py _casting_success_tier",
        RULING,
        "#825 (tarmar-engine #26/#27)",
    ),
    HouseRuling(
        "channel_bounds_whole_casting",
        "For a kind of magic that counts the cost (the default; see "
        "channel_may_exclude_the_cost), "
        "Channel bounds the whole mana of one casting: the spell's cost and "
        "its pushed mana together, before any tier refund. A spell whose own "
        "cost is past the caster's Channel for it cannot be cast, and leaves "
        "the menu; where Push's own optional cap is injected too, the "
        "tighter of the two holds.",
        "spell cost + pushed mana",
        "tarmar_engine/magic.py MagicRules.cast_within_channel, called by "
        "tarmar_engine/engine.py _check_within_channel (cast_spell, "
        "_begin_craft) and tarmar_engine/policy.py _within_channel",
        RULING,
        "#825 (tarmar-engine #29)",
    ),
    HouseRuling(
        "channel_may_exclude_the_cost",
        "A kind of magic may leave the spell's cost out of Channel "
        "(ChannelDerivation.counts_cost false). Its cost then always fits, "
        "however it is paid, and Channel bounds only the mana past the cost, "
        "pushed from the purse or borrowed: unlifted, a casting may take at "
        "most its cost plus its Channel, so a spell costing more than the "
        "caster's Channel is still cast for its cost. The menu's casts, "
        "pushes and borrowings and the engine's refusals read the one answer "
        "(ChannelRules.counted_mana), and a debt cap, where one is injected, "
        "still bounds borrowing. A kind that counts the cost keeps "
        "channel_bounds_whole_casting. True Magic's kind must count it: the "
        "engine refuses rules whose True kind leaves it out, so a True cast "
        "still needs a True skill of at least its spell's level and its push, "
        "and a working's tier and push stay within it.",
        {"counts the cost": "cost + pushed mana", "leaves it out": "pushed mana"},
        "tarmar_engine/magic.py ChannelRules.counted_mana "
        "(MagicRules.channel_bound, MagicRules.cast_within_channel, "
        "MagicRules.past_channel, MagicRules.lifted_bounds_passed), "
        "MagicRules._true_derivation; tarmar_engine/engine.py "
        "_check_within_channel; tarmar_engine/policy.py _push_candidates, "
        "_borrow_candidates, _craft_mana_bound, _channel_note",
        "Spencer's ruling of 2026-11-21 on tarmar-studio #196 (" + RULING + ")",
        "#196 (tarmar-engine #83)",
    ),
    HouseRuling(
        "channel_unrecorded_level",
        "A spell or general skill the caster's snapshot records no level for "
        "is read at level 0 when Channel derives from it, as a weapon "
        "missing from the weapon-skill map is. A counter's opposed roll "
        "reads a spell's level the same way for either side's familiarity: "
        "no level recorded is level 0.",
        0,
        "tarmar_engine/magic.py UNRECORDED_SKILL_LEVEL, "
        "ChannelDerivation.skill_level (ChannelDerivation.recorded_level, "
        "MagicRules.true_level), spell_skill_level "
        "(ChannelDerivation.recorded_level, "
        "CounterspellRules.caster_familiarity, "
        "CounterspellRules.defender_familiarity)",
        RULING,
        "#825 (tarmar-engine #29); #208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "channel_kind_belongs_to_the_spell",
        "The kind of magic that picks a Channel derivation belongs to the "
        "spell (injected per spell key, with an injected default), not to the "
        "caster: two casters casting one spell derive Channel the same way. "
        "The page does not say which: the alternative reading makes the kind "
        "belong to the way a caster casts the spell, keyed by caster and "
        "spell together, so one spell could take either derivation. Amended "
        "for True Magic toward that alternative, in one case: a cast may name "
        "its kind, which then stands in for the spell's own, and a True cast "
        "or a working names the True kind. Every other cast names none and "
        "derives by the spell's own.",
        "per spell, unless the cast names a kind",
        "tarmar_engine/magic.py ChannelRules.kind_for, MagicRules.cast_kind",
        "Spencer's decision of 2026-11-17 that a True cast derives Channel "
        "from the True skill (" + RULING + ")",
        "#825 (tarmar-engine #29); #208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "channel_not_on_renewal",
        "Channel bounds a casting (phase 5), not a phase-2 renewal: a renewal "
        "pays only the spell's cost again, which its casting already held "
        "within the Channel, and is not checked a second time.",
        "casting only",
        "tarmar_engine/engine.py phase_renew_spells",
        RULING,
        "#825 (tarmar-engine #29)",
    ),
    HouseRuling(
        "debt_roll_after_effect",
        "The debt roll is made after the spell's aim and effect, so the spell "
        "is paid for before the caster learns the cost, and it is made on "
        "every cast that borrowed, whatever became of the spell: a failed "
        "casting roll that paid, a Control Roll that stopped the spell and "
        "an aim that missed all still owe. Only a caster the spell itself "
        "felled makes none (felled_by_their_own_spell). A failure cannot "
        "take the spell back; it lands in an injected band, which is "
        "narrated, takes its cost and starts a Runaway when it is one "
        "(debt_roll_graded_bands). "
        "It is made even when a tier's refund has paid the "
        "whole debt back, since the caster borrowed on this cast. The target "
        "is the injected attributes summed less the injected penalty per "
        "point owed, and less the casting roll's injury band and off-balance "
        "penalty, as the Control Roll takes them (orchestrator's ruling: one "
        "roll-under reading for the magic rolls).",
        ("casting", "spell aim", "spell damage", "debt"),
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, "
        "_complete_working), _debt_roll (_roll_and_resolve, _lose_working)",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "borrowed_when_the_cast_pays",
        "A borrowing cast borrows only when the cast pays (#816): on a "
        "success, and on the failures that lose mana. A failure that keeps "
        "its mana borrows nothing and makes no debt roll.",
        "when the cast pays",
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, _complete_working)",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "borrowing_counts_toward_channel",
        "Channel bounds the whole casting, the spell's cost and its pushed "
        "mana, whether paid from the pool or borrowed, for a kind of magic "
        "that counts the cost (for one that leaves it out, the mana past the "
        "cost, pushed or borrowed: channel_may_exclude_the_cost): a casting "
        "past Channel is refused, borrowing or not. With no injected debt "
        "cap Channel is the only bound, so Borrowing without a cap needs "
        "Channel rules.",
        "spell cost + pushed mana, borrowed or not",
        "tarmar_engine/engine.py _check_within_channel (cast_spell, "
        "_begin_craft); tarmar_engine/policy.py "
        "_borrow_candidates; tarmar_engine/magic.py "
        "MagicRules.cast_within_channel and MagicRules.channel_bound",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "ai_never_borrows",
        "As with Push, only a player's choice borrows: the borrowing variants "
        "are on the menu at a score of 0 and the AI's choice is the one it "
        "makes without them.",
        "player only",
        "tarmar_engine/policy.py _borrow_candidates",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "debt_persists_on_the_combatant",
        "What a caster owes is kept on the combatant across turns and in its "
        "snapshot, for the caller to write back to the character after the "
        "battle; the engine settles it only by refunds.",
        "CombatantState.debt",
        "tarmar_engine/state.py CombatantState",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "refunds_pay_debt_first",
        "When the injected rules say refunds pay the debt first, the mana a "
        "tier's refund hands back (the only mana the engine hands back) "
        "reduces the debt before it refills the pool, before the debt roll. "
        "When they say it does not, the refund refills the pool and is "
        "capped at what the pool paid (the cost less what was borrowed), so "
        "a borrowing cast never leaves the pool above where it started.",
        "tier refund",
        "tarmar_engine/engine.py _regain_mana",
        RULING,
        "#825 (tarmar-engine #28)",
    ),
    HouseRuling(
        "debt_roll_graded_bands",
        "A failed debt roll is graded as the Control Roll is: its margin "
        "picks an injected band, and a natural total on the automatic list "
        "lands in the last, open-ended band whatever the margin. A band's "
        "cost is its injected cost per point of debt times the debt owed at "
        "the roll, after any refund has paid some back (the debt the roll's "
        "penalty counts), taken from the band's pool by the path a gait's "
        "Fatigue cost takes, so unconsciousness and the survival saves apply "
        "as for any other loss and a death cites the debt roll; a band with "
        "no pool, or a cost of 0, takes nothing.",
        ("debt owed at the roll", "automatic total in the last band"),
        "tarmar_engine/engine.py _debt_roll, apply_pool_cost",
        "Spencer's ruling of 2026-11-17 on tarmar-engine #74 (" + RULING + ")",
        "#825 (tarmar-engine #74)",
    ),
)

HOUSE_RULINGS += (
    HouseRuling(
        "one_runaway_at_a_time",
        "A combatant already feeding a Runaway that starts another keeps the "
        "first: the second is logged and starts nothing, so one spell at a "
        "time feeds on a combatant.",
        1,
        "tarmar_engine/engine.py _begin_runaway (_roll_and_resolve, "
        "_push_control_roll, _debt_roll, _lose_working, anchor_runaway)",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
    HouseRuling(
        "runaway_drain_in_renew_phase",
        "A Runaway feeds on its caster in phase 2, Renew Spells, before the "
        "renewals, on every turn after the one it began (that turn's cost is "
        "the casting's own), conscious caster or not.",
        2,
        "tarmar_engine/engine.py phase_renew_spells, _feed_runaway",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
    HouseRuling(
        "runaway_effect_is_narrated_not_reapplied",
        "The page leaves the growth of a Runaway's effect to the Game Master, "
        "so the engine does not apply the spell's effect again on its later "
        "turns: the drain event carries the turns it has run and the "
        "injected growth per turn, for the caller to narrate. Once anchored, "
        "the growth (the injected bonus per turn x the turns it ran) is added "
        "where a tier's bonus is to the anchorer's next cast of that spell, "
        "and consumed by it, with no time limit. A continuing spell's "
        "renewal rolls no effect, so for it the growth is narrative only, "
        "and its record goes when the spell leaves the anchorer's active "
        "spells.",
        ("turn", "effect_bonus_per_turn"),
        "tarmar_engine/engine.py _feed_runaway",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
    HouseRuling(
        "anchor_takes_casting_penalties",
        "Both anchor rolls, the caster's own and a helper's, are roll-under "
        "against the injected attribute less the casting roll's injury band "
        "and off-balance penalty, as the Control Roll and the debt roll take "
        "them (one roll-under reading for the magic rolls).",
        "injury band and off-balance",
        "tarmar_engine/engine.py anchor_runaway; tarmar_engine/policy.py _anchor_note",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
    HouseRuling(
        "ai_anchors_only_itself",
        "The page says nothing of the AI. It always anchors its own Runaway "
        "when it acts, since anchoring is the only way to survive one, and "
        "never another's: a helper's anchor is on the menu at a score of 0, "
        "for a player.",
        "its own only",
        "tarmar_engine/policy.py _menu, _anchor_candidates",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
    HouseRuling(
        "anchored_spell_becomes_the_anchorers",
        "A continuing spell's Runaway, anchored, becomes an ordinary active "
        "spell of whoever anchored it, the caster or a helper; the caster "
        "loses it if it held it. The anchorer keeps it going by renewing it "
        "in phase 2 or it lapses unpaid, as any continuing spell (the engine "
        "offers no other choice to end it). Any other spell has had its "
        "effect, so anchoring it simply ends the Runaway. One cast on a "
        "friend stays on them (anchored_spell_stays_on_the_friend).",
        "CombatantState.active_spells",
        "tarmar_engine/engine.py anchor_runaway",
        RULING,
        "#825 (tarmar-engine #30)",
    ),
)

HOUSE_RULINGS += (
    HouseRuling(
        "counter_resolves_at_the_cast",
        "The page orders a counter's declaration by adjusted DEX. In this "
        "engine every action is chosen before the Actions phase runs, so a "
        "counter is always chosen before the cast it opposes: the opposed roll "
        "is made when the spell is cast, before its casting roll, against "
        "every defender who chose a counter against that caster, whatever "
        "their DEX order. A faster defender pays its commitment at its own "
        "action; a slower one pays it at the cast, and its own action is then "
        "spent. The page's two timings collapse into one roll at the cast.",
        "at the cast",
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, "
        "_complete_working), _oppose_cast (_roll_and_resolve), declare_counter",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "counter_names_a_caster",
        "The page has a faster defender commit before it sees the cast, so a "
        "counter names a caster, not a cast: any mage (a spell known or a "
        "spell skill recorded) may counter any enemy that could cast this "
        "turn, whether or not that caster has chosen its action yet, and the "
        "counter opposes that caster's cast this turn whatever its target. "
        "The page does not say who may counter; whether only the spell's "
        "target may is left to the canon's own rulings. A counter is a whole "
        "action, standing still. With True Magic injected a level in the "
        "True skill makes a mage too. An enemy could cast when a cast its "
        "own menu builds is one it may make this turn: a spell known that is "
        "no generic counter, or with True Magic injected a True cast, within "
        "its Channel as its kind of magic counts it, and paid for from its "
        "purse or, with Borrowing injected, within the debt the cap still "
        "leaves; or a working it may begin that goes off the turn it is "
        "begun. A craft standing on it names it when its continuation takes "
        "the working's last turn and can be paid. One that has already "
        "chosen an action this turn is named only for a cast, or a craft "
        "action that takes its working's last turn. A counter against any "
        "other figure could only lapse (tarmar-engine #79, #87): so a mage "
        "with a spell skill and no spell known, or only generic counters, or "
        "none of its spells within its Channel or its means, or only "
        "workings of more than one turn, may counter and is not named.",
        "any mage against an enemy that could cast",
        "tarmar_engine/policy.py _counter_candidates (choose_option), _is_mage "
        "(_counter_candidates, _anchor_candidates), _may_be_countered "
        "(_counter_candidates), _may_cast (_score_options, "
        "_may_be_countered), _has_castings (_may_cast, _borrow_candidates), "
        "_castings_open (_may_be_countered), _spells_cast (_cast_candidates, "
        "_castings_open), _cast_open (_casts_of, _castings_open), _craft_keys "
        "(_craft_candidates, _castings_open), _craft_action_sets_off "
        "(_may_be_countered), _affordable (_castings_open), "
        "_borrowing_bounds (_affordable, _borrow_candidates, "
        "_craft_mana_bound); tarmar_engine/magic.py "
        "BorrowingRules.leaves_room (_may_be_countered, _borrow_candidates, "
        "_affordable), "
        "TrueMagicRules.turns_left (_craft_action_sets_off, _crafts_of, "
        "TurnRunner._complete_workings), TrueMagicRules.share_payable "
        "(_craft_action_sets_off, TurnRunner.craft_working)",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "ai_neither_counters_nor_escalates",
        "The page says nothing of the AI. As with Push and Borrowing, the AI "
        "never counters and never presses a countered spell again: both are "
        "on the menu at a score of 0, for a player, and an AI caster whose "
        "spell stands countered takes its next best option, which ends the "
        "contest. It stands with a familiarity bonus injected: familiarity "
        "changes each side's odds on the opposed roll, not who chooses to "
        "make one.",
        "player only",
        "tarmar_engine/policy.py choose_option, _menu (choose_option), "
        "_mark_escalations (_menu), _counter_candidates (choose_option)",
        RULING,
        "#825 (tarmar-engine #31); #208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "committed_mana_is_spent",
        "The defender commits its mana as its action. A counter whose caster "
        "casts nothing that meets it this turn lapses at the end of the "
        "Actions phase, and the mana stays spent.",
        "spent",
        "tarmar_engine/engine.py declare_counter, _lapse_counters",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "countered_cast_makes_no_casting_roll",
        "The opposed roll comes before the casting roll. A countered spell "
        "makes no casting roll, so no tier, Control Roll or Runaway can come "
        "of it; its whole mana is paid all the same (pushed and borrowed mana "
        "included, and a borrowing cast's debt roll follows), where an "
        "ordinary failed casting roll would keep it.",
        "no casting roll, mana paid",
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, _complete_working)",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "contest_ends_on_any_other_action",
        "A countered spell's contest stands on its caster across turns. It "
        "ends when the caster chooses anything but casting that spell at that "
        "target again, when such a cast meets no counter (the cast then goes "
        "on as an ordinary one), when the caster gets past the counter, or "
        "when the caster falls unconscious: one a Heal wakes casts the spell "
        "afresh. The defender cannot start one: a counter needs a cast to oppose.",
        "another_action",
        "tarmar_engine/engine.py phase_initial_movement, _escalates, "
        "_fall_unconscious, _end_contest",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "defender_off_balance_not_on_counter",
        "A defender owing an off-balance penalty spends it on its counter "
        "action, which makes no roll of its own, so the penalty never reaches "
        "its side of the opposed roll; that roll takes only its injury band. "
        "The caster's side, made inside the cast, takes both, as the casting "
        "roll does.",
        "injury band only",
        "tarmar_engine/engine.py _oppose_cast (_roll_and_resolve)",
        RULING,
        "#825 (tarmar-engine #31)",
    ),
    HouseRuling(
        "lifted_counter_minimum_is_zero",
        "Spencer's ruling of 2026-10-14 lets a Game Master lift a counter's "
        "commitment bounds for one figure without saying what then bounds it. "
        "The lifted least is 0 and the lifted most is the defender's whole "
        "purse; a negative commitment is refused for everyone. A commitment "
        "of 0 buys no bonus but still gets a full opposed roll on the "
        "defender's attribute, so a mage with the bounds lifted is offered a "
        "counter every turn, even with an empty purse. Awaiting Spencer's "
        "word: the Game Master lifts the bounds knowingly.",
        0,
        "tarmar_engine/magic.py LIFTED_COUNTER_MINIMUM, CounterspellRules.bounds",
        RULING,
        "#37",
    ),
    HouseRuling(
        "lifted_cast_names_its_channel",
        "A cast that goes past a bound a Game Master lifted for its caster "
        "still names the caster's Channel for the spell (channel, "
        "channel_kind and 'Channel N' in the message), and lists each lifted "
        "bound it actually went past under lifted_bounds, push_cap before "
        "channel; a counter past its lifted bounds lists counter_bounds on "
        "its counter_declared event. A cast or counter within the bounds "
        "carries no such key, lifted or not.",
        "lifted_bounds",
        "tarmar_engine/engine.py cast_spell, _working_channel (craft_working, "
        "_complete_working), _channel_used, _cast_cost_keys, declare_counter",
        RULING,
        "#37",
    ),
    HouseRuling(
        "lifted_channel_bounds_the_shortfall",
        "With Channel lifted for a caster, a casting from its own mana is "
        "bounded by the purse alone, and a borrowing casting by the injected "
        "debt cap where there is one. Where Borrowing has no debt cap, "
        "Channel bounds only the shortfall: a borrowing casting may take the "
        "caster's mana plus its Channel. Amended for a kind of magic that "
        "leaves the cost out of Channel (channel_may_exclude_the_cost): there "
        "it may take the greater of the caster's mana and the spell's cost, "
        "plus its Channel, so a lift never binds tighter than the unlifted "
        "bound of cost plus Channel. The bound is finite, so the menu can "
        "list the amounts; more mana never refuses a cast that less mana "
        "allowed; and the lifted caster borrows at least as much as it could "
        "unlifted. Awaiting Spencer's word: the ruling lifts Channel without "
        "saying what then bounds a borrowing.",
        {
            "counts the cost": "mana + Channel, when Borrowing has no debt cap",
            "leaves it out": "max(mana, cost) + Channel, when Borrowing has no "
            "debt cap",
        },
        "tarmar_engine/magic.py MagicRules.channel_bound; "
        "tarmar_engine/policy.py _craft_mana_bound (_craft_tiers), "
        "_borrow_candidates",
        RULING,
        "#37; #196 (tarmar-engine #83)",
    ),
    HouseRuling(
        "generic_counter_is_learned_never_cast",
        "schools-of-magic.md lists Counter 1 to Counter 5 among Protection's "
        "spells. spell-descriptions.md's Counter row describes one spell of "
        "levels 1 to 5 that is cast, investing mana in the Counterspell duel: "
        "'Its five tiers are the five levels of investment a caster can bring "
        "to that duel, not five different spells.' The catalog departs from "
        "that row, on the consuming game's reading that the rungs are five "
        "spells, which Spencer confirmed on 2026-11-17. It holds each rung as "
        "a generic counter: a figure learns it as it learns any spell, and "
        "its level is the highest spell level its holder's counter is helped "
        "against. It is never cast: the menu offers no cast of one, the "
        "engine refuses one, and it names no aim, no effect, no renewal and "
        "no element." + _WHILE_COUNTERS_ARE_FIVE_SPELLS,
        "learned, never cast",
        "tarmar_engine/spells.py Spell.generic_counter; "
        "tarmar_engine/policy.py _cast_candidates (_score_options, "
        "_mastery_three_casts), _has_castings (_may_cast, "
        "_borrow_candidates), _is_generic_counter "
        "(_has_castings); "
        "tarmar_engine/engine.py cast_spell",
        "Spencer's confirmation of 2026-11-17 that the Counter rungs are five "
        "spells (" + RULING + ")",
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "generic_counter_level_is_the_highest_rung_known",
        "A figure's generic counter level is the level of the highest generic "
        "counter among the spells it knows, and 0 with none. The rungs do not "
        "add together, and a rung's mastery level changes nothing: the level "
        "is read off the list of spells known and nothing else."
        + _WHILE_COUNTERS_ARE_FIVE_SPELLS,
        "highest rung known",
        "tarmar_engine/spells.py generic_counter_level (magic.py "
        "CounterspellRules.defender_familiarity)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "generic_counters_climb_one_ladder",
        "The generic counters stand on one ladder of their own, indexed "
        "beside the elements' ladders, so a rung's lower tier is the generic "
        "counter one level down, whatever its school. A caller that holds a "
        "student to an element's ladder rung by rung can hold the Counter "
        "rungs to theirs the same way. A generic counter has no element and "
        "no element siblings." + _WHILE_COUNTERS_ARE_FIVE_SPELLS,
        "generic counter",
        "tarmar_engine/spells.py GENERIC_COUNTER_LADDER, _index_ladders, lower_tier",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "working_mana_is_its_tier",
        "A working's mana is its tier and any mana pushed into it, by the "
        "public rule that a spell costs its level: a built working's level "
        "is its tier, so whatever reads a casting's mana counts a working as "
        "it counts a catalog spell.",
        "tier",
        "tarmar_engine/magic.py TrueMagicRules.working, casting_mana; "
        "tarmar_engine/engine.py _begin_craft, craft_working",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "craft_gathers_even_shares",
        "A working's whole mana is gathered in even shares, one per craft "
        "turn: the mana gathered after a turn is the whole mana times the "
        "craft turns taken, over the turns the working takes, rounded down. "
        "The mana gathered never runs ahead of an even pace, no two shares "
        "differ by more than a point, and the last turn brings the whole. "
        "The alternative reading pays the whole mana when the craft begins.",
        "even shares, rounded down",
        "tarmar_engine/magic.py TrueMagicRules.gathered_after, "
        "TrueMagicRules.share_due (engine.py craft_working, policy.py "
        "_crafts_of); tarmar_engine/engine.py craft_working",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "channel_lift_lifts_the_tier_cap",
        "A Game Master lets a figure craft a working above its tier cap by "
        "lifting Channel for it: the one lift lifts the cap too, since both "
        "bound how large a casting the figure may make. No bound of its own "
        "names the cap, so the liftable bounds are as they were, and a "
        "working whose tier is past the cap reports Channel as the lifted "
        "bound it went past. The alternative reading is a further bound, "
        "lifted on its own.",
        "channel",
        "tarmar_engine/magic.py MagicRules.tier_cap, lifted_bounds_passed, "
        "MagicRules.past_tier_cap (MagicRules.lifted_bounds_passed, policy.py "
        "_channel_note), MagicRules.unlifted_tier_cap (MagicRules.tier_cap, "
        "MagicRules.past_tier_cap, policy.py _channel_note); "
        "tarmar_engine/engine.py _begin_craft; "
        "tarmar_engine/policy.py _craft_tiers (_craft_keys), "
        "_channel_note (_within_channel, _push_note)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "grant_stands_until_withdrawn",
        "A Game Master's grant of a working is not spent by a craft: it "
        "stands for the battle, as a lifted bound does, until the Game Master "
        "withdraws it in the consuming game's record. The engine reads a "
        "figure's granted workings and never writes them. The alternative "
        "reading is a single use, which the engine would take off the list "
        "when the craft begins.",
        "stands until withdrawn",
        "tarmar_engine/magic.py MagicRules.granted; "
        "tarmar_engine/state.py CombatantState.granted_workings; "
        "tarmar_engine/engine.py _begin_craft; tarmar_engine/policy.py "
        "_craft_candidates (_cast_candidates)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "true_cast_rolls_the_spells_own_roll",
        "A True cast of a spell makes that spell's ordinary casting roll, "
        "under the spell's own attribute, with no bonus for the caster's "
        "level in the True skill. Only a working's roll takes that bonus. "
        "The alternative reading adds the bonus to a True cast too.",
        "the spell's own roll",
        "tarmar_engine/engine.py cast_spell; tarmar_engine/policy.py "
        "_as_true_cast (_cast_candidates)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "crafting_ends_continuing_spells",
        "A caster who crafts a working does nothing else, and that includes "
        "keeping a spell up: each spell the caster has running ends when the "
        "craft begins, in the action that begins it. Ending them in the Renew "
        "Spells phase instead would treat workings unevenly, since that phase "
        "comes before the turn's choice: a working of one turn would never "
        "lose them, and a longer one would lose them before its caster chose "
        "whether to go on. The alternative reading is that renewing a spell "
        "is no action, and goes on as usual through a craft.",
        "end when the craft begins",
        "tarmar_engine/engine.py _begin_craft",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "another_action_abandons_the_craft",
        "A crafting caster does not move, defend, dodge or counter. The craft "
        "option chosen again is the craft's continuation; choosing any other "
        "option ends the working when the choice is recorded in Initial "
        "Movement, before the caster moves. The working is lost with the "
        "mana it had gathered. It is abandoned when the continuation was on "
        "the menu to choose, as it is wherever the craft may go on, with or "
        "without an enemy left to aim the working at; a caster the menu "
        "withholds it from loses the working another way "
        "(what_else_breaks_a_craft).",
        "abandoned",
        "tarmar_engine/engine.py _settle_craft_choice "
        "(phase_initial_movement); tarmar_engine/policy.py _score_options "
        "(_menu, _borrow_candidates), _crafts_of (_craft_candidates, "
        "_score_options)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "craft_begins_where_a_cast_may",
        "A craft is begun exactly where a cast may be made: disengaged or "
        "engaged, in hand-to-hand (a weapon in hand dropped, free, "
        "hth_casting_hands_free), and never in a grapple. "
        "A working has no Spell Mastery level, so it reads at level 1 under "
        "the one guard a cast answers to. As for a cast, a prone figure "
        "outside hand-to-hand has STAND UP alone on its menu, so no craft "
        "begins there, and the engine does not check it again: nothing knocks "
        "a standing figure prone between its choice and its action but "
        "unconsciousness.",
        "where a cast may be made",
        "tarmar_engine/engine.py _begin_craft (craft_working), _cast_blocked "
        "(cast_spell, craft_working, _begin_craft, _settle_craft_choice); "
        "tarmar_engine/policy.py _cast_candidates (_score_options, "
        "_mastery_three_casts), _craft_candidates (_cast_candidates)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "working_aimed_by_its_last_craft_action",
        "The figure a working is aimed at is the one its latest craft action "
        "named: each craft action that is counted names the target anew, and "
        "may name another figure than the last did, or none.",
        "latest craft action",
        "tarmar_engine/engine.py craft_working, _complete_working "
        "(_complete_workings); tarmar_engine/state.py CraftState.target_id; "
        "tarmar_engine/policy.py _crafts_of (_craft_candidates, _score_options)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "craft_fixes_push_and_borrow_at_the_start",
        "The mana pushed into a working, and whether a share its caster's "
        "pool cannot pay may be borrowed, are chosen when the craft begins "
        "and change on no later turn. The continuation carries both as they "
        "began; a craft option that names another working, another push or "
        "another borrowing while a craft stands is a caller's error, refused "
        "where the choice is recorded.",
        "fixed when the craft begins",
        "tarmar_engine/engine.py _begin_craft, _settle_craft_choice; "
        "tarmar_engine/state.py CraftState; tarmar_engine/policy.py "
        "_continues_craft (_within_channel, _push_candidates, "
        "_borrow_candidates)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "craft_hit_is_damage_that_lands",
        "A hit on a crafting caster is any damage that takes at least a "
        "point from them after armour: a weapon's, a bare-handed blow's or a "
        "spell's. Each forces its own roll to keep the working, made once "
        "the damage is applied, by a caster it has left active. A blow the "
        "armour stops entirely forces none, and neither does a cost the "
        "caster pays from their own pool (a debt band's, a Runaway's feed, a "
        "drain), which is no damage. The alternative readings count a "
        "stopped blow, or a cost.",
        "damage past the armour",
        "tarmar_engine/engine.py apply_damage (resolve_attack, _resolve_cast), "
        "_interruption_roll (apply_damage)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "interruption_takes_the_injury_band",
        "The roll to keep a working takes its caster's injury band, by the "
        "one reading every roll a figure makes as its action takes it, and "
        "reads the band after the hit's damage is applied, so the blow that "
        "forces the roll can itself bring the band on. The working's own "
        "roll takes the band too, as it stands when the working goes off, "
        "and so does its side of a counter. An off-balance penalty reaches "
        "none of these rolls. A figure is put off-balance only by its own "
        "fumble, which a crafting caster makes none of, or by a grapple "
        "that takes hold on a natural 20, which ends the craft; and a "
        "penalty owed as a craft begins is spent by the action that begins "
        "it, which rolls nothing, before the working goes off.",
        "injury band, read after the hit",
        "tarmar_engine/engine.py _interruption_roll (apply_damage), "
        "_roll_and_resolve (cast_spell, _complete_working), _oppose_cast "
        "(_roll_and_resolve), _action_roll_penalty; tarmar_engine/policy.py "
        "_crafts_of (_craft_candidates, _score_options)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "working_runaway_costs_the_mana_gathered",
        "A working that runs away as a hit breaks its craft starts a Runaway "
        "whose original cost is the mana the craft had gathered by then, as "
        "a cast's Runaway feeds on what the cast took: not the working's "
        "whole mana, and not only the part of it borrowed. It feeds, is "
        "kept and is anchored as any Runaway is; anchored, it simply stops, "
        "a working being no continuing spell. A working whose craft has "
        "gathered nothing has nothing to run away with: it is lost and "
        "starts no Runaway, even on a band or a total that is one, and its "
        "event says it does not run away. With no Runaway rules injected a "
        "working that runs away is flagged and nothing starts.",
        "mana gathered",
        "tarmar_engine/engine.py _interruption_roll (apply_damage), "
        "_lose_working (_settle_craft_choice, craft_working, "
        "_interruption_roll, _fall_unconscious, _establish_grapple, "
        "_roll_and_resolve), "
        "_begin_runaway (_roll_and_resolve, _push_control_roll, _debt_roll, "
        "_lose_working, anchor_runaway)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "what_else_breaks_a_craft",
        "Three things besides a hit can reach a crafting caster. A grapple "
        "that takes hold ends the working with no roll, since a held figure "
        "casts only at a Spell Mastery a working has none of. An enemy "
        "entering hand-to-hand does not end it: a caster with a weapon in "
        "hand drops it, free, at its craft action and crafts on (Spencer's "
        "ruling of 2026-12-08 on tarmar-engine #116; the line's payload "
        "says dropped_to_craft), so the continuation stays on its menu and "
        "passing it over abandons the working; the blow that opened the "
        "hand-to-hand forces the usual roll if it lands. A fall does not end "
        "it: a prone caster is offered the continuation beside STAND UP, and "
        "its craft action goes on. Unconsciousness ends it, which is no "
        "choice. The alternative reading for the grapple is that it forces "
        "the roll a hit does.",
        {
            "grapple": "grappled",
            "hand-to-hand, weapon in hand": None,
            "fall": None,
            "unconsciousness": "unconscious",
        },
        "tarmar_engine/engine.py _establish_grapple (attempt_grapple), "
        "craft_working (_free_hands_to_cast, _drop_weapon_free), "
        "_settle_craft_choice (phase_initial_movement), "
        "_cast_blocked (cast_spell, craft_working, _begin_craft, "
        "_settle_craft_choice), _fall_unconscious (check_unconsciousness, "
        "_feed_runaway); tarmar_engine/policy.py _score_options "
        "(_menu, _borrow_candidates)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "working_goes_off_after_the_actions",
        "A working goes off at the end of the Actions phase of the turn its "
        "last craft action is taken, after every figure has acted and before "
        "the counters no spell met lapse. A working whose craft takes one "
        "turn, begun this turn, can therefore still be broken by a slower "
        "enemy's hit. Several workings go off in the phase's own order. The "
        "alternative reading has it go off in its caster's own action.",
        "end of the Actions phase",
        "tarmar_engine/engine.py phase_actions, _complete_workings "
        "(phase_actions), _complete_working (_complete_workings), "
        "_in_action_order (phase_actions, _complete_workings)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "failed_working_keeps_its_mana",
        "A working whose roll fails on a total that keeps the mana gets back "
        "every share its craft gathered: the pool what it paid, and the debt "
        "what the craft borrowed. It owes no drain and makes no debt roll, "
        "as a failed cast keeps its mana (mana_on_failure). A failing total "
        "that loses the mana keeps the shares spent, and the working is "
        "drained as one that failed. The alternative reading leaves the "
        "shares spent on any failure, since they had already left the pool.",
        "shares handed back",
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, "
        "_complete_working), _return_shares (_roll_and_resolve)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "drain_counts_the_whole_working",
        "A working's drain counts all its mana, the mana pushed into it and "
        "the mana its craft borrowed included, before any tier refund, as "
        "Channel counts a casting. It is taken last, after the debt roll, so "
        "a caster it fells has made that roll. A working that goes off and "
        "misses its aim, or lands on no one, still owes it. A True cast of a "
        "catalog spell is drained for its pushed mana alone.",
        {"working": "whole mana", "catalog spell": "pushed mana"},
        "tarmar_engine/engine.py _roll_and_resolve (cast_spell, "
        "_complete_working), _take_drain (_roll_and_resolve, _lose_working); "
        "tarmar_engine/magic.py TrueMagicRules.drained_mana (engine.py "
        "_roll_and_resolve, policy.py _drain_of); tarmar_engine/policy.py "
        "_drain_of (_crafts_of, _push_note)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "healing_working_names_its_figure",
        "A healing working heals the figure its craft named when that is the "
        "caster or one of the caster's living teammates, conscious or not, and "
        "the caster in every other case: an enemy named, a dead figure, or "
        "none. It wakes one who is down as Heal does "
        "(healing_wakes_when_nothing_else_keeps_it_down). It heals at any "
        "distance, as no rule says how near the figure must be, and restores "
        "no Body on a strong roll. Heal, the catalog's spell, has rules of its "
        "own (heal_on_a_friend).",
        "the caster or a living teammate",
        "tarmar_engine/engine.py _spell_recipient (_resolve_cast), _resolve_cast "
        "(_roll_and_resolve); tarmar_engine/state.py BattleState.teammates_of; "
        "tarmar_engine/policy.py _crafts_of (_craft_candidates, _score_options)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "narrated_working_rolls_its_tier",
        "A working whose effect the engine does not apply still takes its "
        "tier's turns, mana and drain and makes its roll. When it goes off "
        "the engine rolls the effect's dice at that tier, where it has any, "
        "and reports the total, with the figure the craft named passed "
        "through as given; the Game Master says what the total does. It "
        "makes no aim roll and applies nothing, takes no tier's or push's "
        "bonus, and cannot be pushed, there being no rolled effect for a "
        "bonus to add to. Its tier is a Game Master's to name: an effect "
        "that needs a grant is crafted only at the keys granted.",
        "the effect's dice at the tier, reported and not applied",
        "tarmar_engine/engine.py _narrated_effect (_resolve_cast), "
        "_narrate_working (_resolve_cast), _check_push (cast_spell, "
        "_begin_craft), _begin_craft (craft_working); tarmar_engine/magic.py "
        "WorkingEffect.dice_at",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "pushed_working_makes_one_control_roll",
        "A pushed working makes Push's Control Roll once, when it goes off, "
        "after its own roll succeeds, with Push's rules and bands as "
        "injected: no craft turn makes one. The roll to keep a working "
        "through a hit is a separate roll with its own bands, one for each "
        "hit, and its penalty already counts the pushed shares, which are "
        "part of the mana gathered.",
        "once, when the working goes off",
        "tarmar_engine/engine.py _resolve_cast (_roll_and_resolve), "
        "_push_control_roll (_resolve_cast), craft_working, _interruption_roll "
        "(apply_damage)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "craft_borrows_share_by_share",
        "A borrowing craft checks the debt cap against its whole projected "
        "shortfall when it begins, adds each share's shortfall to the debt "
        "as that share falls due, and makes one debt roll when the craft "
        "ends, whether its working goes off, is stopped, fails on a total "
        "that loses the mana or is lost. It makes none on a failure that "
        "keeps the mana, whose borrowed shares come off the debt again, nor "
        "for a caster no longer active when the craft is lost.",
        "one debt roll, when the craft ends",
        "tarmar_engine/engine.py _begin_craft (craft_working), craft_working, "
        "_lose_working (_settle_craft_choice, craft_working, "
        "_interruption_roll, _fall_unconscious, _establish_grapple, "
        "_roll_and_resolve), _roll_and_resolve (cast_spell, _complete_working), "
        "_debt_roll (_roll_and_resolve, _lose_working)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "true_cast_familiarity",
        "On a counter's opposed roll the caster adds the injected bonus for "
        "each level it holds in the exact spell it casts. Two castings have "
        "no such level: a working, and a True cast of a spell the caster "
        "holds no level in, as the same rung of an element it never studied "
        "is. For those two the caster adds its level in the True skill. A "
        "True cast of a spell the caster does hold a level in adds that "
        "level, whichever of the two is the higher, so a caster whose True "
        "level is above its level in a spell is harder to counter in an "
        "element it never studied than in its own. To hold a level is to "
        "have one above 0 recorded, a spell with none recorded reading at 0 "
        "(channel_unrecorded_level); a cast that is no True cast adds its "
        "recorded level, 0 included. The alternative reading, which removes "
        "the anomaly, has a True cast in an unstudied element add the "
        "caster's level in the same rung of an element it does know.",
        {
            "working": "true level",
            "true cast, no level in the spell": "true level",
            "true cast, a level in the spell": "spell level",
        },
        "tarmar_engine/magic.py CounterspellRules.caster_familiarity "
        "(engine.py _oppose_cast), spell_skill_level "
        "(ChannelDerivation.recorded_level, "
        "CounterspellRules.caster_familiarity, "
        "CounterspellRules.defender_familiarity); tarmar_engine/engine.py "
        "_oppose_cast (_roll_and_resolve)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "working_is_countered_when_it_goes_off",
        "A working takes several turns to craft, and a counter meets a cast. "
        "A defender counters a working only as it goes off, at the end of "
        "the Actions phase of its last craft turn and before its roll, and "
        "the caster's side of the opposed roll counts the working's whole "
        "mana, pushed mana included. A counter declared on an earlier craft "
        "turn meets no cast and lapses, its mana spent "
        "(committed_mana_is_spent). A countered working is lost and leaves "
        "no contest: it cannot be pressed again, and crafting it anew takes "
        "its turns.",
        "when it goes off",
        "tarmar_engine/engine.py _complete_working (_complete_workings), "
        "_roll_and_resolve (cast_spell, _complete_working), _oppose_cast "
        "(_roll_and_resolve), _lose_working (_settle_craft_choice, "
        "craft_working, _interruption_roll, _fall_unconscious, "
        "_establish_grapple, _roll_and_resolve), _lapse_counters "
        "(phase_actions)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "generic_counter_reads_a_workings_tier",
        "A generic counter helps its holder against a spell of its level or "
        "lower, and a working is a spell whose level is its tier "
        "(working_mana_is_its_tier). So the highest generic counter a "
        "defender knows counts toward its familiarity with a working of "
        "that tier or lower, whatever mana is pushed into it, as it counts "
        "against a catalog spell of that level. The alternative reading is "
        "that a generic counter knows nothing of a working."
        + _WHILE_COUNTERS_ARE_FIVE_SPELLS,
        "tier",
        "tarmar_engine/magic.py CounterspellRules.defender_familiarity "
        "(engine.py _oppose_cast, policy.py _familiarity_note), "
        "TrueMagicRules.working "
        "(TrueMagicRules.__post_init__, TrueMagicRules.working_from_key, "
        "policy.py _craft_tiers)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "ai_crafts_up_to_its_cap",
        "An AI caster with a level in the True skill may begin a craft of "
        "any working it is offered, at any tier from 1 to its tier cap that "
        "its mana covers: the cap is a ceiling, not the one tier it crafts "
        "at. It never pushes a working and never borrows for one: those "
        "variants are on the menu at a score of 0, for a player, as a cast's "
        "are. Nor does it True cast a spell, which is on the menu the same "
        "way. The alternative reading has it craft at its cap and no lower.",
        "any tier from 1 to its cap, never pushed, never borrowing",
        "tarmar_engine/policy.py _craft_tiers (_craft_keys), _craft_keys "
        "(_craft_candidates, _castings_open), _craft_candidates "
        "(_cast_candidates), _as_true_cast (_cast_candidates), "
        "_push_candidates (_menu), _borrow_candidates (_menu)",
        RULING,
        "#208 (tarmar-engine #77)",
    ),
    HouseRuling(
        "ai_crafts_what_it_can_survive",
        "The AI weighs a craft action turn for turn against its other "
        "options. A damaging working scores its forecast (the chance of its "
        "roll, times the chance of its aim, times the expected damage after "
        "armour) divided by the craft turns left, this one included, so the "
        "score of a craft that stands rises as it nears its end. A working "
        "whose drain, when it goes off, would take the pool it is drained "
        "from to 0 or below scores 0: the AI crafts nothing that would fell "
        "it. A healing working and a narrated one score 0, as does a "
        "damaging one with no enemy left to aim at, and as every pushed and "
        "every borrowing variant does. The continuation of a craft that was "
        "begun pushed or borrowing scores 0 too and carries no forecast, as "
        "a pushed cast carries none: the AI begins no such craft "
        "(ai_crafts_up_to_its_cap), so only a player's is ever carried on, "
        "and the AI weighs none.",
        {
            "damaging": "forecast / craft turns left",
            "drain to 0 or below": 0.0,
            "healing": 0.0,
            "narrated": 0.0,
            "pushed or borrowing": 0.0,
        },
        "tarmar_engine/policy.py _crafts_of (_craft_candidates, "
        "_score_options), _drain_of (_crafts_of, _push_note), "
        "_left_to_a_player (_crafts_of, _push_candidates, _borrow_candidates), "
        "_push_candidates (_menu), _borrow_candidates (_menu)",
        TACTIC,
        "#208 (tarmar-engine #77)",
    ),
)


def ruling(key: str) -> HouseRuling:
    """Look one entry up by key.

    Raises:
        KeyError: for a key no entry carries.
    """
    for entry in HOUSE_RULINGS:
        if entry.key == key:
            return entry
    raise KeyError(key)
