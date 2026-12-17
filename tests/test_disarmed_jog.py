"""A disarmed figure that cannot run jogs to a weapon or into its foe
(tarmar-engine #115).

Seated as a game seats them, two figures whose weapons had broken on
fumbles stood two and three hexes apart for the rest of the fight. A figure
in chainmail or heavier, or under a Medium load, may not run, so it has no
MOVE (action-options.md: "a | MOVE | Run/Sprint"); bare hands make no CHARGE
ATTACK; and the AI's DODGE, which the same table moves at "Jog or less",
jogged only at a missile threat. Both chose DODGE, standing, every turn to
the 1000th.

A figure that can run had the opposite fault. Its MOVE closed on the nearest
enemy whatever it could do there, so an archer whose bow had broken ran at
a swordsman in plate, stepped away and ran back, and fell to the Fatigue of
a run in one fight in ten. Its MOVE now goes where the jog goes and is
priced by what the run carries it to.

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
from .test_policy import PROOF
from .test_shot_over_move import RUNNING, SEATED_PLATE
from .test_state import make_combatant

MOVE = "a"
CHARGE = "b"
CHARGE_HTH = actions.CHARGE_HTH_OPTION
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
#: The one dead-end figure whose jog reaches the other, by board and figure:
#: the figure in leather, a jog of five, three hexes from the figure in
#: plate. Its menu has the CHARGE ATTACK into hand-to-hand (tarmar-engine
#: #116), and it takes it.
CHARGES_INTO_CLOSE = ("scenario 20, seed 17", 1)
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


def chosen(state: BattleState, figure_id: int = 1) -> str:
    """The option the AI takes for the figure."""
    return policy.choose_option(state, state.by_id(figure_id)).chosen.letter


def play_turn(state: BattleState, seed: int = 0) -> list[dict]:
    """Play one turn, the AI on both sides; its events."""
    events: list[dict] = []
    engine.run_turn(state, SeededStubRoller(seed), events.append, policy.choose_option)
    return events


def charges_into_close(state: BattleState, figure_id: int) -> bool:
    """Does the figure's jog reach the other figure, so that its menu holds
    a CHARGE ATTACK into hand-to-hand (tarmar-engine #116)?"""
    return bool(policy._charges_into_hand_to_hand(state, state.by_id(figure_id)))


class TheDeadEndsTest(TestCase):
    """The traced boards: both figures bare-handed, two or three hexes
    apart, neither able to run."""

    def test_the_menu_is_the_rules_and_holds_no_move_and_no_charge_attack(self):
        """No MOVE and no CHARGE ATTACK (b). The figure in leather, whose
        jog of five reaches the figure in plate three hexes off, has the
        CHARGE ATTACK into hand-to-hand (tarmar-engine #116); a jog of one
        reaches nobody two or three hexes off."""
        for label, figure, partner, _reasons in DEAD_ENDS:
            for figure_id in (1, 2):
                with self.subTest(board=label, figure=figure_id):
                    state = board(figure, partner)
                    expected = [DODGE, DROP, actions.yield_key(DODGE)]
                    if (label, figure_id) == CHARGES_INTO_CLOSE:
                        expected = [
                            DODGE,
                            DROP,
                            CHARGE_HTH,
                            actions.yield_key(DODGE),
                            actions.yield_key(CHARGE_HTH),
                        ]
                    self.assertEqual(letters(state, figure_id), expected)

    def test_each_figures_dodge_jogs_at_the_other(self):
        """Every option scores nothing, as it did, and DODGE is the first
        of them, as it was. It now names the other figure, and the jog it
        makes brings the two nearer. A figure whose jog reaches the other
        charges into hand-to-hand instead (tarmar-engine #116): its strike
        gets through plate only on a critical, which is more than the
        nothing every other option scores."""
        for label, figure, partner, reasons in DEAD_ENDS:
            for figure_id, reason in zip((1, 2), reasons, strict=True):
                with self.subTest(board=label, figure=figure_id):
                    state = board(figure, partner)
                    actor, other = state.by_id(figure_id), state.by_id(3 - figure_id)
                    decision = policy.choose_option(state, actor)
                    if (label, figure_id) == CHARGES_INTO_CLOSE:
                        self.assertEqual(decision.chosen.letter, CHARGE_HTH)
                        self.assertGreater(decision.chosen.score, 0.0)
                        self.assertEqual(decision.chosen.target_id, other.combatant_id)
                        self.assertIn(
                            f"Charge {other.name}: in close ({reason})",
                            decision.chosen.rationale,
                        )
                        continue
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
        the figure in leather jogs the whole way in one and strikes in
        close as it arrives (tarmar-engine #116)."""
        for label, figure, partner, _reasons in DEAD_ENDS:
            with self.subTest(board=label):
                state = board(figure, partner)
                first, second = state.by_id(1), state.by_id(2)
                turns = 0
                charges = (label, 1) == CHARGES_INTO_CLOSE
                while not combat_math.figures_adjacent(first, second):
                    play_turn(state)
                    turns += 1
                    self.assertLessEqual(turns, 2)
                if charges:
                    self.assertEqual(turns, 1)
                    self.assertTrue(movement.in_hand_to_hand(state, first))
                    continue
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
        within its Jog of 5, and no target. The rationale counts the hexes;
        the hex itself is the candidate's destination."""
        sword = make_combatant().weapon
        lying = [GroundWeapon(q=-4, r=0, weapon=sword)]
        state = apart(3, DISARMED_IN_LEATHER, DISARMED_IN_PLATE, ground_weapons=lying)
        dodge = option(state, DODGE)
        self.assertEqual(dodge.score, 0.0)
        self.assertEqual(dodge.destination, (-3, 0))
        self.assertIsNone(dodge.target_id)
        self.assertIn(
            "jogging 3 hexes toward the Broadsword lying 4 hexes off", dodge.rationale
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
        self.assertIn(
            "jogging 1 hex toward the Dagger lying 3 hexes off", dodge.rationale
        )


class TheJogIsLeftAloneTest(TestCase):
    """Where the dodge's jog is spoken for, or bare hands have nothing to
    jog to, DODGE is what it was."""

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
        figure, swordsman = state.by_id(1), state.by_id(2)
        arriving = policy._arriving_beside(state, figure, swordsman)
        assert arriving is not None
        self.assertIsNone(combat_math.hth_entry_reason(state, arriving, swordsman))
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


class ARunGoesWhereTheJogGoesTest(TestCase):
    """A figure with no weapon in hand that can run: its MOVE goes where its
    jog goes, and is priced by what the run carries it to."""

    #: The disarmed figures above, able to run.
    RUNNER_IN_PLATE = {**DISARMED_IN_PLATE, "move_run": 12}
    RUNNER_IN_LEATHER = {**DISARMED_IN_LEATHER, "move_run": 12}
    #: A figure in no armour whose weapon is gone, as ``make_combatant``
    #: moves one: Walk 4, Jog 7, Run 12.
    DISARMED = {"weapon": BARE_HANDS}
    #: Hexes to an enemy past the reach of a charge at a Jog of 7 and
    #: within a Run of 12.
    BEYOND_A_CHARGE = 10

    def test_a_weapon_beyond_a_jog_is_run_to(self):
        """A Broadsword six hexes behind a figure that jogs one hex: the
        run reaches the hex beside it this turn, for a Fatigue, and the
        figure takes it up the next."""
        lying = [GroundWeapon(q=-6, r=0, weapon=make_combatant().weapon)]
        state = apart(3, self.RUNNER_IN_PLATE, DISARMED_IN_PLATE, ground_weapons=lying)
        figure = state.by_id(1)
        move = option(state, MOVE)
        self.assertEqual(move.score, policy.MOVE_BASE_SCORE)
        self.assertEqual(move.destination, (-5, 0))
        self.assertIsNone(move.target_id)
        self.assertIn(
            "No weapon in hand: run 5 hexes toward the Broadsword lying 6 hexes "
            "off: no jog gets as near, so the full 1.000",
            move.rationale,
        )
        self.assertEqual(option(state, DODGE).destination, (-1, 0))
        self.assertEqual(policy.choose_option(state, figure).chosen.letter, MOVE)
        fatigue = figure.fatigue
        play_turn(state)
        self.assertEqual(figure.position, (-5, 0))
        self.assertEqual(figure.fatigue, fatigue - movement.RUN_FATIGUE_COST)
        self.assertEqual(
            policy.choose_option(state, figure).chosen.letter, PICK_UP_WEAPON
        )

    def test_a_weapon_within_a_jog_is_jogged_to(self):
        """The same sword four hexes behind a figure that jogs five: the
        DODGE's jog gets as near as the run for no Fatigue, so the MOVE
        scores nothing, comes after its equals, and the figure jogs."""
        lying = [GroundWeapon(q=-4, r=0, weapon=make_combatant().weapon)]
        state = apart(
            3, self.RUNNER_IN_LEATHER, DISARMED_IN_PLATE, ground_weapons=lying
        )
        figure = state.by_id(1)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertEqual(move.destination, (-3, 0))
        self.assertIn(
            "a DODGE jogs as near for no Fatigue, so moving gains nothing over it",
            move.rationale,
        )
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertEqual(decision.chosen.letter, DODGE)
        self.assertEqual(decision.chosen.destination, (-3, 0))
        fatigue = figure.fatigue
        play_turn(state)
        self.assertEqual(figure.position, (-3, 0))
        self.assertEqual(figure.fatigue, fatigue)

    def test_a_foe_to_fight_in_close_is_jogged_at_and_not_run_at(self):
        """Two disarmed figures in plate three hexes apart, one able to
        run: its jog closes on the other a hex a turn for no Fatigue, and
        a fight with bare hands is not worth a run's to begin a turn
        sooner."""
        state = apart(3, self.RUNNER_IN_PLATE, DISARMED_IN_PLATE)
        figure = state.by_id(1)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertEqual(move.target_id, 2)
        self.assertIn(
            "run toward Partner to fight in close (both bare-handed): a DODGE "
            "jogs at them for no Fatigue, so moving gains nothing over it",
            move.rationale,
        )
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, DODGE)
        self.assertEqual(decision.chosen.target_id, 2)

    def test_an_armed_enemy_no_condition_admits_is_not_run_at(self):
        """The archer whose bow has broken, three hexes from a swordsman in
        plate it may not take into hand-to-hand: nothing lies on the ground
        and there is nothing beside the swordsman for it. Its MOVE scored
        the half for closing within a jog, and it ran at the sword. It now
        scores nothing and names no enemy. Every option then scores
        nothing, and the MOVE, the first of them, comes after its equals:
        the figure dodges where it stands, and is not logged as choosing a
        MOVE it then stands through."""
        state = apart(3, self.DISARMED, PLATE)
        figure = state.by_id(1)
        decision = policy.choose_option(state, figure)
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.candidates[0].letter, MOVE)
        self.assertEqual(decision.chosen.letter, DODGE)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertIsNone(move.target_id)
        self.assertIsNone(move.destination)
        self.assertIn(
            "no run gets nearer to a weapon lying on the ground or to an enemy "
            "they may fight in close",
            move.rationale,
        )
        self.assertIsNone(option(state, DODGE).target_id)
        stood_at, fatigue = figure.position, figure.fatigue
        play_turn(state)
        self.assertEqual(figure.position, stood_at)
        self.assertEqual(figure.fatigue, fatigue)

    def test_an_archer_it_is_dodging_is_jogged_at_and_not_run_at(self):
        """An archer with a shot at the figure names the jog of its DODGE,
        which closes on the archer as it dodges. Slower than the figure, the
        archer may be taken into hand-to-hand, but the run gains nothing
        over that jog: a disarmed brawler ran at a bowman with its last
        Fatigue and fell to the run. Ten hexes off, past the reach of a
        CHARGE ATTACK at a jog of seven, which would make the strike this
        turn (tarmar-engine #116)."""
        quicker = {**self.DISARMED, "movement_modifier": 1}
        state = apart(self.BEYOND_A_CHARGE, quicker, {"weapon": SMALL_BOW})
        self.assertFalse(charges_into_close(state, 1))
        dodge = option(state, DODGE)
        self.assertGreater(dodge.score, 0.0)
        self.assertEqual(dodge.target_id, 2)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertIn(
            "run toward Partner to fight in close (they are slower): a DODGE "
            "jogs at them for no Fatigue, so moving gains nothing over it",
            move.rationale,
        )
        self.assertEqual(chosen(state), DODGE)

    def test_a_run_at_a_foe_no_jog_is_closing_on_is_priced_by_the_strike(self):
        """A disarmed enemy ten hexes one way, past a charge's reach, and an
        archer eight the other: the figure's DODGE jogs at the archer whose
        shot it dodges, so no jog is closing on the enemy it may fight in
        close. The run at that enemy keeps its score while the strike there
        can hurt, and through armour no strike gets through it scores
        nothing."""
        for label, armour, score, words in (
            ("no armour", {}, policy.MOVE_BASE_SCORE, "no jog closes on them"),
            ("proof", PROOF, 0.0, "their strike in close does nothing through"),
        ):
            with self.subTest(enemy=label):
                state = apart(
                    self.BEYOND_A_CHARGE, self.DISARMED, {**self.DISARMED, **armour}
                )
                state.combatants.append(
                    make_combatant(3, name="Archer", q=-8, r=0, weapon=SMALL_BOW)
                )
                self.assertEqual(option(state, DODGE).target_id, 3)
                move = option(state, MOVE)
                self.assertEqual(move.score, score)
                self.assertEqual(move.target_id, 2)
                self.assertIn(
                    "run toward Partner to fight in close (both bare-handed)",
                    move.rationale,
                )
                self.assertIn(words, move.rationale)

    def test_the_disarmed_archer_spends_no_fatigue_running(self):
        """Whole fights from the board the archer's bow broke on: bare
        hands, no armour, a swordsman in plate seated as a game seats one
        coming on a hex a turn. Before, the archer ran at it and stepped
        away by turns and fell to the Fatigue of a run in one fight in ten.
        It now runs nowhere, and falls to the sword, unless the swordsman
        fumbles that away and the archer takes it up (seed 1, in which the
        swordsman then steps inside it: tarmar-studio #369)."""
        for seed in FIGHT_SEEDS:
            with self.subTest(seed=seed):
                state = apart(3, self.DISARMED, SEATED_PLATE)
                figure, swordsman = state.by_id(1), state.by_id(2)
                roller = SeededStubRoller(seed)
                sword = swordsman.weapon.name
                run: list[int] = []

                def sink(event: dict, spent: list[int] = run) -> None:
                    payload = event.get("payload") or {}
                    if payload.get("reason") == RUNNING:
                        spent.append(payload["cost"])

                turns = 0
                while figure.active and swordsman.active:
                    turns += 1
                    self.assertLessEqual(turns, FIGHT_TURN_LIMIT)
                    engine.run_turn(state, roller, sink, policy.choose_option)
                self.assertEqual(run, [])
                if not swordsman.active:
                    self.assertEqual(figure.weapon.name, sword)


class ARunThatWouldFellTheFigureTest(TestCase):
    """A turn's run costs a Fatigue, and a figure with one left falls to it.
    MOVE was priced without that cost, by main and by this branch alike, so
    a figure on its last Fatigue ran at its enemy and fell where it ran to.
    Such a MOVE now scores nothing and comes after its equals, for any
    figure."""

    #: Hexes to an enemy past the reach of a charge at a Jog of 7. The enemy
    #: is the swordsman in plate that walks a hex a turn, so it is still out
    #: of that reach when the figure moves.
    BEYOND_A_CHARGE = 10
    FELLS = "they have 1 Fatigue left and the run costs 1, which would fell them"

    def test_a_swordsman_on_its_last_fatigue_jogs_and_does_not_run(self):
        """Ten hexes from its enemy, past its charge's reach: the MOVE kept
        the full score and the swordsman ran and fell. It now charges, a
        jog that costs nothing and falls short, and is still standing."""
        state = apart(self.BEYOND_A_CHARGE, {"fatigue": 1}, SEATED_PLATE)
        figure = state.by_id(1)
        decision = policy.choose_option(state, figure)
        move = decision.candidates[0]
        self.assertEqual(move.letter, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertEqual(move.target_id, 2)
        self.assertIn(self.FELLS, move.rationale)
        self.assertEqual({candidate.score for candidate in decision.candidates}, {0.0})
        self.assertEqual(decision.chosen.letter, CHARGE)
        play_turn(state)
        self.assertTrue(figure.active)
        self.assertEqual(figure.fatigue, 1)
        self.assertEqual(
            figure.position, (movement.option_allowance(figure, CHARGE), 0)
        )

    def test_with_fatigue_to_spare_it_runs(self):
        state = apart(self.BEYOND_A_CHARGE, {"fatigue": 2}, SEATED_PLATE)
        figure = state.by_id(1)
        move = option(state, MOVE)
        self.assertEqual(move.score, policy.MOVE_BASE_SCORE)
        self.assertNotIn("would fell them", move.rationale)
        self.assertEqual(chosen(state), MOVE)
        play_turn(state)
        self.assertTrue(figure.active)
        self.assertEqual(figure.fatigue, 2 - movement.RUN_FATIGUE_COST)

    def test_the_run_itself_would_have_felled_it(self):
        """What the price guards against: the same swordsman held to the
        MOVE runs, pays its last Fatigue and collapses."""
        state = apart(self.BEYOND_A_CHARGE, {"fatigue": 1}, SEATED_PLATE)
        figure = state.by_id(1)

        def running(board: BattleState, actor: CombatantState) -> policy.Decision:
            decision = policy.choose_option(board, actor)
            if actor is figure:
                decision.chosen = decision.candidates[0]
            return decision

        engine.run_turn(state, SeededStubRoller(0), lambda _event: None, running)
        self.assertFalse(figure.conscious)

    def test_a_disarmed_figure_on_its_last_fatigue_jogs_to_its_weapon(self):
        """A Broadsword six hexes behind a figure that jogs one hex: with
        Fatigue to spare it runs there, and on its last it takes the jog,
        which costs nothing."""
        lying = [GroundWeapon(q=-6, r=0, weapon=make_combatant().weapon)]
        runner = {**DISARMED_IN_PLATE, "move_run": 12, "fatigue": 1}
        state = apart(3, runner, DISARMED_IN_PLATE, ground_weapons=lying)
        figure = state.by_id(1)
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertEqual(move.destination, (-5, 0))
        self.assertIn(self.FELLS, move.rationale)
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, DODGE)
        self.assertEqual(decision.chosen.destination, (-1, 0))
        play_turn(state)
        self.assertTrue(figure.active)
        self.assertEqual(figure.position, (-1, 0))
        self.assertEqual(figure.fatigue, 1)

    def test_a_move_that_scores_nothing_anyway_gives_its_own_reason(self):
        """Within its charge's reach the MOVE already scores nothing, for
        the charge that does its work, and says so."""
        state = apart(3, {"fatigue": 1}, {})
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertIn("a CHARGE ATTACK jogs to Partner", move.rationale)
        self.assertNotIn("would fell them", move.rationale)


class TheHexItComesUpInTest(TestCase):
    """The entry condition is asked of the hex the engine's own walk ends
    in, so a jog is offered only where the figure may fight when it gets
    there, and for the reason given."""

    #: How far from the swordsman the figure starts, at most.
    SWEEP_RADIUS = 4

    def test_the_copy_stands_where_the_engines_walk_ends(self):
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE)
        figure, partner = state.by_id(1), state.by_id(2)
        arriving = policy._arriving_beside(state, figure, partner)
        assert arriving is not None
        route = movement.approach_route(state, figure, partner, 3).route
        self.assertEqual(arriving.position, route[-1][0])
        self.assertEqual(arriving.position, (2, 0))
        self.assertEqual(figure.position, (0, 0))

    def test_a_walk_that_ends_short_comes_up_beside_nobody(self):
        """A third figure's sword holds the walker a hex short of the
        enemy it set out for: it is engaged there and goes no further."""
        state = apart(3, DISARMED_IN_PLATE, DISARMED_IN_PLATE)
        state.combatants.append(
            make_combatant(3, name="Guard", q=1, r=1, facing=2, **PLATE)
        )
        figure, partner = state.by_id(1), state.by_id(2)
        route = movement.approach_route(state, figure, partner, 3)
        self.assertGreater(route.distance, 1)
        self.assertIsNone(policy._arriving_beside(state, figure, partner))

    def test_every_jog_offered_arrives_where_its_reason_holds(self):
        """A disarmed figure started in every hex within four of a standing
        swordsman of its own speed, the swordsman facing each way in turn,
        in the open: only the rear admits it. Wherever its DODGE names the
        swordsman, walking the jog out brings it up where that reason
        holds. A hex guessed as the neighbour nearest its start did not, on
        48 of these boards.
        """
        offered = 0
        for label, figure_fields in (
            ("a hex a turn", DISARMED_IN_PLATE),
            ("a jog of five", DISARMED_IN_LEATHER),
        ):
            for start in (
                cell
                for radius in range(2, self.SWEEP_RADIUS + 1)
                for cell in hexes.ring(radius)
            ):
                for facing in range(6):
                    state = board((figure_fields, start, 0), (PLATE, (0, 0), facing))
                    figure, swordsman = state.by_id(1), state.by_id(2)
                    dodge = option(state, DODGE)
                    if dodge.target_id is None:
                        continue
                    offered += 1
                    with self.subTest(figure=label, start=start, facing=facing):
                        self.assertIn(
                            "to fight in close (from their rear)", dodge.rationale
                        )
                        for _turn in range(self.SWEEP_RADIUS):
                            if combat_math.figures_adjacent(figure, swordsman):
                                break
                            engine.run_turn(
                                state,
                                SeededStubRoller(0),
                                lambda _event: None,
                                self.each_dodges,
                            )
                        self.assertEqual(
                            combat_math.hth_entry_reason(state, figure, swordsman),
                            "from their rear",
                        )
        self.assertGreater(offered, 100)

    @staticmethod
    def each_dodges(state: BattleState, actor: CombatantState) -> policy.Decision:
        """Each figure takes the DODGE on its menu: the Figure's jogs where
        the policy priced it, though within reach the policy would charge
        into hand-to-hand (tarmar-engine #116), and the Partner dodges where
        it stands, facing as it faced."""
        decision = policy.choose_option(state, actor)
        decision.chosen = next(
            candidate for candidate in decision.candidates if candidate.letter == DODGE
        )
        return decision


