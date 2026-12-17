"""Pins every entry of ``tarmar_engine.house_rulings`` to the code using it.

tarmar-studio #826: each number the engine uses with no page behind it gets
a ruling (marked for Spencer) or a page, "and then a drift test". A change
to the record or to the code without the other fails here.
"""

import ast
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

import tarmar_rules

from tarmar_engine import (
    actions,
    burst,
    combat_math,
    engine,
    hexes,
    movement,
    policy,
    spells,
    step_back,
)
from tarmar_engine.house_rulings import (
    HOUSE_RULINGS,
    PAGE,
    RULING,
    SPENCER,
    TACTIC,
    ruling,
)
from tarmar_engine.magic import WORKING_KEY_PREFIX, WORKING_KEY_SEPARATOR
from tarmar_engine.state import BattleState, RunawayState, WeaponState

from .test_engine import ScriptedRoller, events_of_type
from .test_state import make_combatant
from .test_true_magic import example_true_magic_rules


class HouseRulingsRecordTest(TestCase):
    def test_every_entry_names_its_authority_and_issue(self):
        keys = [entry.key for entry in HOUSE_RULINGS]
        self.assertEqual(len(keys), len(set(keys)))
        for entry in HOUSE_RULINGS:
            with self.subTest(key=entry.key):
                self.assertTrue(
                    any(
                        mark in entry.authority
                        for mark in (PAGE, RULING, TACTIC, SPENCER)
                    )
                )
                self.assertTrue(entry.issue.startswith("#"))

    def test_spell_magnitudes(self):
        value = ruling("spell_magnitudes").value
        # One magnitude per Elemental tier, held by that tier's spell in
        # every element (#75).
        for tier in spells._ELEMENTAL_TIERS:
            tier_key = tier.name_suffix.lower()
            for element in spells.ELEMENTS:
                spell_key = f"{element}_{tier_key}"
                self.assertEqual(
                    spells.SPELLS[spell_key].damage, value[tier_key], spell_key
                )
        for key in ("heal", "fatigue", "wound"):
            self.assertEqual(spells.SPELLS[key].damage, value[key], key)
        self.assertEqual(spells.SPELLS["shield"].tn_bonus, value["shield_tn_bonus"])
        self.assertEqual(
            spells.SPELLS["shield"].aim_penalty, value["shield_aim_penalty"]
        )
        self.assertEqual(
            spells.SPELLS["blur"].attacker_penalty, value["blur_attacker_penalty"]
        )

    def test_spells_aimed_at_a_hex(self):
        # tarmar-studio #365: which hexes, what the aim allows for and whom
        # it strikes. test_aimed_spells plays each out.
        state = BattleState(
            arena_radius=3,
            combatants=[
                make_combatant(1, q=-2, r=0),
                make_combatant(2, q=1, r=0, dodging=True),
            ],
        )
        caster = state.by_id(1)
        self.assertEqual(ruling("spell_aimed_at_any_hex").value, "any hex on the board")
        self.assertEqual(
            set(policy.legal_aim_hexes(state, caster, "fire_bolt")),
            set(hexes.arena_hexes(state.arena_radius)),
        )
        value = ruling("spell_aimed_at_a_hex").value
        events: list[dict] = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner._aim_misses_by(caster, state.by_id(2), (1, 0))
        self.assertEqual(
            events[0]["payload"]["target_number"],
            caster.dexterity - value["dodge_penalty"],
        )
        self.assertEqual(value["strikes"], "the living figure in the hex")
        state.by_id(2).conscious = False
        self.assertEqual(state.figures_in([(1, 0)]), [state.by_id(2)])
        state.by_id(2).alive = False
        self.assertEqual(state.figures_in([(1, 0)]), [])
        self.assertEqual(ruling("workings_are_aimed_at_figures").value, "figures only")
        working = WORKING_KEY_SEPARATOR.join((WORKING_KEY_PREFIX, "any", "1"))
        self.assertIsNotNone(policy.aim_refusal(state, caster, working, (1, 0)))
        # The step back and the debt roll after a self-inflicted knockout.
        self.assertEqual(
            ruling("step_back_shuns_the_aim").value, "steps elsewhere or stands"
        )
        caster.chosen_letter = "h"
        caster.chosen_target_hex = (-3, 0)
        self.assertIn((-3, 0), step_back.hexes_aimed_at(runner.state, caster))
        self.assertEqual(
            ruling("felled_by_their_own_spell").value,
            {"debt_roll": False, "drain": True},
        )

    def test_shield_on_a_friend(self):
        # tarmar-studio #372. test_friend_spells plays each out.
        shield = spells.SPELLS["shield"]
        self.assertEqual(
            ruling("shield_on_a_friend").value,
            {"tn_bonus": shield.tn_bonus, "aim_penalty": shield.aim_penalty},
        )
        state = BattleState(
            combatants=[
                make_combatant(1, q=0, r=0, team="red", mana=5, conscious=False),
                make_combatant(2, q=1, r=0, team="red", active_spells=["shield"]),
            ]
        )
        caster, friend = state.combatants
        events: list[dict] = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        self.assertEqual(ruling("two_shields_count_once").value, "once")
        for _cast in range(2):
            runner._put_spell(caster, "shield", friend)
        self.assertEqual(len(state.spells_kept_by(caster)), 1)
        self.assertEqual(combat_math.spell_tn_bonus(friend), shield.tn_bonus)
        self.assertEqual(
            ruling("shield_against_spells").value, "off the aim roll alone"
        )
        self.assertEqual(combat_math.spell_aim_penalty(friend), shield.aim_penalty)
        self.assertEqual(ruling("friend_spell_ends_with_either").value, "at once")
        runner._end_cut_off_spells()
        self.assertEqual(state.spells_kept_by(caster), [])
        holder, field_name = ruling("anchored_spell_stays_on_the_friend").value.split(
            "."
        )
        self.assertEqual(holder, RunawayState.__name__)
        self.assertTrue(hasattr(RunawayState("shield", 1), field_name))

    def test_heal_on_a_friend(self):
        # tarmar-studio #372. test_friend_spells plays each out.
        heal = spells.SPELLS["heal"]
        self.assertEqual(
            ruling("heal_on_a_friend").value,
            {"body_when_strong": heal.body_when_strong},
        )
        state = BattleState(
            arena_radius=3,
            combatants=[
                make_combatant(1, q=0, r=0, team="red", fatigue=30),
                make_combatant(2, q=1, r=0, team="red", fatigue=30),
                make_combatant(3, q=-2, r=0, team="red"),
                make_combatant(4, q=0, r=1, team="blue"),
            ],
        )
        caster, friend = state.combatants[:2]
        self.assertEqual(
            ruling("spell_on_a_friend_beside").value,
            "a living teammate in the next hex",
        )
        self.assertEqual(policy.spell_recipients(state, caster, heal), [caster, friend])
        self.assertEqual(ruling("ai_weighs_a_friend_as_itself").value, "as on itself")
        roll = policy._CastingRoll(0.5, "P(cast) 0.500")
        for priced, spell in (
            (policy._healing_cast, heal),
            (policy._buff_cast, spells.SPELLS["shield"]),
        ):
            mine, theirs = (
                priced(caster, figure, "h", spell, roll).score
                for figure in (caster, friend)
            )
            self.assertEqual(mine, theirs)
        # test_friend_spells.HealBodyTest and HealAndTheTurnTest pin these.
        self.assertEqual(
            ruling("heal_strong_roll").value, "a tier with an effect bonus"
        )
        self.assertEqual(
            ruling("step_back_stays_by_the_friend").value, "steps elsewhere or stands"
        )

    def test_the_balls_burst(self):
        # tarmar-studio #368: the area, held by every element's Ball and by
        # nothing else, and each reading of it. test_ball_burst plays it out.
        value = ruling("ball_burst").value
        self.assertEqual(ruling("ball_burst").authority, SPENCER)
        rules = spells.SPELLS["fire_ball"].burst
        assert rules is not None
        self.assertEqual(
            value,
            {
                "edge_divisor": rules.edge_divisor,
                "edge_radius": rules.edge_radius,
                "scatter_dice": rules.scatter_dice,
                "miss_bands": {band.missed_by: band.hexes for band in rules.miss_bands},
            },
        )
        self.assertEqual(
            {key for key, spell in spells.SPELLS.items() if spell.burst == rules},
            {f"{element}_ball" for element in spells.ELEMENTS},
        )
        self.assertEqual(
            {key for key, spell in spells.SPELLS.items() if spell.burst is not None},
            {f"{element}_ball" for element in spells.ELEMENTS},
        )
        self.assertEqual(ruling("ball_scatter_directions").value, hexes.DIRECTION_NAMES)

        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=-4, r=0, dodging=False),
                make_combatant(2, q=0, r=0, size_hexes=7, dodging=True),
                make_combatant(3, q=2, r=0, stops=2),
            ],
        )
        caster, beast, edge = state.combatants
        self.assertEqual(
            ruling("ball_centered_on_a_figure").value,
            "the figure's hex nearest the caster",
        )
        self.assertEqual(burst.center_on(caster, beast), (-1, 0))
        self.assertEqual(
            ruling("ball_strikes_at_once").value,
            {"order": "center, then around it", "strikes_per_figure": 1},
        )
        struck = burst.burst_at(state, rules, (1, 0)).struck
        self.assertEqual(
            [(strike.figure.combatant_id, strike.divisor) for strike in struck],
            [(2, 1), (3, 2)],
        )
        # DEX 12 less the dodge's 4: a 13 misses the beast by 5.
        self.assertEqual(ruling("ball_missed_by").value, "total - effective DEX")
        events: list[dict] = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[5, 4, 4], [1], [5, 4]]), events.append
        )
        runner._land_spell(
            caster, spells.SPELLS["fire_ball"], 0, 1, target_id=2, target_hex=None
        )
        # Two wide to the east of (-1, 0): the beast whole, the other half.
        shares = ruling("ball_damage_shares").value
        self.assertEqual(
            [
                event["payload"]["purpose"]
                for event in events_of_type(events, "roll")
                if event["payload"]["purpose"] == "spell damage"
            ],
            ["spell damage"] * shares["rolls"],
        )
        taken = {
            event["payload"]["target"]: event["payload"]
            for event in events_of_type(events, "damage")
        }
        self.assertEqual(taken[2]["net"], 9)
        self.assertEqual(taken[edge.combatant_id]["raw"], shares["half_of_9"])
        # Its 2 stops take nothing off (``spell_damage_armour``).
        self.assertEqual(edge.stops, 2)
        self.assertEqual(taken[edge.combatant_id]["net"], shares["half_of_9"])
        weights = ruling("ball_priced_by_everyone_struck").value
        fallen = make_combatant(4, q=0, r=-2, conscious=False)
        friend = make_combatant(5, q=2, r=-2, team="red", conscious=False)
        caster.team, beast.team, edge.team = "red", "blue", "blue"
        state.combatants.extend([fallen, friend])
        for figure, weight in (
            (edge, weights["enemies"]),
            (friend, weights["own_side"]),
            (fallen, weights["enemies_already_down"]),
        ):
            around = figure.position
            state.combatants = [caster, figure]
            worth, _counted = policy._BurstWorths(state, caster).of(
                spells.SPELLS["fire_ball"], rules, around
            )
            # 2d6 averages 7, whatever armour a figure wears.
            self.assertEqual(worth, weight * 7)
        self.assertIs(ruling("workings_do_not_burst").value, False)
        working = example_true_magic_rules().working("scorch", 2)
        self.assertIsNotNone(working.damage)
        self.assertIsNone(working.burst)

    def test_geometry_and_tactics(self):
        self.assertEqual(hexes.HEXES_PER_MEGAHEX_STEP, ruling("megahex_step").value)
        self.assertEqual(step_back.WALK_SLOW_MAX, ruling("walk_slow_step").value)
        self.assertEqual(
            step_back.PREFERRED_STANDOFF, ruling("preferred_standoff").value
        )

    def test_armour_goes_by_how_a_spell_reaches_a_figure(self):
        from tarmar_engine import combat_math

        from .test_state import make_combatant

        reading = ruling("spell_damage_armour").value
        figure = make_combatant(2, q=0, r=0, stops=5, shield_stops=1)
        stops_by_kind: dict[str, set[int]] = {}
        for spell in spells.SPELLS.values():
            if spell.damage is not None and not spell.heals:
                kind = spell.key.rpartition("_")[2]
                stops_by_kind.setdefault(kind, set()).add(
                    combat_math.stops_against_spell(spell, figure)
                )
        self.assertEqual(
            stops_by_kind,
            {kind: {5} for kind in reading["armour_stops"]}
            | {kind: {0} for kind in reading["ignores"]},
        )

    def test_plate_cracking_rounds_down(self):
        # 5 stops halved: 2 still apply, so a 7 gets 5 through.
        self.assertEqual(
            tarmar_rules.damage_after_armour(7, 5, "Heavy Striking", "Heavy"), 5
        )
        self.assertEqual(ruling("plate_cracking_rounding").value, "stops // 2")

    def test_the_review_rulings(self):
        from tarmar_engine import combat_math
        from tarmar_engine.state import BattleState, WeaponState

        from .test_state import make_combatant

        bare = WeaponState(damage="1d6-2")
        first = make_combatant(1, q=0, r=0, facing=0, weapon=bare)
        second = make_combatant(2, q=1, r=0, facing=3, weapon=bare)
        state = BattleState(arena_radius=6, combatants=[first, second])
        self.assertIn(
            combat_math.hth_entry_reason(state, first, second),
            ruling("hth_by_agreement").value,
        )
        # The arena edge: a target at the rim facing inward.
        edge = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=5, r=0, facing=0),
                make_combatant(2, q=6, r=0, facing=3),
            ],
        )
        self.assertEqual(
            combat_math.hth_entry_reason(edge, edge.by_id(1), edge.by_id(2)),
            "their back is to the wall",
        )
        self.assertEqual(ruling("unconscious_caster_spells_end").authority, RULING)
        self.assertEqual(ruling("dodge_closes_on_missile_threat").authority, TACTIC)

    def test_squeeze_ignores_every_defence(self):
        from .test_engine import ScriptedRoller, duel_state, rolls_of

        entry = ruling("squeeze_defences")
        self.assertIn(SPENCER, entry.authority)
        defences = {
            "shield": {"shield_bonus": 2},
            "defend stance": {"defending": True},
            "dex dodge": {"dexterity": 18},
            "shield spell": {"active_spells": ["shield"]},
            "blur": {"active_spells": ["blur"]},
        }
        self.assertEqual(set(entry.value), set(defences))

        def struck(by_another: bool = False, **defence) -> tuple[int, int]:
            state = duel_state()
            holder, held = state.combatants
            holder.grappling, held.grappled_by = 2, 1
            for name, value in {"dexterity": 10, **defence}.items():
                setattr(held, name, value)
            events: list[dict] = []
            runner = engine.TurnRunner(state, ScriptedRoller([[2]]), events.append)
            if by_another:
                holder.grappling, held.grappled_by = None, 3
                runner.resolve_attack(holder, held, ranged=False)
            else:
                runner.grapple_squeeze(holder)
            (attack,) = rolls_of(events, "attack")
            payload = attack["payload"]
            return payload["target_number"], payload["total"]

        plain, another = struck(), struck(by_another=True)
        for name, defence in defences.items():
            with self.subTest(defence=name):
                self.assertEqual(struck(**defence), plain)
                # Somebody else's blow still meets what being held leaves it.
                self.assertEqual(
                    struck(by_another=True, **defence) != another,
                    name in {"dex dodge", "shield spell", "blur"},
                )

    def test_a_held_figures_dodge_is_worth_nothing_to_a_spell(self):
        from .test_engine import rolls_of
        from .test_magic import cast, wizard_state

        entry = ruling("held_figure_dodge_and_spells")
        self.assertIn(SPENCER, entry.authority)
        state = wizard_state()
        held = state.by_id(2)
        held.dodging, held.grappled_by = True, 99
        aim = rolls_of(cast(state, [[1, 1, 1], [6, 6, 6]]), "spell aim")[0]
        taken_off = state.by_id(1).dexterity - aim["payload"]["target_number"]
        self.assertEqual(taken_off, entry.value)

    def test_a_held_figures_shield_stops_nothing(self):
        from tarmar_engine import combat_math

        from .test_state import make_combatant

        entry = ruling("held_figure_shield_stops")
        self.assertIn(SPENCER, entry.authority)
        held = make_combatant(stops=5, shield_stops=2, grappled_by=99)
        self.assertEqual(entry.value, "stops - shield_stops")
        self.assertEqual(combat_math.stops_counted(held), 5 - 2)

    def test_a_shield_beside_a_two_handed_weapon(self):
        from tarmar_engine.state import WeaponState

        entry = ruling("shield_beside_a_two_handed_weapon")
        self.assertIn(SPENCER, entry.authority)
        self.assertEqual(entry.value, "not weapon.two_handed")
        for two_handed in (False, True):
            weapon = WeaponState(two_handed=two_handed)
            self.assertIs(make_combatant(weapon=weapon).shield_counts, not two_handed)
        self.assertEqual(ruling("shield_back_in_use_is_free").authority, RULING)
        priced = ruling("ai_counts_the_shield_a_weapon_costs")
        self.assertEqual(priced.authority, TACTIC)
        self.assertEqual(priced.value, policy.REARM_LEAST_SCORE)

    def test_no_retreat_is_forced_in_the_turn_a_hold_ends(self):
        from tarmar_engine.retreat import TarmarForcedRetreat

        from .test_state import make_combatant

        entry = ruling("forced_retreat_after_a_hold")
        self.assertIn(SPENCER, entry.authority)
        pusher, victim = make_combatant(1), make_combatant(2)
        rules = TarmarForcedRetreat()
        self.assertEqual(rules.fresh_from_a_hold(pusher, victim), [])
        setattr(victim, entry.value, True)
        self.assertEqual(rules.fresh_from_a_hold(pusher, victim), [victim])
        victim.reset_for_turn()
        self.assertEqual(rules.fresh_from_a_hold(pusher, victim), [])

    def test_weapon_parry(self):
        from tarmar_engine import combat_math

        entry = ruling("weapon_parry")
        self.assertIn(SPENCER, entry.authority)
        self.assertEqual(
            entry.value,
            {
                "per level": combat_math.WEAPON_PARRY_TN_PER_LEVEL,
                "most": combat_math.WEAPON_PARRY_TN_MOST,
            },
        )
        self.assertEqual(ruling("weapon_parry_reach").authority, RULING)
        self.assertEqual(ruling("weapon_parry_leaves_defend_score").authority, TACTIC)

    def test_mana_on_failure(self):
        from .test_magic import CASTING_FAILURE_PROFILE, cast, wizard_state

        self.assertIs(ruling("mana_on_failure").value, True)
        # INT 10 and the invented casting failure rules (mana lost on 12 and
        # 14): both totals fail, and only the named one spends the mana.
        pays = wizard_state(intelligence=10)
        cast(pays, [[4, 4, 4]], profile=CASTING_FAILURE_PROFILE)  # 12: named
        self.assertEqual(pays.by_id(1).mana, 9)
        keeps = wizard_state(intelligence=10)
        cast(keeps, [[5, 4, 4]], profile=CASTING_FAILURE_PROFILE)  # 13: not named
        self.assertEqual(keeps.by_id(1).mana, 10)

    def test_the_pass_rulings(self):
        self.assertEqual(
            tarmar_rules.CRIT_DAMAGE_ROLLS,
            ruling("critical_modifier_once").value["critical_dice_rolls"],
        )
        self.assertEqual(
            tarmar_rules.SEVERE_CRIT_DAMAGE_ROLLS,
            ruling("critical_modifier_once").value["severe_dice_rolls"],
        )
        self.assert_critical_adds_the_modifier_once()
        self.assertEqual(ruling("forced_retreat_choice").value, "policy.choose_retreat")
        self.assertTrue(callable(policy.choose_retreat))
        self.assertIn(
            "q",
            actions.legal_actions(
                engaged=False,
                prone=False,
                has_missile=False,
                has_spells=False,
                has_melee_target=False,
                can_pick_up=True,
            ),
        )

    def assert_critical_adds_the_modifier_once(self) -> None:
        """A severe critical by a STR 18 wielder of a +2 weapon: the +2 and
        the STR +4 ride the first damage roll alone (tarmar-rules#4)."""
        from .test_battle_rules_pass import runner_for
        from .test_engine import duel_state, rolls_of
        from .test_state import make_combatant

        value = ruling("critical_modifier_once").value
        state = duel_state()
        attacker = state.by_id(1)
        attacker.strength = 18
        attacker.weapon = replace(make_combatant().weapon, damage="2d6+2")
        events: list[dict] = []
        runner_for(state, [[20], [19]], events).resolve_attack(
            attacker, state.by_id(2), ranged=False
        )
        modifiers = [roll["payload"]["modifier"] for roll in rolls_of(events, "damage")]
        self.assertEqual(len(modifiers), value["severe_dice_rolls"])
        carrying = [modifier for modifier in modifiers if modifier]
        self.assertEqual(len(carrying), value["modifier_counts"])
        self.assertEqual(len(carrying), value["strength_bonus_counts"])
        self.assertEqual(carrying, [2 + tarmar_rules.attribute_bonus(18)])


