"""Per-phase engine tests with scripted and seeded stub rollers.

The engine consumes anything with the ``common.rolling.Roller`` interface;
these tests drive it with a scripted stub (exact faces per roll, for branch
coverage) and a seeded stub (realistic full turns). The end-to-end golden
battle through the real ``Roller`` lives in ``test_services``.
"""

import random
from dataclasses import dataclass
from unittest import TestCase
from unittest.mock import patch

from tarmar_engine import combat_math, engine, policy
from tarmar_engine.state import BODY_POOL, FATIGUE_POOL, BattleState, WeaponState

from .test_state import make_combatant


@dataclass(frozen=True)
class StubRecord:
    purpose: str
    specification: str
    faces: tuple
    modifier: int
    total: int
    target_number: int | None
    outcome: str | None


class ScriptedRoller:
    """Returns scripted faces per roll, in order; then midline defaults."""

    def __init__(self, faces_queue=()):
        self.faces_queue = list(faces_queue)

    def roll(
        self, specification, *, purpose, modifier=0, target_number=None, outcome=None
    ):
        from tarmar_engine.dice import parse_dice_expression

        count, sides, spec_modifier = parse_dice_expression(specification)
        if self.faces_queue:
            faces = tuple(self.faces_queue.pop(0))
        else:
            faces = tuple((sides + 1) // 2 for _ in range(count))
        total_modifier = spec_modifier + modifier
        return StubRecord(
            purpose=purpose,
            specification=specification.strip().lower(),
            faces=faces,
            modifier=total_modifier,
            total=sum(faces) + total_modifier,
            target_number=target_number,
            outcome=outcome,
        )


class PurposeRoller(ScriptedRoller):
    """Scripted faces per roll purpose, so a full turn's other dice cannot
    shift which faces the casting and control rolls get."""

    def __init__(self, faces_by_purpose: dict[str, list[list[int]]]):
        super().__init__()
        self.faces_by_purpose = {
            purpose: list(queue) for purpose, queue in faces_by_purpose.items()
        }

    def roll(
        self, specification, *, purpose, modifier=0, target_number=None, outcome=None
    ):
        queue = self.faces_by_purpose.get(purpose, [])
        self.faces_queue = [queue.pop(0)] if queue else []
        return super().roll(
            specification,
            purpose=purpose,
            modifier=modifier,
            target_number=target_number,
            outcome=outcome,
        )


class SeededStubRoller(ScriptedRoller):
    """Same interface, faces from a private seeded RNG — deterministic turns."""

    def __init__(self, seed):
        super().__init__()
        self.random = random.Random(seed)

    def roll(
        self, specification, *, purpose, modifier=0, target_number=None, outcome=None
    ):
        from tarmar_engine.dice import parse_dice_expression

        count, sides, spec_modifier = parse_dice_expression(specification)
        faces = tuple(self.random.randint(1, sides) for _ in range(count))
        total_modifier = spec_modifier + modifier
        return StubRecord(
            purpose=purpose,
            specification=specification.strip().lower(),
            faces=faces,
            modifier=total_modifier,
            total=sum(faces) + total_modifier,
            target_number=target_number,
            outcome=outcome,
        )


def duel_state(**overrides):
    """Two engaged fighters face to face."""
    first = make_combatant(1, q=0, r=0, facing=0)
    second = make_combatant(2, q=1, r=0, facing=3)
    state = BattleState(arena_radius=6, combatants=[first, second])
    for field, value in overrides.items():
        setattr(state, field, value)
    return state


def run_one_turn(state, roller):
    events = []
    engine.run_turn(state, roller, events.append, policy.choose_option)
    return events


def events_of_type(events, event_type):
    return [event for event in events if event["event_type"] == event_type]


def roll_purposes(events) -> list[str]:
    return [event["payload"]["purpose"] for event in events_of_type(events, "roll")]


def rolls_of(events, purpose: str) -> list[dict]:
    """Each roll event of one purpose in an event stream, in order."""
    return [
        event
        for event in events_of_type(events, "roll")
        if event["payload"]["purpose"] == purpose
    ]


class PhaseStructureTest(TestCase):
    def test_every_turn_emits_all_six_phases_in_order(self):
        events = run_one_turn(duel_state(), SeededStubRoller(1))
        phase_events = events_of_type(events, "phase")
        self.assertEqual(len(phase_events), 6)
        self.assertEqual(
            [event["payload"]["phase_name"] for event in phase_events],
            [name for _number, name in engine.PHASES],
        )
        self.assertEqual(
            [event["phase"] for event in phase_events],
            [number for number, _name in engine.PHASES],
        )

    def test_sequences_are_monotonic_and_unique(self):
        state = duel_state()
        events = run_one_turn(state, SeededStubRoller(2))
        sequences = [event["sequence"] for event in events]
        self.assertEqual(sequences, sorted(sequences))
        self.assertEqual(len(sequences), len(set(sequences)))
        self.assertEqual(state.next_sequence, sequences[-1] + 1)

    def test_turn_number_increments(self):
        state = duel_state()
        run_one_turn(state, SeededStubRoller(3))
        self.assertEqual(state.turn, 1)
        run_one_turn(state, SeededStubRoller(4))
        self.assertEqual(state.turn, 2)


class InitiativeTest(TestCase):
    def test_each_combatant_rolls_own_d6_and_order_follows_totals(self):
        # First rolls 2, second rolls 5 (both DEX 12, +1): the second moves
        # first on the higher total.
        events = []
        state = duel_state()
        runner = engine.TurnRunner(state, ScriptedRoller([[2], [5]]), events.append)
        state.turn += 1
        order = runner.phase_initiative()
        self.assertEqual([combatant.combatant_id for combatant in order], [2, 1])
        initiative_rolls = rolls_of(events, "initiative")
        self.assertEqual(len(initiative_rolls), 2)
        info = events_of_type(events, "info")[0]
        self.assertIn("Movement order", info["message"])

    def test_initiative_roll_carries_the_adjdex_modifier(self):
        # DEX 16 is a +3 modifier: the roll record and event payload must
        # show faces, modifier, and total so the UI renders "d6: [2] +3 = 5".
        state = duel_state()
        state.by_id(1).dexterity = 16
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2], [4]]), events.append)
        runner.phase_initiative()
        first_roll = events_of_type(events, "roll")[0]
        self.assertEqual(first_roll["payload"]["faces"], [2])
        self.assertEqual(first_roll["payload"]["modifier"], 3)
        self.assertEqual(first_roll["payload"]["total"], 5)
        self.assertIn("[2] +3 = 5", first_roll["message"])

    def test_higher_total_beats_higher_face(self):
        # First rolls 5 (+1 = 6); second, DEX 18 (+4), rolls 3 (= 7) and
        # still moves first: the total orders, not the bare die.
        state = duel_state()
        state.by_id(2).dexterity = 18
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[5], [3]]), events.append)
        order = runner.phase_initiative()
        self.assertEqual([combatant.combatant_id for combatant in order], [2, 1])

    def test_initiative_tie_breaks_by_higher_adjdex(self):
        # DEX 12 and DEX 13 are both +1: equal faces tie on total, and the
        # higher adjDEX (13) wins the tie.
        state = duel_state()
        state.by_id(2).dexterity = 13
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[4], [4]]), events.append)
        order = runner.phase_initiative()
        self.assertEqual(order[0].combatant_id, 2)

    def test_full_tie_keeps_stable_order(self):
        # Same face, same DEX: the tie falls through to combatant id.
        state = duel_state()
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[4], [4]]), events.append)
        order = runner.phase_initiative()
        self.assertEqual([combatant.combatant_id for combatant in order], [1, 2])


class RenewSpellsTest(TestCase):
    def test_affordable_spell_is_renewed_and_mana_paid(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.active_spells = ["shield"]
        caster.mana = 3
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_renew_spells()
        self.assertEqual(caster.mana, 2)
        self.assertEqual(caster.active_spells, ["shield"])
        self.assertIn("renews Shield", events_of_type(events, "action")[0]["message"])

    def test_unaffordable_spell_ends(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.active_spells = ["blur"]  # costs 2
        caster.mana = 1
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_renew_spells()
        self.assertEqual(caster.active_spells, [])
        self.assertIn("it ends", events_of_type(events, "status")[0]["message"])


class MovementTest(TestCase):
    def test_distant_fighters_close_and_stop_when_engaged(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=-5, r=0, facing=0),
                make_combatant(2, q=5, r=0, facing=3),
            ],
        )
        events = run_one_turn(state, SeededStubRoller(5))
        movements = events_of_type(events, "movement")
        self.assertTrue(movements)
        first, second = state.by_id(1), state.by_id(2)
        # They ended adjacent (engaged) — never in the same hex.
        self.assertNotEqual(first.position, second.position)
        distance = engine.hexes.distance(first.position, second.position)
        self.assertEqual(distance, 1)

    def test_running_costs_fatigue(self):
        # A lone runner far from a single enemy: chooses MOVE (run) or
        # CHARGE (jog). Force MOVE by scripting the choice.
        state = BattleState(
            arena_radius=10,
            combatants=[
                make_combatant(1, q=-9, r=0, facing=0),
                make_combatant(2, q=9, r=0, facing=3),
            ],
        )
        mover = state.by_id(1)
        mover.chosen_letter = "a"
        mover.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.move_towards_target(mover)
        self.assertEqual(mover.fatigue, mover.max_fatigue - engine.RUN_FATIGUE_COST)
        statuses = events_of_type(events, "status")
        self.assertIn("running", statuses[0]["message"])

    def test_kite_step_opens_distance(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=2, r=0, facing=3),
            ],
        )
        archer = state.by_id(1)
        archer.chosen_letter = "f"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.kite_step(archer)
        self.assertEqual(
            engine.hexes.distance(archer.position, state.by_id(2).position), 3
        )
        self.assertTrue(events_of_type(events, "movement"))


