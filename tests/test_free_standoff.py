"""Free fights do not stand off (tarmar-engine #90).

Two figures out of hand-to-hand, each with a bow or crossbow in hand, stood
beside each other until the turn limit: one chose DEFEND every turn and the
other DEFEND or DISENGAGE. A missile weapon cannot be shot by an engaged
figure once its One Last Shot is spent, and it cannot be swung at all, so
neither could deal a blow where it stood. DEFEND was still priced by "the
expected melee damage from adjacent enemies, if all swing", and that sum
took a swing with the bow or crossbow the enemy held. A blow the engine
never lets the enemy make outscored the step away that would have freed
both weapons.

DEFEND's threat is now the blows the adjacent enemies' own menus would aim
at the figure, and DODGE's the shots the menus of enemies with a missile
weapon in hand would. The tests here hold each to the enemy's menu over a
set of boards, then put the stand-off boards on the table and play whole
seeded fights on them with the policy on both sides. Before the fix none of
the fights on the free boards ended inside the grid probe's 150 turns, on
any seed: no dice were rolled at all.
"""

from collections.abc import Callable
from dataclasses import replace
from unittest import TestCase

from tarmar_engine import actions, engine, policy
from tarmar_engine.state import BattleState, CombatantState, WeaponState

from .test_battle_rules_pass import DAGGER, SMALL_BOW, THROWN_ROCK
from .test_engine import SeededStubRoller, duel_state
from .test_forecast_penalties import option
from .test_hth_table_and_destinations import LIGHT_CROSSBOW, PLATE, in_hand_to_hand
from .test_policy import make_beast_actor
from .test_state import make_combatant

LIGHT_ARMOUR = {"armour_tier": "Light", "stops": 2}
SPEAR = WeaponState(
    item_id="spear",
    name="Spear",
    weapon_class="Piercing",
    damage="1d6+1",
    str_req=11,
    is_thrown=True,
)
#: The arena every board here is fought in; a figure at its radius on the
#: row through the centre has its back to the edge.
ARENA_RADIUS = 8
#: Seeds each board's fight is played on.
FIGHT_SEEDS = range(12)
#: The turns a fight must end within. The grid probe that measured the issue
#: stopped a fight at 150; the longest of these runs under 60.
FIGHT_TURN_LIMIT = 100
DEFEND = "k"
DISENGAGE = "n"
DODGE = "c"
ATTACK = "j"
#: A beast's body low enough to count as badly wounded (below
#: ``policy.HURT_THRESHOLD`` of the 27 it starts with).
WOUNDED_BODY = 6
#: A movement modifier above the default, so the figure may close with a
#: slower enemy ("has a lower movement modifier than you").
FASTER = 1


def scores(state: BattleState, figure: CombatantState) -> dict[str, float]:
    """The score of each option on ``figure``'s menu, by its letter."""
    decision = policy.choose_option(state, figure)
    return {candidate.letter: candidate.score for candidate in decision.candidates}


def menu_forecasts(
    state: BattleState,
    figure: CombatantState,
    target: CombatantState,
    options: frozenset[str],
) -> list[float]:
    """What ``figure``'s whole menu, every target listed, forecasts for each
    of ``options`` it may aim at ``target``: the forecasts' own scores, which
    no caution or keeping of a weapon has adjusted."""
    decision = policy.choose_option(state, figure, every_target=True)
    return [
        candidate.forecast.score
        for candidate in decision.candidates
        if actions.base_option(candidate.letter) in options
        and candidate.target_id == target.combatant_id
        and candidate.forecast is not None
    ]


def incoming_threat(state: BattleState, actor: CombatantState) -> float:
    """The melee threat DEFEND and DISENGAGE are priced by: the blows the
    enemies beside ``actor`` would aim at it, added as the menu adds them."""
    return policy._threat_damage(policy._incoming_melee_blows(state, actor))


