"""A disarmed figure that cannot run jogs to a weapon or into its foe
(tarmar-engine #115).

Seated as a game seats them, two figures whose weapons had broken on
fumbles stood two and three hexes apart for the rest of the fight. A figure
in chainmail or heavier, or under a Medium load, may not run, so it has no
MOVE (action-options.md: "a | MOVE | Run/Sprint"); bare hands make no CHARGE
ATTACK; and the AI's DODGE, which the same table moves at "Jog or less",
jogged only at a missile threat. Both chose DODGE, standing, every turn to
the 1000th.

The menu is the rules' and is not changed. The AI's DODGE now says where
its jog goes when no missile threat names it and the figure has no weapon
in hand and no MOVE: to a weapon lying on the ground, as far as the hex it
can be picked up from, or with none at the nearest enemy it may fight in
close once beside it. The boards below are the ones the dead ends were
traced on, `probes/common_sense` scenarios 9, 11 and 20.
"""

from dataclasses import replace
from unittest import TestCase

from tarmar_engine import actions, combat_math, engine, hexes, movement, policy
from tarmar_engine.state import BattleState, CombatantState, GroundWeapon, WeaponState

from .test_battle_rules_pass import DAGGER, SMALL_BOW
from .test_engine import SeededStubRoller
from .test_forecast_penalties import option
from .test_hth_table_and_destinations import LIGHT_CROSSBOW, PLATE
from .test_state import make_combatant

MOVE = "a"
CHARGE = "b"
DODGE = "c"
DROP = "d"
HTH_ATTACK = "t"
PICK_UP_WEAPON = "q"
BARE_HANDS = WeaponState()
BOTH_BARE_HANDED = "both bare-handed"
#: A figure in Plate Armor at STR 12 as tarmar-studio seats one, its weapon
#: gone: DEX less the armour's 5, no Run, and, Overloaded, a Walk of 1 that
#: its Jog falls back to.
DISARMED_IN_PLATE = {
    **PLATE,
    "weapon": BARE_HANDS,
    "dexterity": 7,
    "move_walk": 1,
    "move_jog": 1,
    "move_run": 0,
}
#: The same in Leather Armor under a Medium load: no Run, a Jog of 5.
DISARMED_IN_LEATHER = {
    "armour_tier": "Light",
    "stops": 2,
    "weapon": BARE_HANDS,
    "dexterity": 10,
    "move_walk": 2,
    "move_jog": 5,
    "move_run": 0,
}
#: The boards the dead ends were traced on, as each fight stood at its
#: 1000th turn: the scenario and seed, each figure's fields, hex and facing,
#: and the entry condition that lets each take the other into hand-to-hand
#: (the first that holds, as ``combat_math.hth_entry_reason`` orders them).
#: All are on a board of radius 12, and the first two at its edge.
DEAD_ENDS = (
    (
        "scenario 9, seed 17",
        (DISARMED_IN_PLATE, (0, -12), 0),
        ({**DISARMED_IN_PLATE, "movement_modifier": 1}, (3, -12), 3),
        (BOTH_BARE_HANDED, "their back is to the wall"),
    ),
    (
        "scenario 11, seed 0",
        (DISARMED_IN_PLATE, (3, -12), 3),
        ({**DISARMED_IN_PLATE, "movement_modifier": 1}, (0, -10), 1),
        (BOTH_BARE_HANDED, "they are slower"),
    ),
    (
        "scenario 20, seed 17",
        (DISARMED_IN_LEATHER, (11, 1), 4),
        (DISARMED_IN_PLATE, (8, 4), 1),
        (BOTH_BARE_HANDED, BOTH_BARE_HANDED),
    ),
)
ARENA_RADIUS = 12
#: The seeds each board's fight is played on, and the turns it may take.
FIGHT_SEEDS = range(5)
FIGHT_TURN_LIMIT = 1000