class MagicRulingsTest(TestCase):
    """The magic readings, pinned by probe (tarmar-engine #26/#27)."""

    def test_success_tier_needs_a_success(self):
        from .test_magic import cast, status_payloads, wizard_state

        self.assertEqual(ruling("success_tier_needs_a_success").value, "success first")
        events = cast(wizard_state(intelligence=5), [[2, 2, 2]])
        self.assertEqual(status_payloads(events, "success_tier"), [])

    def test_magic_bonus_on_rolled_effect(self):
        from tarmar_engine.magic import SpellEffectKind

        from .test_magic import cast, wizard_state

        self.assertEqual(
            ruling("magic_bonus_on_rolled_effect").value,
            tuple(kind.value for kind in SpellEffectKind),
        )
        state = wizard_state()
        state.by_id(2).stops = 3
        cast(state, [[2, 2, 2], [2, 2, 2], [5]])
        # 5 rolled + 5 radiant = 10, less 3 stopped.
        self.assertEqual(state.by_id(2).fatigue, state.by_id(2).max_fatigue - 7)
        with self.assertRaises(ValueError):
            cast(wizard_state(), [[3, 3, 3]], spell="shield", push=1)

    def test_push_control_after_casting(self):
        from .test_engine import roll_purposes
        from .test_magic import cast, wizard_state

        events = cast(wizard_state(), [[3, 3, 3], [3, 3], [2, 2, 2], [5]], push=1)
        self.assertEqual(
            tuple(roll_purposes(events)[:3]),
            ruling("push_control_after_casting").value,
        )
        injured = wizard_state(fatigue=1)
        events = cast(injured, [[3, 3, 3], [3, 3], [2, 2, 2], [5]], push=1)
        casting, control = [
            event["payload"]["target_number"]
            for event in events
            if event["event_type"] == "roll"
        ][:2]
        self.assertLess(casting, 14)  # the injury band reached the cast...
        self.assertEqual(control, 12 - 2 - (14 - casting))  # ...and the control

    def test_pushed_mana_paid_with_cost(self):
        from .test_magic import CASTING_FAILURE_PROFILE, cast, wizard_state

        self.assertEqual(ruling("pushed_mana_paid_with_cost").value, "with the cost")
        state = wizard_state(intelligence=18)
        # 12: the invented floor, a failure that loses its mana.
        cast(state, [[4, 4, 4]], profile=CASTING_FAILURE_PROFILE, push=2)
        self.assertEqual(state.by_id(1).mana, 10 - 1 - 2)

    def test_tier_refund_before_control(self):
        from .test_magic import (
            cast,
            control_payload,
            events_of_type,
            status_payloads,
            wizard_state,
        )

        self.assertEqual(
            ruling("tier_refund_before_control").value, "before the Control Roll"
        )
        state = wizard_state()
        # Keen (natural 7, 1 back), then an automatic Runaway on the control.
        events = cast(state, [[2, 2, 3], [1, 1]], push=2)
        refund = next(
            event
            for event in events_of_type(events, "status")
            if event["payload"].get("success_tier")
        )
        control_roll = events_of_type(events, "roll")[1]
        self.assertLess(refund["sequence"], control_roll["sequence"])
        self.assertTrue(control_payload(events)["runaway"])
        self.assertEqual(status_payloads(events, "mana_refund")[0]["mana_refund"], 1)
        self.assertEqual(state.by_id(1).mana, 10 - 1 - 2 + 1)

    def test_tier_refund_cap_includes_push(self):
        from tarmar_engine.profile import TarmarProfile

        from .test_magic import cast, example_magic_rules, wizard_state

        self.assertEqual(
            ruling("tier_refund_cap_includes_push").value, "spell cost + pushed mana"
        )
        rules = example_magic_rules()
        keen = replace(rules.casting_success_tiers[1], mana_refund=99)
        lavish = replace(
            rules,
            casting_success_tiers=(rules.casting_success_tiers[0], keen),
        )
        state = wizard_state()
        # Level 1 + 2 pushed = 3 paid; the refund of 99 is capped at 3.
        cast(
            state,
            [[2, 2, 3], [3, 3], [2, 2, 2], [5]],
            push=2,
            profile=TarmarProfile(magic=lavish),
        )
        self.assertEqual(state.by_id(1).mana, 10)


class ChannelRulingsTest(TestCase):
    """The Channel readings, pinned by probe (tarmar-engine #29)."""

    def test_channel_bounds_whole_casting(self):
        from .test_channel import CHANNEL_PROFILE, channel_caster
        from .test_magic import cast

        self.assertEqual(
            ruling("channel_bounds_whole_casting").value, "spell cost + pushed mana"
        )
        # Channel 3: cost 1 + 2 pushed fits, cost 1 + 3 pushed does not.
        cast(
            channel_caster({"fire_missile": 2}, wisdom=30),
            [[3, 3, 3], [3, 3], [2, 2, 2], [5]],
            profile=CHANNEL_PROFILE,
            push=2,
        )
        with self.assertRaises(ValueError):
            cast(
                channel_caster({"fire_missile": 2}),
                [[3, 3, 3]],
                profile=CHANNEL_PROFILE,
                push=3,
            )
        # Lightning Bolt's own cost of 3 past a Channel of 1.
        with self.assertRaises(ValueError):
            cast(
                channel_caster({"lightning_bolt": 1}, spells=["lightning_bolt"]),
                [[3, 3, 3]],
                profile=CHANNEL_PROFILE,
                spell="lightning_bolt",
            )

    def test_channel_unrecorded_level(self):
        from tarmar_engine.magic import UNRECORDED_SKILL_LEVEL, ChannelDerivation
        from tarmar_engine.spells import get_spell

        from .test_channel import channel_caster
        from .test_counterspell import FAMILIARITY_RULES

        self.assertEqual(ruling("channel_unrecorded_level").value, 0)
        self.assertEqual(UNRECORDED_SKILL_LEVEL, 0)
        caster = channel_caster({}, skill_levels={}).by_id(1)
        per_spell = ChannelDerivation(source_skill=None, multiplier=5, offset=0)
        general = ChannelDerivation(source_skill="tapestry", multiplier=5, offset=0)
        spell = get_spell("fire_missile")
        self.assertEqual(per_spell.recorded_level(caster, spell), 0)
        self.assertEqual(general.recorded_level(caster, spell), 0)
        # A counter's familiarity reads a spell's level the same way, for
        # either side.
        self.assertEqual(
            FAMILIARITY_RULES.caster_familiarity(caster, spell, 0, true_cast=False), 0
        )
        self.assertEqual(
            FAMILIARITY_RULES.defender_familiarity(caster, spell, 0), (0, None)
        )

    def test_channel_kind_belongs_to_the_spell(self):
        from tarmar_engine.spells import get_spell

        from .test_channel import channel_caster, example_channel_rules
        from .test_true_magic import KNOT_KIND, KNOT_SKILL, true_magic_rules

        self.assertEqual(
            ruling("channel_kind_belongs_to_the_spell").value,
            "per spell, unless the cast names a kind",
        )
        rules = example_channel_rules()
        first = channel_caster({}, skill_levels={"tapestry": 4}).by_id(1)
        second = channel_caster({}, skill_levels={"tapestry": 1}).by_id(1)
        heal = get_spell("heal")
        self.assertEqual(rules.kind_for(heal), "weft")
        self.assertEqual(rules.channel_for(first, heal), 4 + 2)
        self.assertEqual(rules.channel_for(second, heal), 1 + 2)
        # A kind the cast names stands in for the spell's own, and a True
        # cast names the True kind: "knot", 3 x the "knotwork" level + 1.
        self.assertEqual(rules.kind_for(heal, "loom"), "loom")
        magic = true_magic_rules()
        knotter = channel_caster({}, skill_levels={"tapestry": 4, KNOT_SKILL: 2}).by_id(
            1
        )
        self.assertIsNone(magic.cast_kind(heal))
        named = magic.cast_kind(heal, true_cast=True)
        self.assertEqual(named, KNOT_KIND)
        self.assertEqual(magic.channel_for(knotter, heal), 4 + 2)
        self.assertEqual(magic.channel_for(knotter, heal, named), 3 * 2 + 1)

    def test_channel_not_on_renewal(self):
        from tarmar_engine import engine

        from .test_channel import CHANNEL_PROFILE, channel_caster
        from .test_engine import ScriptedRoller

        self.assertEqual(ruling("channel_not_on_renewal").value, "casting only")
        # Shield is up with no recorded level: Channel 0, yet it renews.
        state = channel_caster({}, active_spells=["shield"])
        events: list[dict] = []
        runner = engine.TurnRunner(
            state, ScriptedRoller(), events.append, profile=CHANNEL_PROFILE
        )
        runner.phase_renew_spells()
        self.assertEqual(state.by_id(1).active_spells, ["shield"])
        self.assertEqual(state.by_id(1).mana, 10 - 1)


class BorrowingRulingsTest(TestCase):
    """The Borrowing readings, pinned by probe (tarmar-engine #28)."""

    def test_debt_roll_after_effect(self):
        from .test_borrowing import (
            BOLT_FACES,
            KEEN_BOLT_FACES,
            borrow_cast,
            borrower,
            debt_payload,
            whole_debt_refund_profile,
        )
        from .test_engine import events_of_type, roll_purposes
        from .test_magic import control_payload

        events = borrow_cast(borrower(), [*BOLT_FACES, [1, 1]])
        self.assertEqual(
            tuple(roll_purposes(events)), ruling("debt_roll_after_effect").value
        )
        # An aim that misses still owes, and still rolls.
        missed = borrow_cast(borrower(), [[3, 3, 3], [6, 6, 6], [1, 1]])
        self.assertEqual(roll_purposes(missed), ["casting", "spell aim", "debt"])
        # A Control Roll that stops the spell still owes, and still rolls:
        # 11 against WIS 12 less 2 x 2 pushed lands in a non-Runaway band
        # that stops the spell.
        stopped_state = borrower(mana=2)
        stopped = borrow_cast(
            stopped_state,
            [[3, 3, 3], [6, 5], [1, 1]],
            spell="fire_missile",
            push=2,
        )
        self.assertFalse(control_payload(stopped)["takes_effect"])
        self.assertFalse(control_payload(stopped)["runaway"])
        self.assertEqual(roll_purposes(stopped), ["casting", "control", "debt"])
        self.assertEqual(stopped_state.by_id(1).debt, 1)
        # The casting roll's injury band comes off the debt roll's target too.
        injured = borrow_cast(borrower(fatigue=1), [*BOLT_FACES, [1, 1]])
        casting_target = events_of_type(injured, "roll")[0]["payload"]["target_number"]
        self.assertLess(casting_target, 14)
        self.assertEqual(debt_payload(injured)["target"], 10 - (14 - casting_target))
        # A refund that pays the whole debt back leaves the roll to be made.
        cleared_state = borrower(mana=0)
        cleared = borrow_cast(
            cleared_state, KEEN_BOLT_FACES, profile=whole_debt_refund_profile()
        )
        self.assertEqual(cleared_state.by_id(1).debt, 0)
        self.assertEqual(debt_payload(cleared)["debt"], 0)

    def test_borrowed_when_the_cast_pays(self):
        from .test_borrowing import FAILING_BORROWING_PROFILE, borrow_cast, borrower

        self.assertEqual(
            ruling("borrowed_when_the_cast_pays").value, "when the cast pays"
        )
        # The invented casting failure rules: 13 fails and keeps its mana,
        # 12 fails and loses it.
        keeps = borrower(mana=0, intelligence=18)
        borrow_cast(keeps, [[5, 4, 4]], profile=FAILING_BORROWING_PROFILE)
        self.assertEqual(keeps.by_id(1).debt, 0)
        loses = borrower(mana=0, intelligence=18)
        borrow_cast(loses, [[4, 4, 4], [1, 1]], profile=FAILING_BORROWING_PROFILE)
        self.assertEqual(loses.by_id(1).debt, 3)

    def test_borrowing_counts_toward_channel(self):
        from tarmar_engine.magic import MagicRules
        from tarmar_engine.profile import TarmarProfile

        from .test_borrowing import (
            BOLT_FACES,
            borrow_cast,
            channel_borrowing_rules,
            example_borrowing_rules,
        )
        from .test_channel import channel_caster

        self.assertEqual(
            ruling("borrowing_counts_toward_channel").value,
            "spell cost + pushed mana, borrowed or not",
        )
        with self.assertRaisesRegex(ValueError, "Channel"):
            borrow_cast(
                channel_caster({"lightning_bolt": 1}, mana=0),
                BOLT_FACES,
                profile=TarmarProfile(magic=channel_borrowing_rules()),
            )
        with self.assertRaisesRegex(ValueError, "Channel"):
            MagicRules(borrowing=example_borrowing_rules(max_debt=None))

    def test_ai_never_borrows(self):
        from .test_borrowing import borrower, borrowing_magic_rules

        self.assertEqual(ruling("ai_never_borrows").value, "player only")
        state = borrower(mana=0)
        decision = policy.choose_option(
            state, state.by_id(1), magic=borrowing_magic_rules()
        )
        self.assertFalse(decision.chosen.borrow)
        borrowed = [candidate for candidate in decision.candidates if candidate.borrow]
        self.assertTrue(borrowed)
        for candidate in borrowed:
            self.assertEqual(candidate.score, policy.PLAYER_ONLY_SCORE)

    def test_debt_persists_on_the_combatant(self):
        from .test_borrowing import borrower

        self.assertEqual(
            ruling("debt_persists_on_the_combatant").value, "CombatantState.debt"
        )
        state = borrower(debt=3)
        state.by_id(1).reset_for_turn()
        restored = BattleState.from_dict(state.to_dict())
        self.assertEqual(restored.by_id(1).debt, 3)

    def test_refunds_pay_debt_first(self):
        from .test_borrowing import (
            KEEN_BOLT_FACES,
            POOL_REFUND_PROFILE,
            borrow_cast,
            borrower,
            debt_payload,
        )

        self.assertEqual(ruling("refunds_pay_debt_first").value, "tier refund")
        state = borrower(mana=0)
        # A keen natural 7 hands 1 back before the debt roll.
        events = borrow_cast(state, KEEN_BOLT_FACES)
        self.assertEqual(state.by_id(1).debt, 2)
        self.assertEqual(debt_payload(events)["debt"], 2)
        # Kept by the pool instead, the refund is capped at what the pool paid.
        pool_only = borrower(mana=0)
        borrow_cast(pool_only, KEEN_BOLT_FACES, profile=POOL_REFUND_PROFILE)
        self.assertEqual((pool_only.by_id(1).mana, pool_only.by_id(1).debt), (0, 3))

    def test_debt_roll_graded_bands(self):
        from .test_borrowing import (
            BOLT_FACES,
            borrow_cast,
            borrower,
            debt_payload,
        )

        self.assertEqual(
            ruling("debt_roll_graded_bands").value,
            ("debt owed at the roll", "automatic total in the last band"),
        )
        # A keen natural 7 pays 1 of the 3 borrowed back: 2 owed at the roll,
        # WIS 12 less 2 x 2 = 8, and an 11 misses by 3, the Backlash band at
        # 2 fatigue per point owed: 4, not the 6 the cast first borrowed.
        state = borrower(mana=0)
        fatigue = state.by_id(1).fatigue
        events = borrow_cast(state, [[2, 2, 3], [2, 2, 2], [3, 3, 3], [6, 5]])
        self.assertEqual(debt_payload(events)["target"], 8)
        self.assertEqual(state.by_id(1).fatigue, fatigue - 4)
        # The automatic total lands in the last band, whatever the margin.
        events = borrow_cast(borrower(wisdom=17), [*BOLT_FACES, [8, 8]])
        failure = next(
            event["payload"]
            for event in events
            if "debt_failure" in event.get("payload", {})
        )
        self.assertEqual(failure["debt_failure"], "surge")