class AttackResolutionTest(TestCase):
    def _attack(self, faces_queue, attacker_overrides=None, defender_overrides=None):
        state = duel_state()
        attacker = state.by_id(1)
        defender = state.by_id(2)
        for field, value in (attacker_overrides or {}).items():
            setattr(attacker, field, value)
        for field, value in (defender_overrides or {}).items():
            setattr(defender, field, value)
        attacker.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(faces_queue), events.append)
        runner.resolve_attack(attacker, defender, ranged=False)
        return state, events

    def test_plain_hit_applies_post_armour_damage(self):
        # d20 = 18 (hit), damage 2d6+1 = [4, 4] + 1 (STR 12, tarmar-rules#4)
        # = 9 minus 2 stops = 7.
        state, events = self._attack(
            [[18], [4, 4]], defender_overrides={"stops": 2, "armour_tier": "Light"}
        )
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 7)
        damage_event = events_of_type(events, "damage")[0]
        self.assertEqual(damage_event["payload"]["net"], 7)
        self.assertEqual(damage_event["payload"]["raw"], 9)
        # The chain names the attack roll and the damage roll.
        roll_sequences = [event["sequence"] for event in events_of_type(events, "roll")]
        self.assertEqual(damage_event["payload"]["chain"], roll_sequences)

    def test_miss_leaves_the_defender_untouched(self):
        state, events = self._attack([[3]])
        self.assertEqual(state.by_id(2).fatigue, state.by_id(2).max_fatigue)
        self.assertEqual(events_of_type(events, "damage"), [])

    def test_natural_twenty_rolls_damage_twice(self):
        # Nat 20, confirm misses (3): critical, two damage rolls; STR 12's +1
        # comes with the first only (tarmar-rules#4).
        state, events = self._attack([[20], [3], [4, 4], [2, 3]])
        purposes = roll_purposes(events)
        self.assertEqual(purposes, ["attack", "confirm", "damage", "damage"])
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 14)
        self.assertEqual(defender.body, defender.max_body)  # not severe

    def test_confirmed_severe_critical_reaches_body_and_bleeds(self):
        # Nat 20, confirm 19 (hits): three damage rolls, body damage, bleeding;
        # STR 12's +1 with the first roll only (tarmar-rules#4).
        state, events = self._attack([[20], [19], [4, 4], [2, 3], [6, 1]])
        defender = state.by_id(2)
        total = 8 + 1 + 5 + 7
        self.assertEqual(defender.fatigue, defender.max_fatigue - total)
        self.assertEqual(defender.body, defender.max_body - total)
        bleeding = [
            event
            for event in events_of_type(events, "status")
            if event["payload"].get("bleeding")
        ]
        self.assertEqual(len(bleeding), 1)
        self.assertEqual(
            bleeding[0]["message"],
            f"{defender.name} is bleeding (severe critical; "
            f"{engine.BLEEDING_ADJUDICATION})",
        )

    def test_fumble_drop_weapon_disarms(self):
        # Nat 1, fumble d6 = 4: drop weapon.
        state, events = self._attack([[1], [4]])
        attacker = state.by_id(1)
        self.assertEqual(attacker.weapon.item_id, "")
        self.assertEqual(attacker.weapon_skill_level, 0)
        status = events_of_type(events, "status")[0]
        self.assertIn("drops their Broadsword", status["message"])

    def test_fumble_off_balance_penalizes_next_attack_once(self):
        state, events = self._attack([[1], [2]])
        attacker = state.by_id(1)
        self.assertTrue(attacker.off_balance)
        # The next swing takes -2, and the flag clears.
        events2 = []
        runner = engine.TurnRunner(state, ScriptedRoller([[10]]), events2.append)
        runner.resolve_attack(attacker, state.by_id(2), ranged=False)
        self.assertFalse(attacker.off_balance)
        first_roll = events_of_type(events2, "roll")[0]
        clean_events = []
        runner2 = engine.TurnRunner(state, ScriptedRoller([[10]]), clean_events.append)
        runner2.resolve_attack(attacker, state.by_id(2), ranged=False)
        clean_roll = events_of_type(clean_events, "roll")[0]
        self.assertEqual(
            first_roll["payload"]["modifier"],
            clean_roll["payload"]["modifier"] - engine.combat_math.OFF_BALANCE_PENALTY,
        )

    def test_second_fumble_on_stressed_weapon_breaks_it(self):
        state, _events = self._attack([[1], [6]])
        attacker = state.by_id(1)
        self.assertTrue(attacker.weapon_stressed)
        self.assertEqual(attacker.weapon.item_id, "broadsword")
        events2 = []
        runner = engine.TurnRunner(state, ScriptedRoller([[1], [6]]), events2.append)
        runner.resolve_attack(attacker, state.by_id(2), ranged=False)
        self.assertEqual(attacker.weapon.item_id, "")
        self.assertIn("breaks", events_of_type(events2, "status")[0]["message"])

    def test_armour_can_stop_the_whole_blow(self):
        state, events = self._attack(
            [[18], [1, 1]], defender_overrides={"stops": 5, "armour_tier": "Medium"}
        )
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue)
        damage_event = events_of_type(events, "damage")[0]
        self.assertEqual(damage_event["payload"]["net"], 0)
        self.assertIn("armour stops the blow", damage_event["message"])


class UnconsciousnessAndDeathTest(TestCase):
    def test_fatigue_at_zero_collapses(self):
        state, events = duel_state(), []
        defender = state.by_id(2)
        defender.fatigue = 5
        state.by_id(1).chosen_target = 2
        runner = engine.TurnRunner(state, ScriptedRoller([[18], [4, 4]]), events.append)
        runner.resolve_attack(state.by_id(1), defender, ranged=False)
        self.assertFalse(defender.conscious)
        self.assertTrue(defender.prone)
        self.assertFalse(defender.active)
        collapse = [
            event
            for event in events_of_type(events, "status")
            if event["payload"].get("unconscious")
        ]
        self.assertEqual(len(collapse), 1)

    def test_failed_survival_save_is_death_with_full_fatal_chain(self):
        state = duel_state()
        defender = state.by_id(2)
        defender.fatigue = 2  # max 40: survival save at -20
        events = []
        # Attack 18 hits; damage [6,6]+... 2d6 = 12+12 scripted twice? One
        # blow of 2d6 = [6, 6] = 12 brings fatigue to -10; not deep enough,
        # so script a huge second blow via low CON instead: set fatigue so
        # one blow crosses the save line.
        defender.fatigue = -8  # next 12 damage -> -20 == save threshold
        defender.conscious = False
        defender.prone = True
        state.by_id(1).chosen_target = 2
        runner = engine.TurnRunner(
            state, ScriptedRoller([[18], [6, 6], [6, 6, 6]]), events.append
        )
        runner.resolve_attack(state.by_id(1), defender, ranged=False)
        runner.survival_saves()  # 3d6 = 18 > CON 12: dies
        self.assertFalse(defender.alive)
        death = events_of_type(events, "death")[0]
        chain = death["payload"]["fatal_chain"]
        self.assertEqual(len(chain), 3)  # to-hit, damage, survival save
        rolls = {event["sequence"]: event for event in events_of_type(events, "roll")}
        self.assertEqual(
            [rolls[sequence]["payload"]["purpose"] for sequence in chain],
            ["attack", "damage", "survival"],
        )

    def test_made_survival_save_clings_to_life(self):
        state = duel_state()
        defender = state.by_id(2)
        defender.fatigue = -25
        defender.conscious = False
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner.survival_saves()
        self.assertTrue(defender.alive)
        self.assertIn("clings to life", events_of_type(events, "info")[0]["message"])

    def test_the_save_rolls_the_survival_save_dice(self):
        # tarmar-studio #168: the save throws the one constant the studio's
        # sheet and prompt read, not dice written inline.
        state = duel_state()
        defender = state.by_id(2)
        defender.fatigue = -25
        defender.conscious = False
        events = []
        with patch.object(engine, "SURVIVAL_SAVE_DICE", "4d6"):
            runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
            runner.survival_saves()
        save = events_of_type(events, "roll")[0]
        self.assertEqual(save["payload"]["purpose"], "survival")
        self.assertEqual(save["payload"]["specification"], "4d6")

    def test_save_past_negative_max_is_penalized(self):
        state = duel_state()
        defender = state.by_id(2)
        defender.fatigue = -45  # max 40: 5 past -max
        defender.conscious = False
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner.survival_saves()
        save = events_of_type(events, "roll")[0]
        self.assertEqual(save["payload"]["modifier"], 5)
        self.assertEqual(save["payload"]["total"], 11)

    def test_dead_actors_act_no_more(self):
        state = duel_state()
        state.by_id(2).alive = False
        events = run_one_turn(state, SeededStubRoller(6))
        dead_name = state.by_id(2).name
        for event in events:
            self.assertNotEqual(event["actor"], dead_name)


