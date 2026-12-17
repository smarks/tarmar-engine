"""A charge at an archer who will step back (tarmar-engine #140).

An archer who shoots, and a caster who casts, steps back up to two hexes in
Final Movement. A plain CHARGE ATTACK jogs in Initial Movement, so it ended
beside the archer and the archer stepped away from it: the AI charged turn
after turn and fell short each time. The charge held for Final Movement jogs
after the step. The two scored the same and the plain one was listed first,
so the AI took it, and a player's menu marked it as the AI's pick.
"""

import copy
from unittest import TestCase

from tarmar_engine import actions, engine, movement, policy, step_back
from tarmar_engine.state import BattleState

from .test_battle_rules_pass import SMALL_BOW
from .test_disarmed_jog import apart
from .test_engine import SeededStubRoller
from .test_hth_table_and_destinations import DAGGER
from .test_state import make_combatant

CHARGE = "b"
HELD_CHARGE = actions.yield_key(CHARGE)
CHARGE_IN_CLOSE = actions.CHARGE_HTH_OPTION
MISSILE_ATTACK = "f"
CHARGER_ID, ARCHER_ID = 1, 2


def chooses(state: BattleState, figure_id: int, letter: str, **chosen) -> None:
    """Record a figure's choice as Initial Movement does for one whose move
    comes in Final Movement."""
    figure = state.by_id(figure_id)
    figure.chosen_letter = letter
    figure.yielded = True
    for name, value in chosen.items():
        setattr(figure, name, value)


def facing_an_archer(
    distance: int = 6, charger: dict | None = None, *, shoots: bool = True
) -> BattleState:
    """A swordfighter and an archer, the archer's shot chosen already."""
    state = apart(distance, charger or {}, {"weapon": SMALL_BOW})
    if shoots:
        chooses(state, ARCHER_ID, MISSILE_ATTACK, chosen_target=CHARGER_ID)
    return state


def by_letter(
    state: BattleState, *, every_target: bool = False
) -> dict[str, list[policy.Candidate]]:
    decision = policy.choose_option(
        state, state.by_id(CHARGER_ID), every_target=every_target
    )
    menu: dict[str, list[policy.Candidate]] = {}
    for candidate in decision.candidates:
        menu.setdefault(candidate.letter, []).append(candidate)
    return menu


def picked(state: BattleState) -> policy.Candidate:
    return policy.choose_option(state, state.by_id(CHARGER_ID)).chosen


class AnArcherAboutToStepBackTest(TestCase):
    def test_the_ai_holds_its_charge(self):
        state = facing_an_archer()
        chosen = picked(state)
        self.assertEqual(chosen.letter, HELD_CHARGE)
        self.assertGreater(chosen.score, 0)

    def test_the_plain_charge_scores_nothing_and_says_why(self):
        (plain,) = by_letter(facing_an_archer())[CHARGE]
        self.assertEqual(plain.score, 0.0)
        self.assertIsNone(plain.forecast)
        self.assertIn(
            "Partner steps back in Final Movement, 3 hexes from where the jog "
            "ends, so the charge falls short = 0.000",
            plain.rationale,
        )

    def test_the_held_charge_is_worth_the_blow_and_keeps_its_odds(self):
        (held,) = by_letter(facing_an_archer())[HELD_CHARGE]
        (unhindered,) = by_letter(facing_an_archer(shoots=False))[HELD_CHARGE]
        self.assertEqual(held, unhindered)
        self.assertIsNotNone(held.forecast)

    def test_the_board_is_not_touched(self):
        state = facing_an_archer()
        before = copy.deepcopy(state.to_dict())
        by_letter(state, every_target=True)
        self.assertEqual(state.to_dict(), before)

    def test_a_charger_already_beside_them_is_not_turned_by_the_pricing(self):
        """Its arrival is a turn where it stands, taken on a copy."""
        state = facing_an_archer(1)
        state.by_id(CHARGER_ID).facing = 3
        state.by_id(ARCHER_ID).facing = 0
        before = copy.deepcopy(state.to_dict())
        self.assertIn(CHARGE, by_letter(state, every_target=True))
        self.assertEqual(state.to_dict(), before)

    def test_the_charge_chosen_lands_and_the_plain_one_falls_short(self):
        """The forecast against the engine's own turn, both ways."""
        for letter, lands in ((HELD_CHARGE, True), (CHARGE, False)):
            with self.subTest(letter=letter):
                state = apart(6, {}, {"weapon": SMALL_BOW})

                def choose(board, figure, letter=letter):
                    wanted = (
                        MISSILE_ATTACK if figure.combatant_id == ARCHER_ID else letter
                    )
                    decision = policy.choose_option(board, figure)
                    return policy.Decision(
                        chosen=next(
                            candidate
                            for candidate in decision.candidates
                            if candidate.letter == wanted
                        ),
                        candidates=decision.candidates,
                    )

                events: list[dict] = []
                runner = engine.TurnRunner(state, SeededStubRoller(1), events.append)
                order = [state.by_id(ARCHER_ID), state.by_id(CHARGER_ID)]
                runner.phase_initial_movement(order, choose)
                runner.phase_final_movement(order)
                runner.phase_actions()
                messages = [event["message"] for event in events]
                self.assertIs(
                    any(
                        message.startswith("Figure attacks Partner")
                        for message in messages
                    ),
                    lands,
                )
                self.assertIs(
                    "Figure's charge fell short of Partner" in messages, not lands
                )