class TheChargeIntoCloseTest(TestCase):
    """tarmar-engine #116 beside #115: a figure with no weapon in hand whose
    jog reaches a foe it may fight in close charges into hand-to-hand and
    strikes this turn, where its DODGE jogged there and struck the next. A
    weapon to take up still comes first: in hand-to-hand its menu takes up
    none."""

    #: Two bare-handed figures in no armour, three hexes apart: a Jog of 7
    #: reaches, and "both bare-handed" admits either.
    DISARMED = {"weapon": BARE_HANDS}

    def test_within_its_jog_it_charges_and_the_run_gains_nothing(self):
        state = apart(3, self.DISARMED, self.DISARMED)
        figure = state.by_id(1)
        decision = policy.choose_option(state, figure)
        self.assertEqual(decision.chosen.letter, CHARGE_HTH)
        self.assertEqual(decision.chosen.target_id, 2)
        self.assertIn(
            "Charge Partner: in close (both bare-handed) with bare hands",
            decision.chosen.rationale,
        )
        move = option(state, MOVE)
        self.assertEqual(move.score, 0.0)
        self.assertIn(
            "a CHARGE ATTACK (HTH) jogs to Partner and strikes this turn, so "
            "moving gains nothing over it",
            move.rationale,
        )
        # It strikes in close, and only a push parts the two again as the turn
        # ends (tarmar-studio #385).
        said = [event["message"] for event in play_turn(state)]
        self.assertTrue(
            [
                line
                for line in said
                if line.startswith("Figure closes and strikes Partner")
            ],
            said,
        )
        pushed = any(" back a hex" in line for line in said)
        parted = any("is no longer in hand-to-hand with" in line for line in said)
        self.assertEqual(parted, pushed)
        self.assertNotEqual(movement.in_hand_to_hand(state, figure), parted)

    def test_a_weapon_its_jog_goes_to_comes_first(self):
        """The Broadsword four hexes behind a figure in leather: the charge
        at the figure in plate is on the menu, priced at nothing, and the
        DODGE's jog to the sword is taken."""
        lying = [GroundWeapon(q=-4, r=0, weapon=make_combatant().weapon)]
        state = apart(3, DISARMED_IN_LEATHER, DISARMED_IN_PLATE, ground_weapons=lying)
        charge = option(state, CHARGE_HTH)
        self.assertEqual(charge.score, 0.0)
        self.assertIn(
            "but the Broadsword is there to take up, which they may not do in "
            "hand-to-hand = 0.000",
            charge.rationale,
        )
        decision = policy.choose_option(state, state.by_id(1))
        self.assertEqual(decision.chosen.letter, DODGE)
        self.assertEqual(decision.chosen.destination, (-3, 0))

    def test_a_weapon_to_pick_up_or_ready_comes_first(self):
        for label, lying, spares, letter in (
            ("in reach", [GroundWeapon(q=-1, r=0, weapon=replace(DAGGER))], [], "q"),
            ("carried", [], [replace(DAGGER)], "e"),
        ):
            with self.subTest(weapon=label):
                state = apart(
                    3,
                    {**self.DISARMED, "spare_weapons": spares},
                    self.DISARMED,
                    ground_weapons=lying,
                )
                self.assertEqual(option(state, CHARGE_HTH).score, 0.0)
                self.assertEqual(chosen(state), letter)
