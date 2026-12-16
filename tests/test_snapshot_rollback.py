"""A battle saved by this engine loads in v0.9.31 and v0.9.32, so the studio
can roll back to them (tarmar-studio #365).

Those releases build each figure, weapon and state from whatever its snapshot
holds, so one field they have no name for refuses the whole battle. They take
the keys they know from the top of the snapshot and pass over the rest. The
fixture lists the fields they have, read off v0.9.32, whose are v0.9.31's.

A field added to any of those classes is saved beside the figures by being
added (``tarmar_engine.snapshot_baseline``). The tests here hold that for
every class, and fail until a new field is given a value in
:func:`aimed_battle`, so that each one is seen to leave and come back.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import patch

from tarmar_engine import state as state_module
from tarmar_engine.snapshot_baseline import FIELDS_BEFORE_ADDITIONS
from tarmar_engine.state import (
    FIGURE_ADDITIONS_KEY,
    GROUND_WEAPON_ADDITIONS_KEY,
    BattleState,
    ContestState,
    CounterState,
    CraftState,
    FriendSpell,
    GroundWeapon,
    RunawayState,
    WeaponState,
)

from .test_engine import make_combatant

FIELDS_OF_V0_9_32: dict[str, list[str]] = json.loads(
    (Path(__file__).parent / "fixtures" / "snapshot_fields_v0_9_32.json").read_text()
)


def aimed_battle() -> BattleState:
    """Two figures, the first with everything set that v0.9.32 lacks."""
    caster = make_combatant(1, chosen_target_hex=(3, -1))
    caster.stops, caster.shield_stops = 5, 2
    caster.shield_dex_penalty = -1
    caster.hold_ended_this_turn = True
    caster.woke_this_turn = caster.emptied_by_runaway = True
    caster.free_strike_made_this_turn = True
    caster.weapon_lost_this_turn = "Pike"
    caster.weapon_parry_level = 3
    caster.friend_spells = [FriendSpell("shield", 2)]
    caster.runaway = RunawayState("shield", 1, 2, target_id=2)
    caster.contest = ContestState("fire_missile", None, [2], 1, target_hex=(2, 0))
    caster.counter = CounterState(2, 1, 1)
    caster.crafting = CraftState("working:scorch:1", 0, False, 1, 0, 2)
    caster.spare_weapons = [
        WeaponState(name="Club"),
        WeaponState(name="Great Axe", two_handed=True, length="long"),
    ]
    return BattleState(
        combatants=[caster, make_combatant(2)],
        ground_weapons=[GroundWeapon(1, 1), GroundWeapon(2, 2, WeaponState("bow"))],
    )


def held_within(whole: Any, saved: Any) -> Iterator[tuple[Any, dict]]:
    """A state, and every one it holds at any depth, each with what a
    snapshot has for it; those a snapshot leaves out are left out."""
    yield whole, saved
    for held in fields(whole):
        value = getattr(whole, held.name)
        if held.name not in saved:
            continue
        if is_dataclass(value):
            yield from held_within(value, saved[held.name])
        elif isinstance(value, list) and value and is_dataclass(value[0]):
            for one, its_own in zip(value, saved[held.name], strict=True):
                yield from held_within(one, its_own)


def added_since() -> set[tuple[str, str]]:
    """Each field v0.9.32 has no name for, with its class's name."""
    return {
        (class_name, held.name)
        for class_name, known in FIELDS_OF_V0_9_32.items()
        for held in fields(getattr(state_module, class_name))
        if held.name not in known
    }