class WhenThePlainChargeIsBetterTest(TestCase):
    def test_an_archer_who_has_not_chosen_is_charged_at_once(self):
        """Beside the archer first, the charger engages them: they may not
        then step away."""
        menu = by_letter(facing_an_archer(shoots=False))
        self.assertEqual(menu[CHARGE][0].score, menu[HELD_CHARGE][0].score)
        self.assertEqual(picked(facing_an_archer(shoots=False)).letter, CHARGE)

    def test_an_archer_with_nowhere_to_step_is_charged_at_once(self):
        """In the arena's corner every hex farther off is off the board."""
        state = facing_an_archer()
        corner = (state.arena_radius, 0)
        state.by_id(ARCHER_ID).position = corner
        state.by_id(CHARGER_ID).position = (corner[0] - 6, 0)
        self.assertGreater(by_letter(state)[CHARGE][0].score, 0)
        self.assertEqual(picked(state).letter, CHARGE)

    def test_an_engaged_shot_is_no_step_back(self):
        """One Last Shot (l) is loosed from where the archer stands."""
        state = facing_an_archer()
        state.by_id(ARCHER_ID).chosen_letter = "l"
        self.assertGreater(by_letter(state)[CHARGE][0].score, 0)

    def test_a_healer_beside_their_friend_stays_there(self):
        """The step never takes a caster from the friend their cast names
        (house reading ``step_back_stays_by_the_friend``)."""
        state = apart(7, {"team": "Red"}, {"team": "Blue"})
        state.by_id(CHARGER_ID).position = (1, 0)
        # The friend, and another who stands in the one hex the healer could
        # step to and still be beside them.
        for number, cell in ((3, (7, -1)), (4, (8, -1))):
            state.combatants.append(
                make_combatant(number, team="Blue", q=cell[0], r=cell[1], facing=3)
            )
        chooses(state, ARCHER_ID, "h", chosen_spell="heal", chosen_target=3)
        self.assertGreater(by_letter(state)[CHARGE][0].score, 0)
        state.by_id(ARCHER_ID).chosen_target = None
        self.assertEqual(by_letter(state)[CHARGE][0].score, 0.0)


class NeitherChargeLandsTest(TestCase):
    """A figure whose jog is one hex, two hexes from the archer."""

    SLOW = {"move_walk": 1, "move_jog": 1, "move_run": 4}

    def test_both_charges_score_nothing_and_the_figure_runs(self):
        state = facing_an_archer(2, self.SLOW)
        menu = by_letter(state)
        self.assertEqual(menu[CHARGE][0].score, 0.0)
        self.assertEqual(menu[HELD_CHARGE][0].score, 0.0)
        self.assertIn("out of reach of the jog", menu[HELD_CHARGE][0].rationale)
        # MOVE gives way only to a charge that strikes.
        self.assertGreater(menu["a"][0].score, 0.0)

    def test_move_still_gives_way_to_a_held_charge_that_lands(self):
        (move,) = by_letter(facing_an_archer())["a"]
        self.assertEqual(move.score, 0.0)