class HandToHandAndDestinationRulingsTest(TestCase):
    """The hand-to-hand menu (tarmar-engine #19) and the AI's hexes (#20)."""

    def test_hth_table_is_the_menu(self):
        self.assertEqual(
            tuple(
                actions.legal_actions(
                    engaged=True,
                    prone=True,
                    has_missile=True,
                    has_spells=True,
                    has_melee_target=True,
                    can_grapple=True,
                    in_hth=True,
                    can_draw_dagger=True,
                    swings_in_close=True,
                )
            ),
            ruling("hth_table_is_the_menu").value,
        )

    def test_hth_casting_hands_free(self):
        """Ruling 13 on tarmar-engine #116: each way a figure casts in close
        (h chosen before the pair closed, r, a craft begun, a craft crafted
        on) drops a weapon in hand, free, and casts."""
        from .test_cast_pieces import hand_to_hand, runner_on
        from .test_craft import (
            CRAFT_PROFILE,
            choose_craft,
            crafter_beside,
            steady_craft,
        )

        self.assertEqual(
            policy.HTH_NO_GESTURE_MASTERY, ruling("hth_casting_hands_free").value
        )
        dropped_by = {}
        for letter in ("h", "r"):
            state = hand_to_hand(crafter_beside(spells=["shield"]))
            caster = state.by_id(1)
            caster.chosen_letter, caster.chosen_spell = letter, "shield"
            turn_runner, events = runner_on(state, [[3, 3, 3]])
            turn_runner.execute_action(caster)
            dropped_by[letter] = events[0]["payload"].get(engine.DROPPED_TO_CAST)
        state = hand_to_hand(crafter_beside())
        choose_craft(state, "salve", 1)
        turn_runner, events = runner_on(state, (), CRAFT_PROFILE)
        turn_runner.craft_working(state.by_id(1))
        dropped_by["craft begun"] = events[0]["payload"].get(engine.DROPPED_TO_CRAFT)
        state = hand_to_hand(steady_craft(1, state=crafter_beside()))
        turn_runner, events = runner_on(state, (), CRAFT_PROFILE)
        turn_runner.craft_working(state.by_id(1))
        dropped_by["craft crafted on"] = events[0]["payload"].get(
            engine.DROPPED_TO_CRAFT
        )
        self.assertEqual(
            dropped_by,
            {"h": True, "r": True, "craft begun": True, "craft crafted on": True},
        )

    def test_hth_disengage_leaves_every_partner(self):
        from .test_battle_rules_pass import runner_for
        from .test_state import make_combatant

        self.assertIs(ruling("hth_disengage_leaves_every_partner").value, True)
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, hth_with=[2, 3]),
                make_combatant(2, q=1, r=0, facing=3, hth_with=[1]),
                make_combatant(3, q=0, r=1, facing=5, hth_with=[1]),
            ],
        )
        figure = state.by_id(1)
        figure.chosen_letter = "v"
        runner_for(state, [[2, 2, 2, 2]]).execute_action(figure)
        self.assertEqual([state.by_id(n).hth_with for n in (1, 2, 3)], [[], [], []])

    def test_ai_destinations(self):
        from tarmar_engine import movement

        from .test_engine import duel_state

        self.assertEqual(ruling("ai_destinations").value, "stand still")
        state = duel_state()
        decision = policy.choose_option(state, state.by_id(1))
        by_letter = {c.letter: c for c in decision.candidates}
        for letter in ("j", "k", "n"):
            self.assertIsNone(by_letter[letter].destination)
        step = movement.step_away_hex(state, state.by_id(1), state.by_id(2))
        assert step is not None
        way = hexes.direction_name(state.by_id(1).position, step)
        self.assertIn(f"Step away to the {way} ", by_letter["n"].rationale)

    def test_shift_keeps_engagement(self):
        from tarmar_engine import movement

        from .test_engine import duel_state

        self.assertIs(ruling("shift_keeps_engagement").value, True)
        state = duel_state()
        figure = state.by_id(1)
        self.assertFalse(movement.keeps_engagement(state, figure, (-1, 0)))
        self.assertTrue(movement.keeps_engagement(state, figure, (0, 1)))

    def test_charge_ends_in_hth_strike(self):
        """tarmar-engine #116: row b's two endings are the record's, the HTH
        one named under b, and the agreement it makes is read as one."""
        from tarmar_engine import movement

        self.assertEqual(
            set(ruling("charge_ends_in_hth_strike").value), set(actions.CHARGE_OPTIONS)
        )
        self.assertEqual(ruling("charge_ends_in_hth_strike").issue, "#116")
        self.assertIn(actions.CHARGE_HTH_OPTION, actions.MOVE_VARIANTS)
        self.assertFalse(actions.CHARGE_OPTIONS & set(movement.PLACED_GAITS))
        self.assertIn(actions.CHARGE_HTH_OPTION, actions.CLOSING_INTO_HTH_OPTIONS)
        self.assertIn("they close in too", ruling("hth_by_agreement").value)

    def test_hand_to_hand_needs_free_hands(self):
        """tarmar-engine #116: the options that close into hand-to-hand drop
        a weapon in hand that is no dagger, free, and say so."""
        from .test_battle_rules_pass import duel_state, runner_for

        entry = ruling("hand_to_hand_needs_free_hands")
        self.assertEqual(entry.issue, "#116")
        self.assertEqual(set(entry.value), {"o", "t", actions.CHARGE_HTH_OPTION})
        state = duel_state()
        striker, target = state.by_id(1), state.by_id(2)
        target.movement_modifier = -1
        sword = striker.weapon
        striker.chosen_letter, striker.chosen_target = "t", 2
        events: list[dict] = []
        runner_for(state, [[1]], events).execute_action(striker)
        dropped = events[0]
        self.assertTrue(dropped["payload"][engine.DROPPED_TO_CLOSE])
        self.assertEqual(dropped["payload"]["weapon"], sword.name)
        self.assertEqual(striker.weapon.item_id, "")
        self.assertEqual(striker.hth_with, [2])

    def test_a_held_figure_strikes_back_bare_handed_its_weapon_dropped(self):
        """Ruling 11 on tarmar-engine #116: Strike Back drops a weapon that
        is no dagger, free, and is made bare-handed at the HTH +4; a dagger
        in hand strikes as it is."""
        from .test_battle_rules_pass import DAGGER, duel_state, runner_for
        from .test_hth_table_and_destinations import in_hand_to_hand

        for weapon_name in ("Broadsword", "Dagger"):
            with self.subTest(weapon=weapon_name):
                state = in_hand_to_hand(duel_state())
                held_figure, captor = state.by_id(1), state.by_id(2)
                if weapon_name == "Dagger":
                    held_figure.weapon = replace(DAGGER)
                held_figure.grappled_by, captor.grappling = 2, 1
                held_figure.chosen_letter, held_figure.chosen_target = "t", 2
                events: list[dict] = []
                runner_for(state, [[10], [3]], events).execute_action(held_figure)
                dropped = [
                    event
                    for event in events
                    if (event.get("payload") or {}).get(engine.DROPPED_TO_CLOSE)
                ]
                self.assertEqual(len(dropped), weapon_name == "Broadsword")
                (attack,) = [
                    event for event in events if event["event_type"] == "action"
                ]
                self.assertIn("strikes back at", attack["message"])
                self.assertEqual(
                    held_figure.weapon.name,
                    "Dagger" if weapon_name == "Dagger" else "bare hands",
                )
                roll = next(event for event in events if event["event_type"] == "roll")
                self.assertNotIn(engine.RANGE_ZERO_TO_HIT_KEY, attack["payload"])
                self.assertGreaterEqual(roll["payload"]["modifier"], 4)
        decision = policy.choose_option(state, state.by_id(1))
        self.assertNotIn("dropped first", decision.candidates[1].rationale)

    def test_weapon_kept_in_close_swings_at_range_zero(self):
        """tarmar-engine #116: the one constant, and no HTH +4 on the swing."""
        from tarmar_engine import combat_math

        from .test_battle_rules_pass import duel_state
        from .test_hth_table_and_destinations import in_hand_to_hand

        self.assertEqual(
            ruling("weapon_kept_in_close_swings_at_range_zero").value,
            hexes.RANGE_ZERO_TO_HIT,
        )
        state = in_hand_to_hand(duel_state())
        swinger, partner = state.by_id(1), state.by_id(2)
        close = combat_math.attack_numbers(swinger, partner, ranged=False)
        apart = combat_math.attack_numbers(
            replace(swinger, hth_with=[]), partner, ranged=False
        )
        self.assertTrue(close.at_range_zero)
        self.assertEqual(close.bonus, apart.bonus + hexes.RANGE_ZERO_TO_HIT)

    def test_weapon_length_decides_in_close(self):
        """tarmar-studio #369: what each length adds in hand-to-hand, and that
        a long weapon has no swing there. test_weapon_reach plays it out."""
        from tarmar_engine.state import WeaponLength

        from .test_weapon_reach import BROADSWORD, acts, armed_duel
        from .test_weapon_reach import to_hit as blow_bonus

        entry = ruling("weapon_length_decides_in_close")
        self.assertTrue(entry.authority.startswith(SPENCER))
        self.assertEqual(entry.issue, "#369")
        self.assertEqual(set(entry.value), {length.value for length in WeaponLength})
        for length, to_hit in entry.value.items():
            with self.subTest(length=length):
                weapon = replace(BROADSWORD, length=WeaponLength(length))
                inside = armed_duel(weapon, inside=True)
                menu = policy.choose_option(inside, inside.by_id(1)).candidates
                self.assertEqual(
                    "j" in {candidate.letter for candidate in menu},
                    length == WeaponLength.MEDIUM,
                )
                if to_hit is not None:
                    apart = blow_bonus(acts(armed_duel(weapon, inside=False), "j"))
                    self.assertEqual(blow_bonus(acts(inside, "j")) - apart, to_hit)

    def test_long_weapon_in_close_strikes_nobody(self):
        """Nor a third enemy stepping away, which narrows ruling 16."""
        from .test_weapon_reach import PIKE, acts, armed_duel

        entry = ruling("long_weapon_in_close_strikes_nobody")
        self.assertIn(RULING, entry.authority)
        self.assertIn("narrows ruling 16", entry.reading)
        self.assertEqual(set(entry.value), actions.SWING_OPTIONS)
        for letter in entry.value:
            for target_id in (2, 3):
                with self.subTest(letter=letter, target_id=target_id):
                    state = armed_duel(PIKE, inside=True)
                    third = make_combatant(3, q=0, r=2, facing=0)
                    third.disengaged_from = [1]
                    state.combatants.append(third)
                    (line,) = acts(state, letter, faces=(), target_id=target_id)
                    self.assertEqual(
                        line["payload"]["stale_choice_refused"],
                        actions.REFUSED_LONG_WEAPON_IN_HAND_TO_HAND,
                    )

    def test_long_weapon_in_close_parries_nothing(self):
        from .test_weapon_reach import BROADSWORD, PIKE, armed_duel

        entry = ruling("long_weapon_in_close_parries_nothing")
        self.assertIn(RULING, entry.authority)
        for weapon, worth in ((PIKE, entry.value), (BROADSWORD, 2)):
            with self.subTest(weapon=weapon.name):
                state = armed_duel(weapon, inside=True, weapon_parry_level=2)
                self.assertEqual(
                    combat_math.weapon_parry_bonus(state.by_id(1), close=True), worth
                )

    def test_cestus_is_short(self):
        """It strikes at the +4, and drawing a dagger drops it."""
        from .test_battle_rules_pass import DAGGER
        from .test_weapon_reach import CESTUS, acts, armed_duel

        entry = ruling("cestus_is_short")
        self.assertIn(RULING, entry.authority)
        self.assertEqual(CESTUS.length, entry.value)
        state = armed_duel(CESTUS, inside=True, spare_weapons=[replace(DAGGER)])
        acts(state, "u", faces=())
        self.assertEqual(state.by_id(1).weapon.name, "Dagger")
        (lying,) = state.ground_weapons
        self.assertEqual(lying.weapon.name, "Cestus")

    def test_step_inside(self):
        from .test_weapon_reach import MISS, acts, inside, stepping

        entry = ruling("step_inside")
        self.assertEqual(entry.value, actions.STEP_INSIDE_OPTION)
        state = stepping()
        acts(state, entry.value, faces=(MISS,))
        self.assertTrue(inside(state))
        # One fallen unconscious is stepped inside, with no free attack.
        state = stepping()
        state.by_id(2).conscious = False
        events = acts(state, entry.value, faces=())
        self.assertTrue(events[-1]["payload"]["stepped_inside"])
        self.assertIn("no_free_strike", events[-1]["payload"])

    def test_step_inside_free_attack(self):
        """One a turn, at no shift to hit, and an off-balance -2 kept."""
        from .test_weapon_reach import MISS, acts, stepping, to_hit

        entry = ruling("step_inside_free_attack")
        self.assertIn(RULING, entry.authority)
        state = stepping()
        striker, stepper = state.by_id(2), state.by_id(1)
        plain = combat_math.attack_numbers(striker, stepper, ranged=False).bonus
        striker.off_balance = True
        events = acts(state, "y", faces=(MISS,))
        free_attacks = [event for event in events if "free_strike" in event["payload"]]
        self.assertEqual(len(free_attacks), entry.value)
        self.assertEqual(to_hit(events), plain)
        self.assertTrue(striker.off_balance)
        fresh = stepping()
        stepper, striker = fresh.by_id(1), fresh.by_id(2)
        self.assertIsNone(movement.why_no_free_strike(fresh, striker, stepper))
        striker.free_strike_made_this_turn = True
        self.assertIsNotNone(movement.why_no_free_strike(fresh, striker, stepper))

    def test_attack_lost_with_its_weapon(self):
        from .test_weapon_reach import PIKE, acts, armed_duel

        entry = ruling("attack_lost_with_its_weapon")
        self.assertIn(RULING, entry.authority)
        self.assertEqual(set(entry.value), actions.SWING_OPTIONS)
        for letter in entry.value:
            with self.subTest(letter=letter):
                state = armed_duel(PIKE, inside=False)
                state.by_id(1).weapon = WeaponState()
                state.by_id(1).weapon_lost_this_turn = "Pike"
                (line,) = acts(state, letter, faces=())
                self.assertEqual(
                    line["payload"]["stale_choice_refused"],
                    actions.REFUSED_WEAPON_LOST,
                )

    def test_shift_ends_beside_its_target(self):
        from .test_weapon_reach import stepping

        entry = ruling("shift_ends_beside_its_target")
        self.assertTrue(entry.authority.startswith(SPENCER))
        self.assertEqual(entry.issue, "#132")
        self.assertEqual(set(entry.value), movement.BESIDE_TARGET_OPTIONS)
        state = stepping(enemy={"facing": 0})
        for key in entry.value:
            for cell in movement.legal_destinations(state, state.by_id(1), key, 2):
                self.assertEqual(hexes.distance(cell, state.by_id(2).position), 1)

    def test_ai_steps_inside(self):
        """Scored by its forecast, and 0 where an HTH ATTACK gets it in."""
        from .test_forecast_penalties import option
        from .test_weapon_reach import stepping

        self.assertEqual(ruling("ai_steps_inside").authority, TACTIC)
        self.assertGreater(option(stepping(), "y").score, 0)
        declined = option(stepping(enemy={"movement_modifier": -1}), "y")
        self.assertEqual(declined.score, policy.PLAYER_ONLY_SCORE)
        self.assertIn(policy.AI_STRIKES_ITS_WAY_IN_NOTE, declined.rationale)

    def test_shot_chosen_before_hand_to_hand_is_refused(self):
        """tarmar-engine #116, ruling 8: the shots the entry names are the
        engine's, and each is refused in close."""
        from .test_battle_rules_pass import SMALL_BOW
        from .test_hth_table_and_destinations import stale_choice_in_close

        entry = ruling("shot_chosen_before_hand_to_hand_is_refused")
        self.assertEqual(set(entry.value), actions.SHOT_OPTIONS)
        for letter in entry.value:
            with self.subTest(letter=letter):
                _state, (refusal,) = stale_choice_in_close(letter, SMALL_BOW)
                self.assertEqual(
                    refusal["payload"]["stale_choice_refused"],
                    actions.REFUSED_SHOT_IN_HAND_TO_HAND,
                )

    def test_weapon_readied_before_hand_to_hand_is_taken_up(self):
        """tarmar-engine #116, ruling 9: the entry names the rearming options,
        none of which is refused in close."""
        from .test_battle_rules_pass import BROADSWORD, DAGGER
        from .test_hth_table_and_destinations import stale_choice_in_close

        entry = ruling("weapon_readied_before_hand_to_hand_is_taken_up")
        self.assertEqual(entry.value, actions.REARM_OPTIONS)
        state, events = stale_choice_in_close(
            "e", DAGGER, spare_weapons=[replace(BROADSWORD)]
        )
        self.assertEqual(state.by_id(1).weapon.name, "Broadsword")
        self.assertFalse(
            any(
                (event.get("payload") or {}).get("stale_choice_refused")
                for event in events
            )
        )

    def test_disengage_chosen_before_hand_to_hand_is_the_hth_one(self):
        """Ruling 17 on tarmar-engine #116: the stale n is made as v."""
        from .test_hth_table_and_destinations import StaleDisengageAndTheRecordsTest

        entry = ruling("disengage_chosen_before_hand_to_hand_is_the_hth_one")
        self.assertTrue(entry.authority.startswith(SPENCER))
        self.assertEqual(entry.value, actions.HTH_DISENGAGE_OPTION)
        _state, _striker, leaver, events = (
            StaleDisengageAndTheRecordsTest().stale_disengage([[3, 3, 3, 3]])
        )
        self.assertEqual(
            events_of_type(events, "info")[0]["payload"][engine.STALE_CHOICE_BECAME],
            entry.value,
        )
        self.assertEqual(leaver.hth_with, [])

    def test_hand_to_hand_records_agree_with_the_board(self):
        from .test_battle_rules_pass import duel_state
        from .test_hth_table_and_destinations import in_hand_to_hand

        entry = ruling("hand_to_hand_records_agree_with_the_board")
        self.assertTrue(entry.authority.startswith(SPENCER))
        self.assertEqual(entry.value, engine.HTH_ENDED)
        state = in_hand_to_hand(duel_state())
        state.by_id(2).position = (3, 0)
        self.assertTrue(state.hand_to_hand_record_faults())
        state.part_hand_to_hand_out_of_reach(state.by_id(2))
        self.assertEqual(state.hand_to_hand_record_faults(), [])

    def test_a_push_ends_hand_to_hand(self):
        from .test_battle_rules_pass import duel_state, runner_for
        from .test_hth_table_and_destinations import in_hand_to_hand

        entry = ruling("a_push_ends_hand_to_hand")
        self.assertTrue(entry.authority.startswith(SPENCER))
        state = in_hand_to_hand(duel_state())
        pusher, victim = state.by_id(1), state.by_id(2)
        runner_for(state, [], []).push_back(pusher, victim)
        self.assertEqual((pusher.position, victim.position), ((1, 0), (2, 0)))
        self.assertEqual((pusher.hth_with, victim.hth_with), ([], []))
        # The argument the entry names is what parts them side by side.
        in_hand_to_hand(state)
        self.assertEqual(state.part_hand_to_hand_out_of_reach(victim), [])
        self.assertEqual(
            state.part_hand_to_hand_out_of_reach(victim, **{entry.value: pusher}),
            [pusher],
        )

    def test_ai_keeps_its_weapon_out_of_close(self):
        """Spencer's ruling 10 on tarmar-engine #116: out of close, the
        strikes that drop its sword are offered and scored nothing."""
        from .test_battle_rules_pass import duel_state

        entry = ruling("ai_keeps_its_weapon_out_of_close")
        self.assertTrue(entry.authority.startswith(SPENCER))
        state = duel_state()
        state.by_id(2).movement_modifier = -1
        decision = policy.choose_option(state, state.by_id(1))
        kept = [
            candidate
            for candidate in decision.candidates
            if candidate.letter in entry.value
        ]
        self.assertTrue(kept)
        for candidate in kept:
            self.assertEqual(candidate.score, policy.PLAYER_ONLY_SCORE)
            self.assertIn(policy.AI_KEEPS_ITS_WEAPON_NOTE, candidate.rationale)

    def test_sheathe_weapon(self):
        """Ruling 14 on tarmar-engine #116: the weapon slung, hands free."""
        from .test_battle_rules_pass import duel_state, runner_for

        entry = ruling("sheathe_weapon")
        self.assertTrue(entry.authority.startswith(SPENCER))
        self.assertEqual(set(entry.value), actions.SHEATHE_OPTIONS)
        self.assertIn("w", movement.SHIFT_OPTIONS)
        state = duel_state()
        figure = state.by_id(1)
        sword = figure.weapon
        figure.chosen_letter = "w"
        events: list[dict] = []
        runner_for(state, [], events).execute_action(figure)
        self.assertTrue(events[-1]["payload"][engine.SHEATHED])
        self.assertIn(sword, figure.spare_weapons)
        self.assertEqual(figure.weapon.item_id, "")

    def test_ai_does_not_sheathe(self):
        from .test_battle_rules_pass import duel_state

        self.assertTrue(ruling("ai_does_not_sheathe").authority.startswith(SPENCER))
        state = duel_state()
        decision = policy.choose_option(state, state.by_id(1))
        (sheathe,) = [
            candidate for candidate in decision.candidates if candidate.letter == "w"
        ]
        self.assertEqual(sheathe.score, policy.PLAYER_ONLY_SCORE)
        self.assertIn(policy.AI_DOES_NOT_SHEATHE_NOTE, sheathe.rationale)

    def test_hth_agreement_by_game_master(self):
        from tarmar_engine import combat_math

        self.assertEqual(
            combat_math.GAME_MASTER_AGREEMENT,
            ruling("hth_agreement_by_game_master").value,
        )


