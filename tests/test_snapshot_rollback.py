"""A battle saved by this engine loads in v0.9.32, so the studio can roll
back to it (tarmar-studio #365).

v0.9.32 builds each figure and each state it holds from whatever its snapshot
holds, so one field it has no name for refuses the whole battle. It takes the
keys it knows from the top of the snapshot and passes over the rest. The
fixture lists the fields it has, read off that release.
"""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from unittest import TestCase

from tarmar_engine import state as state_module
from tarmar_engine.state import (
    ADDED_FIELDS,
    ADDED_STATE_FIELDS,
    FIGURE_ADDITIONS_KEY,
    BattleState,
    ContestState,
    FriendSpell,
    RunawayState,
)

from .test_engine import make_combatant

FIELDS_OF_V0_9_32: dict[str, list[str]] = json.loads(
    (Path(__file__).parent / "fixtures" / "snapshot_fields_v0_9_32.json").read_text()
)

#: The class of each state a figure holds, by its field.
STATES_HELD = {
    "runaway": "RunawayState",
    "counter": "CounterState",
    "contest": "ContestState",
    "crafting": "CraftState",
}


def aimed_battle() -> BattleState:
    """Two figures, the first with everything set that v0.9.32 lacks."""
    caster = make_combatant(1, chosen_target_hex=(3, -1))
    caster.stops, caster.shield_stops = 5, 2
    caster.hold_ended_this_turn = True
    caster.weapon_parry_level = 3
    caster.friend_spells = [FriendSpell("shield", 2)]
    caster.runaway = RunawayState("shield", 1, 2, target_id=2)
    caster.contest = ContestState("fire_missile", None, [2], 1, target_hex=(2, 0))
    return BattleState(combatants=[caster, make_combatant(2)])


class RollbackTest(TestCase):
    def test_every_field_added_since_is_kept_beside_the_figures(self):
        """A new field not listed here would refuse a rolled-back battle."""
        added = {
            class_name: tuple(
                held.name
                for held in fields(getattr(state_module, class_name))
                if held.name not in known
            )
            for class_name, known in FIELDS_OF_V0_9_32.items()
        }
        self.assertEqual(added.pop("CombatantState"), ADDED_FIELDS)
        for holder, class_name in STATES_HELD.items():
            self.assertEqual(added.pop(class_name), ADDED_STATE_FIELDS.get(holder, ()))
        # Nothing takes additions to these out of a snapshot.
        self.assertEqual(set(added.values()), {()})

    def test_the_figures_hold_only_what_v0_9_32_knows(self):
        saved = aimed_battle().to_dict()
        for figure in saved["combatants"]:
            self.assertLessEqual(set(figure), set(FIELDS_OF_V0_9_32["CombatantState"]))
        self.assertLessEqual(
            set(saved["combatants"][0]["contest"]),
            set(FIELDS_OF_V0_9_32["ContestState"]),
        )
        self.assertEqual(
            saved[FIGURE_ADDITIONS_KEY],
            {
                "1": {
                    "weapon_parry_level": 3,
                    "shield_stops": 2,
                    "friend_spells": [{"spell_key": "shield", "caster_id": 2}],
                    "chosen_target_hex": (3, -1),
                    "hold_ended_this_turn": True,
                    "runaway": {"target_id": 2},
                    "contest": {"target_hex": (2, 0)},
                }
            },
        )

    def test_the_additions_come_back(self):
        battle = aimed_battle()
        saved = json.loads(json.dumps(battle.to_dict()))
        before = json.dumps(saved)
        self.assertEqual(BattleState.from_dict(saved), battle)
        self.assertEqual(json.dumps(saved), before)

    def test_a_battle_that_comes_back_without_them_loads(self):
        """What v0.9.32 saves after a rollback has dropped the key."""
        saved = aimed_battle().to_dict()
        del saved[FIGURE_ADDITIONS_KEY]
        caster = BattleState.from_dict(saved).by_id(1)
        assert caster.contest is not None and caster.runaway is not None
        self.assertEqual((caster.stops, caster.shield_stops), (5, 0))
        self.assertFalse(caster.hold_ended_this_turn)
        self.assertEqual(caster.weapon_parry_level, 0)
        self.assertEqual(caster.friend_spells, [])
        self.assertIsNone(caster.runaway.target_id)
        self.assertIsNone(caster.chosen_target_hex)
        self.assertIsNone(caster.contest.target_hex)

    def test_a_battle_with_nothing_to_add_has_no_key(self):
        caster = make_combatant(1)
        caster.contest = ContestState("fire_missile", 2, [2], 1)
        battle = BattleState(combatants=[caster, make_combatant(2)])
        self.assertNotIn(FIGURE_ADDITIONS_KEY, battle.to_dict())

    def test_a_figure_saved_on_its_own_loads_with_its_fields_in_place(self):
        """The studio's lobby keeps ``asdict`` of one figure."""
        caster = make_combatant(1)
        entry = {**BattleState(combatants=[caster]).to_dict()["combatants"][0]}
        entry["chosen_target_hex"] = [3, -1]
        entry["friend_spells"] = [{"spell_key": "shield", "caster_id": 2}]
        loaded = BattleState.from_dict({"combatants": [entry]}).by_id(1)
        self.assertEqual(loaded.friend_spells, [FriendSpell("shield", 2)])
        self.assertEqual(loaded.chosen_target_hex, (3, -1))