class EveryTargetTest(TestCase):
    """A player's menu offers the charge at each enemy, each priced alone."""

    def test_only_the_archers_plain_charge_is_struck_out(self):
        state = facing_an_archer(4)
        state.combatants.append(make_combatant(3, name="Sword", q=0, r=4, facing=0))
        menu = by_letter(state, every_target=True)
        plain = {charge.target_id: charge.score for charge in menu[CHARGE]}
        held = {charge.target_id: charge.score for charge in menu[HELD_CHARGE]}
        self.assertEqual(plain[ARCHER_ID], 0.0)
        self.assertGreater(plain[3], 0.0)
        self.assertGreater(held[ARCHER_ID], 0.0)
        self.assertGreater(held[3], 0.0)


def a_line_of_fire(*others: tuple[int, dict]) -> BattleState:
    """A swordfighter in the middle, an archer who shoots four hexes off, and
    ``others``, each on the archer's side: a figure's id and its fields."""
    state = facing_an_archer(4)
    for figure in state.combatants:
        figure.team = "Red" if figure.combatant_id == CHARGER_ID else "Blue"
    charger = state.by_id(CHARGER_ID).position
    for number, fields in others:
        q, r = fields.pop("cell")
        state.combatants.append(
            make_combatant(
                number,
                **{
                    "team": "Blue",
                    "q": charger[0] + q,
                    "r": charger[1] + r,
                    "facing": 3,
                }
                | fields,
            )
        )
    return state


class OthersWhoStepBackTest(TestCase):
    """Every step back owed is taken before the blow, not the target's alone."""

    def test_one_behind_the_target_steps_first_and_leaves_it_room(self):
        """The archer is hemmed in by two friends who stand and one who
        shoots. Once that one has stepped, the archer can."""
        state = a_line_of_fire(
            (3, {"cell": (5, 0), "weapon": SMALL_BOW}),
            (4, {"cell": (5, -1)}),
            (5, {"cell": (4, 1)}),
        )
        # Stepped in roster order, so the one behind goes before the target.
        state.combatants.insert(1, state.combatants.pop(2))
        hemmed_in = by_letter(state, every_target=True)[CHARGE]
        self.assertGreater(hemmed_in[0].score, 0)
        chooses(state, 3, MISSILE_ATTACK, chosen_target=CHARGER_ID)
        charges = {
            charge.target_id: charge
            for charge in by_letter(state, every_target=True)[CHARGE]
        }
        self.assertEqual(charges[ARCHER_ID].score, 0.0)
        self.assertIn("the charge falls short", charges[ARCHER_ID].rationale)

    def test_the_ai_charges_an_enemy_it_can_strike_past_one_it_cannot(self):
        """Both stand two hexes from a figure whose jog is one."""
        state = facing_an_archer(2, NeitherChargeLandsTest.SLOW)
        charger = state.by_id(CHARGER_ID).position
        state.combatants.append(
            make_combatant(3, name="Sword", q=charger[0] - 2, r=charger[1])
        )
        (plain,) = by_letter(state)[CHARGE]
        self.assertEqual(plain.target_id, 3)
        self.assertGreater(plain.score, 0)
        self.assertIn(self.PASSED_OVER, plain.rationale)

    PASSED_OVER = "Partner is nearer but steps back before the blow"

    def test_the_enemy_passed_over_is_not_said_to_be_nearer_than_itself(self):
        """A player's menu charges every enemy in reach, the nearest too."""
        state = facing_an_archer(2, NeitherChargeLandsTest.SLOW)
        charger = state.by_id(CHARGER_ID).position
        state.combatants.append(
            make_combatant(3, name="Sword", q=charger[0] - 2, r=charger[1])
        )
        menu = by_letter(state, every_target=True)
        for letter in (CHARGE, HELD_CHARGE):
            with self.subTest(letter=letter):
                said = {charge.target_id: charge.rationale for charge in menu[letter]}
                self.assertIn(self.PASSED_OVER, said[3])
                self.assertNotIn("nearer", said[ARCHER_ID])

    def test_an_archer_already_beside_the_figure_is_passed_over_too(self):
        """Charger behind them, so neither engages the other."""
        state = facing_an_archer(1, NeitherChargeLandsTest.SLOW)
        charger = state.by_id(CHARGER_ID)
        charger.facing, state.by_id(ARCHER_ID).facing = 3, 0
        state.combatants.append(
            make_combatant(
                3,
                name="Sword",
                q=charger.position[0] - 2,
                r=charger.position[1],
            )
        )
        (plain,) = by_letter(state)[CHARGE]
        self.assertEqual(plain.target_id, 3)
        self.assertGreater(plain.score, 0)

    def test_a_jog_cut_short_by_where_the_others_turn_says_so(self):
        """Neither archer has room to step; each only turns to face, and the
        jog held for after that ends short of the one it is made at."""
        state = BattleState(
            arena_radius=7,
            combatants=[
                make_combatant(
                    CHARGER_ID, name="Sword", team="A", q=-4, r=4, move_jog=3
                ),
                make_combatant(
                    ARCHER_ID, name="Archer", team="B", q=0, r=3, weapon=SMALL_BOW
                ),
                make_combatant(
                    3, name="Friend", team="B", q=-1, r=3, weapon=SMALL_BOW, move_jog=1
                ),
            ],
        )
        for archer in (ARCHER_ID, 3):
            chooses(state, archer, MISSILE_ATTACK, chosen_target=CHARGER_ID)
        said = [c.rationale for c in by_letter(state, every_target=True)[HELD_CHARGE]]
        self.assertTrue(
            any("step back or turn first" in s for s in said),
            said,
        )