def board(
    figure: tuple[dict, hexes.Hex, int],
    partner: tuple[dict, hexes.Hex, int],
    ground_weapons: list[GroundWeapon] | None = None,
) -> BattleState:
    """The Figure (id 1) and the Partner (id 2), each from its fields, hex
    and facing."""
    combatants = [
        make_combatant(
            combatant_id, name=name, q=position[0], r=position[1], facing=facing, **own
        )
        for combatant_id, name, (own, position, facing) in (
            (1, "Figure", figure),
            (2, "Partner", partner),
        )
    ]
    return BattleState(
        arena_radius=ARENA_RADIUS,
        combatants=combatants,
        ground_weapons=ground_weapons or [],
    )


def apart(distance: int, figure: dict, partner: dict, **ground) -> BattleState:
    """The two ``distance`` hexes apart on one row at the board's middle,
    facing each other."""
    return board((figure, (0, 0), 0), (partner, (distance, 0), 3), **ground)


def letters(state: BattleState, figure_id: int = 1) -> list[str]:
    """The options on the figure's menu, in its order."""
    decision = policy.choose_option(state, state.by_id(figure_id))
    return [candidate.letter for candidate in decision.candidates]


def play_turn(state: BattleState, seed: int = 0) -> None:
    engine.run_turn(
        state, SeededStubRoller(seed), lambda _event: None, policy.choose_option
    )


class TheDeadEndsTest(TestCase):
    """The traced boards: both figures bare-handed, two or three hexes
    apart, neither able to run."""

    def test_the_menu_is_the_rules_and_holds_no_move_and_no_charge(self):
        for label, figure, partner, _reasons in DEAD_ENDS:
            for figure_id in (1, 2):
                with self.subTest(board=label, figure=figure_id):
                    state = board(figure, partner)
                    self.assertEqual(
                        letters(state, figure_id),
                        [DODGE, DROP, actions.yield_key(DODGE)],
                    )

    def test_each_figures_dodge_jogs_at_the_other(self):
        """Every option scores nothing, as it did, and DODGE is the first
        of them, as it was. It now names the other figure, and the jog it
        makes brings the two nearer."""
        for label, figure, partner, reasons in DEAD_ENDS:
            for figure_id, reason in zip((1, 2), reasons, strict=True):
                with self.subTest(board=label, figure=figure_id):
                    state = board(figure, partner)
                    actor, other = state.by_id(figure_id), state.by_id(3 - figure_id)
                    decision = policy.choose_option(state, actor)
                    self.assertEqual(
                        {candidate.score for candidate in decision.candidates}, {0.0}
                    )
                    self.assertEqual(decision.chosen.letter, DODGE)
                    self.assertEqual(decision.chosen.target_id, other.combatant_id)
                    self.assertIsNone(decision.chosen.destination)
                    self.assertIn(
                        f"jogging toward {other.name} to fight in close ({reason})",
                        decision.chosen.rationale,
                    )

    def test_the_two_come_together_and_fight_in_close(self):
        """Walking a hex a turn each, the pair in plate are beside each
        other in two turns at most, and the turn after are in hand-to-hand;
        the figure in leather jogs the whole way in one."""
        for label, figure, partner, _reasons in DEAD_ENDS:
            with self.subTest(board=label):
                state = board(figure, partner)
                first, second = state.by_id(1), state.by_id(2)
                turns = 0
                while not combat_math.figures_adjacent(first, second):
                    play_turn(state)
                    turns += 1
                    self.assertLessEqual(turns, 2)
                self.assertEqual(
                    policy.choose_option(state, first).chosen.letter, HTH_ATTACK
                )
                play_turn(state)
                self.assertTrue(movement.in_hand_to_hand(state, first))
                self.assertTrue(movement.in_hand_to_hand(state, second))

    def test_every_fight_ends(self):
        """Played on from the board it stopped on, each fight ends, where
        each stood at its 1000th turn before. Bare hands at STR 12 get
        through plate only on a critical, so the fights in plate are long."""
        for label, figure, partner, _reasons in DEAD_ENDS:
            for seed in FIGHT_SEEDS:
                with self.subTest(board=label, seed=seed):
                    state = board(figure, partner)
                    first, second = state.by_id(1), state.by_id(2)
                    roller = SeededStubRoller(seed)
                    turns = 0
                    while first.active and second.active:
                        turns += 1
                        self.assertLessEqual(turns, FIGHT_TURN_LIMIT)
                        engine.run_turn(
                            state, roller, lambda _event: None, policy.choose_option
                        )
                    self.assertNotEqual(first.active, second.active)


