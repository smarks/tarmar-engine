"""Check the variant patch against the real engine before trusting any grid.

For each variant and a spread of weapons and STR, resolve 4,000 attacks through
the engine's own ``TurnRunner.resolve_attack`` with the patch installed, record
every damage roll the roller is asked for, and check:

1. the first damage roll of each hit asks for the weapon's expression with the
   variant's bonus folded in (``variants.adjusted_expression``);
2. a critical's later rolls ask for the dice alone, so the bonus counts once;
3. bare hands (an HTH strike) and a beast's natural attack ask for their own
   expression, untouched;
4. the policy's forecast for the same attack names the adjusted expression and
   the engine's exact expected damage of it;
5. the policy's HTH strike forecast (``_hth_strike_forecast``) names the adjusted
   dagger expression for a dagger in hand, and the untouched bare-handed table
   expression for a figure holding a broadsword (added after review);
6. DEX's step, for every variant (added with F): after importing every
   ``tarmar_engine`` and ``tarmar_rules`` module, no module binds the wrong DEX
   function; and for a spread of DEX, the engine's own d20 attack modifier, the
   Target Number a defender's dodge sets, the initiative roll's modifier,
   ``dex_bonus`` and the policy's forecast bonus all move with
   ``variants.dexterity_modifier``, with fixed spot values (DEX 8: -1 today, 0
   under F). It runs again for today after F, so F's rebinding is undone.

usage: check_patch.py  (prints one line per check, exits non-zero on a failure)
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path

PROBE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(PROBE_DIRECTORY))
sys.path.insert(0, str(PROBE_DIRECTORY.parents[1]))

import figures  # noqa: E402
import variants  # noqa: E402
import tarmar_engine  # noqa: E402
import tarmar_rules  # noqa: E402
from tarmar_engine import combat_math, engine, policy  # noqa: E402
from tarmar_engine import resolution as combat  # noqa: E402
from tarmar_engine.dice import parse_dice_expression  # noqa: E402
from tarmar_engine.state import BattleState, WeaponState  # noqa: E402
from tests.test_engine import SeededStubRoller  # noqa: E402

ATTACKS = 4000
#: (weapon, STR, DEX); the last two exercise F's finesse (a Piercing weapon).
CASES = (
    ("broadsword", 18, 12),
    ("dagger", 16, 12),
    ("great_sword", 14, 12),
    ("small_bow", 18, 12),
    ("light_crossbow", 18, 12),
    ("shortsword", 5, 12),
    ("dagger", 8, 18),
    ("rapier", 8, 18),
)
DEXTERITIES = (6, 7, 8, 9, 10, 12, 16, 18)
NEUTRAL_DEXTERITY = 10  # 0 on every variant's ladder
#: Fixed spot values, so the check does not lean on dexterity_modifier alone.
SPOT_VALUES = {
    "today": {7: -2, 8: -1, 9: -1, 16: 3},
    "shared_ladder": {7: -1, 8: 0, 9: 0, 16: 3},
}


class RecordingRoller(SeededStubRoller):
    def __init__(self, seed):
        super().__init__(seed)
        self.damage_rolls: list[list[str]] = []
        self.modifiers: dict[str, list[tuple[int, int | None]]] = {}

    def roll(self, specification, *, purpose, **keywords):
        if purpose == "attack":
            self.damage_rolls.append([])
        if purpose == "damage":
            self.damage_rolls[-1].append(specification.strip().lower())
        self.modifiers.setdefault(purpose, []).append(
            (keywords.get("modifier", 0), keywords.get("target_number"))
        )
        return super().roll(specification, purpose=purpose, **keywords)


def runner_for(attacker, defender, roller):
    state = BattleState(arena_radius=8, combatants=[attacker, defender])
    return engine.TurnRunner(state, roller, lambda event: None)


def check_case(
    variant: str, weapon_id: str, strength: int, dexterity: int, missile_policy: str
) -> list[str]:
    failures = []
    variants.install(variant, missile_policy)
    attacker = figures.figure(
        1,
        strength=strength,
        dexterity=dexterity,
        weapon_id=weapon_id,
        armour_id="none",
        position=(0, 0),
        facing=0,
    )
    defender = figures.figure(2, strength=12, weapon_id="broadsword", armour_id="leather_armor", position=(1, 0), facing=3)
    roller = RecordingRoller(seed=7)
    runner = runner_for(attacker, defender, roller)
    weapon = attacker.weapon
    bonus = variants.damage_bonus(attacker, weapon)
    expected = variants.adjusted_expression(weapon.damage, bonus) if bonus else weapon.damage
    count, sides, _modifier = parse_dice_expression(weapon.damage)
    dice_only = f"{count}d{sides}"
    critical_hits = 0
    for _ in range(ATTACKS):
        attacker.weapon = weapon  # a fumble may drop or stress it
        attacker.off_balance = False
        defender.fatigue = defender.body = 10_000
        runner.resolve_attack(attacker, defender, ranged=weapon.is_missile)
        rolls = roller.damage_rolls[-1]
        if not rolls:
            continue
        if rolls[0] != expected.lower():
            failures.append(f"first damage roll {rolls[0]!r}, expected {expected!r}")
            break
        for later in rolls[1:]:
            critical_hits += 1
            if later != dice_only:
                failures.append(f"critical's later roll {later!r} is not dice only")
    forecast, _rationale = policy._attack_forecast(attacker, defender, ranged=weapon.is_missile)
    stops = combat.applied_armour_stops(defender.stops, weapon.weapon_class, defender.armour_tier)
    if forecast.damage_expression != expected:
        failures.append(f"forecast names {forecast.damage_expression!r}, expected {expected!r}")
    exact = round(combat_math.expected_landed_damage(expected, stops), 2)
    if abs(forecast.expected_damage - exact) > 0.011:
        failures.append(f"forecast expects {forecast.expected_damage}, exact {exact}")
    if attacker.weapon.damage != weapon.damage:
        failures.append("forecast left the adjusted weapon in the hand")
    print(
        f"{variant:8} {missile_policy:15} {weapon_id:15} STR {strength:2} DEX "
        f"{dexterity:2}: bonus {bonus:+d} "
        f"rolls {expected:7} crit rolls checked {critical_hits:3} "
        f"forecast {forecast.damage_expression:7} {'ok' if not failures else 'FAIL'}"
    )
    return failures


def check_untouched(variant: str) -> list[str]:
    """Bare hands in an HTH strike and a bear's bite keep their own dice."""
    failures = []
    variants.install(variant)
    attacker = figures.figure(1, strength=18, weapon_id=None, armour_id="none", position=(0, 0), facing=0)
    defender = figures.figure(2, strength=12, weapon_id="broadsword", armour_id="none", position=(1, 0), facing=3)
    roller = RecordingRoller(seed=11)
    runner = runner_for(attacker, defender, roller)
    unarmed = engine.TurnRunner._unarmed_weapon(attacker)
    bear = figures.beast(3, "Black Bear", position=(0, 0), facing=0)
    bear_runner = runner_for(bear, defender, roller)
    seen = set()
    for _ in range(400):
        defender.fatigue = defender.body = 10_000
        attacker.off_balance = bear.off_balance = False
        runner.resolve_attack(attacker, defender, ranged=False, weapon_override=unarmed)
        seen.update(roller.damage_rolls[-1][:1])
        bear_runner.resolve_attack(bear, defender, ranged=False)
        seen.update(roller.damage_rolls[-1][:1])
    allowed = {unarmed.damage.lower(), bear.weapon.damage.lower()}
    if not seen <= allowed:
        failures.append(f"bare hands or a beast rolled {sorted(seen - allowed)}")
    print(f"{variant:8} bare hands STR 18 rolls {unarmed.damage}, Black Bear STR {bear.strength} rolls {bear.weapon.damage}: seen {sorted(seen)} {'ok' if not failures else 'FAIL'}")
    return failures