def _box_in(state, *cells):
    """Fill the rim victim's two open side hexes, so no retreat hex is left.

    These tests put the victim on the rim so the hex straight behind is off
    the arena. Until tarmar-studio #779 that alone left "no retreat hex";
    the rule pushes "in any direction", so the side hexes are filled too.
    """
    for offset, cell in enumerate(cells):
        state.combatants.append(
            make_combatant(90 + offset, q=cell[0], r=cell[1], team="walls")
        )


class SurvivalSavePayloadTest(TestCase):
    """tarmar-studio #248: a survival save's events name the figure by
    ``combatant_id`` and give the pools it rolled at, so a game reads who
    saved from the log, not from the figure's name or the state it ends in."""

    @staticmethod
    def deep_twins() -> BattleState:
        """Two unconscious figures of one name, each deep enough to save."""
        state = duel_state()
        for combatant, (fatigue, body) in zip(
            state.combatants, ((-25, 20), (-30, -14)), strict=True
        ):
            combatant.name = "Twin"
            combatant.conscious = False
            combatant.fatigue = fatigue
            combatant.body = body
        return state

    def test_two_figures_of_one_name_are_told_apart(self):
        state, events = self.deep_twins(), []
        # Fighter 1 rolls 6 and saves; Fighter 2 rolls 18 and dies.
        runner = engine.TurnRunner(
            state, ScriptedRoller([[2, 2, 2], [6, 6, 6]]), events.append
        )
        runner.survival_saves()
        saves = rolls_of(events, "survival")
        self.assertEqual([save["actor"] for save in saves], ["Twin", "Twin"])
        self.assertEqual(
            [
                {
                    key: save["payload"][key]
                    for key in (engine.SURVIVAL_SAVER_KEY, FATIGUE_POOL, BODY_POOL)
                }
                for save in saves
            ],
            [
                {engine.SURVIVAL_SAVER_KEY: 1, FATIGUE_POOL: -25, BODY_POOL: 20},
                {engine.SURVIVAL_SAVER_KEY: 2, FATIGUE_POOL: -30, BODY_POOL: -14},
            ],
        )
        made = events_of_type(events, "info")
        self.assertEqual(
            [event["message"] for event in made],
            ["Twin clings to life (survival save made)"],
        )
        self.assertEqual(
            made[0]["payload"],
            {
                engine.SURVIVAL_SAVER_KEY: 1,
                FATIGUE_POOL: -25,
                BODY_POOL: 20,
                "purpose": "survival",
                "outcome": "clings to life",
            },
        )
        self.assertEqual([state.by_id(1).alive, state.by_id(2).alive], [True, False])

    def test_the_save_that_kills_names_the_figure_and_its_pools(self):
        state, events = duel_state(), []
        defender = state.by_id(2)
        defender.conscious = False
        defender.fatigue = -22
        defender.body = 5
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.survival_saves()
        self.assertFalse(defender.alive)
        (save,) = rolls_of(events, "survival")
        self.assertEqual(save["payload"]["outcome"], "dies")
        self.assertEqual(save["payload"][engine.SURVIVAL_SAVER_KEY], 2)
        self.assertEqual(
            (save["payload"][FATIGUE_POOL], save["payload"][BODY_POOL]), (-22, 5)
        )
        # The roll's own keys are all still there beside the figure's.
        self.assertEqual(save["payload"]["purpose"], "survival")
        self.assertEqual(save["payload"]["total"], 18)
        self.assertEqual(save["message"].split(" — ")[-1], "dies")
        (death,) = events_of_type(events, "death")
        self.assertEqual(death["payload"]["fatal_chain"][-1], save["sequence"])
        self.assertEqual(events_of_type(events, "info"), [])

    def test_a_key_the_roll_already_has_is_refused(self):
        state, events = duel_state(), []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        with self.assertRaisesRegex(ValueError, "total"):
            runner.roll(
                "3d6",
                purpose="survival",
                actor="Fighter 1",
                extra_payload={"total": 3},
            )
        self.assertEqual(events, [])


class ForcedRetreatTest(TestCase):
    def test_push_back_and_advance(self):
        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        self.assertEqual(victim.position, (2, 0))
        self.assertEqual(pusher.position, (1, 0))
        self.assertIn("forces", events_of_type(events, "movement")[0]["message"])

    def test_no_retreat_hex_forces_dex_roll_and_fall(self):
        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        victim.position = (6, 0)  # on the arena rim
        pusher.position = (5, 0)
        _box_in(state, (6, -1), (5, 1))
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.phase_forced_retreat()
        self.assertTrue(victim.prone)
        self.assertIn("falls", events_of_type(events, "status")[0]["message"])

    def test_no_retreat_hex_kept_feet_on_made_roll(self):
        state = duel_state()
        pusher, victim = state.by_id(1), state.by_id(2)
        victim.position = (6, 0)
        pusher.position = (5, 0)
        _box_in(state, (6, -1), (5, 1))
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner.phase_forced_retreat()
        self.assertFalse(victim.prone)
        self.assertIn("keeps their feet", events_of_type(events, "info")[0]["message"])

    def test_taking_damage_forfeits_the_push(self):
        state = duel_state()
        pusher = state.by_id(1)
        pusher.dealt_physical_hit_this_turn = True
        pusher.took_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        self.assertEqual(events_of_type(events, "movement"), [])