def actor_and(*others: CombatantState, **actor_fields: object) -> BattleState:
    """The Actor (id 1) at the centre facing east, on the "near" team, and
    the figures given."""
    fields = {"name": "Actor", "q": 0, "r": 0, "facing": 0, "team": "near"}
    actor = make_combatant(1, **{**fields, **actor_fields})
    return BattleState(arena_radius=ARENA_RADIUS, combatants=[actor, *others])


def foe(combatant_id: int = 2, **fields: object) -> CombatantState:
    """An enemy of the Actor's, by default in the hex east of it, facing it."""
    placed = {"name": f"Foe {combatant_id}", "q": 1, "r": 0, "facing": 3, "team": "far"}
    return make_combatant(combatant_id, **{**placed, **fields})


def ally(**fields: object) -> CombatantState:
    """An ally of the Actor's (id 9), bare-handed unless given a weapon, so
    engaging nobody; by default two hexes east of the Actor, on the far side
    of a foe in the hex between."""
    placed = {"name": "Ally", "q": 2, "r": 0, "facing": 3, "team": "near"}
    return make_combatant(9, **{**placed, "weapon": WeaponState(), **fields})


def held_by_the_ally(state: BattleState, *, foe_holds: bool = False) -> BattleState:
    """Foe 2 in a hold with the Ally: held by it, or with ``foe_holds``
    holding it."""
    captor, captive = (2, 9) if foe_holds else (9, 2)
    state.by_id(captor).grappling = captive
    state.by_id(captive).grappled_by = captor
    return state


def melee_boards() -> dict[str, BattleState]:
    """Boards an enemy's melee blows at the Actor are read on, by what they
    show. In each the Actor is figure 1."""
    return {
        "a swordsman": actor_and(foe()),
        "a beast": actor_and(make_beast_actor(2, q=1, r=0, facing=3, team="far")),
        "an archer, its last shot spent": actor_and(
            foe(weapon=SMALL_BOW, last_shot_spent=True)
        ),
        "an archer with its last shot": actor_and(foe(weapon=SMALL_BOW)),
        "an archer with a dagger and a sword carried": actor_and(
            foe(
                weapon=SMALL_BOW,
                last_shot_spent=True,
                spare_weapons=[DAGGER, make_combatant().weapon],
            )
        ),
        "a dagger with no way into close": actor_and(foe(weapon=DAGGER)),
        "a dagger that may close": actor_and(
            foe(weapon=DAGGER, movement_modifier=FASTER)
        ),
        "bare hands with no way into close": actor_and(
            foe(), foe(3, q=0, r=1, facing=4, weapon=WeaponState())
        ),
        "bare hands that may close": actor_and(
            foe(weapon=WeaponState(), movement_modifier=FASTER)
        ),
        "a swordsman down beside one standing": actor_and(
            foe(), foe(3, q=0, r=1, facing=4, prone=True)
        ),
        "a swordsman the ally holds": held_by_the_ally(actor_and(foe(), ally())),
        "a swordsman holding the ally": held_by_the_ally(
            actor_and(foe(), ally()), foe_holds=True
        ),
        "a swordsman in close with the ally": in_hand_to_hand(
            actor_and(foe(), ally()), 2, 9
        ),
        "an archer in close with the ally, faster than the actor": in_hand_to_hand(
            actor_and(
                foe(weapon=SMALL_BOW, last_shot_spent=True, movement_modifier=FASTER),
                ally(),
            ),
            2,
            9,
        ),
        "a swordsman behind the actor, free to charge": actor_and(foe(), facing=3),
        "a swordsman beside the actor, another in charge reach": actor_and(
            foe(), foe(3, q=-3, r=0, facing=0)
        ),
    }


