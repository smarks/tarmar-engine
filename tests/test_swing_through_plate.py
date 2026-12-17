"""A figure with a swing that can land makes it (tarmar-engine #88).

Out of hand-to-hand, a hurt swordsman in plate facing a knife fighter in
plate never swung. Its swing forecast 0.346 a turn, and two flat scores
outranked it: beside the knife fighter DISENGAGE, 0.400 for a hurt figure
whatever it stepped away from, and a hex off MOVE, 0.500 for closing "within
a jog" on an enemy its CHARGE ATTACK reached and struck. The knife fighter
chose the same two, and MOVE runs, which costs a Fatigue a turn, so the pair
stepped apart and ran together until one of them had run its Fatigue out.
With the policy on both sides the swordsman lost 243 fights in 300, to a
dagger that forecasts 0.014 a turn through its plate. (Those figures are
v0.9.28's, the STR damage bonus of tarmar-rules#4 in them and a natural 20
given one share in twenty of a blow's hits. With the 20's whole share,
tarmar-engine #65, the same swing forecasts 0.691 and outranks both flat
scores by itself, so the tests that need a swing under them take a
swordsman at DEX 10 against Fine Plate, whose swing forecasts 0.468.)

Each flat score stood for something the board did not hold. MOVE's stands
for the blow a move sets up, and where the menu's own CHARGE ATTACK makes
that blow this turn a move gains nothing over it. DISENGAGE's stands for
being out of the enemies' blows, and a figure that gives up a blow of its
own for the step is now paid by the threat it steps out of, the one DEFEND
is priced by. The tests hold each score to that, leave both options on the
menu, and play the issue's matchup on seeded dice.
"""

from unittest import TestCase

from tarmar_engine import actions, engine, movement, policy, weapons
from tarmar_engine.state import BattleState, CombatantState, WeaponState

from .test_battle_rules_pass import DAGGER, SMALL_BOW
from .test_engine import SeededStubRoller
from .test_forecast_penalties import option
from .test_free_standoff import incoming_threat
from .test_hth_table_and_destinations import PLATE, held_pair
from .test_state import make_combatant

MOVE = "a"
CHARGE = "b"
ATTACK = "j"
DEFEND = "k"
DISENGAGE = "n"
HTH_ATTACK = "t"
#: The swings a figure out of hand-to-hand makes with the weapon in hand.
SWINGS = frozenset({ATTACK, CHARGE})
#: Fatigue under ``policy.HURT_THRESHOLD`` of the 40 a figure starts with.
HURT_FATIGUE = 12
#: The issue's two figures: a swordsman in plate at DEX 13, and a knife
#: fighter in plate quick enough to close with it.
SWORDSMAN = {**PLATE, "dexterity": 13}
KNIFE_FIGHTER = {**PLATE, "weapon": DAGGER, "movement_modifier": 1}
#: A pair whose swordsman's swing forecasts under the half MOVE scored: DEX
#: 10 against the 6 stops of Fine Plate (0.468, the module docstring).
WEAK_SWORDSMAN = {**PLATE, "dexterity": 10}
KNIFE_FIGHTER_IN_FINE_PLATE = {**KNIFE_FIGHTER, "stops": 6}
#: The words a score scaled by the melee threat carries.
THREAT_WORDS = "threat scale"
#: The seeds the issue's matchup is played on, and the turns each may take.
FIGHT_SEEDS = range(20)
FIGHT_TURN_LIMIT = 150


def apart(
    distance: int, figure: dict | None = None, partner: dict | None = None
) -> BattleState:
    """The Figure (id 1) and the Partner (id 2) ``distance`` hexes apart on
    one row, facing each other, each :func:`make_combatant`'s broadsword
    fighter with the fields given."""
    first = make_combatant(1, name="Figure", q=0, r=0, facing=0, **(figure or {}))
    second = make_combatant(
        2, name="Partner", q=distance, r=0, facing=3, **(partner or {})
    )
    return BattleState(arena_radius=12, combatants=[first, second])


def hurt(fields: dict) -> dict:
    """``fields`` for a figure down to :data:`HURT_FATIGUE`."""
    return {**fields, "fatigue": HURT_FATIGUE}


def chosen_letter(state: BattleState, figure_id: int = 1) -> str:
    """The option the AI takes for the figure."""
    return policy.choose_option(state, state.by_id(figure_id)).chosen.letter


def threat_working(rationale: str) -> str:
    """The threat scale a rationale prints, with the threat it came from:
    "0.173 threat scale (0.346 expected incoming damage / 2, capped at
    1.000)"."""
    start = rationale.index(THREAT_WORDS) - len("0.000 ")
    return rationale[start : rationale.index(")", start) + 1]