class GrappleAttemptTest(TestCase):
    """Option o (attempt_grapple): Flexible/Snare TN, HTH +4, no weapon skill.

    duel_state()'s default combatants (DEX 12, no armour, no shield) give a
    Flexible/Snare-vs-None TN of 13 + 1 dodge = 14, and a bonus of DEX +1
    plus the HTH +4 = 5 — die 9 is exactly a hit, die 8 exactly a miss.
    """

    def _attempt(self, faces_queue):
        state = duel_state()
        attacker = state.by_id(1)
        attacker.chosen_target = 2
        # "Entering Hand-to-Hand" needs a way in (#823): the defender is the
        # slower figure. Movement modifier touches no roll these tests pin.
        state.by_id(2).movement_modifier = -1
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(faces_queue), events.append)
        runner.attempt_grapple(attacker)
        return state, events

    def test_hit_establishes_the_grapple_both_ways(self):
        state, events = self._attempt([[9]])
        attacker, defender = state.by_id(1), state.by_id(2)
        self.assertEqual(attacker.grappling, 2)
        self.assertEqual(defender.grappled_by, 1)
        self.assertIn(
            "grapples and holds", events_of_type(events, "action")[0]["message"]
        )
        roll = events_of_type(events, "roll")[0]
        self.assertEqual(roll["payload"]["purpose"], "grapple attempt")
        self.assertEqual(roll["payload"]["target_number"], 14)

    def test_miss_leaves_both_sides_free(self):
        state, events = self._attempt([[8]])
        attacker, defender = state.by_id(1), state.by_id(2)
        self.assertIsNone(attacker.grappling)
        self.assertIsNone(defender.grappled_by)
        self.assertIn(
            "fails to grapple", events_of_type(events, "action")[0]["message"]
        )

    def test_natural_twenty_grapples_and_stuns_no_confirm_roll(self):
        state, events = self._attempt([[20]])
        attacker, defender = state.by_id(1), state.by_id(2)
        self.assertEqual(attacker.grappling, 2)
        self.assertTrue(defender.off_balance)
        purposes = roll_purposes(events)
        self.assertEqual(purposes, ["grapple attempt"])  # no confirm, no damage
        self.assertIn("briefly stunned", events_of_type(events, "action")[0]["message"])

    def test_natural_one_off_balance_variant(self):
        state, events = self._attempt([[1], [2]])  # fumble d6=2 -> off_balance
        attacker = state.by_id(1)
        self.assertTrue(attacker.off_balance)
        self.assertFalse(attacker.prone)
        self.assertIn(
            "overextends and is off-balance",
            events_of_type(events, "status")[-1]["message"],
        )

    def test_natural_one_drop_weapon_becomes_prone(self):
        state, events = self._attempt([[1], [4]])  # fumble d6=4 -> drop_weapon
        attacker = state.by_id(1)
        self.assertTrue(attacker.prone)
        self.assertFalse(attacker.off_balance)
        self.assertIn(
            "overextends and ends up prone",
            events_of_type(events, "status")[-1]["message"],
        )
        # The sword was dropped, free, before the attempt: hand-to-hand needs
        # free hands (tarmar-engine #116), so the fumble's line comes second.
        self.assertEqual(
            events_of_type(events, "status")[0]["payload"]["weapon"], "Broadsword"
        )

    def test_natural_one_weapon_stress_becomes_off_balance(self):
        state, events = self._attempt([[1], [6]])  # fumble d6=6 -> weapon_stress
        attacker = state.by_id(1)
        self.assertTrue(attacker.off_balance)
        self.assertFalse(attacker.weapon_stressed)  # no weapon to stress
        self.assertIn(
            "overextends and is off-balance",
            events_of_type(events, "status")[-1]["message"],
        )

    def test_the_injury_band_applies_to_the_grapple_roll(self):
        """injury-thresholds-death.md prices a badly hurt figure at -1/-2 on
        *all* rolls; the grapple attempt was the one attack path that skipped
        it, so a fighter at 3 of 40 Fatigue punched at -2 and grabbed at +0
        (#12). Bonus 5 less the -2 band is 3, so die 10 now falls one short
        of TN 14 where it used to land.
        """
        state = duel_state()
        attacker = state.by_id(1)
        attacker.chosen_target = 2
        state.by_id(2).movement_modifier = -1  # a way in (#823)
        attacker.fatigue = 3
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[10]]), events.append)
        runner.attempt_grapple(attacker)
        self.assertIsNone(attacker.grappling)
        self.assertIn(
            "fails to grapple", events_of_type(events, "action")[0]["message"]
        )

    def test_the_injury_band_and_off_balance_stack_on_a_grapple(self):
        """The same two penalties a plain attack already carried together."""
        state = duel_state()
        attacker = state.by_id(1)
        attacker.chosen_target = 2
        state.by_id(2).movement_modifier = -1  # a way in (#823)
        attacker.fatigue = 3  # -2 band
        attacker.off_balance = True  # -2, and spent by the attempt
        events = []
        # Bonus 5 less 4 is 1: die 12 is one short of TN 14, die 13 lands.
        runner = engine.TurnRunner(state, ScriptedRoller([[12]]), events.append)
        runner.attempt_grapple(attacker)
        self.assertIsNone(attacker.grappling)
        self.assertFalse(attacker.off_balance)

    def test_a_healthy_grappler_is_unpenalized(self):
        state, _events = self._attempt([[9]])
        self.assertEqual(state.by_id(1).grappling, 2)

    def test_cannot_grapple_an_already_held_target(self):
        state = duel_state()
        attacker, defender = state.by_id(1), state.by_id(2)
        attacker.chosen_target = 2
        defender.grappled_by = 99
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[9]]), events.append)
        runner.attempt_grapple(attacker)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertIsNone(attacker.grappling)
        # A refusal is an outcome the player has to be able to read (#14).
        self.assertIn("already held", events_of_type(events, "info")[0]["message"])

    def test_cannot_attempt_while_already_grappling(self):
        state = duel_state()
        attacker, defender = state.by_id(1), state.by_id(2)
        attacker.chosen_target = 2
        attacker.grappling = 77
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[9]]), events.append)
        runner.attempt_grapple(attacker)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertIsNone(defender.grappled_by)
        self.assertIn("already in a hold", events_of_type(events, "info")[0]["message"])


class GrappleRefusalIsLoggedTest(TestCase):
    """Every refused grapple writes a line (#14).

    Options are chosen in Phase 3 and enacted in Phase 5, with everybody's
    movement in between, so a declared ATTEMPT HTH can arrive at a target
    that has stepped away or that someone else grabbed first. Each of
    attempt_grapple's refusals used to be a bare ``return``, leaving the
    player a Forecast line and then nothing at all for the turn — where the
    comparable melee path already writes "X's charge fell short of Y".
    """

    def _refuse(self, prepare):
        state = duel_state()
        attacker, defender = state.by_id(1), state.by_id(2)
        attacker.chosen_target = 2
        prepare(attacker, defender)
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[9]]), events.append)
        runner.attempt_grapple(attacker)
        self.assertEqual(events_of_type(events, "roll"), [])
        self.assertIsNone(attacker.grappling)
        info = events_of_type(events, "info")
        self.assertEqual(len(info), 1)
        return info[0]

    def test_no_target_chosen_is_logged(self):
        def clear_the_target(attacker, _defender):
            attacker.chosen_target = None

        info = self._refuse(clear_the_target)
        self.assertIn("no one to close on", info["message"])

    def test_a_target_that_stepped_away_is_logged(self):
        def walk_the_target_out_of_reach(_attacker, defender):
            defender.position = (5, 0)

        info = self._refuse(walk_the_target_out_of_reach)
        self.assertIn("could not close on", info["message"])

    def test_a_target_that_has_been_felled_is_logged(self):
        def fell_the_target(_attacker, defender):
            defender.conscious = False

        info = self._refuse(fell_the_target)
        self.assertIn("could not close on", info["message"])

    def test_an_attacker_already_held_is_logged(self):
        def put_the_attacker_in_someone_elses_grip(attacker, _defender):
            attacker.grappled_by = 77

        info = self._refuse(put_the_attacker_in_someone_elses_grip)
        self.assertIn("already in a hold", info["message"])


class GrappleTurnChoicesTest(TestCase):
    def test_struggle_free_success_ends_the_grapple_and_moves(self):
        state = duel_state()
        grapplee, grappler = state.by_id(1), state.by_id(2)
        grapplee.grappled_by = 2
        grappler.grappling = 1
        events = []
        # 4d6 = [1,1,1,1] = 4 <= DEX 12: success.
        runner = engine.TurnRunner(state, ScriptedRoller([[1, 1, 1, 1]]), events.append)
        runner.grapple_struggle_free(grapplee)
        self.assertIsNone(grapplee.grappled_by)
        self.assertIsNone(grappler.grappling)
        self.assertNotEqual(grapplee.position, (0, 0))
        status = events_of_type(events, "status")[0]
        self.assertIn("struggles free", status["message"])

    def test_struggle_free_failure_leaves_the_hold(self):
        state = duel_state()
        grapplee, grappler = state.by_id(1), state.by_id(2)
        grapplee.grappled_by = 2
        grappler.grappling = 1
        events = []
        # 4d6 = [6,6,6,6] = 24 > DEX 12: failure.
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6, 6]]), events.append)
        runner.grapple_struggle_free(grapplee)
        self.assertEqual(grapplee.grappled_by, 2)
        self.assertEqual(grappler.grappling, 1)
        self.assertEqual(grapplee.position, (0, 0))
        self.assertIn(
            "fails to struggle free", events_of_type(events, "info")[0]["message"]
        )

    def test_strike_back_uses_bare_hands_with_the_hth_bonus(self):
        state = duel_state()
        grapplee, grappler = state.by_id(1), state.by_id(2)
        grapplee.grappled_by = 2
        grappler.grappling = 1
        events = []
        # Bonus 5 vs TN 14: die 18 hits; bare-handed damage 1d6-2 = [4] = 2.
        runner = engine.TurnRunner(state, ScriptedRoller([[18], [4]]), events.append)
        runner.grapple_strike_back(grapplee)
        self.assertEqual(grappler.fatigue, grappler.max_fatigue - 2)
        action = events_of_type(events, "action")[0]
        self.assertIn("strikes back at", action["message"])
        self.assertIn("bare hands", action["message"])
        # Spencer's ruling 11 on tarmar-engine #116: the Broadsword in hand
        # is dropped, free, first, and lies in the grapplee's hex.
        self.assertEqual(grapplee.weapon.item_id, "")
        (lying,) = state.ground_weapons
        self.assertEqual(lying.weapon.item_id, "broadsword")
        self.assertEqual((lying.q, lying.r), grapplee.position)

    def test_squeeze_ignores_the_targets_shield_dodge_and_defend(self):
        state = duel_state()
        grappler, held = state.by_id(1), state.by_id(2)
        grappler.grappling = 2
        held.grappled_by = 1
        held.shield_bonus = 3
        held.defending = True
        held.dexterity = 16  # would normally add a +3 dodge modifier
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[13], [3]]), events.append)
        runner.grapple_squeeze(grappler)
        attack_roll = events_of_type(events, "roll")[0]
        # Striking/None base 13, no shield/dodge/defend added at all.
        self.assertEqual(attack_roll["payload"]["target_number"], 13)
        self.assertEqual(held.fatigue, held.max_fatigue - 1)  # 1d6-2 = [3] = 1
        self.assertIn("squeezes", events_of_type(events, "action")[0]["message"])

    def test_a_third_party_swings_past_a_held_figures_shield(self):
        """The same rule the Squeeze already honoured, now honoured by
        anyone else's blow too (#13): a grappled figure gains no benefit
        from a shield, whoever is attacking it.
        """
        state = duel_state()
        held, captor = state.by_id(1), state.by_id(2)
        held.grappled_by = 2
        captor.grappling = 1
        held.shield_bonus = 3
        held.defending = True
        third_party = make_combatant(3, q=-1, r=0, facing=0, team="green")
        state.combatants.append(third_party)
        third_party.chosen_target = 1
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[13], [3]]), events.append)
        runner.melee_attack(third_party)
        attack_roll = events_of_type(events, "roll")[0]
        # Striking/None base 13 + the held figure's own DEX dodge modifier;
        # neither the shield's 3 nor Defend's 4 is added.
        unheld = make_combatant(1, q=0, r=0, facing=0)
        self.assertEqual(
            attack_roll["payload"]["target_number"],
            combat_math.attack_numbers(third_party, unheld).target_number,
        )

    def test_release_ends_the_grapple(self):
        state = duel_state()
        grappler, held = state.by_id(1), state.by_id(2)
        grappler.grappling = 2
        held.grappled_by = 1
        grappler.chosen_letter = "release"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.execute_action(grappler)
        self.assertIsNone(grappler.grappling)
        self.assertIsNone(held.grappled_by)
        self.assertIn("releases", events_of_type(events, "status")[0]["message"])

    def test_maintain_changes_nothing(self):
        state = duel_state()
        grappler, held = state.by_id(1), state.by_id(2)
        grappler.grappling = 2
        held.grappled_by = 1
        grappler.chosen_letter = "maintain"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.execute_action(grappler)
        self.assertEqual(grappler.grappling, 2)
        self.assertEqual(held.grappled_by, 1)
        self.assertIn("maintains", events_of_type(events, "action")[0]["message"])

    def test_hold_still_changes_nothing(self):
        state = duel_state()
        held = state.by_id(1)
        held.grappled_by = 2
        held.chosen_letter = "hold_still"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.execute_action(held)
        self.assertEqual(held.grappled_by, 2)
        self.assertIn("holds still", events_of_type(events, "action")[0]["message"])