def shot_boards() -> dict[str, BattleState]:
    """Boards an enemy's shots at the Actor are read on, by what they show.
    In each the Actor is figure 1, three hexes west of the centre unless the
    board says where it stands."""
    away = {"q": -3, "r": 0}
    sword = make_combatant().weapon
    return {
        "a loaded bow": actor_and(foe(weapon=SMALL_BOW), **away),
        "a loaded crossbow": actor_and(foe(weapon=LIGHT_CROSSBOW), **away),
        "a crossbow two turns from loaded": actor_and(
            foe(weapon=replace(LIGHT_CROSSBOW, reload_turns_left=2)), **away
        ),
        "an archer the ally engages, its last shot spent": actor_and(
            foe(weapon=SMALL_BOW, facing=0, last_shot_spent=True),
            ally(weapon=sword),
            **away,
        ),
        "an archer the ally engages, its last shot for the ally": actor_and(
            foe(weapon=SMALL_BOW, facing=0), ally(weapon=sword), **away
        ),
        "an archer with its last shot, the actor behind it": actor_and(
            foe(weapon=SMALL_BOW, facing=0), ally(weapon=sword), q=0, r=0, facing=3
        ),
        "an archer down": actor_and(foe(weapon=SMALL_BOW, prone=True), **away),
        "an archer in close with the ally": in_hand_to_hand(
            actor_and(foe(weapon=SMALL_BOW), ally(), **away), 2, 9
        ),
        "a dagger to throw, a sword carried": actor_and(
            foe(weapon=DAGGER, spare_weapons=[sword]), **away
        ),
        "a dagger to throw, the only weapon": actor_and(foe(weapon=DAGGER), **away),
        "a swordsman": actor_and(foe(), **away),
        "three spears to throw": actor_and(
            foe(weapon=SPEAR),
            foe(3, q=1, r=1, weapon=SPEAR),
            foe(4, q=2, r=-1, weapon=SPEAR),
            **away,
        ),
        "a bow and a crossbow": actor_and(
            foe(weapon=SMALL_BOW), foe(3, q=1, r=1, weapon=LIGHT_CROSSBOW), **away
        ),
    }


def cornered_archer() -> BattleState:
    """An unarmoured crossbowman beside an archer in plate whose back is to
    the arena's edge, both One Last Shots spent: the board the issue's
    matchup settled into."""
    crossbowman = make_combatant(
        1,
        name="Crossbowman",
        q=ARENA_RADIUS - 1,
        r=0,
        facing=0,
        weapon=LIGHT_CROSSBOW,
        dexterity=10,
        last_shot_spent=True,
    )
    archer = make_combatant(
        2,
        name="Archer",
        q=ARENA_RADIUS,
        r=0,
        facing=3,
        weapon=SMALL_BOW,
        last_shot_spent=True,
        **PLATE,
    )
    return BattleState(arena_radius=ARENA_RADIUS, combatants=[crossbowman, archer])


def archers_in_the_open() -> BattleState:
    """A crossbowman and an archer in light armour beside each other in the
    middle of the arena, both One Last Shots spent: each has room to step."""
    crossbowman = make_combatant(
        1,
        name="Crossbowman",
        q=0,
        r=0,
        facing=0,
        weapon=LIGHT_CROSSBOW,
        dexterity=13,
        last_shot_spent=True,
    )
    archer = make_combatant(
        2,
        name="Archer",
        q=1,
        r=0,
        facing=3,
        weapon=SMALL_BOW,
        last_shot_spent=True,
        **LIGHT_ARMOUR,
    )
    return BattleState(arena_radius=ARENA_RADIUS, combatants=[crossbowman, archer])


def held_crossbowman_and_plate_archer() -> BattleState:
    """The issue's matchup as its grid probe began it: an unarmoured
    crossbowman and an archer in plate, in hand-to-hand."""
    crossbowman = make_combatant(
        1,
        name="Crossbowman",
        q=0,
        r=0,
        facing=0,
        weapon=LIGHT_CROSSBOW,
        dexterity=10,
    )
    archer = make_combatant(
        2, name="Archer", q=1, r=0, facing=3, weapon=SMALL_BOW, **PLATE
    )
    return in_hand_to_hand(
        BattleState(arena_radius=ARENA_RADIUS, combatants=[crossbowman, archer])
    )