class MoveLeavesTheBlowToTheChargeTest(TestCase):
    """MOVE scores nothing where the menu's CHARGE ATTACK reaches the enemy
    it would close on."""

    def test_a_move_gains_nothing_where_the_charge_strikes(self):
        """Two hexes off, a full jog off, and the hex past it that a jog
        still ends beside: the charge strikes, so the move scores nothing,
        and the hurt swordsman charges on a swing that forecasts less than
        the half MOVE scored."""
        jog = movement.option_allowance(make_combatant(**WEAK_SWORDSMAN), CHARGE)
        for distance in (2, jog, jog + 1):
            with self.subTest(distance=distance):
                state = apart(
                    distance,
                    hurt(WEAK_SWORDSMAN),
                    hurt(KNIFE_FIGHTER_IN_FINE_PLATE),
                )
                move = option(state, MOVE)
                charge = option(state, CHARGE)
                self.assertEqual(move.score, 0.0)
                self.assertIn(
                    "a CHARGE ATTACK jogs to Partner and strikes this turn, so "
                    "moving gains nothing over it",
                    move.rationale,
                )
                self.assertGreater(charge.score, 0.0)
                self.assertLess(charge.score, policy.MOVE_BASE_SCORE / 2)
                self.assertEqual(chosen_letter(state), CHARGE)

    def test_past_the_charges_reach_the_move_keeps_its_score(self):
        jog = movement.option_allowance(make_combatant(**SWORDSMAN), CHARGE)
        state = apart(jog + 2, hurt(SWORDSMAN), hurt(KNIFE_FIGHTER))
        self.assertEqual(option(state, MOVE).score, policy.MOVE_BASE_SCORE)
        self.assertEqual(option(state, CHARGE).score, 0.0)
        self.assertEqual(chosen_letter(state), MOVE)

    def test_a_figure_with_no_charge_on_its_menu_is_priced_by_its_own_rule(self):
        """Bare hands make no swing and a bow is no club: neither menu holds
        a CHARGE ATTACK, so the charge leaves their MOVE alone. Each held
        the flat half for closing within a jog until it was seen to run at a
        swordsman in plate to no purpose. A bow's MOVE is now priced by the
        shot it has from where it stands (``test_shot_over_move``), and bare
        hands' by what the run carries them to (``test_disarmed_jog``):
        here, a swordsman they may not take into hand-to-hand, so nothing."""
        for label, weapon in (("a bow", SMALL_BOW), ("bare hands", WeaponState())):
            with self.subTest(figure=label):
                state = apart(3, {"weapon": weapon})
                letters = {
                    candidate.letter
                    for candidate in policy.choose_option(
                        state, state.by_id(1)
                    ).candidates
                }
                self.assertNotIn(CHARGE, letters)
                move = option(state, MOVE)
                self.assertEqual(move.score, 0.0)
                self.assertNotIn("CHARGE ATTACK", move.rationale)

    def test_the_move_stays_on_the_menu_for_a_player(self):
        """Scored at nothing, MOVE and its yielded copy are still offered:
        the menu's legality is the rules', not the AI's."""
        state = apart(2, hurt(SWORDSMAN), hurt(KNIFE_FIGHTER))
        yielded = option(state, actions.yield_key(MOVE))
        self.assertEqual(yielded.score, option(state, MOVE).score)
        self.assertEqual(yielded.target_id, 2)