class GrappleEndsWhenACombatantLeavesTheFightTest(TestCase):
    """A hold ends the moment either side stops fighting (#11).

    hand-to-hand-and-grappling.md locks both combatants "in place, side
    by side, until the grapple ends" and names only Struggle Free and Release as the
    ways out, publishing no case in which a felled figure keeps holding or
    keeps being held. Before this, nothing cleared ``grappling``/
    ``grappled_by`` on death or unconsciousness, so a grappler holding a
    corpse stayed movement-locked and squeezing for the rest of the battle
    and two such pairs made a battle that could not end.
    """

    def _held_pair(self):
        state = duel_state()
        captor, captive = state.by_id(1), state.by_id(2)
        captor.grappling = 2
        captive.grappled_by = 1
        return state, captor, captive

    def test_a_captive_falling_unconscious_frees_the_captor(self):
        state, captor, captive = self._held_pair()
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        captive.fatigue = 0
        runner.check_unconsciousness(captive, [])
        self.assertFalse(captive.conscious)
        self.assertIsNone(captor.grappling)
        self.assertIsNone(captive.grappled_by)
        grapple_ended = [
            event
            for event in events_of_type(events, "status")
            if event["payload"].get("grapple_ended")
        ]
        self.assertEqual(len(grapple_ended), 1)

    def test_a_captor_falling_unconscious_frees_the_captive(self):
        state, captor, captive = self._held_pair()
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        captor.body = 0
        runner.check_unconsciousness(captor, [])
        self.assertIsNone(captor.grappling)
        self.assertIsNone(captive.grappled_by)

    def test_death_in_the_survival_save_ends_the_hold(self):
        state, captor, captive = self._held_pair()
        # Deep below zero and already out: a save is due, and 6+6+6 fails it.
        captive.conscious = False
        captive.fatigue = -captive.max_fatigue - 5
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.survival_saves()
        self.assertFalse(captive.alive)
        self.assertIsNone(captor.grappling)
        self.assertIsNone(captive.grappled_by)

    def test_a_captor_holding_a_corpse_is_free_to_move_and_fight_on(self):
        """The whole defect end to end: the captor rejoins the battle rather
        than spending every remaining turn squeezing a body it cannot let go
        of, so the last team standing can actually be the last one standing.
        """
        state = duel_state()
        captor, captive = state.by_id(1), state.by_id(2)
        captor.team, captive.team = "red", "blue"
        survivor = make_combatant(3, q=5, r=0, facing=3, team="blue")
        state.combatants.append(survivor)
        captor.grappling = 2
        captive.grappled_by = 1
        captive.conscious = False
        captive.fatigue = -captive.max_fatigue - 5

        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.survival_saves()
        self.assertFalse(captive.alive)

        captor_start = captor.position
        events.clear()
        runner = engine.TurnRunner(state, SeededStubRoller(17), events.append)
        order = [captor, survivor]
        runner.phase_initial_movement(order, policy.choose_option)
        runner.phase_actions()
        self.assertNotEqual(captor.position, captor_start)
        squeezes = [
            event
            for event in events_of_type(events, "action")
            if "squeezes" in event["message"]
        ]
        self.assertEqual(squeezes, [])
        standing_teams = {
            combatant.team for combatant in state.combatants if combatant.active
        }
        self.assertEqual(standing_teams, {"red", "blue"})

    def test_a_squeeze_on_a_felled_target_stops_and_ends_the_hold(self):
        """Belt and braces for a hold that reached Phase 5 already stale —
        a consumer driving the verbs itself can still get here."""
        state, captor, captive = self._held_pair()
        captive.alive = False
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[18], [4]]), events.append)
        runner.grapple_squeeze(captor)
        self.assertIsNone(captor.grappling)
        self.assertIsNone(captive.grappled_by)
        self.assertEqual(events_of_type(events, "roll"), [])

    def test_strike_back_at_a_felled_captor_stops_and_ends_the_hold(self):
        state, captor, captive = self._held_pair()
        captor.conscious = False
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[18], [4]]), events.append)
        runner.grapple_strike_back(captive)
        self.assertIsNone(captor.grappling)
        self.assertIsNone(captive.grappled_by)
        self.assertEqual(events_of_type(events, "roll"), [])

    def test_a_grapple_locked_figure_cannot_plain_disengage_out_of_the_hold(self):
        """Struggle Free is the published way out; a plain Disengage must not
        walk a held figure out of its place with the hold still on."""
        state, captor, captive = self._held_pair()
        start = captive.position
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.disengage_step(captive)
        self.assertEqual(captive.position, start)
        self.assertEqual(captive.grappled_by, 1)
        self.assertIn("struggle free", events_of_type(events, "info")[0]["message"])


class GrappleMovementLockTest(TestCase):
    def test_grappled_pair_does_not_move_in_phases_3_or_4(self):
        state = duel_state()
        grapplee, grappler = state.by_id(1), state.by_id(2)
        grapplee.grappled_by = 2
        grappler.grappling = 1
        grapplee_start, grappler_start = grapplee.position, grappler.position
        events = []
        runner = engine.TurnRunner(state, SeededStubRoller(11), events.append)
        order = [grappler, grapplee]  # grappler acts first, still doesn't move
        runner.phase_initial_movement(order, policy.choose_option)
        runner.phase_final_movement(order)
        self.assertEqual(grapplee.position, grapplee_start)
        self.assertEqual(grappler.position, grappler_start)
        self.assertFalse(grapplee.yielded)
        self.assertFalse(grappler.yielded)


class GrappleForcedRetreatExemptionTest(TestCase):
    """A push is owed for a physical hit (#813), so each test arms one and
    shows the push lands once the hold is gone: the exemption is what stops
    it, not a missing hit (tarmar-engine #18)."""

    def test_no_push_when_the_attacker_is_the_grappler(self):
        state = duel_state()
        grappler, held = state.by_id(1), state.by_id(2)
        grappler.grappling = 2
        held.grappled_by = 1
        grappler.dealt_physical_hit_this_turn = True
        grappler.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        self.assertEqual(events_of_type(events, "movement"), [])
        self.assertEqual(held.position, (1, 0))
        grappler.grappling = held.grappled_by = None
        runner.phase_forced_retreat()
        self.assertEqual(held.position, (2, 0))

    def test_no_push_when_the_victim_is_held_by_a_third_party(self):
        # A third combatant lands a hit on someone who happens to be
        # grappled by a different figure — still exempt ("against — or to
        # — a grappled figure").
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=1, r=0, facing=3, grappled_by=3),
                make_combatant(3, q=2, r=0, facing=3, grappling=2),
            ],
        )
        attacker = state.by_id(1)
        attacker.dealt_physical_hit_this_turn = True
        attacker.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        self.assertEqual(events_of_type(events, "movement"), [])
        self.assertEqual(state.by_id(2).position, (1, 0))
        state.by_id(2).grappled_by = state.by_id(3).grappling = None
        runner.phase_forced_retreat()
        self.assertNotEqual(state.by_id(2).position, (1, 0))