def check_hth_strike(variant: str) -> list[str]:
    """``_hth_strike_forecast``: a STR 18 dagger takes the bonus, bare hands do not."""
    failures = []
    variants.install(variant)
    defender = figures.figure(2, strength=12, weapon_id="broadsword", armour_id="none", position=(1, 0), facing=3)
    seen = []
    for weapon_id in ("dagger", "broadsword"):
        striker = figures.figure(1, strength=18, weapon_id=weapon_id, armour_id="none", position=(0, 0), facing=0)
        state = BattleState(arena_radius=8, combatants=[striker, defender])
        forecast, _rationale = policy._hth_strike_forecast(state, striker, defender)
        if weapon_id == "dagger":
            bonus = variants.damage_bonus(striker, striker.weapon)
            expected = variants.adjusted_expression(striker.weapon.damage, bonus) if bonus else striker.weapon.damage
        else:
            expected = combat_math.bare_handed_expression(striker)
        if forecast.damage_expression != expected:
            failures.append(f"HTH strike with {weapon_id} forecasts {forecast.damage_expression!r}, expected {expected!r}")
        if striker.weapon.damage != figures.weapon(weapon_id).damage:
            failures.append("HTH strike forecast left the adjusted weapon in the hand")
        seen.append(f"{weapon_id} {forecast.damage_expression}")
    print(f"{variant:10} HTH strike forecast at STR 18: {', '.join(seen)} {'ok' if not failures else 'FAIL'}")
    return failures