class RollbackTest(TestCase):
    def test_the_record_of_what_those_releases_know_is_theirs(self):
        """A new field entered there would be saved on the figure, and refuse
        a rolled-back battle."""
        self.assertEqual(
            {name: frozenset(known) for name, known in FIELDS_OF_V0_9_32.items()},
            FIELDS_BEFORE_ADDITIONS,
        )

    def test_every_field_added_since_is_set_in_the_battle_here(self):
        """Give a new field a value of its own in ``aimed_battle``: the tests
        below then see it leave the figure and come back."""
        battle = aimed_battle()
        unset = added_since()
        for whole, _saved in held_within(battle, asdict(battle)):
            plain = type(whole)(
                **{
                    held.name: getattr(whole, held.name)
                    for held in fields(whole)
                    if (type(whole).__name__, held.name) not in unset
                }
            )
            for held in fields(whole):
                if getattr(whole, held.name) != getattr(plain, held.name):
                    unset.discard((type(whole).__name__, held.name))
        self.assertEqual(unset, set())

    def test_the_figures_hold_only_what_v0_9_32_knows(self):
        battle = aimed_battle()
        saved = battle.to_dict()
        seen = set()
        for whole, its_own in held_within(battle, saved):
            class_name = type(whole).__name__
            known = set(FIELDS_OF_V0_9_32[class_name])
            if class_name == "BattleState":
                # Passed over at the top, and read by name from here.
                known |= {FIGURE_ADDITIONS_KEY, GROUND_WEAPON_ADDITIONS_KEY}
            self.assertLessEqual(set(its_own), known, class_name)
            seen.add(class_name)
        self.assertEqual(seen, set(FIELDS_OF_V0_9_32))
        self.assertEqual(
            saved[FIGURE_ADDITIONS_KEY],
            {
                "1": {
                    "weapon_parry_level": 3,
                    "shield_stops": 2,
                    "shield_dex_penalty": -1,
                    "spare_weapons": {"1": {"two_handed": True, "length": "long"}},
                    "friend_spells": [{"spell_key": "shield", "caster_id": 2}],
                    "chosen_target_hex": (3, -1),
                    "hold_ended_this_turn": True,
                    "woke_this_turn": True,
                    "free_strike_made_this_turn": True,
                    "weapon_lost_this_turn": "Pike",
                    "emptied_by_runaway": True,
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

    def test_a_field_added_to_any_class_is_saved_apart_by_being_added(self):
        """Each class with one field v0.9.32 does know taken for a new one:
        it leaves every place the class is held, and comes back."""
        axe = WeaponState(name="Axe", str_req=9)
        caster = make_combatant(1, weapon=axe, fatigue=7)
        caster.spare_weapons = [WeaponState(name="Club"), axe]
        caster.runaway = RunawayState("shield", 1, 2)
        caster.counter = CounterState(2, 1, 4)
        caster.contest = ContestState("fire_missile", 2, [2], 3)
        caster.crafting = CraftState("working:scorch:1", 0, False, 1, 5, 2)
        battle = BattleState(
            combatants=[caster],
            ground_weapons=[GroundWeapon(1, 1), GroundWeapon(2, 3, axe)],
        )
        for class_name, name, figures, ground in (
            ("CombatantState", "fatigue", {"fatigue": 7}, None),
            (
                "WeaponState",
                "str_req",
                {"weapon": {"str_req": 9}, "spare_weapons": {"1": {"str_req": 9}}},
                {"1": {"weapon": {"str_req": 9}}},
            ),
            ("GroundWeapon", "r", None, {"0": {"r": 1}, "1": {"r": 3}}),
            ("RunawayState", "turns_running", {"runaway": {"turns_running": 2}}, None),
            ("CounterState", "declared_turn", {"counter": {"declared_turn": 4}}, None),
            ("ContestState", "turns", {"contest": {"turns": 3}}, None),
            ("CraftState", "borrowed", {"crafting": {"borrowed": 5}}, None),
        ):
            known = FIELDS_BEFORE_ADDITIONS[class_name]
            with (
                self.subTest(field=f"{class_name}.{name}"),
                patch.dict(FIELDS_BEFORE_ADDITIONS, {class_name: known - {name}}),
            ):
                saved = json.loads(json.dumps(battle.to_dict()))
                self.assertEqual(
                    saved.get(FIGURE_ADDITIONS_KEY), figures and {"1": figures}
                )
                self.assertEqual(saved.get(GROUND_WEAPON_ADDITIONS_KEY), ground)
                for whole, its_own in held_within(battle, saved):
                    if type(whole).__name__ == class_name:
                        self.assertNotIn(name, its_own)
                self.assertEqual(BattleState.from_dict(saved), battle)

    def test_a_field_added_to_the_battle_itself_comes_back(self):
        """It stays at the top, where v0.9.32 passes over it, and only when
        it is set."""

        @dataclass
        class LaterBattle(BattleState):
            weather: str = "clear"

        known = FIELDS_BEFORE_ADDITIONS["BattleState"]
        with patch.dict(FIELDS_BEFORE_ADDITIONS, {"LaterBattle": known}):
            for weather in ("clear", "fog"):
                with self.subTest(weather=weather):
                    battle = LaterBattle(turn=3, weather=weather)
                    saved = json.loads(json.dumps(battle.to_dict()))
                    self.assertEqual("weather" in saved, weather == "fog")
                    self.assertEqual(LaterBattle.from_dict(saved), battle)

    def test_a_battle_with_nothing_to_add_has_no_key(self):
        caster = make_combatant(1)
        caster.contest = ContestState("fire_missile", 2, [2], 1)
        battle = BattleState(combatants=[caster, make_combatant(2)])
        battle.ground_weapons = [GroundWeapon(1, 1)]
        self.assertEqual(set(battle.to_dict()), set(FIELDS_OF_V0_9_32["BattleState"]))

    def test_a_figure_saved_on_its_own_loads_with_its_fields_in_place(self):
        """The studio's lobby keeps ``asdict`` of one figure."""
        caster = make_combatant(1)
        entry = {**BattleState(combatants=[caster]).to_dict()["combatants"][0]}
        entry["chosen_target_hex"] = [3, -1]
        entry["friend_spells"] = [{"spell_key": "shield", "caster_id": 2}]
        loaded = BattleState.from_dict({"combatants": [entry]}).by_id(1)
        self.assertEqual(loaded.friend_spells, [FriendSpell("shield", 2)])
        self.assertEqual(loaded.chosen_target_hex, (3, -1))