class RunawayRulingsTest(TestCase):
    """tarmar-engine #30's readings, each pinned to the code that makes it."""

    def test_one_runaway_at_a_time(self):
        from .test_magic import cast
        from .test_runaway import (
            FAILING_RUNAWAY_PROFILE,
            RUNAWAY_TOTAL_FACES,
            running_state,
        )

        self.assertEqual(ruling("one_runaway_at_a_time").value, 1)
        state = running_state()
        first = state.by_id(1).runaway
        cast(
            state, [RUNAWAY_TOTAL_FACES], profile=FAILING_RUNAWAY_PROFILE, spell="heal"
        )
        self.assertIs(state.by_id(1).runaway, first)

    def test_runaway_drain_in_renew_phase(self):
        from .test_engine import ScriptedRoller
        from .test_runaway import RUNAWAY_PROFILE, running_state

        phase = ruling("runaway_drain_in_renew_phase").value
        self.assertEqual(dict(engine.PHASES)[phase], "Renew Spells")
        # Unconscious, the caster is still fed on.
        state = running_state(conscious=False)
        events: list[dict] = []
        runner = engine.TurnRunner(
            state, ScriptedRoller(), events.append, profile=RUNAWAY_PROFILE
        )
        runner.run(policy.choose_option)
        drains = [event for event in events if event["payload"].get("runaway_drain")]
        self.assertEqual([event["phase"] for event in drains], [phase])
        self.assertEqual(state.by_id(1).mana, 10 - 5)

    def test_runaway_effect_is_narrated_not_reapplied(self):
        from .test_magic import status_payloads
        from .test_runaway import feed, running_state

        keys = ruling("runaway_effect_is_narrated_not_reapplied").value
        state = running_state()
        events = feed(state)
        drain = status_payloads(events, "runaway_drain")[0]
        self.assertEqual((drain[keys[0]], drain[keys[1]]), (1, 2))
        # No effect is rolled or applied: the target is untouched.
        self.assertEqual(
            [event for event in events if event["event_type"] in ("roll", "damage")],
            [],
        )
        self.assertEqual(state.by_id(2).fatigue, 40)

    def test_anchor_takes_casting_penalties(self):
        from tarmar_engine import combat_math
        from tarmar_engine.profile import TARMAR

        from .test_runaway import anchor, anchor_roll, running_state, with_helper

        self.assertEqual(
            ruling("anchor_takes_casting_penalties").value,
            "injury band and off-balance",
        )
        injured = running_state(fatigue=1)
        injury = TARMAR.reactions.injury_penalty(injured.by_id(1))
        self.assertGreater(injury, 0)
        self.assertEqual(
            anchor_roll(anchor(injured, 1, [[8, 8]]))["target_number"], 12 - injury
        )
        unsteady = with_helper(running_state(), off_balance=True)
        self.assertEqual(
            anchor_roll(anchor(unsteady, 2, [[8, 8]]))["target_number"],
            13 - combat_math.OFF_BALANCE_PENALTY,
        )

    def test_ai_anchors_only_itself(self):
        from .test_runaway import runaway_magic_rules, running_state, with_helper

        self.assertEqual(ruling("ai_anchors_only_itself").value, "its own only")
        state = with_helper(running_state())
        rules = runaway_magic_rules()
        own = policy.choose_option(state, state.by_id(1), magic=rules)
        self.assertEqual(own.chosen.anchor_target, 1)
        other = policy.choose_option(state, state.by_id(2), magic=rules)
        self.assertIsNone(other.chosen.anchor_target)
        self.assertTrue(
            any(candidate.anchor_target == 1 for candidate in other.candidates)
        )

    def test_anchored_spell_becomes_the_anchorers(self):
        from tarmar_engine.state import RunawayState

        from .test_runaway import anchor, running_state, with_helper

        self.assertEqual(
            ruling("anchored_spell_becomes_the_anchorers").value,
            "CombatantState.active_spells",
        )
        state = with_helper(running_state(active_spells=["shield"]))
        state.by_id(1).runaway = RunawayState("shield", 1)
        anchor(state, 2, [[1, 1]])
        self.assertEqual(state.by_id(1).active_spells, [])
        self.assertEqual(state.by_id(2).active_spells, ["shield"])


class CounterspellRulingsTest(TestCase):
    """tarmar-engine #31's readings, each pinned to the code that makes it."""

    def test_counter_resolves_at_the_cast(self):
        from .test_counterspell import (
            CASTER_LOW,
            DEFENDER_HIGH,
            choose_counter,
            counter_rolls,
            counter_state,
            runner,
        )

        self.assertEqual(ruling("counter_resolves_at_the_cast").value, "at the cast")
        # The slower defender's counter is met at the faster caster's cast.
        state = counter_state(dexterity=8)
        choose_counter(state, 3)
        turn_runner, events = runner(state, [CASTER_LOW, DEFENDER_HIGH])
        turn_runner.phase_actions()
        caster_casts = next(
            event for event in events if "spell_countered" in event["payload"]
        )
        self.assertEqual(caster_casts["actor"], "Fighter 1")
        self.assertTrue(
            all(
                roll["sequence"] < caster_casts["sequence"]
                for roll in counter_rolls(events)
            )
        )

    def test_counter_names_a_caster(self):
        from .test_counterspell import counter_state, counters, decide

        self.assertEqual(
            ruling("counter_names_a_caster").value,
            "any mage against an enemy that could cast",
        )
        # Offered before the caster has chosen anything, and against a caster
        # aiming elsewhere: the counter names the caster.
        undecided = counter_state()
        undecided.by_id(1).chosen_letter = ""
        undecided.by_id(1).chosen_target = None
        self.assertEqual({c.target_id for c in counters(decide(undecided, 2))}, {1})
        self.assertEqual(counters(decide(counter_state(spells=[]), 2)), [])
        # A level in the True skill makes a mage: with no spell known, the
        # crafter may counter, and may be named when a working it may begin
        # goes off this turn, crafted in one turn (tarmar-engine #87).
        from .test_counterspell import example_counterspell_rules
        from .test_craft import craft_rules, crafter

        rules = replace(
            craft_rules(turns_per_tier=1), counterspell=example_counterspell_rules()
        )
        true_mage = crafter(spells=[])
        true_mage.by_id(2).spells = ["shield"]
        true_mage.by_id(2).spell_skill_levels = {"shield": 1}
        true_mage.by_id(2).mana = 6
        for actor_id, named in ((1, 2), (2, 1)):
            offered = counters(decide(true_mage, actor_id, rules))
            self.assertEqual({candidate.target_id for candidate in offered}, {named})
        # Crafted over two turns a tier, no working of its goes off this
        # turn, and a counter would lapse: it is not named.
        slow = replace(craft_rules(), counterspell=example_counterspell_rules())
        self.assertEqual(counters(decide(true_mage, 2, slow)), [])
        # Nor is a mage whose Channel lets it cast none of its spells.
        true_mage.by_id(2).spell_skill_levels = {}
        self.assertEqual(counters(decide(true_mage, 1, rules)), [])
        # One enemy mage is not named: no level in the True skill, and
        # every spell it knows a generic counter. It may counter still.
        rungs_only = counter_state()
        rungs_only.by_id(1).spells = ["counter_1", "counter_5"]
        self.assertEqual(counters(decide(rungs_only, 2)), [])
        self.assertEqual(
            {candidate.target_id for candidate in counters(decide(rungs_only, 1))},
            {2},
        )
        # Nor is a mage with a spell skill and no spell known, or one that
        # has chosen to do something other than cast (tarmar-engine #79).
        skill_only = counter_state()
        skill_only.by_id(1).chosen_letter = ""
        skill_only.by_id(1).spells = []
        skill_only.by_id(1).spell_skill_levels = {"fire_missile": 3}
        self.assertEqual(counters(decide(skill_only, 2)), [])
        dodging = counter_state()
        dodging.by_id(1).chosen_letter = "c"
        self.assertEqual(counters(decide(dodging, 2)), [])

    def test_ai_neither_counters_nor_escalates(self):
        from tarmar_engine.state import ContestState

        from .test_counterspell import (
            FAMILIARITY_PROFILE,
            counter_state,
            counters,
            decide,
        )

        self.assertEqual(
            ruling("ai_neither_counters_nor_escalates").value, "player only"
        )
        # It stands with familiarity injected, however far it favours the
        # side choosing: a defender who knows a generic counter above the
        # spell, and a caster with a high level in the spell it presses.
        for familiarity, magic in ((False, None), (True, FAMILIARITY_PROFILE.magic)):
            with self.subTest(familiarity=familiarity):
                defended = counter_state(
                    spells=["shield", "counter_5"],
                    spell_skill_levels={"fire_missile": 9},
                )
                defender = decide(defended, 2, magic)
                self.assertTrue(counters(defender))
                self.assertIsNone(defender.chosen.counter_mana)
                contested = counter_state()
                contested.by_id(1).spell_skill_levels = {"fire_missile": 9}
                contested.by_id(1).contest = ContestState("fire_missile", 2, [2], 1)
                caster = decide(contested, 1, magic)
                self.assertFalse(caster.chosen.escalate)
                self.assertTrue(
                    any(candidate.escalate for candidate in caster.candidates)
                )

    def test_committed_mana_is_spent(self):
        from .test_counterspell import choose_counter, counter_state, runner

        self.assertEqual(ruling("committed_mana_is_spent").value, "spent")
        state = counter_state()
        state.by_id(1).chosen_letter = "k"
        choose_counter(state, 2)
        runner(state)[0].phase_actions()
        self.assertEqual(state.by_id(2).mana, 6 - 2)
        self.assertIsNone(state.by_id(2).counter)

    def test_countered_cast_makes_no_casting_roll(self):
        from .test_counterspell import (
            CASTER_LOW,
            DEFENDER_HIGH,
            counter_state,
            countered_cast,
        )
        from .test_engine import roll_purposes

        self.assertEqual(
            ruling("countered_cast_makes_no_casting_roll").value,
            "no casting roll, mana paid",
        )
        state = counter_state()
        events = countered_cast(state, [CASTER_LOW, DEFENDER_HIGH], push=2)
        self.assertNotIn("casting", roll_purposes(events))
        self.assertEqual(state.by_id(1).mana, 10 - 1 - 2)

    def test_contest_ends_on_any_other_action(self):
        from tarmar_engine.state import ContestState

        from .test_counterspell import COUNTER_PROFILE, counter_state, runner

        reason = ruling("contest_ends_on_any_other_action").value
        state = counter_state()
        caster = state.by_id(1)
        caster.contest = ContestState("fire_missile", 2, [2], 1)
        turn_runner, events = runner(state)

        def dodge(battle, actor):
            return policy.Decision(
                chosen=policy.Candidate("c", "DODGE", 0.0, "test"), candidates=[]
            )

        self.assertIs(turn_runner.profile, COUNTER_PROFILE)
        turn_runner.phase_initial_movement([caster], dodge)
        self.assertIsNone(caster.contest)
        ended = next(event for event in events if "contest_ended" in event["payload"])
        self.assertEqual(ended["payload"]["reason"], reason)

    def test_defender_off_balance_not_on_counter(self):
        from .test_counterspell import (
            CASTER_LOW,
            DEFENDER_HIGH,
            choose_counter,
            counter_rolls,
            counter_state,
            runner,
        )

        self.assertEqual(
            ruling("defender_off_balance_not_on_counter").value, "injury band only"
        )
        # Faster and slower than the caster, an off-balance defender's side of
        # the opposed roll is its WIS 11 + 1 for 3 mana, with no penalty.
        for dexterity in (16, 8):
            state = counter_state(dexterity=dexterity, off_balance=True)
            choose_counter(state, 3)
            turn_runner, events = runner(state, [CASTER_LOW, DEFENDER_HIGH])
            turn_runner.phase_actions()
            with self.subTest(dexterity=dexterity):
                self.assertEqual(
                    counter_rolls(events)[1]["payload"]["modifier"], 11 + 1
                )
                self.assertFalse(state.by_id(2).off_balance)