def wounded_wolf_and_archer() -> BattleState:
    """A badly wounded wolf beside an unarmoured archer whose One Last Shot
    is spent. The wolf guarded itself and the archer guarded against the
    wolf, every turn."""
    wolf = make_beast_actor(1, name="Wolf", q=0, r=0, facing=0, body=WOUNDED_BODY)
    archer = make_combatant(
        2,
        name="Archer",
        q=1,
        r=0,
        facing=3,
        weapon=SMALL_BOW,
        last_shot_spent=True,
    )
    return BattleState(arena_radius=ARENA_RADIUS, combatants=[wolf, archer])


def turns_to_a_finish(build: Callable[[], BattleState], seed: int) -> int | None:
    """The turn a seeded fight on ``build``'s board ends on, the policy
    choosing for both figures, or ``None`` if both still stand after
    :data:`FIGHT_TURN_LIMIT` turns."""
    state = build()
    roller = SeededStubRoller(seed)
    for turn in range(1, FIGHT_TURN_LIMIT + 1):
        engine.run_turn(state, roller, lambda event: None, policy.choose_option)
        if not all(figure.active for figure in state.combatants):
            return turn
    return None


class DefendThreatTest(TestCase):
    """DEFEND is priced by the blows the adjacent enemies' menus would aim at
    the figure."""

    def test_a_missile_weapon_in_hand_is_no_melee_threat(self):
        for weapon in (SMALL_BOW, LIGHT_CROSSBOW, THROWN_ROCK):
            with self.subTest(weapon=weapon.name):
                state = duel_state()
                state.by_id(2).weapon = weapon
                actor = state.by_id(1)
                self.assertEqual(incoming_threat(state, actor), 0.0)
                defend = option(state, DEFEND)
                self.assertEqual(defend.score, 0.0)
                self.assertIn("(0.000 expected incoming damage / 2", defend.rationale)

    def test_the_blow_read_for_an_enemy_is_the_one_its_menu_holds(self):
        """On every board, for every enemy beside the actor: a blow is read
        exactly when the enemy's own menu holds an ATTACK, CHARGE ATTACK or
        HTH ATTACK it may aim at the actor, and it is the one of them
        forecasting most."""
        for label, state in melee_boards().items():
            actor = state.by_id(1)
            for enemy in state.enemies_of(actor):
                if not policy.combat_math.figures_adjacent(actor, enemy):
                    continue
                with self.subTest(board=label, enemy=enemy.name):
                    on_its_menu = menu_forecasts(
                        state, enemy, actor, policy.MELEE_BLOW_OPTIONS
                    )
                    blow = policy._melee_blow_at(state, enemy, actor)
                    self.assertEqual(
                        None if blow is None else blow.score,
                        max(on_its_menu, default=None),
                    )

    def test_the_threat_is_the_adjacent_enemies_menu_blows(self):
        for label, state in melee_boards().items():
            actor = state.by_id(1)
            with self.subTest(board=label):
                expected = sum(
                    max(
                        menu_forecasts(state, enemy, actor, policy.MELEE_BLOW_OPTIONS),
                        default=0.0,
                    )
                    for enemy in state.enemies_of(actor)
                    if policy.combat_math.figures_adjacent(actor, enemy)
                )
                self.assertAlmostEqual(incoming_threat(state, actor), expected)

    def test_the_boards_show_each_kind_of_blow_and_each_kind_of_none(self):
        """What the two tests above cover: which enemy on which board has a
        blow at the actor, by its id, so a reading of none anywhere, or of
        one everywhere, would not pass them unnoticed."""
        with_a_blow = {
            (label, enemy.combatant_id)
            for label, state in melee_boards().items()
            for enemy in state.enemies_of(state.by_id(1))
            if policy._melee_blow_at(state, enemy, state.by_id(1)) is not None
        }
        self.assertEqual(
            with_a_blow,
            {
                ("a swordsman", 2),
                ("a beast", 2),
                ("a dagger with no way into close", 2),
                ("a dagger that may close", 2),
                ("bare hands with no way into close", 2),
                ("bare hands that may close", 2),
                ("a swordsman down beside one standing", 2),
                ("an archer in close with the ally, faster than the actor", 2),
                ("a swordsman behind the actor, free to charge", 2),
                ("a swordsman beside the actor, another in charge reach", 2),
            },
        )

    def test_a_bare_handed_enemy_counts_only_with_a_way_into_close(self):
        """Beside an armed actor a bare-handed enemy with no entry condition
        has no strike on its menu, and adds nothing to a swordsman's swing."""
        state = melee_boards()["bare hands with no way into close"]
        actor, swordsman, bare_handed = state.combatants
        self.assertIsNone(policy._melee_blow_at(state, bare_handed, actor))
        swing = policy._melee_blow_at(state, swordsman, actor)
        assert swing is not None
        self.assertEqual(incoming_threat(state, actor), swing.score)

    def test_a_strike_in_close_is_priced_as_the_strike(self):
        """Bare hands are priced by the HTH strike's own forecast (the HTH
        bonus to hit, bare-handed damage), not as a swing with no weapon."""
        state = melee_boards()["bare hands that may close"]
        actor, enemy = state.combatants
        strike = policy._hth_strike_forecast(state, enemy, actor)[0]
        self.assertEqual(incoming_threat(state, actor), strike.score)
        self.assertGreater(strike.score, 0.0)

    def test_a_dagger_that_may_close_threatens_its_better_blow(self):
        state = melee_boards()["a dagger that may close"]
        actor, enemy = state.combatants
        swing = policy._attack_forecast(enemy, actor, ranged=False)[0].score
        strike = policy._hth_strike_forecast(state, enemy, actor)[0].score
        self.assertNotEqual(swing, strike)
        self.assertEqual(incoming_threat(state, actor), max(swing, strike))

    def test_an_archer_in_close_with_an_ally_may_strike_the_actor(self):
        """In hand-to-hand the menu is the HTH table whatever is in hand, so
        an archer there strikes bare-handed at any enemy an entry condition
        admits, the actor beside it included."""
        label = "an archer in close with the ally, faster than the actor"
        state = melee_boards()[label]
        actor, enemy = state.by_id(1), state.by_id(2)
        strike = policy._hth_strike_forecast(state, enemy, actor)[0]
        self.assertEqual(incoming_threat(state, actor), strike.score)
        self.assertGreater(option(state, DEFEND).score, 0.0)

    def test_a_charger_not_yet_beside_the_actor_is_left_out_of_the_threat(self):
        """The threat is the adjacent enemies', as it was. An enemy whose
        charge would reach the actor has the blow on its menu, and it is not
        read or counted until the enemy stands beside the actor."""
        state = melee_boards()["a swordsman beside the actor, another in charge reach"]
        actor, beside, charger = state.combatants
        self.assertTrue(
            menu_forecasts(state, charger, actor, policy.MELEE_BLOW_OPTIONS)
        )
        self.assertIsNone(policy._melee_blow_at(state, charger, actor))
        swing = policy._melee_blow_at(state, beside, actor)
        assert swing is not None
        self.assertEqual(incoming_threat(state, actor), swing.score)

    def test_a_swordsman_beside_an_archer_is_the_whole_threat(self):
        """Two adjacent enemies, one with a sword and one with a bow: the
        threat is the sword's swing and nothing more."""
        both = BattleState(
            arena_radius=6,
            combatants=[
                make_combatant(1, q=0, r=0, facing=0, team="near"),
                make_combatant(2, q=1, r=0, facing=3, team="far"),
                make_combatant(3, q=0, r=1, facing=4, weapon=SMALL_BOW, team="far"),
            ],
        )
        sword_alone = duel_state()
        threat = incoming_threat(both, both.by_id(1))
        self.assertGreater(threat, 0.0)
        self.assertEqual(threat, incoming_threat(sword_alone, sword_alone.by_id(1)))