class ChargeIntoHandToHandTest(TestCase):
    """The hand-to-hand ending is priced the same way."""

    def archer_facing_away(self) -> BattleState:
        """An archer four hexes off with their back to a charger with a
        dagger, and friends in every hex they could step to."""
        state = a_line_of_fire(
            (3, {"cell": (5, 0)}), (4, {"cell": (5, -1)}), (5, {"cell": (4, 1)})
        )
        state.by_id(CHARGER_ID).weapon = DAGGER
        state.by_id(ARCHER_ID).facing = 0
        return state

    def test_an_archer_who_will_turn_is_not_entered_from_the_rear(self):
        """With nowhere to step they still turn to face the charger, and the
        rear that let the charger in is gone."""
        state = self.archer_facing_away()
        for letter in (CHARGE_IN_CLOSE, actions.yield_key(CHARGE_IN_CLOSE)):
            with self.subTest(letter=letter):
                (charge,) = by_letter(state)[letter]
                self.assertEqual(charge.score, 0.0)
                self.assertIn("Partner turns", charge.rationale)
                self.assertIn("no way in close", charge.rationale)
        # The swing needs no way in, and the archer cannot leave.
        self.assertGreater(by_letter(state)[CHARGE][0].score, 0)

    def test_the_rear_lets_the_charger_in_while_the_archer_has_not_chosen(self):
        state = self.archer_facing_away()
        state.by_id(ARCHER_ID).chosen_letter = ""
        state.by_id(ARCHER_ID).yielded = False
        self.assertGreater(by_letter(state)[CHARGE_IN_CLOSE][0].score, 0)

    def test_the_held_one_is_worth_more(self):
        state = facing_an_archer(6, {"weapon": DAGGER})
        # Slower than the charger, which is what lets them in close.
        state.by_id(ARCHER_ID).movement_modifier = -2
        menu = by_letter(state)
        self.assertEqual(menu[CHARGE_IN_CLOSE][0].score, 0.0)
        self.assertGreater(menu[actions.yield_key(CHARGE_IN_CLOSE)][0].score, 0.0)


class TheStepIsTheEnginesTest(TestCase):
    def test_who_owes_one(self):
        state = facing_an_archer(shoots=False)
        archer = state.by_id(ARCHER_ID)
        self.assertFalse(step_back.is_owed(archer))
        for letter in sorted(movement.WALK_SLOW_OPTIONS):
            chooses(state, ARCHER_ID, letter)
            self.assertTrue(step_back.is_owed(archer))
        archer.conscious = False
        self.assertFalse(step_back.is_owed(archer))