def import_every_engine_module() -> None:
    """Import every ``tarmar_engine`` and ``tarmar_rules`` module, so none escapes."""
    for package in (tarmar_engine, tarmar_rules):
        for module in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            importlib.import_module(module.name)


def observed_dexterity(variant: str, dexterity: int) -> dict[str, int]:
    """What the engine and the policy read for a DEX ``dexterity`` figure."""
    variants.install(variant)
    figure = figures.figure(
        1,
        strength=12,
        dexterity=dexterity,
        weapon_id="broadsword",
        armour_id="none",
        position=(0, 0),
        facing=0,
    )
    partner = figures.figure(
        2,
        strength=12,
        weapon_id="broadsword",
        armour_id="none",
        position=(1, 0),
        facing=3,
    )
    roller = RecordingRoller(seed=3)
    runner_for(figure, partner, roller).phase_initiative()
    initiative = dict(roller.modifiers["initiative"][:1])
    roller.modifiers.clear()
    partner.fatigue = partner.body = figure.fatigue = figure.body = 10_000
    runner = runner_for(figure, partner, roller)
    runner.resolve_attack(figure, partner, ranged=False)
    attack_modifier = roller.modifiers["attack"][0][0]
    runner.resolve_attack(partner, figure, ranged=False)
    dodge_target = roller.modifiers["attack"][1][1]
    forecast, _rationale = policy._attack_forecast(figure, partner, ranged=False)
    return {
        "dex_bonus": figure.dex_bonus,
        "initiative": next(iter(initiative)),
        "attack": attack_modifier,
        "forecast": forecast.bonus,
        "dodge_target": dodge_target,
    }


def check_dexterity(variant: str) -> list[str]:
    """DEX's step under ``variant``, everywhere the engine and the policy read it."""
    failures = []
    variants.install(variant)
    expected_function = variants.dex_modifier
    if variant == variants.SHARED_LADDER:
        expected_function = variants.shared_ladder
    for module, name in variants.dex_modifier_bindings():
        if getattr(module, name) is not expected_function:
            bound = f"{module.__name__}.{name}"
            failures.append(f"{bound} is not {expected_function.__name__}")
    neutral = observed_dexterity(variant, NEUTRAL_DEXTERITY)
    seen = []
    for dexterity in DEXTERITIES:
        step = variants.dexterity_modifier(variant, dexterity)
        spot = SPOT_VALUES.get(variant, SPOT_VALUES["today"]).get(dexterity)
        if spot is not None and step != spot:
            failures.append(f"DEX {dexterity}: step {step:+d}, expected {spot:+d}")
        observed = observed_dexterity(variant, dexterity)
        expected = {
            "dex_bonus": step,
            "initiative": step,
            "attack": neutral["attack"] + step,
            "forecast": neutral["attack"] + step,
            "dodge_target": neutral["dodge_target"] + max(0, step),
        }
        for key, value in expected.items():
            if observed[key] != value:
                failures.append(
                    f"DEX {dexterity} {key}: {observed[key]}, expected {value}"
                )
        seen.append(f"{dexterity}:{observed['attack']:+d}/{observed['initiative']:+d}")
    print(
        f"{variant:13} DEX to-hit/initiative modifier {' '.join(seen)} "
        f"{'ok' if not failures else 'FAIL'}"
    )
    return failures


def main() -> None:
    import_every_engine_module()
    failures = []
    for variant in variants.VARIANTS:
        for weapon_id, strength, dexterity in CASES:
            for missile_policy in ("bows_and_slings", "all_missiles"):
                weapon = figures.weapon(weapon_id)
                if missile_policy == "all_missiles" and not weapon.is_missile:
                    continue
                failures += check_case(
                    variant, weapon_id, strength, dexterity, missile_policy
                )
        failures += check_untouched(variant)
        failures += check_hth_strike(variant)
        failures += check_dexterity(variant)
    failures += check_dexterity("today")  # after F: its rebinding is undone
    assert WeaponState().item_id == ""
    if failures:
        print("\n".join(failures))
        raise SystemExit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