class WoundedBeastGuardTest(TestCase):
    """A badly wounded beast guards itself against a blow that can come, and
    only then."""

    def wolf_and(self, enemy: CombatantState) -> BattleState:
        wolf = make_beast_actor(
            1, name="Wolf", q=0, r=0, facing=0, body=WOUNDED_BODY, team="near"
        )
        return BattleState(arena_radius=ARENA_RADIUS, combatants=[wolf, enemy])

    def test_beside_a_swordsman_it_takes_the_guard_bonus(self):
        defend = option(self.wolf_and(foe()), DEFEND)
        self.assertGreaterEqual(defend.score, policy.WOUNDED_BEAST_DEFEND_BONUS)
        self.assertIn("wounded beast guarding itself", defend.rationale)

    def test_beside_an_archer_that_cannot_strike_it_takes_none(self):
        state = self.wolf_and(foe(weapon=SMALL_BOW, last_shot_spent=True))
        defend = option(state, DEFEND)
        self.assertEqual(defend.score, 0.0)
        self.assertNotIn("wounded beast", defend.rationale)
        self.assertEqual(
            policy.choose_option(state, state.by_id(1)).chosen.letter, ATTACK
        )


class DodgeThreatTest(TestCase):
    """DODGE is priced by the shots the enemies' menus would aim at the
    figure."""

    def test_a_shot_is_read_for_a_missile_weapon_when_its_menu_holds_one(self):
        """On every board, for every enemy: with a missile weapon in hand a
        shot is read exactly when the enemy's own menu holds a MISSILE
        ATTACK or ONE LAST SHOT it may aim at the actor. With a hand weapon
        it may throw, none is read, though the throw is on its menu
        (tarmar-engine #100)."""
        for label, state in shot_boards().items():
            actor = state.by_id(1)
            for enemy in state.enemies_of(actor):
                with self.subTest(board=label, enemy=enemy.name):
                    on_its_menu = menu_forecasts(
                        state, enemy, actor, policy.SHOT_OPTIONS
                    )
                    shoots = policy._shots_at(state, enemy, actor) is not None
                    if enemy.weapon.is_missile:
                        self.assertEqual(shoots, bool(on_its_menu))
                    else:
                        self.assertFalse(shoots)

    def test_a_thrown_hand_weapon_is_on_its_holders_menu_and_not_dodged(self):
        """The boards that show the narrowing: each thrower's menu holds the
        throw at the actor, and DODGE counts none of them. Three spearmen
        leave it at nothing, where a flat score each would outscore every
        MOVE and CHARGE and hold a fight of teams in plate still."""
        for label in (
            "a dagger to throw, a sword carried",
            "a dagger to throw, the only weapon",
            "three spears to throw",
        ):
            state = shot_boards()[label]
            actor = state.by_id(1)
            with self.subTest(board=label):
                for enemy in state.enemies_of(actor):
                    self.assertTrue(
                        menu_forecasts(state, enemy, actor, policy.SHOT_OPTIONS)
                    )
                dodge = option(state, DODGE)
                self.assertEqual(dodge.score, 0.0)
                self.assertIn("0 missile threat(s)", dodge.rationale)

    def test_dodge_is_priced_by_the_shots_that_can_be_loosed_at_the_actor(self):
        """Each enemy whose menu holds a shot at the actor counts by what its
        shots forecast: in full at :data:`policy.FULL_THREAT` a turn, and by
        its share under it, as DEFEND counts the blows beside a figure. It
        was a flat 0.300 for each such enemy whatever its shot could do
        (tarmar-engine #89, #100)."""
        shots = {
            "a loaded bow": (1.829,),
            "a loaded crossbow": (3.29,),
            "a crossbow two turns from loaded": (),
            "an archer the ally engages, its last shot spent": (),
            "an archer the ally engages, its last shot for the ally": (),
            "an archer with its last shot, the actor behind it": (2.564,),
            "an archer down": (),
            "an archer in close with the ally": (),
            "a dagger to throw, a sword carried": (),
            "a dagger to throw, the only weapon": (),
            "a swordsman": (),
            "three spears to throw": (),
            "a bow and a crossbow": (1.829, 3.29),
        }
        boards = shot_boards()
        self.assertEqual(set(shots), set(boards))
        for label, state in boards.items():
            with self.subTest(board=label):
                actor = state.by_id(1)
                read = tuple(
                    loosed[0]
                    for enemy in state.enemies_of(actor)
                    if (loosed := policy._shots_at(state, enemy, actor)) is not None
                )
                self.assertEqual(read, shots[label])
                scale = sum(
                    min(1.0, forecast / policy.FULL_THREAT) for forecast in read
                )
                dodge = option(state, DODGE)
                self.assertEqual(
                    dodge.score,
                    policy.product_of(
                        policy.DODGE_BASE_SCORE, policy.round_score(scale)
                    ),
                )
                self.assertIn(f"{len(read)} missile threat(s)", dodge.rationale)

    def test_a_shot_worth_the_full_threat_is_dodged_for_what_it_was(self):
        """A loaded crossbow's bolt at an unarmoured figure forecasts over
        :data:`policy.FULL_THREAT`: the dodge is the 0.300 it was. The bow's
        arrow forecasts a little under it, and its dodge a little under."""
        boards = shot_boards()
        crossbow = option(boards["a loaded crossbow"], DODGE)
        self.assertEqual(crossbow.score, policy.DODGE_BASE_SCORE)
        self.assertIn(
            "1 missile threat(s): 0.300 base x 1.000 threat scale (3.290 "
            "expected incoming damage from Foe 2 / 2, capped at 1.000) = 0.300",
            crossbow.rationale,
        )
        bow = option(boards["a loaded bow"], DODGE)
        self.assertEqual(bow.score, 0.274)
        both = option(boards["a bow and a crossbow"], DODGE)
        self.assertEqual(both.score, 0.574)
        self.assertIn(
            "2 missile threat(s): 0.300 base x (0.914 threat scale (1.829 "
            "expected incoming damage from Foe 2 / 2, capped at 1.000) + 1.000 "
            "threat scale (3.290 expected incoming damage from Foe 3 / 2, "
            "capped at 1.000)) = 0.574",
            both.rationale,
        )