class LiftedBoundsRulingsTest(TestCase):
    """The readings on a Game Master's lifted magic bounds (tarmar-studio
    #37), each pinned to the code that makes it."""

    def test_lifted_counter_minimum_is_zero(self):
        from tarmar_engine.magic import COUNTER_BOUNDS, LIFTED_COUNTER_MINIMUM

        from .test_counterspell import counter_state, counters, decide

        self.assertEqual(
            ruling("lifted_counter_minimum_is_zero").value, LIFTED_COUNTER_MINIMUM
        )
        state = counter_state()
        state.by_id(2).lifted_magic_bounds = [COUNTER_BOUNDS]
        offered = [candidate.counter_mana for candidate in counters(decide(state, 2))]
        self.assertEqual(offered, list(range(LIFTED_COUNTER_MINIMUM, 6 + 1)))

    def test_lifted_cast_names_its_channel(self):
        from tarmar_engine.magic import CHANNEL, LIFTED_BOUNDS_KEY

        from .test_channel import CHANNEL_PROFILE, cast_payload, channel_caster
        from .test_magic import cast

        self.assertEqual(
            ruling("lifted_cast_names_its_channel").value, LIFTED_BOUNDS_KEY
        )
        state = channel_caster(
            {"lightning_bolt": 1}, spells=["lightning_bolt"], intelligence=18
        )
        state.by_id(1).lifted_magic_bounds = [CHANNEL]
        payload = cast_payload(
            cast(
                state,
                [[3, 3, 3], [2, 2, 2], [3, 3, 3]],
                profile=CHANNEL_PROFILE,
                spell="lightning_bolt",
            )
        )
        self.assertEqual(payload["channel"], 1)
        self.assertEqual(payload[LIFTED_BOUNDS_KEY], [CHANNEL])

    def test_lifted_channel_bounds_the_shortfall(self):
        from tarmar_engine.magic import CHANNEL

        from .test_borrowing import channel_borrowing_rules, example_borrowing_rules
        from .test_channel import channel_caster

        self.assertEqual(
            ruling("lifted_channel_bounds_the_shortfall").value,
            {
                "counts the cost": "mana + Channel, when Borrowing has no debt cap",
                "leaves it out": "max(mana, cost) + Channel, when Borrowing has "
                "no debt cap",
            },
        )
        # Leaving the cost out, Channel 1 and cost 3: the greater of the
        # mana and the cost, plus the Channel.
        from .test_channel_counts_cost import BOLT, bolt_caster, magic_rules

        leaving = magic_rules(counts_cost=False)
        for mana, bound in ((0, 3 + 1), (5, 5 + 1)):
            lifted_caster = bolt_caster(mana, lifted_magic_bounds=[CHANNEL]).by_id(1)
            self.assertEqual(
                leaving.channel_bound(
                    lifted_caster, spells.get_spell(BOLT), borrowing=True
                ),
                bound,
            )
        rules = channel_borrowing_rules()
        # Channel 1 for the Bolt, 2 mana.
        caster = channel_caster({"lightning_bolt": 1}, mana=2).by_id(1)
        bolt = spells.get_spell("lightning_bolt")
        self.assertEqual(rules.channel_bound(caster, bolt, borrowing=True), 1)
        caster.lifted_magic_bounds = [CHANNEL]
        self.assertIsNone(rules.channel_bound(caster, bolt))
        self.assertEqual(rules.channel_bound(caster, bolt, borrowing=True), 2 + 1)
        capped = replace(rules, borrowing=example_borrowing_rules(max_debt=4))
        self.assertIsNone(capped.channel_bound(caster, bolt, borrowing=True))
        # The menu ends its list of crafts by the same bound. Channel lifted,
        # 2 mana and a Channel of 4 by the True kind: with no debt cap the
        # crafts a borrowing may reach stop at tier 2 + 4, and with a cap of
        # 4 at tier 2 + 4 less the 1 already owed.
        from .test_craft import craft_rules, crafter
        from .test_true_magic import KNOT_SKILL
        from .test_true_magic_menu import casts, tiers_of

        lifted = crafter(
            skill_levels={KNOT_SKILL: 1},
            mana=2,
            debt=1,
            lifted_magic_bounds=[CHANNEL],
        )
        uncapped = replace(
            craft_rules(), borrowing=example_borrowing_rules(max_debt=None)
        )
        self.assertEqual(
            tiers_of(casts(lifted, uncapped, beyond_purse=True)), [1, 2, 3, 4, 5, 6]
        )
        self.assertEqual(
            tiers_of(casts(lifted, craft_rules(), beyond_purse=True)), [1, 2, 3, 4, 5]
        )


class ChannelCostRulingsTest(TestCase):
    """The reading on a kind of magic that leaves the cost out of Channel
    (tarmar-engine #83), pinned to the code that makes it."""

    def test_channel_may_exclude_the_cost(self):
        from tarmar_engine.magic import MagicRules

        from .test_channel_counts_cost import BOLT, bolt_caster, magic_rules
        from .test_true_magic import (
            KNOT_KIND,
            example_true_magic_rules,
            knot_channel_rules,
        )

        self.assertEqual(
            ruling("channel_may_exclude_the_cost").value,
            {"counts the cost": "cost + pushed mana", "leaves it out": "pushed mana"},
        )
        bolt = spells.get_spell(BOLT)
        for counts_cost, counted in ((True, 3 + 2), (False, 2)):
            channel = magic_rules(counts_cost=counts_cost).channel
            assert channel is not None
            self.assertEqual(channel.counted_mana(bolt, 2), counted)
        # The cost always fits: a cost of 3 past a Channel of 1 is cast,
        # unpushed and borrowed alike.
        leaving = magic_rules(counts_cost=False)
        self.assertTrue(leaving.cast_within_channel(bolt_caster(10).by_id(1), bolt))
        self.assertTrue(
            leaving.cast_within_channel(bolt_caster(0).by_id(1), bolt, borrowing=True)
        )
        # True Magic's kind must count it.
        channel = knot_channel_rules()
        knot = replace(channel.derivations[KNOT_KIND], counts_cost=False)
        with self.assertRaises(ValueError):
            MagicRules(
                channel=replace(
                    channel, derivations={**channel.derivations, KNOT_KIND: knot}
                ),
                true_magic=example_true_magic_rules(),
            )


class GenericCounterRulingsTest(TestCase):
    """The readings on the Counter rungs as generic counters (tarmar-engine
    #77), each pinned to the code that makes it."""

    def test_generic_counter_is_learned_never_cast(self):
        from .test_engine import ScriptedRoller
        from .test_state import make_combatant

        self.assertEqual(
            ruling("generic_counter_is_learned_never_cast").value,
            "learned, never cast",
        )
        self.assertTrue(spells.get_spell("counter_2").generic_counter)
        state = BattleState(
            combatants=[
                make_combatant(1, spells=["counter_2", "shield"], mana=10, q=-4, r=0),
                make_combatant(2, q=4, r=0),
            ]
        )
        caster = state.by_id(1)
        offered = [
            candidate.spell_key
            for candidate in policy._cast_candidates(state, caster, "h")
        ]
        self.assertEqual(offered, ["shield"])
        # A rung is nothing to cast: a figure that knows rungs alone has no
        # casting, and the whole menu offers it no cast of one.
        self.assertTrue(policy._is_generic_counter("counter_2"))
        self.assertFalse(policy._is_generic_counter("shield"))
        self.assertTrue(policy._has_castings(caster, None))
        whole_menu = policy.choose_option(state, caster).candidates
        self.assertEqual(
            {candidate.spell_key for candidate in whole_menu if candidate.spell_key},
            {"shield"},
        )
        caster.spells = ["counter_2"]
        self.assertFalse(policy._has_castings(caster, None))
        self.assertEqual(
            [
                candidate
                for candidate in policy.choose_option(state, caster).candidates
                if candidate.spell_key
            ],
            [],
        )
        caster.spells = ["counter_2", "shield"]
        caster.chosen_spell = "counter_2"
        events: list[dict] = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        with self.assertRaises(ValueError):
            runner.cast_spell(caster)
        self.assertEqual(caster.mana, 10)
        self.assertEqual(events, [])

    def test_generic_counter_level_is_the_highest_rung_known(self):
        self.assertEqual(
            ruling("generic_counter_level_is_the_highest_rung_known").value,
            "highest rung known",
        )
        self.assertEqual(spells.generic_counter_level(["heal"]), 0)
        # Counter 1 and Counter 3 give 3, not 4.
        self.assertEqual(spells.generic_counter_level(["counter_1", "counter_3"]), 3)

    def test_generic_counters_climb_one_ladder(self):
        self.assertEqual(
            ruling("generic_counters_climb_one_ladder").value,
            spells.GENERIC_COUNTER_LADDER,
        )
        rungs = [spells.get_spell(f"counter_{level}") for level in range(1, 6)]
        self.assertIsNone(spells.lower_tier(rungs[0]))
        for below, rung in zip(rungs, rungs[1:]):
            with self.subTest(rung=rung.key):
                self.assertIs(spells.lower_tier(rung), below)
                self.assertIs(
                    spells._LADDER_INDEX[(spells.GENERIC_COUNTER_LADDER, rung.level)],
                    rung,
                )
                self.assertEqual(spells.element_siblings(rung), ())
        # The ladder is the generic counters', not a school's.
        elsewhere = replace(rungs[2], school="Passage")
        self.assertIs(spells.lower_tier(elsewhere), rungs[1])

    def test_generic_counter_reads_a_workings_tier(self):
        from .test_counterspell import FAMILIARITY_RULES
        from .test_craft_completion import working_opposed
        from .test_true_magic import example_true_magic_rules, versed

        self.assertEqual(ruling("generic_counter_reads_a_workings_tier").value, "tier")
        rules = example_true_magic_rules()
        defender = versed({}, "counter_3")
        for tier, familiarity in (
            (2, (3, "generic")),
            (3, (3, "generic")),
            (4, (0, None)),
        ):
            with self.subTest(tier=tier):
                working = rules.working("scorch", tier)
                self.assertEqual(working.level, tier)
                self.assertEqual(
                    FAMILIARITY_RULES.defender_familiarity(defender, working, 0),
                    familiarity,
                )
        # The mana pushed into a working is no part of its tier: Counter 2
        # reaches the steady Scorch, tier 2 and 4 mana, when it goes off.
        result, _modifiers = working_opposed(spells=["shield", "counter_2"])
        self.assertEqual(result["defender_totals"][0]["familiarity"], 2)


