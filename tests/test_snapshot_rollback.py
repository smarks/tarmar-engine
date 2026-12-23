"""A battle saved by this engine loads in v0.9.31 and v0.9.32, and in v0.9.33
to v0.9.38, so the studio can roll back to them (tarmar-studio #365, #431).

Those releases build each figure, weapon and state from whatever its snapshot
holds, so one field they have no name for refuses the whole battle. They take
the keys they know from the top of the snapshot and pass over the rest. The
fixture lists the fields they have, read off v0.9.32, whose are v0.9.31's.

A field added to any of those classes is saved beside the figures by being
added (``tarmar_engine.snapshot_baseline``). The tests here hold that for
every class, and fail until a new field is given a value in
:func:`aimed_battle`, so that each one is seen to leave and come back.

v0.9.33 to v0.9.38 put what is beside the figures back and build each class
from the whole, so one field there they have no name for refuses the battle as
well. A field added since v0.9.38 is saved under a key of its own, which they
pass over; the second fixture lists their fields, read off v0.9.38.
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
from tarmar_engine.snapshot_baseline import (
    FIELDS_BEFORE_ADDITIONS,
    FIELDS_BEFORE_LATER_ADDITIONS,
)
from tarmar_engine.state import (
    FIGURE_ADDITIONS_KEY,
    GROUND_WEAPON_ADDITIONS_KEY,
    LATER_ADDITIONS_KEY,
    LATER_FIGURE_ADDITIONS_KEY,
    LATER_GROUND_WEAPON_ADDITIONS_KEY,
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
FIELDS_OF_V0_9_38: dict[str, list[str]] = json.loads(
    (Path(__file__).parent / "fixtures" / "snapshot_fields_v0_9_38.json").read_text()
)

#: What v0.9.33 to v0.9.38's ``BattleState.from_dict`` builds each part of a
#: figure as, by the key it is under; every other key is the figure's own.
CLASSES_HELD_IN_V0_9_38: dict[str, str] = {
    "weapon": "WeaponState",
    "spare_weapons": "WeaponState",
    "friend_spells": "FriendSpell",
    "runaway": "RunawayState",
    "counter": "CounterState",
    "contest": "ContestState",
    "crafting": "CraftState",
}


def with_additions_as_v0_9_38(saved: dict, additions: dict) -> dict:
    """v0.9.38's ``_with_additions``, as it was: what is beside the figures
    put back on them, whatever it names."""
    whole = {**saved}
    for name, value in additions.items():
        if name not in saved:
            whole[name] = value
        elif isinstance(saved[name], list):
            whole[name] = [
                with_additions_as_v0_9_38(held, value.get(str(place), {}))
                for place, held in enumerate(saved[name])
            ]
        else:
            whole[name] = with_additions_as_v0_9_38(saved[name], value)
    return whole


def refused_in_v0_9_38(saved: dict) -> list[str]:
    """Each field, as "Class.field", that v0.9.38 would build a class with
    and has no name for: it refuses the battle on the first. It passes over a
    key it does not know at the top of the snapshot."""
    refused: list[str] = []

    def build(class_name: str, entry: dict) -> None:
        known = FIELDS_OF_V0_9_38[class_name]
        refused.extend(f"{class_name}.{name}" for name in entry if name not in known)

    added = saved.get(FIGURE_ADDITIONS_KEY, {})
    for raw_entry in saved.get("combatants", []):
        entry = with_additions_as_v0_9_38(
            raw_entry, added.get(str(raw_entry["combatant_id"]), {})
        )
        for name, class_name in CLASSES_HELD_IN_V0_9_38.items():
            held = entry.get(name)
            for one in held if isinstance(held, list) else [held]:
                if one is not None:
                    build(class_name, one)
        build("CombatantState", entry)
    lying_added = saved.get(GROUND_WEAPON_ADDITIONS_KEY, {})
    for place, raw_lying in enumerate(saved.get("ground_weapons", [])):
        lying = with_additions_as_v0_9_38(raw_lying, lying_added.get(str(place), {}))
        build("GroundWeapon", lying)
        build("WeaponState", lying["weapon"])
    return refused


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
        WeaponState(
            name="Great Axe", two_handed=True, length="long", to_hit_modifier=1
        ),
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
                known |= {
                    FIGURE_ADDITIONS_KEY,
                    GROUND_WEAPON_ADDITIONS_KEY,
                    LATER_ADDITIONS_KEY,
                }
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
        """What v0.9.32 saves after a rollback has dropped the keys."""
        saved = aimed_battle().to_dict()
        del saved[FIGURE_ADDITIONS_KEY], saved[LATER_ADDITIONS_KEY]
        caster = BattleState.from_dict(saved).by_id(1)
        assert caster.contest is not None and caster.runaway is not None
        self.assertEqual((caster.stops, caster.shield_stops), (5, 0))
        self.assertFalse(caster.hold_ended_this_turn)
        self.assertEqual(caster.weapon_parry_level, 0)
        self.assertEqual(caster.spare_weapons[1].to_hit_modifier, 0)
        self.assertEqual(caster.friend_spells, [])
        self.assertIsNone(caster.runaway.target_id)
        self.assertIsNone(caster.chosen_target_hex)
        self.assertIsNone(caster.contest.target_hex)

    def test_a_field_added_to_any_class_is_saved_apart_by_being_added(self):
        """Each class with one field v0.9.32 does know taken for a new one:
        it leaves every place the class is held, and comes back."""
        battle = battle_with_one_of_each()
        # v0.9.32 has no friend spells, so they would be beside the figure
        # whichever field is taken.
        battle.combatants[0].friend_spells = []
        for class_name, name, figures, ground in ONE_FIELD_OF_EACH_CLASS:
            if class_name not in FIELDS_BEFORE_ADDITIONS:
                continue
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


#: One field of each class v0.9.38 knows, and where a battle that holds it
#: once of each (:func:`battle_with_one_of_each`) saves it when the field is
#: taken for a new one: beside the figure, and beside the ground's weapons.
ONE_FIELD_OF_EACH_CLASS: tuple[tuple[str, str, dict | None, dict | None], ...] = (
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
    ("FriendSpell", "caster_id", {"friend_spells": {"0": {"caster_id": 2}}}, None),
)


def battle_with_one_of_each() -> BattleState:
    """A figure holding each class once, and two weapons on the ground."""
    axe = WeaponState(name="Axe", str_req=9)
    caster = make_combatant(1, weapon=axe, fatigue=7)
    caster.spare_weapons = [WeaponState(name="Club"), axe]
    caster.friend_spells = [FriendSpell("shield", 2)]
    caster.runaway = RunawayState("shield", 1, 2)
    caster.counter = CounterState(2, 1, 4)
    caster.contest = ContestState("fire_missile", 2, [2], 3)
    caster.crafting = CraftState("working:scorch:1", 0, False, 1, 5, 2)
    return BattleState(
        combatants=[caster],
        ground_weapons=[GroundWeapon(1, 1), GroundWeapon(2, 3, axe)],
    )


class RollbackToV0938Test(TestCase):
    """A battle saved here loads in v0.9.33 to v0.9.38, which refuse a field
    beside the figures they have no name for (tarmar-studio #431)."""

    def test_the_record_of_what_those_releases_know_is_theirs(self):
        self.assertEqual(
            {name: frozenset(known) for name, known in FIELDS_OF_V0_9_38.items()},
            FIELDS_BEFORE_LATER_ADDITIONS,
        )

    def test_a_battle_saved_here_loads_in_v0_9_38(self):
        saved = json.loads(json.dumps(aimed_battle().to_dict()))
        self.assertEqual(refused_in_v0_9_38(saved), [])
        self.assertEqual(
            saved[LATER_ADDITIONS_KEY],
            {
                LATER_FIGURE_ADDITIONS_KEY: {
                    "1": {"spare_weapons": {"1": {"to_hit_modifier": 1}}}
                }
            },
        )

    def test_the_check_refuses_what_v0_9_38_refuses(self):
        """Saved beside the figures, as v0.9.39 first had it, a field v0.9.38
        lacks refuses the battle there."""
        widened = {
            **FIELDS_BEFORE_LATER_ADDITIONS,
            "WeaponState": frozenset(held.name for held in fields(WeaponState)),
        }
        with patch.dict(state_module.FIELDS_BEFORE_LATER_ADDITIONS, widened):
            saved = aimed_battle().to_dict()
        self.assertNotIn(LATER_ADDITIONS_KEY, saved)
        self.assertEqual(refused_in_v0_9_38(saved), ["WeaponState.to_hit_modifier"])

    def test_a_field_added_since_to_any_class_is_saved_under_its_own_key(self):
        """Each class with one field v0.9.38 does know taken for a new one:
        it goes under the later key from every place the class is held, never
        beside the figures, and comes back."""
        battle = battle_with_one_of_each()
        for class_name, name, figures, ground in ONE_FIELD_OF_EACH_CLASS:
            known = FIELDS_BEFORE_LATER_ADDITIONS[class_name]
            with (
                self.subTest(field=f"{class_name}.{name}"),
                patch.dict(
                    state_module.FIELDS_BEFORE_LATER_ADDITIONS,
                    {class_name: known - {name}},
                ),
            ):
                saved = json.loads(json.dumps(battle.to_dict()))
                later = saved[LATER_ADDITIONS_KEY]
                self.assertEqual(
                    later.get(LATER_FIGURE_ADDITIONS_KEY), figures and {"1": figures}
                )
                self.assertEqual(later.get(LATER_GROUND_WEAPON_ADDITIONS_KEY), ground)
                beside = json.dumps(
                    [
                        saved.get(FIGURE_ADDITIONS_KEY),
                        saved.get(GROUND_WEAPON_ADDITIONS_KEY),
                    ]
                )
                self.assertNotIn(f'"{name}"', beside)
                self.assertEqual(refused_in_v0_9_38(saved), [])
                self.assertEqual(BattleState.from_dict(saved), battle)

    def test_a_battle_saved_by_v0_9_38_loads_here(self):
        """What v0.9.38 saves after a rollback keeps what is beside the
        figures and has dropped the later key: those fields hold their
        defaults."""
        saved = aimed_battle().to_dict()
        del saved[LATER_ADDITIONS_KEY]
        spare = BattleState.from_dict(saved).by_id(1).spare_weapons[1]
        self.assertEqual((spare.two_handed, spare.length), (True, "long"))
        self.assertEqual(spare.to_hit_modifier, 0)

    def test_what_this_release_has_no_field_for_is_left_out(self):
        """A battle saved by a later release, under the later key, loads
        here without the fields this one lacks, at any depth."""
        saved = aimed_battle().to_dict()
        saved[LATER_ADDITIONS_KEY] = {
            LATER_FIGURE_ADDITIONS_KEY: {
                "1": {
                    "weather_sense": 4,
                    "weapon": {"to_hit_modifier": 2, "glows": True},
                    "spare_weapons": {"1": {"to_hit_modifier": 1, "runes": 3}},
                    "runaway": {"target_id": 2, "colour": "red"},
                }
            },
            LATER_GROUND_WEAPON_ADDITIONS_KEY: {"1": {"weapon": {"glows": True}}},
            "beasts": {},
        }
        loaded = BattleState.from_dict(saved)
        caster = loaded.by_id(1)
        self.assertEqual(caster.weapon.to_hit_modifier, 2)
        self.assertEqual(caster.spare_weapons[1].to_hit_modifier, 1)
        assert caster.runaway is not None
        self.assertEqual(caster.runaway.target_id, 2)
        self.assertEqual(loaded.ground_weapons[1].weapon, WeaponState("bow"))

    def test_a_whole_value_from_a_later_release_is_left_without_them(self):
        """A field this release knows that is saved whole under the later key
        loses what it holds that this one has no name for."""
        battle = battle_with_one_of_each()
        known = FIELDS_BEFORE_LATER_ADDITIONS["CombatantState"]
        with patch.dict(
            state_module.FIELDS_BEFORE_LATER_ADDITIONS,
            {"CombatantState": known - {"runaway", "spare_weapons"}},
        ):
            saved = json.loads(json.dumps(battle.to_dict()))
        figure = saved[LATER_ADDITIONS_KEY][LATER_FIGURE_ADDITIONS_KEY]["1"]
        figure["runaway"]["colour"] = "red"
        figure["spare_weapons"][1]["runes"] = 3
        self.assertEqual(BattleState.from_dict(saved), battle)
