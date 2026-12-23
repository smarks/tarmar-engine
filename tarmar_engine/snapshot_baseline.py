"""What a saved battle could hold before v0.9.33, which every later field is
kept apart from.

v0.9.31 and v0.9.32 build each figure, weapon and state from whatever its
snapshot holds, so one field they have no name for refuses the whole battle,
while a key they do not know beside the figures is passed over. A studio must
be able to roll back to them (tarmar-studio #365), so
:meth:`.state.BattleState.to_dict` writes on a figure only the fields named
here, and any other, whichever class it is on, beside the figures. A field of
the battle itself is beside them already, and is only left out while it holds
its default.

This is a record of those releases and not a list to keep up: a field added to
a class since is left out of it, and is then saved apart with nothing more to
do. Never add to it.
"""

from collections.abc import Mapping

#: The fields each class a snapshot holds had in v0.9.31 and v0.9.32, by the
#: class's name. One that is not here (:class:`.state.FriendSpell`) is held
#: only by fields that are not here either.
FIELDS_BEFORE_ADDITIONS: Mapping[str, frozenset[str]] = {
    "BattleState": frozenset(
        {
            "arena_radius",
            "turn",
            "next_sequence",
            "combatants",
            "ground_weapons",
        }
    ),
    "CombatantState": frozenset(
        {
            "combatant_id",
            "name",
            "archetype",
            "strength",
            "dexterity",
            "intelligence",
            "wisdom",
            "constitution",
            "max_fatigue",
            "max_body",
            "fatigue",
            "body",
            "q",
            "r",
            "facing",
            "weapon",
            "weapon_skill_level",
            "armour_tier",
            "stops",
            "shield_bonus",
            "move_walk",
            "move_jog",
            "move_run",
            "move_sprint",
            "movement_modifier",
            "spare_weapons",
            "weapon_skills",
            "max_mana",
            "mana",
            "spells",
            "active_spells",
            "spell_mastery",
            "spell_skill_levels",
            "skill_levels",
            "debt",
            "runaway",
            "anchored_turns_running",
            "counter",
            "contest",
            "crafting",
            "team",
            "size_hexes",
            "is_beast",
            "alive",
            "conscious",
            "prone",
            "off_balance",
            "last_shot_spent",
            "hth_with",
            "hth_agreed_with",
            "lifted_magic_bounds",
            "granted_workings",
            "defending",
            "dodging",
            "yielded",
            "grappled_by",
            "grappling",
            "chosen_letter",
            "chosen_target",
            "chosen_spell",
            "chosen_push_mana",
            "chosen_borrow",
            "chosen_true_cast",
            "chosen_anchor",
            "chosen_counter",
            "chosen_destination",
            "moved_this_turn",
            "dealt_damage_this_turn",
            "took_damage_this_turn",
            "dealt_physical_hit_this_turn",
            "took_physical_hit_this_turn",
            "disengaged_from",
            "hits_this_turn",
            "wounded_last_turn",
            "retreat_push_targets_this_turn",
            "fatal_chain",
        }
    ),
    "WeaponState": frozenset(
        {
            "item_id",
            "name",
            "weapon_class",
            "damage",
            "str_req",
            "is_missile",
            "is_thrown",
            "hth_usable",
            "stressed",
            "double_shot_dex",
            "reload_turns",
            "quick_reload_dex",
            "quick_reload_turns",
            "reload_turns_left",
        }
    ),
    "GroundWeapon": frozenset(
        {
            "q",
            "r",
            "weapon",
        }
    ),
    "RunawayState": frozenset(
        {
            "spell_key",
            "original_cost",
            "turns_running",
            "caught_from",
        }
    ),
    "CounterState": frozenset(
        {
            "caster_id",
            "mana_committed",
            "declared_turn",
        }
    ),
    "ContestState": frozenset(
        {
            "spell_key",
            "target_id",
            "defender_ids",
            "turns",
        }
    ),
    "CraftState": frozenset(
        {
            "spell_key",
            "push_mana",
            "borrow",
            "turns_done",
            "borrowed",
            "target_id",
        }
    ),
}

#: The fields each class a snapshot holds had in v0.9.33 to v0.9.38: those of
#: v0.9.32 and the ones those releases added. They save what v0.9.32 lacks
#: beside the figures, then put it back and build each class from the whole,
#: so a field they have no name for refuses the battle there as well. Any
#: field added since is saved under a key of its own, which they pass over,
#: and a later release reads it leaving out what it has no name for
#: (:meth:`.state.BattleState.from_dict`). A record like the one above: never
#: add to it.
FIELDS_BEFORE_LATER_ADDITIONS: Mapping[str, frozenset[str]] = {
    **FIELDS_BEFORE_ADDITIONS,
    "CombatantState": FIELDS_BEFORE_ADDITIONS["CombatantState"]
    | {
        "weapon_parry_level",
        "shield_stops",
        "shield_dex_penalty",
        "friend_spells",
        "emptied_by_runaway",
        "chosen_target_hex",
        "hold_ended_this_turn",
        "woke_this_turn",
        "free_strike_made_this_turn",
        "weapon_lost_this_turn",
    },
    "WeaponState": FIELDS_BEFORE_ADDITIONS["WeaponState"] | {"two_handed", "length"},
    "RunawayState": FIELDS_BEFORE_ADDITIONS["RunawayState"] | {"target_id"},
    "ContestState": FIELDS_BEFORE_ADDITIONS["ContestState"] | {"target_hex"},
    "FriendSpell": frozenset({"spell_key", "caster_id"}),
}