class GrappleRenewSpellsTest(TestCase):
    def test_grappled_casters_active_spells_lapse(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.active_spells = ["shield"]
        caster.mana = 5
        caster.grappled_by = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_renew_spells()
        self.assertEqual(caster.active_spells, [])
        self.assertEqual(caster.mana, 5)  # never paid for
        status = events_of_type(events, "status")[0]
        self.assertIn("grappled and cannot sustain", status["message"])

    def test_ungrappled_caster_still_renews_normally(self):
        state = duel_state()
        caster = state.by_id(1)
        caster.active_spells = ["shield"]
        caster.mana = 5
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_renew_spells()
        self.assertEqual(caster.active_spells, ["shield"])
        self.assertEqual(caster.mana, 4)


class CastingTest(TestCase):
    def _wizard_state(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(
                    1,
                    q=-3,
                    r=0,
                    facing=0,
                    intelligence=14,
                    wisdom=12,
                    spells=["fire_missile", "shield", "heal", "wound", "fatigue"],
                    mana=10,
                    max_mana=10,
                ),
                make_combatant(2, q=3, r=0, facing=3),
            ],
        )
        return state

    def test_successful_targeted_spell_rolls_cast_aim_and_damage(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        events = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[3, 3, 3], [2, 2, 2], [5]]), events.append
        )
        runner.cast_spell(caster)
        purposes = roll_purposes(events)
        self.assertEqual(purposes, ["casting", "spell aim", "spell damage"])
        self.assertEqual(caster.mana, 9)  # level 1 paid
        defender = state.by_id(2)
        self.assertEqual(defender.fatigue, defender.max_fatigue - 5)

    def test_a_failed_casting_roll_keeps_its_mana_without_failure_rules(self):
        # The default profile injects no casting failure rules (#46), so no
        # failing total spends the spell's mana.
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "fire_missile"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.cast_spell(caster)
        self.assertEqual(caster.mana, 10)
        self.assertIn("failure", events_of_type(events, "action")[0]["message"])
        self.assertEqual(events_of_type(events, "damage"), [])

    def test_dodging_target_penalizes_the_aim_roll(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        state.by_id(2).dodging = True
        events = []
        # Aim 3d6 = [3, 3, 3] = 9 vs DEX 12 - 4 = 8: misses.
        runner = engine.TurnRunner(
            state, ScriptedRoller([[3, 3, 3], [3, 3, 3]]), events.append
        )
        runner.cast_spell(caster)
        self.assertIn("misses", events_of_type(events, "info")[0]["message"])
        aim = events_of_type(events, "roll")[1]
        self.assertEqual(aim["payload"]["target_number"], 8)

    def test_the_dodge_line_and_the_menu_say_all_it_gives(self):
        """Each number in the words is the one its roll is made with."""
        state = self._wizard_state()
        caster, dodger = state.by_id(1), state.by_id(2)
        target_number = combat_math.attack_numbers(
            caster, dodger, ranged=True
        ).target_number
        dodger.chosen_letter = "c"
        events = []
        engine.TurnRunner(state, ScriptedRoller(), events.append).execute_action(dodger)
        words = "+4 TN vs missiles and thrown weapons, -4 DEX to aim a spell at them"
        (line,) = events
        self.assertEqual(line["message"], f"{dodger.name} dodges ({words}, this turn)")
        self.assertEqual(line["payload"], {"dodging": True})
        self.assertEqual(
            combat_math.attack_numbers(caster, dodger, ranged=True).target_number,
            target_number + 4,
        )
        self.assertEqual(combat_math.dodge_against_spell(dodger), 4)
        (dodge,) = (
            candidate
            for candidate in policy.choose_option(state, dodger).candidates
            if candidate.letter == "c"
        )
        self.assertTrue(dodge.rationale.startswith(f"{words}; "), dodge.rationale)

    def test_continuing_spell_becomes_active(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "shield"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner.cast_spell(caster)
        self.assertEqual(caster.active_spells, ["shield"])
        self.assertIn("shimmers", events_of_type(events, "status")[0]["message"])

    def test_heal_restores_fatigue_capped_at_max(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.fatigue = caster.max_fatigue - 2
        caster.chosen_spell = "heal"
        events = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[2, 2, 2], [6]]), events.append
        )
        runner.cast_spell(caster)
        self.assertEqual(caster.fatigue, caster.max_fatigue)
        self.assertIn("heals 2 fatigue", events_of_type(events, "status")[0]["message"])

    def test_wound_damages_body_ignoring_armour(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "wound"
        caster.chosen_target = 2
        defender = state.by_id(2)
        defender.stops = 5
        events = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[2, 2, 2], [4]]), events.append
        )
        runner.cast_spell(caster)
        self.assertEqual(defender.body, defender.max_body - 4)
        self.assertEqual(defender.fatigue, defender.max_fatigue)

    def test_insufficient_mana_refuses_the_cast(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.mana = 0
        caster.chosen_spell = "fire_missile"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.cast_spell(caster)
        self.assertIn("lacks the mana", events_of_type(events, "info")[0]["message"])

    def test_shield_casting_roll_uses_wisdom_not_intelligence(self):
        # #291: spell-descriptions.md's Protection table gives Shield WIS,
        # not INT — the doc wins per Spencer's ruling. INT 14 would pass a
        # roll of 6; WIS 5 must not.
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.chosen_spell = "shield"
        caster.wisdom = 5
        events = []
        # 3d6 = [3, 2, 1] = 6.
        runner = engine.TurnRunner(state, ScriptedRoller([[3, 2, 1]]), events.append)
        runner.cast_spell(caster)
        self.assertEqual(caster.active_spells, [])
        self.assertIn("failure", events_of_type(events, "action")[0]["message"])

    def test_a_casting_roll_over_the_attribute_fails_and_rolls_nothing_more(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.intelligence = 12
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        events = []
        # 3d6 = [5, 4, 4] = 13 > 12.
        runner = engine.TurnRunner(state, ScriptedRoller([[5, 4, 4]]), events.append)
        runner.cast_spell(caster)
        self.assertIn("failure", events_of_type(events, "action")[0]["message"])
        purposes = roll_purposes(events)
        self.assertEqual(purposes, ["casting"])  # no aim/damage roll on a failed cast

    def test_without_failure_rules_the_attribute_alone_judges_a_high_total(self):
        # The default profile injects no casting failure rules (#46): no
        # natural total fails on its own, however high.
        for faces in ([6, 6, 4], [6, 6, 5], [6, 6, 6]):
            with self.subTest(faces=faces):
                state = self._wizard_state()
                caster = state.by_id(1)
                caster.wisdom = 18  # shield rolls against WIS (#291)
                caster.chosen_spell = "shield"
                events = []
                runner = engine.TurnRunner(
                    state, ScriptedRoller([faces]), events.append
                )
                runner.cast_spell(caster)
                self.assertEqual(caster.active_spells, ["shield"])
                self.assertEqual(caster.mana, 9)

    def test_a_casting_roll_equal_to_the_attribute_succeeds(self):
        # Roll-under is inclusive; the low-end specials stay narrated-only,
        # per Spencer's ruling on #292's scope.
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.wisdom = 15  # shield rolls against WIS (#291)
        caster.chosen_spell = "shield"
        events = []
        # 3d6 = [6, 6, 3] = 15 <= 15.
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 3]]), events.append)
        runner.cast_spell(caster)
        self.assertEqual(caster.active_spells, ["shield"])