def a_crowded_board(radius: int, *figures: dict) -> BattleState:
    """A board of figures in id order, each archer whose ``shoots_at`` is set
    having chosen that shot. The first is the charger, with a dagger."""
    state = BattleState(
        arena_radius=radius,
        combatants=[
            make_combatant(
                number,
                **{
                    "weapon": SMALL_BOW if number > CHARGER_ID else DAGGER,
                    "is_beast": figure.get("size_hexes", 1) > 1,
                    **{key: figure[key] for key in figure if key != "shoots_at"},
                },
            )
            for number, figure in enumerate(figures, start=1)
        ],
    )
    for number, figure in enumerate(figures, start=1):
        if "shoots_at" in figure:
            chooses(state, number, MISSILE_ATTACK, chosen_target=figure["shoots_at"])
    return state


class TheReasonIsWhatHappensTest(TestCase):
    """Rarer boards, each found by playing random ones through the engine,
    where the reason first given was not what the board then did."""

    def rationales(self, state: BattleState, letter: str) -> dict:
        menu = by_letter(state, every_target=True)
        return {charge.target_id: charge.rationale for charge in menu[letter]}

    def test_a_long_bodied_archer_who_only_turns_is_not_said_to_step(self):
        """With the charger beside them they have no hex to step to, and the
        turn to face the charger takes their body out of reach."""
        state = a_crowded_board(
            4,
            dict(team="A", q=4, r=-4, facing=1, move_jog=6),
            dict(team="B", q=2, r=0, facing=0),
            dict(team="B", q=2, r=-1, facing=4, size_hexes=2, shoots_at=1),
            dict(team="A", q=1, r=-2, facing=4, size_hexes=3),
            dict(team="B", q=-1, r=2, facing=3, size_hexes=2),
        )
        self.assertIn(
            "Fighter 3 turns in Final Movement, 2 hexes from where the jog ends",
            self.rationales(state, CHARGE)[3],
        )

    def test_an_enemy_who_stays_as_they_are_is_not_said_to_turn(self):
        """Another's step brings the held jog in on a side with no way in."""
        state = a_crowded_board(
            4,
            dict(team="A", q=-1, r=-2, facing=4, move_jog=6),
            dict(team="B", q=4, r=-1, facing=0, move_jog=1),
            dict(team="B", q=-2, r=2, facing=5, shoots_at=1),
            dict(team="B", q=-2, r=4, facing=5, shoots_at=5),
            dict(team="A", q=3, r=-2, facing=4, shoots_at=4),
            dict(team="B", q=3, r=1, facing=2, shoots_at=1),
        )
        later = policy._board_after_the_steps_back(state).by_id(2)
        self.assertEqual(
            (later.position, later.facing),
            (state.by_id(2).position, state.by_id(2).facing),
        )
        said = self.rationales(state, actions.yield_key(CHARGE_IN_CLOSE))[2]
        self.assertIn("the archers and casters step back or turn first", said)

    def test_a_long_charger_whose_body_ends_clear_of_them_falls_short(self):
        """Once turned, its two hexes are not beside the nearest, who owes no
        step: the charge there scores nothing, and neither it nor the one that
        passes them over says they step back."""
        state = a_crowded_board(
            5,
            dict(team="A", q=-1, r=4, facing=1, size_hexes=2, move_jog=6),
            dict(team="B", q=-5, r=3, facing=5, size_hexes=3, shoots_at=1),
            dict(team="B", q=-1, r=-2, facing=5),
            dict(team="B", q=-3, r=4, facing=3),
        )
        before = copy.deepcopy(state.to_dict())
        menu = by_letter(state, every_target=True)
        self.assertEqual(state.to_dict(), before)
        for letter in (CHARGE, HELD_CHARGE):
            with self.subTest(letter=letter):
                charges = {charge.target_id: charge for charge in menu[letter]}
                self.assertEqual(charges[4].score, 0.0)
                self.assertIn("the jog ends short of Fighter 4", charges[4].rationale)
                self.assertIn(
                    "Fighter 4 is nearer but no charge would strike them",
                    charges[2].rationale,
                )