class StandOffMenuTest(TestCase):
    """On the stand-off boards the step away outscores a guard against
    nothing, so a figure with room to step takes it."""

    def test_the_figure_holding_a_cornered_archer_steps_away(self):
        state = cornered_archer()
        crossbowman, archer = state.by_id(1), state.by_id(2)
        decision = policy.choose_option(state, crossbowman)
        self.assertEqual(decision.chosen.letter, DISENGAGE)
        self.assertEqual(scores(state, crossbowman)[DEFEND], 0.0)
        self.assertEqual(scores(state, archer)[DEFEND], 0.0)

    def test_two_engaged_archers_in_the_open_step_apart(self):
        state = archers_in_the_open()
        for figure in state.combatants:
            with self.subTest(figure=figure.name):
                decision = policy.choose_option(state, figure)
                self.assertEqual(decision.chosen.letter, DISENGAGE)
                self.assertEqual(scores(state, figure)[DEFEND], 0.0)

    def test_a_figure_engaged_by_a_swordsman_still_defends_over_stepping(self):
        """The guard against a blow that can come keeps its price: an archer
        a swordsman has closed on, its last shot spent, defends."""
        state = duel_state()
        archer = state.by_id(1)
        archer.weapon = SMALL_BOW
        archer.last_shot_spent = True
        decision = policy.choose_option(state, archer)
        self.assertEqual(decision.chosen.letter, DEFEND)
        self.assertGreater(decision.chosen.score, scores(state, archer)[DISENGAGE])


class StandOffFightTest(TestCase):
    """Whole seeded fights on the stand-off boards end."""

    def test_every_fight_ends_well_inside_the_turn_limit(self):
        for label, build in (
            ("cornered archer", cornered_archer),
            ("archers in the open", archers_in_the_open),
            ("the issue's matchup", held_crossbowman_and_plate_archer),
            ("a wounded wolf and an archer", wounded_wolf_and_archer),
        ):
            for seed in FIGHT_SEEDS:
                with self.subTest(board=label, seed=seed):
                    self.assertIsNotNone(turns_to_a_finish(build, seed))