class InjuryRollPenaltyTest(TestCase):
    """#296: injury-thresholds-death.md's -1/-2 "to your rolls" band, worst
    pool governing, applied as a situational modifier on attack, casting,
    spell-aim, and escape rolls. Survival saves carry their own penalty
    arithmetic (reactions.TarmarReactions.survival_save_penalty) and are
    explicitly out of scope here."""

    def _wizard_state(self):
        return BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(
                    1,
                    q=-3,
                    r=0,
                    facing=0,
                    intelligence=14,
                    wisdom=12,
                    spells=["fire_missile"],
                    mana=10,
                    max_mana=10,
                ),
                make_combatant(2, q=3, r=0, facing=3),
            ],
        )

    def test_attack_roll_takes_the_band_penalty(self):
        state = duel_state()
        attacker = state.by_id(1)
        attacker.fatigue = 5  # max_fatigue 40: within the 1-5 band, -2.
        attacker.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[10]]), events.append)
        runner.resolve_attack(attacker, state.by_id(2), ranged=False)
        penalized = events_of_type(events, "roll")[0]

        clean_state = duel_state()
        clean_events = []
        runner2 = engine.TurnRunner(
            clean_state, ScriptedRoller([[10]]), clean_events.append
        )
        runner2.resolve_attack(clean_state.by_id(1), clean_state.by_id(2), ranged=False)
        clean_roll = events_of_type(clean_events, "roll")[0]
        self.assertEqual(
            penalized["payload"]["modifier"], clean_roll["payload"]["modifier"] - 2
        )

    def test_casting_roll_takes_the_band_penalty(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.fatigue = 20  # max_fatigue 40: at half, -1.
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[3, 3, 3]]), events.append)
        runner.cast_spell(caster)
        casting_roll = events_of_type(events, "roll")[0]
        self.assertEqual(casting_roll["payload"]["target_number"], 13)  # INT 14 - 1

    def test_spell_aim_roll_takes_the_band_penalty(self):
        state = self._wizard_state()
        caster = state.by_id(1)
        caster.fatigue = 5  # -2 band.
        caster.chosen_spell = "fire_missile"
        caster.chosen_target = 2
        events = []
        runner = engine.TurnRunner(
            state, ScriptedRoller([[3, 3, 3], [2, 2, 2]]), events.append
        )
        runner.cast_spell(caster)
        aim_roll = events_of_type(events, "roll")[1]
        self.assertEqual(aim_roll["payload"]["purpose"], "spell aim")
        self.assertEqual(aim_roll["payload"]["target_number"], 10)  # DEX 12 - 2

    def test_escape_roll_takes_the_band_penalty(self):
        state = duel_state()
        grapplee, grappler = state.by_id(1), state.by_id(2)
        grapplee.grappled_by = 2
        grappler.grappling = 1
        grapplee.fatigue = 20  # at half, -1.
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[1, 1, 1, 1]]), events.append)
        runner.grapple_struggle_free(grapplee)
        escape_roll = events_of_type(events, "roll")[0]
        self.assertEqual(escape_roll["payload"]["target_number"], 11)  # DEX 12 - 1

    def test_survival_save_is_not_touched_by_the_band_penalty(self):
        # Scope boundary: survival saves keep their own penalty math
        # (TarmarReactions.survival_save_penalty), untouched by this issue.
        state = duel_state()
        combatant = state.by_id(1)
        combatant.fatigue = 5  # would be -2 under the attack/casting band...
        combatant.body = -14  # ...but deep-below-zero body is what triggers
        combatant.alive = True  # a survival save, and that penalty is 0 here.
        combatant.conscious = False
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[6, 6, 6]]), events.append)
        runner.survival_saves()
        save_roll = events_of_type(events, "roll")[0]
        self.assertEqual(save_roll["payload"]["purpose"], "survival")
        self.assertEqual(save_roll["payload"]["modifier"], 0)


class ActionPhaseRemapTest(TestCase):
    def test_engaged_archer_defends_instead_of_shooting(self):
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(
                    1,
                    q=0,
                    r=0,
                    facing=0,
                    weapon=WeaponState(
                        item_id="longbow",
                        name="Longbow",
                        weapon_class="Missile — Bows",
                        damage="1d6+2",
                        is_missile=True,
                    ),
                ),
                make_combatant(2, q=1, r=0, facing=3),
            ],
        )
        archer = state.by_id(1)
        archer.chosen_letter = "f"
        archer.chosen_target = 2
        # This engagement's One Last Shot is already spent (#776), so an
        # archer caught before loosing still defends.
        archer.last_shot_spent = True
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.missile_attack(archer)
        self.assertTrue(archer.defending)
        self.assertIn(
            "engaged before loosing", events_of_type(events, "status")[0]["message"]
        )

    def test_charge_that_fell_short_swings_at_nothing(self):
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_combatant(1, q=-4, r=0, facing=0),
                make_combatant(2, q=4, r=0, facing=3),
            ],
        )
        charger = state.by_id(1)
        charger.chosen_letter = "b"
        charger.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.melee_attack(charger)
        self.assertIn("fell short", events_of_type(events, "info")[0]["message"])

    def test_disengage_steps_away(self):
        state = duel_state()
        mover = state.by_id(1)
        mover.chosen_letter = "n"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.disengage_step(mover)
        self.assertEqual(
            engine.hexes.distance(mover.position, state.by_id(2).position), 2
        )
        self.assertIn("disengages", events_of_type(events, "movement")[0]["message"])

    def test_execute_action_dispatches_dodge_defend_and_cast(self):
        state = duel_state()
        actor = state.by_id(1)
        actor.spells = ["shield"]
        actor.mana = 5
        for letter, expectation in (
            ("c", lambda: actor.dodging),
            ("k", lambda: actor.defending),
        ):
            actor.chosen_letter = letter
            events = []
            runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
            runner.execute_action(actor)
            self.assertTrue(expectation(), letter)
            self.assertTrue(events_of_type(events, "status"), letter)
        actor.chosen_letter = "h"
        actor.chosen_spell = "shield"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller([[2, 2, 2]]), events.append)
        runner.execute_action(actor)
        self.assertEqual(actor.active_spells, ["shield"])

    def test_stand_up_consumes_the_turn(self):
        state = duel_state()
        faller = state.by_id(1)
        faller.prone = True
        faller.chosen_letter = "p"
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.execute_action(faller)
        self.assertFalse(faller.prone)
        self.assertIn("stands up", events_of_type(events, "action")[0]["message"])


class InvariantsTest(TestCase):
    """Seeded multi-turn runs uphold the battle invariants."""

    def _run_battle(self, seed, turns=12):
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=-4, r=0, facing=0),
                make_combatant(2, q=4, r=0, facing=3),
                make_combatant(3, q=0, r=-4, facing=5, dexterity=14),
            ],
        )
        all_events = []
        roller = SeededStubRoller(seed)
        for _turn in range(turns):
            if len(state.active_combatants()) <= 1:
                break
            engine.run_turn(state, roller, all_events.append, policy.choose_option)
        return state, all_events

    def test_roll_faces_sum_to_total_minus_modifier(self):
        _state, events = self._run_battle(seed=11)
        rolls = events_of_type(events, "roll")
        self.assertTrue(rolls)
        for event in rolls:
            payload = event["payload"]
            self.assertEqual(
                sum(payload["faces"]),
                payload["total"] - payload["modifier"],
                payload,
            )

    def test_dead_and_unconscious_actors_stop_acting(self):
        state, events = self._run_battle(seed=12, turns=30)
        downed_at = {}
        for index, event in enumerate(events):
            if event["event_type"] == "death" or event["payload"].get("unconscious"):
                downed_at.setdefault(event["actor"], index)
        self.assertTrue(downed_at, "no one went down in 30 turns")
        for name, downed_index in downed_at.items():
            for event in events[downed_index + 1 :]:
                if event["actor"] == name and event["event_type"] in (
                    "decision",
                    "action",
                ):
                    self.fail(f"{name} acted after going down: {event}")

    def test_every_turn_has_all_six_phase_events(self):
        state, events = self._run_battle(seed=13)
        for turn in range(1, state.turn + 1):
            phases = [
                event["phase"]
                for event in events
                if event["turn"] == turn and event["event_type"] == "phase"
            ]
            self.assertEqual(phases, [1, 2, 3, 4, 5, 6], f"turn {turn}")

    def test_seeded_runs_are_identical(self):
        _state_a, events_a = self._run_battle(seed=14)
        _state_b, events_b = self._run_battle(seed=14)
        self.assertEqual(events_a, events_b)

    def test_no_two_living_combatants_share_a_hex(self):
        state, _events = self._run_battle(seed=15, turns=30)
        positions = [
            combatant.position for combatant in state.combatants if combatant.alive
        ]
        self.assertEqual(len(positions), len(set(positions)))


def make_beast_combatant(combatant_id, size_hexes=1, **overrides):
    """A beast combatant as battle.adaptation would snapshot one."""
    fields = {
        "name": f"Beast {combatant_id}",
        "archetype": "beast",
        "is_beast": True,
        "size_hexes": size_hexes,
        "weapon": WeaponState(name="Bite", weapon_class="Piercing", damage="1d6+1"),
    }
    fields.update(overrides)
    return make_combatant(combatant_id, **fields)