class AWeaponOnTheGroundComesFirstTest(TestCase):
    """A weapon lying on the ground is jogged to before a foe is."""

    def test_the_dodge_jogs_to_where_the_weapon_can_be_picked_up(self):
        """A Broadsword four hexes behind a figure in leather: its DODGE
        names the hex beside the sword nearest to it, three hexes off and
        within its Jog of 5, and no target."""
        sword = make_combatant().weapon
        lying = [GroundWeapon(q=-4, r=0, weapon=sword)]
        state = apart(3, DISARMED_IN_LEATHER, DISARMED_IN_PLATE, ground_weapons=lying)
        dodge = option(state, DODGE)
        self.assertEqual(dodge.score, 0.0)
        self.assertEqual(dodge.destination, (-3, 0))
        self.assertIsNone(dodge.target_id)
        self.assertIn(
            "jogging to (-3, 0) for the Broadsword lying 4 hexes off", dodge.rationale
        )
        yielded = option(state, actions.yield_key(DODGE))
        self.assertEqual(yielded.destination, dodge.destination)

    def test_it_walks_there_picks_the_weapon_up_and_fights_with_it(self):
        """In plate, a hex a turn: three turns to stand beside the dagger,
        the fourth to take it up."""
        lying = [GroundWeapon(q=-4, r=0, weapon=replace(DAGGER))]
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE, ground_weapons=lying)
        figure = state.by_id(1)
        for expected in ((-1, 0), (-2, 0), (-3, 0)):
            self.assertEqual(policy.choose_option(state, figure).chosen.letter, DODGE)
            play_turn(state)
            self.assertEqual(figure.position, expected)
        self.assertEqual(
            policy.choose_option(state, figure).chosen.letter, PICK_UP_WEAPON
        )
        play_turn(state)
        self.assertEqual(figure.weapon.item_id, DAGGER.item_id)
        self.assertEqual(state.ground_weapons, [])

    def test_a_weapon_within_reach_is_picked_up_from_where_it_stands(self):
        lying = [GroundWeapon(q=-1, r=0, weapon=replace(DAGGER))]
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE, ground_weapons=lying)
        dodge = option(state, DODGE)
        self.assertIsNone(dodge.destination)
        self.assertIsNone(dodge.target_id)
        figure = state.by_id(1)
        self.assertEqual(
            policy.choose_option(state, figure).chosen.letter, PICK_UP_WEAPON
        )

    def test_the_nearest_weapon_is_the_one_it_goes_for(self):
        lying = [
            GroundWeapon(q=-6, r=0, weapon=make_combatant().weapon),
            GroundWeapon(q=0, r=3, weapon=replace(DAGGER)),
        ]
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE, ground_weapons=lying)
        dodge = option(state, DODGE)
        self.assertEqual(dodge.destination, (0, 1))
        self.assertIn("for the Dagger lying 3 hexes off", dodge.rationale)


