"""Two archers in plate loose at each other (tarmar-engine #89).

Seated as a game seats them, two hurt archers in Plate Armor never finished
their fight: three of the seated grid's fights stood at the 1000th turn with
both bows in hand. Two hexes apart, the one to move took DODGE, 0.300 flat
for an enemy with a shot at it, over its own shot's 0.122, and the dodge's
jog brought it beside the other; the other, engaged, stepped away; and so on
for a thousand turns, neither loosing.

The dodge guarded against an arrow that gets through plate only on a natural
20, which the +4 it adds to the Target Number does not stop. DODGE is now
priced by the shots that may be loosed at the figure, as DEFEND is by the
blows beside it, so here it scores 0.018 and the archer looses.
"""

from unittest import TestCase

from tarmar_engine import actions, combat_math, engine, movement, policy
from tarmar_engine.state import BattleState, CombatantState

from .test_battle_rules_pass import SMALL_BOW
from .test_disarmed_jog import apart, chosen
from .test_engine import SeededStubRoller
from .test_forecast_penalties import option
from .test_hth_table_and_destinations import LIGHT_CROSSBOW, PLATE, held_pair

DODGE = "c"
MISSILE_ATTACK = "f"
#: An archer in Plate Armor as tarmar-studio seats one at STR 12: DEX less
#: the armour's 5, no Run, and, Overloaded, a Walk of 1 that its Jog falls
#: back to. The Figure of the unfinished fights had DEX 10 or 13 and the
#: Partner 12, each down to 12 Fatigue of 40.
ARCHER_IN_PLATE = {
    **PLATE,
    "weapon": SMALL_BOW,
    "move_walk": 1,
    "move_jog": 1,
    "move_run": 0,
    "fatigue": 12,
}
FIGURES = (
    {**ARCHER_IN_PLATE, "dexterity": 5},
    {**ARCHER_IN_PLATE, "dexterity": 8},
)
PARTNER = {**ARCHER_IN_PLATE, "dexterity": 7}
#: The seeds each board's fight is played on, and the turns it may take.
FIGHT_SEEDS = range(6)
FIGHT_TURN_LIMIT = 1000


class TheDodgeIsWorthTheShotsItGuardsAgainstTest(TestCase):
    def test_an_archer_in_plate_looses_where_it_dodged(self):
        """Two hexes apart, the board the fights cycled on. Each archer's
        arrow lands only on a natural 20 and forecasts 0.122, so the dodge
        from it scores 0.300 x 0.122 / 2, under the archer's own shot."""
        for figure in FIGURES:
            state = apart(2, figure, PARTNER)
            for figure_id in (1, 2):
                with self.subTest(dexterity=figure["dexterity"], figure=figure_id):
                    dodge = option(state, DODGE, figure_id)
                    shot = option(state, MISSILE_ATTACK, figure_id)
                    self.assertEqual(shot.score, 0.122)
                    self.assertEqual(dodge.score, 0.018)
                    self.assertIn(
                        "1 missile threat(s): 0.300 base x 0.061 threat scale "
                        "(0.122 expected incoming damage from",
                        dodge.rationale,
                    )
                    self.assertEqual(chosen(state, figure_id), MISSILE_ATTACK)

    def test_a_shot_that_can_hurt_is_still_dodged(self):
        """The same archer with no armour on, facing a loaded crossbow in
        plate: the bolt forecasts over :data:`policy.FULL_THREAT`, the dodge
        is the 0.300 it was, and it outranks an arrow the plate turns."""
        unarmoured = {"weapon": SMALL_BOW, "dexterity": 12}
        crossbowman = {**ARCHER_IN_PLATE, "weapon": LIGHT_CROSSBOW, "dexterity": 7}
        state = apart(6, unarmoured, crossbowman)
        self.assertEqual(option(state, DODGE).score, policy.DODGE_BASE_SCORE)
        self.assertLess(option(state, MISSILE_ATTACK).score, policy.DODGE_BASE_SCORE)
        self.assertEqual(chosen(state), DODGE)


class TheArchersFightEndsTest(TestCase):
    """Whole fights of the unfinished rows: both archers hurt, begun in
    hand-to-hand, the policy on both sides."""

    def play(self, figure: dict, seed: int) -> tuple[int, list[str], bool]:
        """One seeded fight: the turns it took, every option an archer chose
        free of the other with a loaded bow in hand while the other held
        one, and whether it ended."""
        state = held_pair(figure, PARTNER)
        first, second = state.by_id(1), state.by_id(2)
        free_choices: list[str] = []

        def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
            decision = policy.choose_option(board, actor)
            other = second if actor is first else first
            if (
                actor.weapon.is_missile
                and actor.weapon.reload_turns_left == 0
                and other.weapon.is_missile
                and not movement.in_hand_to_hand(board, actor)
                and not combat_math.figures_adjacent(actor, other)
            ):
                free_choices.append(actions.base_option(decision.chosen.letter))
            return decision

        roller = SeededStubRoller(seed)
        turns = 0
        while first.active and second.active and turns < FIGHT_TURN_LIMIT:
            turns += 1
            engine.run_turn(state, roller, lambda _event: None, choose)
        return turns, free_choices, not (first.active and second.active)

    def test_every_fight_ends_and_a_free_archer_looses(self):
        """Before the price, these fights stood at the 1000th turn or ended
        only once a bow had broken, and an archer free of the other took
        DODGE on nearly every such turn. Now each fight ends, and with a
        loaded bow in hand and the other apart an archer always looses."""
        loosed = 0
        for figure in FIGURES:
            for seed in FIGHT_SEEDS:
                with self.subTest(dexterity=figure["dexterity"], seed=seed):
                    turns, free_choices, ended = self.play(figure, seed)
                    self.assertTrue(ended, f"still fighting at turn {turns}")
                    self.assertEqual(set(free_choices) - {MISSILE_ATTACK}, set())
                    loosed += len(free_choices)
        self.assertGreater(loosed, 100)