class MultiHexFigureTest(TestCase):
    """movement.md multi-hex rules as the engine runs them."""

    def test_three_hex_beast_walks_through_a_single_enemys_front_hex(self):
        # One one-hex bystander cannot engage a 3-6 hex figure (threshold
        # 2+), so the beast jogs straight past its front hex to the target.
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_beast_combatant(1, size_hexes=3, q=-4, r=0, facing=0),
                make_combatant(2, q=4, r=0, facing=3),
                make_combatant(3, q=0, r=-2, facing=5),  # front covers (0,-1)
            ],
        )
        beast = state.by_id(1)
        beast.chosen_letter = "b"
        beast.chosen_target = 2
        runner = engine.TurnRunner(state, ScriptedRoller(), [].append)
        runner.move_towards_target(beast)
        self.assertEqual(beast.position, (3, 0))
        self.assertEqual(engine.combat_math.figure_distance(beast, state.by_id(2)), 1)

    def test_two_one_hex_enemies_stop_a_three_hex_beast(self):
        # movement.md: figures stop immediately when engaged — for a 3-6 hex
        # figure that takes 2+ one-hex figures' front hexes on its body.
        state = BattleState(
            arena_radius=8,
            combatants=[
                make_beast_combatant(1, size_hexes=3, q=-4, r=0, facing=0),
                make_combatant(2, q=4, r=0, facing=3),
                make_combatant(3, q=0, r=-2, facing=5),  # front covers (0,-1)
                make_combatant(4, q=0, r=1, facing=2),  # front covers (0,0)
            ],
        )
        beast = state.by_id(1)
        beast.chosen_letter = "b"
        beast.chosen_target = 2
        runner = engine.TurnRunner(state, ScriptedRoller(), [].append)
        runner.move_towards_target(beast)
        self.assertEqual(beast.position, (0, 0))

    def test_push_back_of_a_three_hex_victim_moves_its_whole_body(self):
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=1, r=0, facing=3),
                make_beast_combatant(2, size_hexes=3, q=0, r=0, facing=0),
            ],
        )
        pusher = state.by_id(1)
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        victim = state.by_id(2)
        self.assertEqual(victim.position, (-1, 0))
        self.assertEqual(pusher.position, (0, 0))
        self.assertIn("and advances", events_of_type(events, "movement")[0]["message"])

    def test_pusher_stays_when_the_vacated_hex_is_still_covered(self):
        # A megahex victim shifted one hex still covers its old anchor.
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=2, r=0, facing=3),
                make_beast_combatant(2, size_hexes=7, q=0, r=0, facing=0),
            ],
        )
        pusher = state.by_id(1)
        pusher.dealt_physical_hit_this_turn = True
        pusher.chosen_target = 2
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.phase_forced_retreat()
        victim = state.by_id(2)
        self.assertEqual(victim.position, (-1, 0))
        self.assertEqual(pusher.position, (2, 0))
        message = events_of_type(events, "movement")[0]["message"]
        self.assertNotIn("and advances", message)

    def test_rotation_is_refused_when_the_body_cannot_swing(self):
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_beast_combatant(1, size_hexes=3, q=0, r=0, facing=0),
                make_combatant(2, q=1, r=0, facing=3),
            ],
        )
        beast = state.by_id(1)
        runner = engine.TurnRunner(state, ScriptedRoller(), [].append)
        # Facing 4 would put the beast's body on (1,0) — the enemy's hex.
        runner.face_towards(beast, (-2, 2))
        self.assertEqual(beast.facing, 0)

    def test_beast_fumbles_degrade_to_off_balance(self):
        # Natural weapons can neither drop nor break (§7 adaptation).
        state = BattleState(
            arena_radius=6,
            combatants=[
                make_beast_combatant(1, q=0, r=0, facing=0),
                make_combatant(2, q=1, r=0, facing=3),
            ],
        )
        beast = state.by_id(1)
        events = []
        runner = engine.TurnRunner(state, ScriptedRoller(), events.append)
        runner.apply_fumble(beast, {"key": "drop_weapon", "effect": "drops weapon"})
        self.assertTrue(beast.off_balance)
        self.assertEqual(beast.weapon.name, "Bite")
        self.assertIn("stumbles", events_of_type(events, "status")[0]["message"])

    def test_seeded_mixed_battle_keeps_footprints_disjoint(self):
        state = BattleState(
            arena_radius=7,
            combatants=[
                make_combatant(1, q=-5, r=0, facing=0),
                make_combatant(2, q=5, r=0, facing=3),
                make_beast_combatant(3, size_hexes=3, q=0, r=-5, facing=5),
            ],
        )
        roller = SeededStubRoller(21)
        for _turn in range(12):
            if len(state.active_combatants()) <= 1:
                break
            engine.run_turn(state, roller, (lambda event: None), policy.choose_option)
            covered = []
            for combatant in state.combatants:
                if combatant.alive:
                    covered.extend(combatant.footprint)
            self.assertEqual(len(covered), len(set(covered)))


class DiceAlwaysOnTheRecordTest(TestCase):
    """tarmar-studio #301: no roll and no verdict happens off-screen.

    Before this, an attack logged ``1d20: [13] +5 = 18 vs TN 14`` and then,
    separately, ``takes 7 damage`` — the reader could see neither which way
    the comparison ran, nor whether the roll had hit, nor what armour took
    out of the damage.
    """

    def test_attack_roll_states_its_verdict_and_which_way_it_is_read(self):
        events = run_one_turn(duel_state(), SeededStubRoller(3))
        attack = rolls_of(events, "attack")[0]
        self.assertIn("(need ", attack["message"])
        self.assertIn("+)", attack["message"])  # d20 is a roll-over test
        self.assertIn(attack["payload"]["outcome"], attack["message"])
        self.assertIn(attack["payload"]["outcome"], ("hit", "miss", "critical"))
        self.assertFalse(attack["payload"]["roll_under"])

    def test_roll_under_checks_say_so(self):
        # A save or attribute check is "3d6 at most"; the old line read
        # "vs TN 12" and left the direction of the comparison to guesswork.
        events = []
        runner = engine.TurnRunner(
            duel_state(), ScriptedRoller([(5, 1, 3)]), events.append
        )
        runner.roll(
            "3d6",
            purpose="retreat save",
            actor="Wulf",
            target_number=12,
            versus="DEX",
            roll_under=True,
            judge=lambda save: "keeps their feet" if save.total <= 12 else "falls",
        )
        self.assertEqual(
            events[0]["message"],
            "Wulf retreat save 3d6: [5, 1, 3] = 9 vs DEX 12 "
            "(need 12 or less) — keeps their feet",
        )
        self.assertTrue(events[0]["payload"]["roll_under"])

    def test_roll_over_checks_read_the_other_way(self):
        events = []
        runner = engine.TurnRunner(duel_state(), ScriptedRoller([(13,)]), events.append)
        runner.roll(
            "1d20",
            purpose="attack",
            actor="Wulf",
            modifier=5,
            target_number=14,
            outcome="hit",
        )
        self.assertEqual(
            events[0]["message"],
            "Wulf attack 1d20: [13] +5 = 18 vs TN 14 (need 14+) — hit",
        )

    def test_damage_shows_the_subtraction_not_only_its_answer(self):
        state = duel_state()
        state.by_id(2).stops = 2
        state.by_id(2).armour_tier = "Light"
        events = run_one_turn(state, ScriptedRoller([(4,), (3,), (14,), (5, 5)]))
        damage = events_of_type(events, "damage")[0]
        self.assertIn("rolled less", damage["message"])
        self.assertIn("stopped by armour", damage["message"])
        self.assertEqual(
            damage["payload"]["raw"] - damage["payload"]["net"],
            damage["payload"]["stopped"],
        )

    def test_critical_confirm_and_fumble_dice_are_logged_with_their_reading(self):
        # Natural 20 for the first attacker, natural 1 for the second.
        state = duel_state()
        events = run_one_turn(state, ScriptedRoller([(4,), (3,), (20,), (20,)]))
        confirm = rolls_of(events, "confirm")
        self.assertTrue(confirm)
        self.assertIn("critical", confirm[0]["message"])

        state = duel_state()
        events = run_one_turn(state, ScriptedRoller([(4,), (3,), (1,), (3,)]))
        fumble = rolls_of(events, "fumble")
        self.assertTrue(fumble)
        self.assertIn(fumble[0]["payload"]["outcome"], fumble[0]["message"])

    def test_deliberation_is_labelled_a_forecast(self):
        events = run_one_turn(duel_state(), SeededStubRoller(3))
        decision = events_of_type(events, "decision")[0]
        self.assertTrue(decision["message"].startswith("Forecast — "))
        self.assertTrue(decision["payload"]["forecast"])

    def test_action_line_restates_the_numbers_the_dice_faced(self):
        events = run_one_turn(duel_state(), SeededStubRoller(3))
        action = events_of_type(events, "action")[0]
        self.assertIn("vs TN", action["message"])
        self.assertIn("hex", action["message"])
        self.assertIn("weapon", action["payload"])
        self.assertIn("to_hit_bonus", action["payload"])

    def test_every_roll_the_roller_makes_reaches_the_log(self):
        seen = []

        class CountingRoller(SeededStubRoller):
            def roll(self, *args, **kwargs):
                record = super().roll(*args, **kwargs)
                seen.append(record)
                return record

        events = run_one_turn(duel_state(), CountingRoller(5))
        self.assertEqual(len(seen), len(events_of_type(events, "roll")))