class TheJogIsLeftAloneTest(TestCase):
    """Where the dodge's jog was already spoken for, or the figure has
    another way to close, DODGE is what it was."""

    def assert_dodge_as_it_was(self, state: BattleState) -> policy.Candidate:
        dodge = option(state, DODGE)
        self.assertIsNone(dodge.destination)
        self.assertNotIn("to fight in close", dodge.rationale)
        self.assertNotIn("lying", dodge.rationale)
        return dodge

    def test_an_armed_enemy_no_condition_admits_is_left_to_come(self):
        """Bare hands against a swordsman of its own speed, facing it in
        the open: no entry condition holds, so there is nothing beside it
        to jog for, and the figure stands."""
        state = apart(3, DISARMED_IN_PLATE, PLATE)
        self.assertIsNone(
            combat_math.hth_entry_reason(
                state, policy._beside(state.by_id(1), state.by_id(2)), state.by_id(2)
            )
        )
        dodge = self.assert_dodge_as_it_was(state)
        self.assertIsNone(dodge.target_id)

    def test_an_armed_enemy_a_condition_admits_is_closed_on(self):
        """The same swordsman, slower than the figure: it may be taken
        into hand-to-hand, and the figure jogs at it."""
        quicker = {**DISARMED_IN_PLATE, "movement_modifier": 1}
        state = apart(3, quicker, PLATE)
        dodge = option(state, DODGE)
        self.assertEqual(dodge.target_id, 2)
        self.assertIn("to fight in close (they are slower)", dodge.rationale)

    def test_a_figure_that_can_run_closes_with_its_move(self):
        runner = {**DISARMED_IN_PLATE, "move_run": 12}
        state = apart(3, runner, DISARMED_IN_PLATE)
        self.assertIn(MOVE, letters(state))
        dodge = self.assert_dodge_as_it_was(state)
        self.assertIsNone(dodge.target_id)
        self.assertEqual(
            policy.choose_option(state, state.by_id(1)).chosen.letter, MOVE
        )

    def test_a_missile_threat_still_names_the_jog(self):
        """An archer with a shot at the figure is what its dodge closes
        on, as before, whatever lies on the ground."""
        lying = [GroundWeapon(q=-4, r=0, weapon=replace(DAGGER))]
        state = apart(3, DISARMED_IN_PLATE, {"weapon": SMALL_BOW}, ground_weapons=lying)
        dodge = self.assert_dodge_as_it_was(state)
        self.assertEqual(dodge.target_id, 2)
        self.assertGreater(dodge.score, 0.0)
        self.assertIn("jogging toward Partner", dodge.rationale)

    def test_a_weapon_in_hand_is_not_disarmed(self):
        """A crossbow being loaded, in the hands of a figure that cannot
        run: it waits where it stands, as it did."""
        loading = replace(LIGHT_CROSSBOW, reload_turns_left=2)
        waiting = {**DISARMED_IN_PLATE, "weapon": loading}
        state = apart(3, waiting, DISARMED_IN_PLATE)
        self.assertNotIn(MOVE, letters(state))
        self.assertNotIn(CHARGE, letters(state))
        dodge = self.assert_dodge_as_it_was(state)
        self.assertIsNone(dodge.target_id)

    def test_the_side_it_would_come_up_on_is_the_side_asked_about(self):
        """Behind a swordsman of its own speed the rear admits the figure,
        and in front of it nothing does."""
        behind = board((DISARMED_IN_PLATE, (-3, 0), 0), (PLATE, (0, 0), 0))
        in_front = board((DISARMED_IN_PLATE, (3, 0), 3), (PLATE, (0, 0), 0))
        self.assertIn(
            "to fight in close (from their rear)", option(behind, DODGE).rationale
        )
        self.assertIsNone(option(in_front, DODGE).target_id)


class TheSideAskedAboutTest(TestCase):
    """The copy an entry condition is asked about leaves the board's figure
    where it stands."""

    def test_beside_does_not_move_the_figure(self):
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE)
        figure: CombatantState = state.by_id(1)
        copy = policy._beside(figure, state.by_id(2))
        self.assertEqual(figure.position, (0, 0))
        self.assertEqual(copy.position, (2, 0))