class StepAwayIsPricedByTheThreatTest(TestCase):
    """DISENGAGE, for a figure with a blow to give up for it, is scaled by
    the melee threat DEFEND is scaled by."""

    def test_a_hurt_swordsman_in_plate_swings_at_the_knife_beside_it(self):
        state = apart(1, hurt(SWORDSMAN), hurt(KNIFE_FIGHTER))
        figure = state.by_id(1)
        incoming = incoming_threat(state, figure)
        step = option(state, DISENGAGE)
        self.assertGreater(incoming, 0.0)
        self.assertEqual(
            step.score,
            policy.product_of(
                policy.DISENGAGE_BASE_SCORE,
                4,
                min(1.0, incoming / policy.FULL_THREAT),
            ),
        )
        self.assertLess(step.score, option(state, ATTACK).score)
        self.assertEqual(chosen_letter(state), ATTACK)

    def test_the_step_and_the_guard_print_the_one_threat(self):
        state = apart(1, hurt(SWORDSMAN), hurt(KNIFE_FIGHTER))
        for figure_id in (1, 2):
            with self.subTest(figure=state.by_id(figure_id).name):
                self.assertEqual(
                    threat_working(option(state, DISENGAGE, figure_id).rationale),
                    threat_working(option(state, DEFEND, figure_id).rationale),
                )

    def test_under_a_full_threat_the_step_scores_what_it_did(self):
        """Beside an unarmoured figure a broadsword forecasts more than
        :data:`policy.FULL_THREAT` a turn: the scale is 1, and the
        step is the flat score it was, four times it for a hurt figure."""
        for label, fields, urgency in (
            ("unhurt", {}, 1),
            ("hurt", {"fatigue": HURT_FATIGUE}, 4),
        ):
            with self.subTest(figure=label):
                state = apart(1, fields)
                self.assertGreaterEqual(
                    incoming_threat(state, state.by_id(1)),
                    policy.FULL_THREAT,
                )
                self.assertEqual(
                    option(state, DISENGAGE).score,
                    policy.product_of(policy.DISENGAGE_BASE_SCORE, urgency),
                )

    def test_a_figure_with_no_blow_where_it_stands_keeps_the_flat_step(self):
        """An archer whose last shot is spent, and a bare-handed figure with
        no way into close, give up no blow for the step, which frees them to
        shoot or rearm: flat, whatever the threat, here a dagger their plate
        turns."""
        for label, weapon in (("an archer", SMALL_BOW), ("bare hands", WeaponState())):
            for fatigue, urgency in ((40, 1), (HURT_FATIGUE, 4)):
                with self.subTest(figure=label, fatigue=fatigue):
                    state = apart(
                        1,
                        {
                            **PLATE,
                            "weapon": weapon,
                            "fatigue": fatigue,
                            "last_shot_spent": True,
                        },
                        {"weapon": DAGGER},
                    )
                    letters = {
                        candidate.letter
                        for candidate in policy.choose_option(
                            state, state.by_id(1)
                        ).candidates
                    }
                    self.assertFalse(letters & policy.MELEE_BLOW_OPTIONS)
                    step = option(state, DISENGAGE)
                    self.assertEqual(
                        step.score,
                        policy.product_of(policy.DISENGAGE_BASE_SCORE, urgency),
                    )
                    self.assertNotIn(THREAT_WORDS, step.rationale)

    def test_a_strike_in_close_is_a_blow_to_give_up(self):
        """Bare hands that may close on a slower enemy have the HTH ATTACK,
        and their step is scaled with a swordsman's."""
        state = apart(1, {"weapon": WeaponState(), "movement_modifier": 1})
        self.assertGreater(option(state, HTH_ATTACK).score, 0.0)
        self.assertIn(THREAT_WORDS, option(state, DISENGAGE).rationale)


class TheIssuesMatchupTest(TestCase):
    """The plate swordsman at DEX 13 against the plate knife fighter, both
    hurt and begun in hand-to-hand, the policy on both sides."""

    def play(self, seed: int) -> tuple[CombatantState, CombatantState, list[str]]:
        """One seeded fight: the two figures as it ends, and every option
        the swordsman chose out of hand-to-hand with its sword in hand (one
        that has dropped it has no swing to make, with a dagger taken up in
        its place or without)."""
        state = held_pair(hurt(SWORDSMAN), hurt(KNIFE_FIGHTER))
        swordsman, knife_fighter = state.by_id(1), state.by_id(2)
        swordsman_length = weapons.length_in_hand(swordsman)
        roller = SeededStubRoller(seed)
        free_choices: list[str] = []

        def choose(board: BattleState, actor: CombatantState) -> policy.Decision:
            decision = policy.choose_option(board, actor)
            if (
                actor.combatant_id == 1
                and weapons.length_in_hand(actor) == swordsman_length
                and not movement.in_hand_to_hand(board, actor)
            ):
                free_choices.append(actions.base_option(decision.chosen.letter))
            return decision

        for _turn in range(FIGHT_TURN_LIMIT):
            if not (swordsman.active and knife_fighter.active):
                break
            engine.run_turn(state, roller, lambda event: None, choose)
        return swordsman, knife_fighter, free_choices

    def test_the_swordsman_swings_once_free_and_wins(self):
        """Before the fix, and with the natural 20 at its old share, the
        swordsman won 4 of these 20 fights and, free, chose MOVE 223 times,
        DISENGAGE 176 times and no swing at all. With its sword in hand every
        choice it makes out of hand-to-hand is a swing.

        It won 19 while it punched beside the sword in close. Spencer's
        rulings of 2026-12-08 (tarmar-engine #116) give it the sword's swing
        at range zero there instead, −4 to hit, which its menu prices above
        breaking away; it now stays in close and swings, and won 14, and 16
        since a push parts the two (tarmar-studio #385).
        Swinging turn after turn it fumbles more: in 13 of the 20 fights a
        natural 1 drops or breaks the sword at some point, and all four losses
        are among them."""
        wins = 0
        choices: list[str] = []
        for seed in FIGHT_SEEDS:
            swordsman, knife_fighter, free_choices = self.play(seed)
            wins += swordsman.active and not knife_fighter.active
            choices += free_choices
        swings = sum(choice in SWINGS for choice in choices)
        self.assertGreaterEqual(wins, 14)
        self.assertTrue(choices)
        self.assertEqual(swings, len(choices))