class TrueMagicRulingsTest(TestCase):
    """The readings on workings and their crafting (tarmar-engine #77), each
    pinned to the code that makes it. The rules are the invented ones of
    ``test_true_magic``."""

    def test_working_mana_is_its_tier(self):
        from tarmar_engine.magic import casting_mana

        from .test_true_magic import example_true_magic_rules

        self.assertEqual(ruling("working_mana_is_its_tier").value, "tier")
        rules = example_true_magic_rules()
        for tier in (1, 4, 9):
            with self.subTest(tier=tier):
                working = rules.working("scorch", tier)
                self.assertEqual(working.level, tier)
                self.assertEqual(casting_mana(working, 0), tier)
                self.assertEqual(casting_mana(working, 3), tier + 3)

    def test_craft_gathers_even_shares(self):
        from .test_craft import STEADY, choose_craft, craft, craft_actions, crafter
        from .test_true_magic import example_true_magic_rules

        self.assertEqual(
            ruling("craft_gathers_even_shares").value, "even shares, rounded down"
        )
        rules = example_true_magic_rules()
        # 7 mana over 3 turns: 7 x 1 // 3, 7 x 2 // 3, then the whole.
        gathered = [rules.gathered_after(7, 3, turns_done) for turns_done in range(4)]
        self.assertEqual(gathered, [0, 2, 4, 7])
        # Not the alternative, which would pay the whole mana at the start.
        self.assertLess(rules.gathered_after(7, 3, 1), 7)
        # A craft pays as it gathers: the action that begins a working of 4
        # mana over 4 turns takes the first share from the pool, not the 4.
        state = crafter()
        caster = choose_craft(state, **STEADY)
        (begun,) = craft_actions(craft(state))
        self.assertEqual(
            (begun["mana_total"], begun["turns"], begun["share"]), (4, 4, 1)
        )
        self.assertEqual(caster.mana, 10 - 1)
        (continued,) = craft_actions(craft(state))
        self.assertEqual((continued["share"], continued["gathered"]), (1, 2))
        self.assertEqual(caster.mana, 10 - 2)

    def test_channel_lift_lifts_the_tier_cap(self):
        from tarmar_engine.magic import CHANNEL, LIFTABLE_BOUNDS

        from .test_true_magic import (
            example_true_magic_rules,
            knot_caster,
            true_magic_rules,
        )

        self.assertEqual(ruling("channel_lift_lifts_the_tier_cap").value, CHANNEL)
        rules = true_magic_rules()
        held = knot_caster(2)
        lifted = knot_caster(2, lifted_magic_bounds=[CHANNEL])
        # "knotwork" 2: a tier cap of 2 x 2 and a Channel of 3 x 2 + 1.
        cap = 2 * 2
        self.assertEqual(rules.tier_cap(held), cap)
        self.assertIsNone(rules.tier_cap(lifted))
        # No bound names the cap itself: every other lift leaves it standing,
        # and a working past it reports Channel.
        for bound in LIFTABLE_BOUNDS:
            if bound == CHANNEL:
                continue
            with self.subTest(bound=bound):
                self.assertEqual(
                    rules.tier_cap(knot_caster(2, lifted_magic_bounds=[bound])), cap
                )
        # Tier 5 is past the cap and, at 5 mana, within Channel.
        past_the_cap = example_true_magic_rules().working("salve", cap + 1)
        self.assertEqual(rules.lifted_bounds_passed(lifted, past_the_cap), (CHANNEL,))
        # The menu follows the one lift: held to the cap, a figure is
        # offered no tier past it; with Channel lifted it is, and that
        # craft carries Channel as the bound it goes past.
        from .test_craft import crafter
        from .test_true_magic_menu import crafts, menu, tiers_of

        self.assertEqual(
            tiers_of(crafts(menu(crafter()).candidates)), list(range(1, cap + 1))
        )
        offered = crafts(menu(crafter(lifted_magic_bounds=[CHANNEL])).candidates)
        self.assertIn(cap + 1, tiers_of(offered))
        unvaried = [
            candidate
            for candidate in offered
            if not candidate.push_mana and not candidate.borrow
        ]
        past = [candidate for candidate in unvaried if candidate.lifted_bounds]
        self.assertEqual({candidate.lifted_bounds for candidate in past}, {(CHANNEL,)})
        # Each tier past the cap, and none within it.
        self.assertEqual(min(tiers_of(past)), cap + 1)
        self.assertEqual(
            tiers_of([candidate for candidate in unvaried if candidate not in past]),
            list(range(1, cap + 1)),
        )

    def test_grant_stands_until_withdrawn(self):
        # The engine never writes a figure's granted workings, so a grant
        # stands until the consuming game withdraws it: a craft begun on a
        # granted working leaves its key listed.
        from .test_craft import choose_craft, craft, crafter, standing_craft
        from .test_state import make_combatant
        from .test_true_magic import knot_caster, true_magic_rules

        self.assertEqual(
            ruling("grant_stands_until_withdrawn").value, "stands until withdrawn"
        )
        self.assertEqual(self.writes_of("granted_workings"), [])
        # The scan sees a write where there is one: a turn's reset clears
        # its choices by assignment.
        self.assertIn("state.py", self.writes_of("chosen_true_cast"))
        grants = ["working:omen:2"]
        granted = knot_caster(2, granted_workings=list(grants))
        self.assertTrue(true_magic_rules().granted(granted, "working:omen:2"))
        granted.reset_for_turn()
        self.assertEqual(granted.granted_workings, grants)
        self.assertEqual(make_combatant(1).granted_workings, [])
        from .test_true_magic_menu import crafts, menu, tiers_of

        state = crafter(granted_workings=list(grants))
        # The menu offers the working at the tier granted, and no other.
        self.assertEqual(tiers_of(crafts(menu(state).candidates), "omen"), [2])
        caster = choose_craft(state, "omen", 2)
        craft(state)
        self.assertEqual(standing_craft(caster).spell_key, "working:omen:2")
        self.assertEqual(caster.granted_workings, grants)
        # Not the alternative, a single use: with that craft gone, the menu
        # offers it again and the same grant begins another.
        caster.crafting = None
        self.assertEqual(tiers_of(crafts(menu(state).candidates), "omen"), [2])
        craft(state)
        self.assertEqual(standing_craft(caster).spell_key, "working:omen:2")
        self.assertEqual(caster.granted_workings, grants)

    def test_true_cast_rolls_the_spells_own_roll(self):
        from tarmar_engine.profile import TarmarProfile

        from .test_engine import ScriptedRoller, events_of_type
        from .test_magic import wizard_state
        from .test_true_magic import (
            KNOT_SKILL,
            example_true_magic_rules,
            true_magic_rules,
        )

        self.assertEqual(
            ruling("true_cast_rolls_the_spells_own_roll").value, "the spell's own roll"
        )
        # The example rules add 2 a level to a working's roll; at "knotwork"
        # 3 a True cast's target is still the caster's INT of 14.
        rules = true_magic_rules()
        self.assertEqual(example_true_magic_rules().roll_bonus_per_level, 2)
        state = wizard_state(skill_levels={KNOT_SKILL: 3})
        caster = state.by_id(1)
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        caster.chosen_true_cast = True
        events: list[dict] = []
        runner = engine.TurnRunner(
            state,
            ScriptedRoller([[3, 3, 3], [2, 2, 2], [5]]),
            events.append,
            profile=TarmarProfile(magic=rules),
        )
        runner.cast_spell(caster)
        casting_roll = events_of_type(events, "roll")[0]["payload"]
        self.assertEqual(casting_roll["purpose"], "casting")
        self.assertEqual(
            (casting_roll["versus"], casting_roll["target_number"]),
            ("INT", caster.intelligence),
        )
        # The menu prices it so: the True cast's forecast is the recipe
        # cast's, under the same roll.
        offered = [
            candidate
            for candidate in policy._cast_candidates(
                wizard_state(skill_levels={KNOT_SKILL: 3}), caster, "h", magic=rules
            )
            if candidate.spell_key == "fire_missile"
        ]
        recipe, true_cast = offered
        self.assertEqual((recipe.true_cast, true_cast.true_cast), (False, True))
        self.assertEqual(true_cast.forecast, recipe.forecast)
        self.assertIn(f"3d6 ≤ INT {caster.intelligence} —", true_cast.rationale)

    def test_crafting_ends_continuing_spells(self):
        from .test_craft import craft_candidate, crafter, run_turn
        from .test_engine import events_of_type

        self.assertEqual(
            ruling("crafting_ends_continuing_spells").value,
            "end when the craft begins",
        )
        state = crafter(active_spells=["shield"])
        caster = state.by_id(1)
        events = run_turn(state, craft_candidate("scorch", 3))
        self.assertEqual(caster.active_spells, [])
        # Renew Spells, which comes before the turn's choice, renews the
        # spell as ever; it ends in the action that begins the craft.
        (renewal,) = [
            event
            for event in events_of_type(events, "action")
            if event["phase"] == 2 and event["payload"].get("spell") == "shield"
        ]
        self.assertIn("renews Shield", renewal["message"])
        (ended,) = [
            event
            for event in events_of_type(events, "status")
            if event["payload"].get("ended")
        ]
        self.assertEqual(ended["phase"], 5)
        self.assertEqual(
            ended["payload"], {"spell": "shield", "ended": True, "crafting": True}
        )
        # No later turn of the craft has a spell to renew.
        later = run_turn(state, craft_candidate("scorch", 3))
        self.assertEqual(
            [event for event in later if event["payload"].get("spell") == "shield"],
            [],
        )

    def test_another_action_abandons_the_craft(self):
        from tarmar_engine.magic import CastingEnding

        from .test_craft import (
            CRAFT_PROFILE,
            DEFEND,
            craft_candidate,
            crafter,
            loss_events,
            losses,
            run_turn,
            standing_craft,
        )

        abandoned = ruling("another_action_abandons_the_craft").value
        self.assertEqual(abandoned, CastingEnding.ABANDONED.value)
        state = crafter()
        caster = state.by_id(1)
        run_turn(state, craft_candidate("scorch", 3))
        self.assertIsNotNone(caster.crafting)
        events = run_turn(state, DEFEND)
        (lost,) = loss_events(events)
        # Lost in Initial Movement, where the choice is recorded.
        self.assertEqual((lost["phase"], lost["payload"]["ending"]), (3, abandoned))
        self.assertIsNone(caster.crafting)
        # The continuation, chosen instead, loses nothing.
        state = crafter()
        run_turn(state, craft_candidate("scorch", 3))
        events = run_turn(state, craft_candidate("scorch", 3))
        self.assertEqual(loss_events(events), [])
        self.assertEqual(standing_craft(state.by_id(1)).turns_done, 2)
        # The continuation was on the menu to choose, both times, and is
        # there with no enemy left to aim the working at: passing it over
        # is what abandons the craft.
        for enemy_active in (True, False):
            with self.subTest(enemy_active=enemy_active):
                state = crafter()
                run_turn(state, craft_candidate("scorch", 3))
                state.by_id(2).conscious = enemy_active
                on_offer = [
                    candidate
                    for candidate in policy.choose_option(
                        state, state.by_id(1), CRAFT_PROFILE.magic
                    ).candidates
                    if candidate.letter == actions.CRAFT_OPTION
                ]
                self.assertEqual(
                    [candidate.spell_key for candidate in on_offer],
                    [craft_candidate("scorch", 3).spell_key],
                )
                (lost,) = losses(run_turn(state, DEFEND))
                self.assertEqual(lost["ending"], abandoned)

    def test_craft_begins_where_a_cast_may(self):
        from tarmar_engine.state import WeaponState

        from .test_cast_pieces import hand_to_hand, held, runner_on
        from .test_craft import (
            CRAFT_PROFILE,
            choose_craft,
            crafter,
            crafter_beside,
        )

        self.assertEqual(
            ruling("craft_begins_where_a_cast_may").value, "where a cast may be made"
        )
        empty_handed = WeaponState()
        situations = {
            "disengaged": (crafter(), True),
            "beside an enemy": (crafter_beside(), True),
            "hand-to-hand, empty hands": (
                hand_to_hand(crafter_beside(weapon=empty_handed)),
                True,
            ),
            # Its weapon dropped, free (Spencer's ruling of 2026-12-08,
            # tarmar-engine #116).
            "hand-to-hand, weapon in hand": (hand_to_hand(crafter_beside()), True),
            "in a grapple": (held(crafter_beside(weapon=empty_handed)), False),
            # The menu withholds a prone figure's craft, as it does its
            # cast; the engine does not check it again.
            "prone": (crafter(prone=True), True),
        }
        for situation, (state, begins) in situations.items():
            with self.subTest(situation=situation):
                caster = choose_craft(state, "salve", 1)
                turn_runner, events = runner_on(state, (), CRAFT_PROFILE)
                # A cast of a spell the caster knows is refused in the same
                # places, by the same guard.
                cast_refused = turn_runner._cast_blocked(
                    caster, spells.get_spell("heal")
                )
                self.assertEqual(cast_refused, not begins)
                # The menu offers a new craft exactly where it offers a
                # cast: wherever the guard allows one, but for a prone
                # figure outside hand-to-hand, whose menu is STAND UP alone.
                menu = policy.choose_option(state, caster, CRAFT_PROFILE.magic)
                letters = {candidate.letter for candidate in menu.candidates}
                self.assertEqual(
                    actions.CRAFT_OPTION in letters, begins and situation != "prone"
                )
                self.assertEqual(
                    actions.CRAFT_OPTION in letters,
                    bool(letters & actions.CAST_OPTIONS),
                )
                events.clear()
                turn_runner.craft_working(caster)
                self.assertEqual(caster.crafting is not None, begins)
                begun = (
                    ["status", "action"]
                    if situation == "hand-to-hand, weapon in hand"
                    else ["action"]
                )
                self.assertEqual(
                    [event["event_type"] for event in events],
                    begun if begins else ["info"],
                )

    def test_working_aimed_by_its_last_craft_action(self):
        from .test_craft import (
            choose_craft,
            craft,
            craft_candidate,
            crafter,
            standing_craft,
        )
        from .test_craft_completion import complete
        from .test_state import make_combatant
        from .test_true_cast import AIM_HITS, CAST_SUCCEEDS

        self.assertEqual(
            ruling("working_aimed_by_its_last_craft_action").value,
            "latest craft action",
        )
        standing_key = craft_candidate("scorch", 2).spell_key
        state = crafter()
        caster = choose_craft(state, "scorch", 3, target=2)
        craft(state)
        self.assertEqual(standing_craft(caster).target_id, 2)
        for named in (1, None):
            with self.subTest(named=named):
                choose_craft(state, "scorch", 3, target=named)
                craft(state)
                self.assertEqual(standing_craft(caster).target_id, named)
        # The working lands on the figure its last craft action named, not
        # the one its first did.
        state = crafter()
        state.combatants.append(make_combatant(3, q=3, r=2, facing=3))
        choose_craft(state, "scorch", 1, target=2)
        craft(state)
        caster = choose_craft(state, "scorch", 1, target=3)
        craft(state)
        # What the caster's choice names once that action is taken is not
        # read again.
        caster.chosen_target = 2
        complete(state, [CAST_SUCCEEDS, AIM_HITS, [3]])
        self.assertEqual((state.by_id(2).body, state.by_id(3).body), (27, 27 - 4))
        # So the menu offers each craft action at every figure the working
        # may name, the first one and each that carries the craft on.
        from .test_craft import CRAFT_PROFILE, craft_turns

        state = crafter()
        state.combatants.append(make_combatant(3, q=3, r=2, facing=3))
        for turns_done in (0, 1):
            with self.subTest(turns_done=turns_done):
                named = [
                    candidate.target_id
                    for candidate in policy.choose_option(
                        state, state.by_id(1), CRAFT_PROFILE.magic, every_target=True
                    ).candidates
                    if candidate.spell_key == standing_key
                    and not candidate.push_mana
                    and not candidate.borrow
                ]
                self.assertCountEqual(named, [2, 3])
                choose_craft(state, "scorch", 2, target=2)
                craft_turns(state, 1)

    def test_craft_fixes_push_and_borrow_at_the_start(self):
        from .test_craft import (
            CRAFT_PROFILE,
            choose_craft,
            craft,
            craft_candidate,
            crafter,
            run_turn,
            standing_craft,
        )

        self.assertEqual(
            ruling("craft_fixes_push_and_borrow_at_the_start").value,
            "fixed when the craft begins",
        )
        state = crafter()
        caster = choose_craft(state, "scorch", 2, push=1, borrow=True)
        craft(state)
        # A later craft action takes neither from the turn's choice.
        choose_craft(state, "scorch", 2, push=3, borrow=False)
        craft(state)
        begun = standing_craft(caster)
        self.assertEqual((begun.push_mana, begun.borrow), (1, True))
        # Two of its four turns in, the craft has gathered 1 of the 3 mana
        # it began with; the 5 the later choice names would have brought 2.
        self.assertEqual(caster.mana, 10 - 1)
        # A choice that names another push or another borrowing is refused
        # where it is recorded, and the craft stands as it began.
        state = crafter()
        caster = state.by_id(1)
        run_turn(state, craft_candidate("scorch", 3, push=1))
        for differing in (
            craft_candidate("scorch", 3, push=2),
            craft_candidate("scorch", 3, push=1, borrow=True),
        ):
            with self.subTest(push=differing.push_mana, borrow=differing.borrow):
                with self.assertRaisesRegex(ValueError, "carried on as it began"):
                    run_turn(state, differing)
                standing = standing_craft(caster)
                self.assertEqual(
                    (standing.push_mana, standing.borrow, standing.turns_done),
                    (1, False, 1),
                )
        # The menu offers the craft that stands as it began and no other
        # way: one continuation, carrying its push and its borrowing, with
        # no pushed or borrowing variant beside it.
        on_offer = [
            (candidate.spell_key, candidate.push_mana, candidate.borrow)
            for candidate in policy.choose_option(
                state, caster, CRAFT_PROFILE.magic
            ).candidates
            if candidate.letter == actions.CRAFT_OPTION
        ]
        self.assertEqual(on_offer, [(craft_candidate("scorch", 3).spell_key, 1, False)])

    def test_craft_hit_is_damage_that_lands(self):
        from tarmar_engine.state import BODY_POOL, FATIGUE_POOL, WeaponState

        from .test_cast_pieces import runner_on
        from .test_craft_broken import (
            BROKEN_PROFILE,
            KEEPS,
            beside,
            concentration_rolls,
            hit,
        )

        self.assertEqual(
            ruling("craft_hit_is_damage_that_lands").value, "damage past the armour"
        )
        # A weapon's blow, a bare-handed one and a spell that land each
        # force the roll, whichever pool the damage comes off: Fire Missile
        # is aimed and takes Fatigue, Wound is not and takes Body alone.
        spell_dice = {
            "fire_missile": [[2, 2, 2], [2, 2, 2], [4]],
            "wound": [[2, 2, 2], [4]],
        }
        for blow in ("weapon", "bare hands", *spell_dice):
            with self.subTest(blow=blow):
                state = beside()
                caster, enemy = state.by_id(1), state.by_id(2)
                fatigue, body = caster.fatigue, caster.body
                if blow in spell_dice:
                    enemy.spells = [blow]
                    enemy.spell_skill_levels = {blow: 2}
                    enemy.mana = 5
                    enemy.chosen_spell = blow
                    enemy.chosen_target = caster.combatant_id
                    turn_runner, events = runner_on(
                        state, [*spell_dice[blow], KEEPS], BROKEN_PROFILE
                    )
                    turn_runner.cast_spell(enemy)
                    # The one spell lands on Body and leaves Fatigue whole;
                    # the other, the reverse.
                    on_body = spells.get_spell(blow).damage_pool == BODY_POOL
                    self.assertEqual(on_body, blow == "wound")
                    self.assertEqual(caster.fatigue, fatigue - (0 if on_body else 4))
                    self.assertEqual(caster.body, body - (4 if on_body else 0))
                else:
                    if blow == "bare hands":
                        enemy.weapon = WeaponState()
                    turn_runner, events = runner_on(
                        state, [[19], [6, 6], KEEPS], BROKEN_PROFILE
                    )
                    turn_runner.resolve_attack(enemy, caster, ranged=False)
                (damage,) = [
                    event for event in events if event["event_type"] == "damage"
                ]
                self.assertGreater(damage["payload"]["net"], 0)
                (roll,) = concentration_rolls(events)
                # Made once the damage is applied.
                self.assertGreater(roll["sequence"], damage["sequence"])
        # A single point past the armour is a hit; a blow stopped entirely
        # is none.
        for net, rolls in ((1, 1), (0, 0)):
            with self.subTest(net=net):
                events, _turn_runner = hit(beside(), net=net)
                self.assertEqual(len(concentration_rolls(events)), rolls)
        # A hit that leaves the caster down forces none: the craft is
        # already lost to the fall.
        state = beside(fatigue=1)
        events, _turn_runner = hit(state, net=1)
        self.assertFalse(state.by_id(1).conscious)
        self.assertEqual(concentration_rolls(events), [])
        # A cost the caster pays from a pool of their own is no damage.
        state = beside()
        turn_runner, events = runner_on(state, (), BROKEN_PROFILE)
        turn_runner.apply_pool_cost(state.by_id(1), FATIGUE_POOL, 1, "running")
        self.assertEqual(concentration_rolls(events), [])

    def test_interruption_takes_the_injury_band(self):
        from .test_cast_pieces import runner_on
        from .test_counterspell import CASTER_LOW, DEFENDER_HIGH
        from .test_craft import STEADY, choose_craft, crafter, steady_craft
        from .test_craft_broken import (
            BROKEN_PROFILE,
            HOLDS_OUTRIGHT,
            KEEPS,
            beside,
            concentration_rolls,
            grapple,
            hit,
        )
        from .test_craft_completion import COMPLETION_PROFILE, countered, whole_craft
        from .test_engine import events_of_type
        from .test_true_cast import AIM_MISSES, CAST_SUCCEEDS

        self.assertEqual(
            ruling("interruption_takes_the_injury_band").value,
            "injury band, read after the hit",
        )
        # Unhurt before the hit, and in the band once its damage is applied:
        # the roll takes the band the hit brought on.
        state = steady_craft(fatigue=22)
        caster = state.by_id(1)
        self.assertEqual(BROKEN_PROFILE.reactions.injury_penalty(caster), 0)
        unhurt_events, _turn_runner = hit(steady_craft(), [KEEPS])
        events, _turn_runner = hit(state, [KEEPS])
        band = BROKEN_PROFILE.reactions.injury_penalty(caster)
        self.assertGreater(band, 0)
        (unhurt_roll,) = concentration_rolls(unhurt_events)
        (roll,) = concentration_rolls(events)
        self.assertEqual(
            roll["payload"]["target_number"],
            unhurt_roll["payload"]["target_number"] - band,
        )
        # The one thing that puts a crafting caster off-balance, a grapple
        # that takes hold on a natural 20, ends the craft: no roll is left
        # for the penalty to reach.
        state = beside()
        caster = state.by_id(1)
        grapple(state, [HOLDS_OUTRIGHT])
        self.assertTrue(caster.off_balance)
        self.assertIsNone(caster.crafting)
        # A penalty owed as a craft begins is spent by the action that
        # begins it, which rolls nothing.
        state = crafter(off_balance=True)
        caster = choose_craft(state, **STEADY)
        turn_runner, events = runner_on(state, (), BROKEN_PROFILE)
        turn_runner.execute_action(caster)
        self.assertIsNotNone(caster.crafting)
        self.assertFalse(caster.off_balance)
        self.assertEqual(events_of_type(events, "roll"), [])
        # The working's own roll takes the band as it stands when the
        # working goes off, and so does its side of a counter that meets it.
        for hurt in (False, True):
            with self.subTest(hurt=hurt):
                state = whole_craft()
                caster = state.by_id(1)
                if hurt:
                    caster.fatigue = caster.max_fatigue // 2
                band = COMPLETION_PROFILE.reactions.injury_penalty(caster)
                self.assertEqual(band > 0, hurt)
                events, _turn_runner = countered(
                    state, [DEFENDER_HIGH, CASTER_LOW, CAST_SUCCEEDS, AIM_MISSES]
                )
                opposed, _defenders, casting = events_of_type(events, "roll")[:3]
                self.assertEqual(
                    (opposed["actor"], opposed["payload"]["purpose"]),
                    (caster.name, "counter"),
                )
                # WIS 12 on each roll, and 2 a level on the working's own.
                self.assertEqual(opposed["payload"]["modifier"], 12 - band)
                self.assertEqual(casting["payload"]["purpose"], "casting")
                self.assertEqual(casting["payload"]["target_number"], 16 - band)
        # The menu forecasts the working's roll the same way: the band and
        # nothing for an off-balance penalty owed, which the craft action
        # will have spent before the working goes off.
        from .test_true_magic_menu import casts, crafts

        hurt = crafter(off_balance=True)
        hurt.by_id(1).fatigue = hurt.by_id(1).max_fatigue // 2
        band = COMPLETION_PROFILE.reactions.injury_penalty(hurt.by_id(1))
        self.assertGreater(band, 0)
        for candidate in crafts(casts(hurt)):
            self.assertIn(
                f": 3d6 ≤ WIS+Knotwork 16 less {band} injury = {16 - band} —",
                candidate.rationale,
            )
            self.assertNotIn("off-balance", candidate.rationale)

    def test_working_runaway_costs_the_mana_gathered(self):
        from tarmar_engine.state import RunawayState

        from .test_craft import (
            STEADY,
            borrowed_craft,
            choose_craft,
            craft,
            craft_true_magic,
            crafter_beside,
            losses,
            standing_craft,
            steady_craft,
        )
        from .test_craft_broken import (
            DEBT_HOLDS,
            RUNAWAY_PROFILE,
            STEADY_KEY,
            UNRAVELS,
            hit,
            interruptions,
        )
        from .test_runaway import anchor
        from .test_true_magic import UNRAVEL

        self.assertEqual(
            ruling("working_runaway_costs_the_mana_gathered").value, "mana gathered"
        )
        whole_mana = STEADY["tier"] + STEADY["push"]
        for turns in (2, 3):
            with self.subTest(turns=turns):
                state = steady_craft(turns)
                caster = state.by_id(1)
                gathered = craft_true_magic().gathered(standing_craft(caster))
                self.assertLess(gathered, whole_mana)
                hit(state, [UNRAVELS], RUNAWAY_PROFILE)
                self.assertEqual(
                    caster.runaway,
                    RunawayState(spell_key=STEADY_KEY, original_cost=gathered),
                )
        # Borrowed mana is gathered mana: the Runaway of a craft that paid
        # one share and borrowed one feeds on both.
        state = borrowed_craft()
        caster = state.by_id(1)
        hit(state, [UNRAVELS, DEBT_HOLDS], RUNAWAY_PROFILE)
        self.assertEqual(
            caster.runaway, RunawayState(spell_key=STEADY_KEY, original_cost=2)
        )
        # Anchored, it simply stops: a working is no continuing spell.
        anchor(state, 1, [[2, 2]], RUNAWAY_PROFILE)
        self.assertIsNone(caster.runaway)
        self.assertEqual(caster.active_spells, [])
        # A craft that has gathered nothing has nothing to run away with:
        # its working is lost on the same band, and no Runaway starts.
        state = crafter_beside(wisdom=6)
        caster = choose_craft(state, "scorch", 1)
        craft(state)
        self.assertEqual(craft_true_magic().gathered(standing_craft(caster)), 0)
        events, _turn_runner = hit(state, [UNRAVELS], RUNAWAY_PROFILE)
        (named,) = interruptions(events)
        self.assertEqual((named["band"], named["runaway"]), (UNRAVEL.key, False))
        self.assertEqual([lost["ending"] for lost in losses(events)], ["interrupted"])
        self.assertIsNone(caster.runaway)
        self.assertIsNone(caster.crafting)

    def test_what_else_breaks_a_craft(self):
        from tarmar_engine.magic import CastingEnding
        from tarmar_engine.state import FATIGUE_POOL, WeaponState

        from .test_cast_pieces import runner_on
        from .test_craft import (
            craft,
            craft_actions,
            losses,
            standing_craft,
        )
        from .test_craft_broken import (
            BROKEN_PROFILE,
            HOLDS,
            SLIPS,
            beside,
            concentration_rolls,
            grapple,
            knock_prone,
        )

        value = ruling("what_else_breaks_a_craft").value
        self.assertEqual(
            value,
            {
                "grapple": CastingEnding.GRAPPLED.value,
                "hand-to-hand, weapon in hand": None,
                "fall": None,
                "unconsciousness": CastingEnding.UNCONSCIOUS.value,
            },
        )

        def endings(events) -> list[str]:
            return [lost["ending"] for lost in losses(events)]

        # A grapple that takes hold ends the working, and no roll is made
        # to keep it.
        state = beside()
        events = grapple(state, [HOLDS])
        self.assertEqual(endings(events), [value["grapple"]])
        self.assertEqual(concentration_rolls(events), [])
        # An enemy in hand-to-hand with a caster who has a weapon in hand:
        # nothing is refused, and the craft action drops the weapon, free,
        # and the working goes on (Spencer's rulings of 2026-12-08,
        # tarmar-engine #116), with no roll made.
        state = beside()
        self.assertEqual(endings(grapple(state, [SLIPS])), [])
        turn_runner, events = runner_on(state, (), BROKEN_PROFILE)
        self.assertFalse(
            turn_runner._cast_blocked(state.by_id(1), spells.get_spell("heal"))
        )
        events = craft(state, BROKEN_PROFILE)
        self.assertIsNone(value["hand-to-hand, weapon in hand"])
        self.assertEqual(endings(events), [])
        self.assertEqual(concentration_rolls(events), [])
        self.assertTrue(
            any(
                event["payload"].get(engine.DROPPED_TO_CRAFT)
                for event in events
                if event["event_type"] == "status"
            )
        )
        self.assertEqual(len(craft_actions(events)), 1)

        def offered(state) -> policy.Decision:
            return policy.choose_option(state, state.by_id(1), BROKEN_PROFILE.magic)

        def names(decision: policy.Decision) -> list[str]:
            return [candidate.name for candidate in decision.candidates]

        continuation = "CRAFT WORKING Scorch (tier 2) (PUSH 2 MANA)"
        # When the enemy closed after the caster's craft action instead, the
        # craft stands into the next turn, whose menu offers the
        # continuation, weapon in hand or not.
        state = beside()
        grapple(state, [SLIPS])
        self.assertIn(continuation, names(offered(state)))
        # With empty hands the caster crafts on too, and is offered the
        # continuation.
        state = beside(weapon=WeaponState())
        grapple(state, [SLIPS])
        self.assertEqual(state.by_id(1).hth_with, [2])
        self.assertIn(continuation, names(offered(state)))
        self.assertEqual(endings(craft(state, BROKEN_PROFILE)), [])
        self.assertEqual(standing_craft(state.by_id(1)).turns_done, 3)
        # A fall ends nothing: a caster knocked prone keeps the craft, is
        # offered the continuation beside STAND UP, and their craft action
        # goes on.
        state = beside()
        self.assertIsNone(value["fall"])
        self.assertEqual(endings(knock_prone(state)), [])
        self.assertIsNotNone(state.by_id(1).crafting)
        self.assertEqual(names(offered(state)), ["STAND UP", continuation])
        events = craft(state, BROKEN_PROFILE)
        self.assertEqual(endings(events), [])
        self.assertEqual(len(craft_actions(events)), 1)
        # Unconsciousness ends it.
        state = beside()
        turn_runner, events = runner_on(state, (), BROKEN_PROFILE)
        turn_runner.apply_pool_cost(state.by_id(1), FATIGUE_POOL, 40, "running")
        self.assertEqual(endings(events), [value["unconsciousness"]])
        self.assertEqual(concentration_rolls(events), [])

    def test_working_goes_off_after_the_actions(self):
        from .test_counterspell import CASTER_LOW, DEFENDER_HIGH
        from .test_craft import craft_actions, losses, steady_craft
        from .test_craft_broken import ATTACK, KEEPS, SNAGS, STRIKES, beside
        from .test_craft_completion import COUNTER, completions, defended, turn
        from .test_engine import roll_purposes
        from .test_magic import status_payloads
        from .test_true_cast import CAST_SUCCEEDS, CONTROL_STOPS

        self.assertEqual(
            ruling("working_goes_off_after_the_actions").value,
            "end of the Actions phase",
        )

        def last_turn_struck(faces) -> list[dict]:
            """The faster caster takes the craft's last turn, and the slower
            enemy beside them then strikes."""
            return turn(
                beside(3),
                [*STRIKES, *faces],
                enemy_choice=ATTACK,
                enemy_dexterity=10,
            )

        # The enemy's hit lands on a craft still standing, its every share
        # gathered, and can break it: the working had not gone off in its
        # caster's own action.
        events = last_turn_struck([SNAGS])
        self.assertEqual(craft_actions(events)[0]["turn"], 4)
        (interrupted,) = status_payloads(events, "craft_interrupted")
        self.assertEqual((interrupted["gathered"], interrupted["held"]), (4, False))
        self.assertEqual([lost["ending"] for lost in losses(events)], ["interrupted"])
        self.assertEqual(completions(events), [])
        self.assertNotIn("casting", roll_purposes(events))
        # Kept through the hit, the working goes off after it, in the same
        # phase.
        events = last_turn_struck([KEEPS, CAST_SUCCEEDS, CONTROL_STOPS])
        (struck,) = [event for event in events if event["event_type"] == "damage"]
        (completed,) = completions(events)
        self.assertEqual(struck["payload"]["target"], 1)
        self.assertLess(struck["sequence"], completed["sequence"])
        self.assertEqual((struck["phase"], completed["phase"]), (5, 5))
        # It goes off before the counters no spell met lapse: one declared
        # against its caster this turn meets it.
        events = turn(
            defended(steady_craft(3)),
            [CASTER_LOW, DEFENDER_HIGH],
            enemy_choice=COUNTER,
        )
        self.assertEqual([lost["ending"] for lost in losses(events)], ["countered"])
        self.assertEqual(status_payloads(events, "counter_lapsed"), [])

    def test_failed_working_keeps_its_mana(self):
        from tarmar_engine.magic import CastingEnding

        from .test_craft import DEBT_HOLDS
        from .test_craft_completion import (
            COMPLETION_DRAINS,
            complete,
            completions,
            whole_borrowed,
        )
        from .test_engine import roll_purposes
        from .test_true_cast import CAST_FAILS_MANA_KEPT, CAST_FAILS_MANA_LOST, drains

        self.assertEqual(
            ruling("failed_working_keeps_its_mana").value, "shares handed back"
        )
        # One share paid and three borrowed: a failure that keeps the mana
        # hands back all four, and nothing more is owed.
        state = whole_borrowed()
        caster = state.by_id(1)
        self.assertEqual((caster.mana, caster.debt), (0, 3))
        events, _turn_runner = complete(state, [CAST_FAILS_MANA_KEPT])
        self.assertEqual((caster.mana, caster.debt), (1, 0))
        payload = completions(events)[0]["payload"]
        self.assertEqual((payload["mana_returned"], payload["debt_returned"]), (1, 3))
        self.assertEqual(drains(events), [])
        self.assertEqual(roll_purposes(events), ["casting"])
        # On a total that loses the mana the shares stay spent, the debt
        # stays owed and rolled for, and the working is drained as failed.
        state = whole_borrowed()
        caster = state.by_id(1)
        events, _turn_runner = complete(state, [CAST_FAILS_MANA_LOST, DEBT_HOLDS])
        self.assertEqual((caster.mana, caster.debt), (0, 3))
        self.assertNotIn("mana_returned", completions(events)[0]["payload"])
        self.assertEqual(roll_purposes(events), ["casting", "debt"])
        self.assertEqual(
            [drain["cost"] for drain in drains(events)],
            [4 * COMPLETION_DRAINS[CastingEnding.FAILED]],
        )

    def test_drain_counts_the_whole_working(self):
        from .test_craft import DEBT_HOLDS
        from .test_craft_completion import (
            CAST_KEEN,
            DRAIN_PER_MANA,
            SCORCH_DICE,
            STEADY_MANA,
            complete,
            steps,
            whole_borrowed,
            whole_craft,
        )
        from .test_true_cast import (
            AIM_HITS,
            AIM_MISSES,
            CAST_SUCCEEDS,
            CONTROL_HELD,
            DAMAGE,
            cast,
            choose,
            drains,
            true_mage,
        )

        self.assertEqual(
            ruling("drain_counts_the_whole_working").value,
            {"working": "whole mana", "catalog spell": "pushed mana"},
        )
        # Tier 2 pushed by 2, three of its four points borrowed, and a tier
        # that hands a point back: the drain counts all four, and comes
        # last, after the debt roll.
        state = whole_borrowed()
        events, _turn_runner = complete(
            state, [CAST_KEEN, CONTROL_HELD, AIM_HITS, SCORCH_DICE, DEBT_HOLDS]
        )
        self.assertEqual(
            [drain["cost"] for drain in drains(events)], [STEADY_MANA * DRAIN_PER_MANA]
        )
        self.assertEqual(steps(events)[-3:], ["debt", "debt_roll", "drain"])
        # The tier's point went to the debt, which the drain does not count
        # less for.
        caster = state.by_id(1)
        self.assertEqual((caster.mana, caster.debt), (0, 2))
        # A working that misses its aim still owes it.
        events, _turn_runner = complete(whole_craft(), [CAST_SUCCEEDS, AIM_MISSES])
        self.assertEqual([drain["cost"] for drain in drains(events)], [DRAIN_PER_MANA])
        # A True cast of a catalog spell is drained for its pushed mana
        # alone: unpushed, for nothing.
        for push, drained in ((0, []), (1, [DRAIN_PER_MANA])):
            with self.subTest(push=push):
                state = true_mage()
                choose(state, "fire_missile", push=push)
                faces = [CAST_SUCCEEDS, *([CONTROL_HELD] if push else []), AIM_HITS]
                events = cast(state, [*faces, DAMAGE])
                self.assertEqual([drain["cost"] for drain in drains(events)], drained)
        # The menu names the same drains: a working's for its whole mana,
        # pushed mana included, and a True cast's for its pushed mana alone.
        from .test_craft import crafter, working_key
        from .test_true_magic_menu import menu

        def drain_named(spell_key: str, push: int, *, true_cast: bool) -> str:
            (candidate,) = (
                candidate
                for candidate in menu(crafter()).candidates
                if (candidate.spell_key, candidate.push_mana, candidate.true_cast)
                == (spell_key, push, true_cast)
                and not candidate.borrow
            )
            _before, drains_it, drain = candidate.rationale.partition("; drains ")
            return drain.partition(" ")[0] if drains_it else ""

        scorch = working_key("scorch", 2)
        self.assertEqual(
            drain_named(scorch, 0, true_cast=False), str(2 * DRAIN_PER_MANA)
        )
        self.assertEqual(
            drain_named(scorch, 3, true_cast=False), str(5 * DRAIN_PER_MANA)
        )
        self.assertEqual(drain_named("fire_missile", 0, true_cast=True), "")
        self.assertEqual(
            drain_named("fire_missile", 3, true_cast=True), str(3 * DRAIN_PER_MANA)
        )

    def test_healing_working_names_its_figure(self):
        from tarmar_engine.state import FATIGUE_POOL

        from .test_cast_pieces import runner_on
        from .test_craft_completion import COMPLETION_PROFILE, complete, healing
        from .test_engine import roll_purposes
        from .test_magic import status_payloads
        from .test_true_cast import CAST_SUCCEEDS

        self.assertEqual(
            ruling("healing_working_names_its_figure").value,
            "the caster or a living teammate",
        )

        def healed_by_naming(target, **teammate) -> tuple[list[int], dict]:
            state = healing(target, **teammate)
            events, _turn_runner = complete(state, [CAST_SUCCEEDS, [6]])
            self.assertEqual(roll_purposes(events), ["casting", "healing"])
            (healed,) = status_payloads(events, "healed")
            return [state.by_id(figure).fatigue for figure in (1, 2, 3)], healed

        # The caster is down 10 Fatigue, the enemy 20 and the teammate 30.
        fatigue, healed = healed_by_naming(3)
        self.assertEqual(fatigue, [30, 20, 16])
        self.assertEqual(healed, {"healed": 6, FATIGUE_POOL: 16, "target": 3})
        # An enemy named, a dead teammate or no one: the caster is healed,
        # never the nearest enemy.
        for target, teammate in ((2, {}), (3, {"alive": False}), (None, {})):
            with self.subTest(target=target, teammate=teammate):
                fatigue, healed = healed_by_naming(target, **teammate)
                self.assertEqual(fatigue, [36, 20, 10])
                self.assertNotIn("target", healed)
        # A teammate who is down is healed, and wakes.
        state = healing(3, conscious=False, fatigue=-4)
        complete(state, [CAST_SUCCEEDS, [6]])
        self.assertEqual(state.by_id(3).fatigue, 2)
        self.assertTrue(state.by_id(3).conscious)
        # The teammate stands two hexes off. A Heal of the catalog's, which
        # reaches only one beside the caster, is refused and heals nobody.
        state = healing(3)
        caster = state.by_id(1)
        caster.crafting = None
        caster.chosen_spell = "heal"
        caster.chosen_target = 3
        turn_runner, events = runner_on(state, (), COMPLETION_PROFILE)
        turn_runner.cast_spell(caster)
        self.assertEqual(events[0]["payload"]["target_refused"], 3)
        self.assertEqual(
            [state.by_id(figure).fatigue for figure in (1, 2, 3)], [30, 20, 10]
        )
        # The menu offers a healing working at those figures and no other:
        # the caster, and for a player each living teammate, conscious or
        # not; never an enemy, and never the dead.
        from .test_craft import working_key
        from .test_true_magic_menu import casts, three_sided

        def named(**keywords) -> list:
            return [
                candidate.target_id
                for candidate in casts(sides, **keywords)
                if candidate.spell_key == working_key("salve", 1)
            ]

        sides = three_sided()
        self.assertFalse(sides.by_id(3).conscious)
        self.assertEqual(named(), [1])
        self.assertEqual(named(every_target=True), [1, 3])
        sides.by_id(3).alive = False
        self.assertEqual(named(every_target=True), [1])

    def test_narrated_working_rolls_its_tier(self):
        from .test_craft import choose_craft, craft, crafter, working_key
        from .test_craft_completion import DRAIN_PER_MANA, complete, omen
        from .test_engine import roll_purposes
        from .test_magic import status_payloads
        from .test_true_cast import CAST_SUCCEEDS, drains

        self.assertEqual(
            ruling("narrated_working_rolls_its_tier").value,
            "the effect's dice at the tier, reported and not applied",
        )
        # The Omen rolls 3d4-1 a tier. It makes its roll and the roll of its
        # dice, no aim roll, and reports the total with the figure named.
        for tier, dice, faces, magnitude in (
            (1, "3d4-1", [4, 3, 2], 8),
            (2, "6d4-2", [4, 3, 2, 1, 1, 1], 10),
        ):
            with self.subTest(tier=tier):
                state = omen(tier=tier)
                target = state.by_id(2)
                events, _turn_runner = complete(state, [CAST_SUCCEEDS, faces])
                self.assertEqual(
                    roll_purposes(events), ["casting", "working magnitude"]
                )
                self.assertEqual(
                    [event["payload"]["specification"] for event in events[:3:2]],
                    ["3d6", dice],
                )
                self.assertEqual(
                    status_payloads(events, "working_effect"),
                    [
                        {
                            "working_effect": "omen",
                            "tier": tier,
                            "narrated": True,
                            "target": 2,
                            "magnitude": magnitude,
                        }
                    ],
                )
                # Nothing is applied, and the tier's drain is owed.
                self.assertEqual((target.fatigue, target.body), (40, 27))
                self.assertEqual(
                    [drain["cost"] for drain in drains(events)], [tier * DRAIN_PER_MANA]
                )
        # The figure named is passed through as given, no one included: no
        # other is chosen in its place.
        events, _turn_runner = complete(omen(None), [CAST_SUCCEEDS])
        self.assertIsNone(status_payloads(events, "working_effect")[0]["target"])
        # It cannot be pushed, and only a figure it was named for crafts it.
        for push, granted in ((1, True), (0, False)):
            with self.subTest(push=push, granted=granted):
                key = working_key("omen", 1)
                state = crafter(granted_workings=[key] if granted else [])
                choose_craft(state, "omen", 1, push=push)
                with self.assertRaises(ValueError):
                    craft(state)
                self.assertIsNone(state.by_id(1).crafting)

    def test_pushed_working_makes_one_control_roll(self):
        from .test_craft import STEADY, choose_craft, craft, crafter, steady_craft
        from .test_craft_broken import KEEPS, concentration_rolls, hit
        from .test_craft_completion import SCORCH_DICE, complete, whole_steady
        from .test_engine import roll_purposes
        from .test_true_cast import (
            AIM_HITS,
            CAST_FAILS_MANA_LOST,
            CAST_SUCCEEDS,
            CONTROL_HELD,
        )

        self.assertEqual(
            ruling("pushed_working_makes_one_control_roll").value,
            "once, when the working goes off",
        )
        # No craft turn of the pushed working makes one.
        state = crafter()
        choose_craft(state, **STEADY)
        for _turn in range(4):
            self.assertEqual(roll_purposes(craft(state)), [])
        # It makes one as it goes off, after its own roll succeeds.
        events, _turn_runner = complete(
            state, [CAST_SUCCEEDS, CONTROL_HELD, AIM_HITS, SCORCH_DICE]
        )
        self.assertEqual(
            roll_purposes(events), ["casting", "control", "spell aim", "spell damage"]
        )
        # A roll that fails makes none.
        events, _turn_runner = complete(whole_steady(), [CAST_FAILS_MANA_LOST])
        self.assertEqual(roll_purposes(events), ["casting"])
        # The roll to keep the working through a hit is another roll, and
        # its penalty of 2 a point counts the pushed shares gathered: three
        # turns in, three points, of which the tier's own are fewer.
        events, _turn_runner = hit(steady_craft(3), [KEEPS])
        self.assertNotIn("control", roll_purposes(events))
        (kept,) = concentration_rolls(events)
        self.assertEqual(kept["payload"]["target_number"], 12 - 2 * 3)

    def test_craft_borrows_share_by_share(self):
        from tarmar_engine.magic import CastingEnding

        from .test_craft import (
            DEBT_HOLDS,
            STEADY,
            borrowed_craft,
            choose_craft,
            craft,
            crafter,
            lose,
        )
        from .test_craft_completion import (
            SCORCH_DICE,
            complete,
            whole_borrowed,
        )
        from .test_engine import roll_purposes
        from .test_true_cast import (
            AIM_HITS,
            CAST_FAILS_MANA_KEPT,
            CAST_SUCCEEDS,
            CONTROL_HELD,
        )

        self.assertEqual(
            ruling("craft_borrows_share_by_share").value,
            "one debt roll, when the craft ends",
        )
        # The debt cap of 4 is checked against the whole shortfall when the
        # craft begins: 4 mana on a purse of 1 would borrow 3.
        state = crafter(mana=1, debt=2)
        choose_craft(state, **STEADY, borrow=True)
        with self.assertRaisesRegex(ValueError, "debt cap"):
            craft(state)
        # Each share's shortfall joins the debt as that share falls due,
        # and no craft turn rolls for it.
        state = crafter(mana=1)
        caster = choose_craft(state, **STEADY, borrow=True)
        debts = []
        for _turn in range(4):
            self.assertEqual(roll_purposes(craft(state)), [])
            debts.append(caster.debt)
        self.assertEqual(debts, [0, 1, 2, 3])
        # One debt roll when the working goes off.
        events, _turn_runner = complete(
            state, [CAST_SUCCEEDS, CONTROL_HELD, AIM_HITS, SCORCH_DICE, DEBT_HOLDS]
        )
        self.assertEqual(roll_purposes(events).count("debt"), 1)
        # None on a failure that keeps the mana: the borrowed shares come
        # off the debt again.
        state = whole_borrowed()
        events, _turn_runner = complete(state, [CAST_FAILS_MANA_KEPT])
        self.assertNotIn("debt", roll_purposes(events))
        self.assertEqual(state.by_id(1).debt, 0)
        # One when the craft is lost, unless its caster is no longer active.
        for conscious, rolls in ((True, ["debt"]), (False, [])):
            with self.subTest(conscious=conscious):
                state = borrowed_craft()
                state.by_id(1).conscious = conscious
                events, _crafts_ended = lose(
                    state, CastingEnding.ABANDONED, [DEBT_HOLDS]
                )
                self.assertEqual(roll_purposes(events), rolls)
                self.assertEqual(state.by_id(1).debt, 1)

    def test_true_cast_familiarity(self):
        from .test_counterspell import FAMILIARITY_RULES
        from .test_craft_completion import working_opposed
        from .test_true_cast import KNOTWORK_LEVEL, true_cast_opposed
        from .test_true_magic import example_true_magic_rules, versed

        self.assertEqual(
            ruling("true_cast_familiarity").value,
            {
                "working": "true level",
                "true cast, no level in the spell": "true level",
                "true cast, a level in the spell": "spell level",
            },
        )
        caster = versed({"fire_missile": 4})
        fire_missile = spells.get_spell("fire_missile")
        water_missile = spells.get_spell("water_missile")
        working = example_true_magic_rules().working("scorch", 3)

        def familiarity(
            spell: spells.Spell, true_level: int, *, true_cast: bool
        ) -> int:
            return FAMILIARITY_RULES.caster_familiarity(
                caster, spell, true_level, true_cast=true_cast
            )

        self.assertEqual(familiarity(working, 6, true_cast=True), 6)
        self.assertEqual(familiarity(water_missile, 6, true_cast=True), 6)
        # A level held stands, above the True level or below it: the
        # anomaly the reading records.
        self.assertEqual(familiarity(fire_missile, 6, true_cast=True), 4)
        self.assertEqual(familiarity(fire_missile, 2, true_cast=True), 4)
        # A cast that is no True cast never adds the True level.
        self.assertEqual(familiarity(water_missile, 6, true_cast=False), 0)
        # The opposed roll is where it is read: a True cast in an element
        # never studied, and a working going off.
        cast_result, _modifiers = true_cast_opposed(
            [[1, 1], [8, 8]], {"fire_missile": 4}, spell="water_missile"
        )
        self.assertEqual(cast_result["caster_familiarity"], KNOTWORK_LEVEL)
        working_result, _modifiers = working_opposed()
        self.assertEqual(working_result["caster_familiarity"], KNOTWORK_LEVEL)

    def test_working_is_countered_when_it_goes_off(self):
        from .test_counterspell import CASTER_LOW, DEFENDER_HIGH
        from .test_craft import losses, steady_craft
        from .test_craft_completion import (
            COUNTER,
            STEADY_MANA,
            completions,
            defended,
            turn,
        )
        from .test_engine import roll_purposes
        from .test_magic import status_payloads

        self.assertEqual(
            ruling("working_is_countered_when_it_goes_off").value, "when it goes off"
        )
        # Declared on an earlier craft turn, a counter meets no cast: no
        # opposed roll is made, the counter lapses spent, the craft goes on.
        state = defended(steady_craft(2))
        events = turn(state, [], enemy_choice=COUNTER)
        self.assertNotIn("counter", roll_purposes(events))
        (lapsed,) = status_payloads(events, "counter_lapsed")
        self.assertEqual(lapsed["mana"], 3)
        self.assertEqual(state.by_id(2).mana, 6 - 3)
        self.assertIsNotNone(state.by_id(1).crafting)
        self.assertEqual(losses(events), [])
        # Declared on the last craft turn, it meets the working as it goes
        # off, before its roll, against the working's whole mana.
        state = defended(steady_craft(3))
        events = turn(state, [CASTER_LOW, DEFENDER_HIGH], enemy_choice=COUNTER)
        self.assertNotIn("casting", roll_purposes(events))
        (result,) = status_payloads(events, "counter_result")
        # The example rules buy 1 for each 2 mana: 2 for the working's 4.
        self.assertEqual(result["caster_bonus"], 2)
        # Countered, it is lost and leaves nothing to press again.
        (lost,) = losses(events)
        self.assertEqual(
            (lost["ending"], lost["mana_spent"]), ("countered", STEADY_MANA)
        )
        caster = state.by_id(1)
        self.assertIsNone(caster.contest)
        self.assertIsNone(caster.crafting)
        self.assertEqual(status_payloads(events, "spell_countered"), [])
        self.assertEqual(completions(events), [])

    def test_ai_crafts_up_to_its_cap(self):
        from tarmar_engine import actions

        from .test_craft import TIER_CAP, craft_rules
        from .test_true_magic import SCORCH
        from .test_true_magic_menu import crafts, empty_handed, menu, tiers_of

        self.assertEqual(
            ruling("ai_crafts_up_to_its_cap").value,
            "any tier from 1 to its cap, never pushed, never borrowing",
        )
        # 2 mana short of the cap: what the AI weighs is each tier its mana
        # covers, never pushed and never borrowing.
        candidates = menu(empty_handed(mana=TIER_CAP - 2)).candidates
        weighed = [candidate for candidate in candidates if candidate.score]
        self.assertEqual(tiers_of(crafts(weighed)), [1, 2])
        self.assertEqual(
            {(candidate.push_mana, candidate.borrow) for candidate in weighed},
            {(0, False)},
        )
        self.assertFalse(any(candidate.true_cast for candidate in weighed))
        # The pushed and borrowing variants, and the True casts, are there
        # for a player.
        for_a_player = [candidate for candidate in candidates if not candidate.score]
        self.assertTrue(any(candidate.push_mana for candidate in crafts(for_a_player)))
        self.assertEqual(
            tiers_of(
                [candidate for candidate in crafts(for_a_player) if candidate.borrow]
            ),
            [1, 2, 3, 4],
        )
        self.assertTrue(any(candidate.true_cast for candidate in for_a_player))
        # The cap is a ceiling, not the one tier it crafts at: where every
        # tier scores alike it takes the first, and where a higher tier
        # scores more (armour stops less of it a turn) it goes up to the cap
        # and no further.
        chosen = menu(empty_handed()).chosen
        self.assertEqual(
            (chosen.letter, tiers_of([chosen])), (actions.CRAFT_OPTION, [1])
        )
        maul = replace(SCORCH, key="maul", label="Maul", ignores_armour=False)
        armoured = empty_handed()
        armoured.by_id(2).stops = 3
        offered = menu(armoured, craft_rules(effects=(maul,)))
        self.assertEqual(tiers_of([offered.chosen], "maul"), [TIER_CAP])
        self.assertEqual(
            tiers_of(crafts(offered.candidates), "maul"), list(range(1, TIER_CAP + 1))
        )

    def test_ai_crafts_what_it_can_survive(self):
        from .test_craft import craft_rules, crafter, working_key
        from .test_true_magic_menu import casts, crafting, crafts, forecast_of, menu

        entry = ruling("ai_crafts_what_it_can_survive")
        self.assertEqual(entry.authority, TACTIC)
        value = entry.value
        self.assertEqual(
            value,
            {
                "damaging": "forecast / craft turns left",
                "drain to 0 or below": 0.0,
                "healing": 0.0,
                "narrated": 0.0,
                "pushed or borrowing": 0.0,
            },
        )

        def working(candidates, effect: str, tier: int) -> policy.Candidate:
            return next(
                candidate
                for candidate in crafts(candidates)
                if candidate.spell_key == working_key(effect, tier)
            )

        # A tier-2 Scorch takes four craft turns: its forecast over the four
        # left when it begins, and over the two left two turns in.
        begun = working(casts(crafter()), "scorch", 2)
        forecast = forecast_of(begun)
        self.assertEqual(begun.score, policy.round_score(forecast.score / 4))
        standing = working(menu(crafting("scorch", 2, 2)).candidates, "scorch", 2)
        self.assertEqual(standing.forecast, forecast)
        self.assertEqual(standing.score, policy.round_score(forecast.score / 2))
        self.assertGreater(standing.score, begun.score)
        # A craft begun pushed, and one begun borrowing, were a player's:
        # carried on, each scores nothing and forecasts nothing.
        pushed = working(menu(crafting("scorch", 2, 2, push=1)).candidates, "scorch", 2)
        self.assertEqual(pushed.push_mana, 1)
        self.assertEqual(
            (pushed.score, pushed.forecast), (value["pushed or borrowing"], None)
        )
        borrowing = working(
            menu(crafting("scorch", 2, 2, borrow=True)).candidates, "scorch", 2
        )
        self.assertTrue(borrowing.borrow)
        self.assertEqual(
            (borrowing.score, borrowing.forecast), (value["pushed or borrowing"], None)
        )
        # A drain of the whole pool is not survived; one short of it is.
        rules = craft_rules(drain_per_mana=10)
        felled = working(casts(crafter(body=20), rules), "scorch", 2)
        self.assertEqual(felled.score, value["drain to 0 or below"])
        self.assertGreater(
            working(casts(crafter(body=21), rules), "scorch", 2).score, 0
        )
        # A healing and a narrated working, and every variant.
        candidates = menu(crafter(mana=3)).candidates
        self.assertEqual(working(candidates, "salve", 1).score, value["healing"])
        self.assertEqual(working(candidates, "hush", 1).score, value["narrated"])
        variants = [
            candidate
            for candidate in crafts(candidates)
            if candidate.push_mana or candidate.borrow
        ]
        self.assertTrue(any(candidate.push_mana for candidate in variants))
        self.assertTrue(any(candidate.borrow for candidate in variants))
        self.assertEqual(
            {candidate.score for candidate in variants}, {value["pushed or borrowing"]}
        )

    #: The list methods that change a list in place.
    LIST_MUTATORS = frozenset(
        {"append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse"}
    )

    def writes_of(self, attribute: str) -> list[str]:
        """The engine modules that write an attribute of this name: assign
        or delete it or an item of it, or call a list method that changes it
        in place. A field's own declaration is not a write."""

        def names_it(node: ast.AST) -> bool:
            return isinstance(node, ast.Attribute) and node.attr == attribute

        writers: list[str] = []
        package = Path(engine.__file__).resolve().parent
        for module in sorted(package.rglob("*.py")):
            for node in ast.walk(ast.parse(module.read_text())):
                written = (
                    (names_it(node) and not isinstance(node.ctx, ast.Load))
                    or (
                        isinstance(node, ast.Subscript)
                        and not isinstance(node.ctx, ast.Load)
                        and names_it(node.value)
                    )
                    or (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in self.LIST_MUTATORS
                        and names_it(node.func.value)
                    )
                )
                if written:
                    writers.append(module.name)
        return sorted(set(writers))
