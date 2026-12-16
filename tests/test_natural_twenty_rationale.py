"""A forecast whose every hit is a natural 20 says so (tarmar-engine #119).

A dagger through plate, 1d6 less 6 stops, gets nothing through on an
ordinary hit, and its 1.706 expected damage a hit is all a natural 20's
critical. The studio's turn menu says "only on a natural 20" of such a blow;
the engine's rationale, which the studio prints under the menu and in the
battle log, said nothing, and DEFEND's incoming threat built from such a
blow said nothing either. The same holds for a blow that hits on one face of
the d20 alone. Every printed number stays as it was: only the words are new.

The fight forecasts of breaking away and drawing a dagger print rates a turn
built from such blows, and say so the same way where every blow a rate is
made of lands only on a natural 20; a rate with an ordinary hit in it says
nothing.
"""

from unittest import TestCase

from tarmar_engine import policy
from tarmar_engine.state import BattleState

from .test_battle_rules_pass import DAGGER, SMALL_BOW
from .test_forecast_penalties import option
from .test_free_standoff import actor_and, foe
from .test_hth_table_and_destinations import held_pair
from .test_swing_through_plate import KNIFE_FIGHTER, SWORDSMAN, apart, hurt

ATTACK = "j"
DODGE = "c"
DEFEND = "k"
HTH_ATTACK = "t"
DISENGAGE = "n"
DRAW_DAGGER = "u"
BREAK_AWAY = "v"
#: The words the issue asks for, as every line prints them.
NOTE = ", only on a natural 20"


def plate_pair(stops: int) -> BattleState:
    """The knife fighter (id 1, a dagger) beside the swordsman (id 2, a
    broadsword), both in plate of ``stops`` stops."""
    return apart(1, {**KNIFE_FIGHTER, "stops": stops}, {**SWORDSMAN, "stops": stops})


class TheWordingIsOneConstantTest(TestCase):
    def test_the_phrase_names_the_d20s_top_face(self):
        self.assertEqual(policy.NATURAL_TWENTY_ONLY, "only on a natural 20")


class AttackLineTest(TestCase):
    """A d20 attack's working names natural 20s after its expected damage."""

    def test_a_dagger_through_plate_lands_only_on_a_natural_20(self):
        """1d6 less 6 stops: no ordinary hit gets through, so the swing's
        1.706 and the strike in close's 0.669 are natural 20s' alone."""
        state = plate_pair(6)
        self.assertIn(
            "d20 +1 vs TN 23 — P(hit) 0.050 (1 of 20 faces) x 1.706 expected "
            "damage, only on a natural 20 (1d6 less 6 armour stops) = 0.085",
            option(state, ATTACK).rationale,
        )
        self.assertIn(
            "d20 +5 vs TN 23 — P(hit) 0.150 (3 of 20 faces) x 0.669 expected "
            "damage, only on a natural 20 (1d6 less 6 armour stops) = 0.100",
            option(state, HTH_ATTACK).rationale,
        )

    def test_a_blow_that_hits_on_one_face_lands_only_on_a_natural_20(self):
        """Against 5 stops an ordinary 1d6 gets 1 through on a 6, but the
        swing hits on the 20 alone, so every hit it lands is a 20's."""
        swing = option(plate_pair(5), ATTACK)
        self.assertIn(
            "P(hit) 0.050 (1 of 20 faces) x 2.440 expected damage, only on a "
            "natural 20 (1d6 less 5 armour stops) = 0.122",
            swing.rationale,
        )

    def test_a_shot_through_plate_lands_only_on_a_natural_20(self):
        state = actor_and(
            foe(weapon=SMALL_BOW), q=-3, r=0, armour_tier="Heavy", stops=6
        )
        self.assertIn(
            "x 1.706 expected damage, only on a natural 20 (1d6 less 6 armour "
            "stops) = 0.085",
            option(state, "f", actor_id=2).rationale,
        )

    def test_an_ordinary_hit_is_unchanged(self):
        """A broadsword through the same plate, and the dagger's strike in
        close through 5 stops, get damage through on ordinary hits: their
        lines read as they always have."""
        self.assertIn(
            "Broadsword at 1 hex, d20 +1 vs TN 19 — P(hit) 0.150 (3 of 20 "
            "faces) x 4.869 expected damage (2d6+1 less 6 armour stops) = 0.730",
            option(plate_pair(6), ATTACK, actor_id=2).rationale,
        )
        strike = option(plate_pair(5), HTH_ATTACK).rationale
        self.assertIn(
            "P(hit) 0.150 (3 of 20 faces) x 1.033 expected damage (1d6 less 5 "
            "armour stops) = 0.155",
            strike,
        )
        self.assertNotIn(policy.NATURAL_TWENTY_ONLY, strike)


class ThreatLineTest(TestCase):
    """DEFEND's and DODGE's incoming threat say so when every blow or shot
    they count lands only on a natural 20."""

    def test_defend_against_a_dagger_through_plate(self):
        """The swordsman's threat is the knife fighter's strike in close,
        0.100 a turn, all of it from natural 20s."""
        self.assertIn(
            "+4 TN vs melee; 0.300 base x 0.050 threat scale (0.100 expected "
            "incoming damage / 2, capped at 1.000, that damage only on a "
            "natural 20) = 0.015",
            option(plate_pair(6), DEFEND, actor_id=2).rationale,
        )

    def test_disengage_from_a_dagger_through_plate(self):
        """A hurt swordsman a hex from the knife fighter, both in 6-stop
        plate: the step away is scaled by the dagger's threat, all of it
        from natural 20s, and prints the line DEFEND prints."""
        state = apart(
            1, hurt({**SWORDSMAN, **heavy(6)}), hurt({**KNIFE_FIGHTER, **heavy(6)})
        )
        threat = (
            "0.046 threat scale (0.093 expected incoming damage / 2, capped at "
            "1.000, that damage only on a natural 20)"
        )
        self.assertIn(
            f"Step away to the west instead of attacking: 0.100 base x 4 (hurt) "
            f"x {threat} = 0.018",
            option(state, DISENGAGE).rationale,
        )
        self.assertIn(threat, option(state, DEFEND).rationale)

    def test_defend_beside_a_dagger_and_a_sword_says_nothing(self):
        """In 6-stop plate beside a dagger, which lands only on a natural 20,
        the threat says so; with a broadsword beside it too, whose blow gets
        through on ordinary hits, the sum is not all natural 20s and says
        nothing."""
        dagger_alone = actor_and(foe(weapon=DAGGER), **heavy(6))
        self.assertIn(
            "(0.085 expected incoming damage / 2, capped at 1.000, that damage "
            "only on a natural 20)",
            option(dagger_alone, DEFEND).rationale,
        )
        both = actor_and(foe(weapon=DAGGER), foe(3, q=0, r=1, facing=4), **heavy(6))
        self.assertEqual(len(policy._incoming_melee_blows(both, both.by_id(1))), 2)
        defend = option(both, DEFEND).rationale
        self.assertIn(
            "+4 TN vs melee; 0.300 base x 0.407 threat scale (0.815 expected "
            "incoming damage / 2, capped at 1.000) = 0.122",
            defend,
        )
        self.assertNotIn(policy.NATURAL_TWENTY_ONLY, defend)

    def test_defend_against_an_ordinary_blow_is_unchanged(self):
        """The knife fighter's threat is the broadsword's swing, which gets
        through on ordinary hits."""
        self.assertIn(
            "+4 TN vs melee; 0.300 base x 0.365 threat scale (0.730 expected "
            "incoming damage / 2, capped at 1.000) = 0.110",
            option(plate_pair(6), DEFEND).rationale,
        )

    def test_dodge_a_bow_shooting_into_plate(self):
        state = actor_and(
            foe(weapon=SMALL_BOW), q=-3, r=0, armour_tier="Heavy", stops=6
        )
        self.assertIn(
            "1 missile threat(s): 0.300 base x 0.043 threat scale (0.085 "
            "expected incoming damage from Foe 2 / 2, capped at 1.000, that "
            "damage only on a natural 20) = 0.013",
            option(state, DODGE).rationale,
        )


def d20_forecast(
    winning_faces: int, armour_stops: int, expected: float
) -> policy.Forecast:
    """A d20 attack's forecast of a 1d6 blow with the figures given."""
    return policy.Forecast(
        hit_chance=winning_faces / 20,
        damage_expression="1d6",
        armour_stops=armour_stops,
        expected_damage=expected,
        target_number=20,
        bonus=0,
        winning_faces=winning_faces,
    )


class NoteTest(TestCase):
    """When the note is added, and when it is not."""

    def test_a_sum_with_an_ordinary_hit_in_it_says_nothing(self):
        natural_only = d20_forecast(3, 6, 0.669)
        ordinary = d20_forecast(3, 5, 1.033)
        self.assertTrue(natural_only.natural_twenty_only)
        self.assertFalse(ordinary.natural_twenty_only)
        self.assertEqual(policy.natural_twenty_note([natural_only]), NOTE)
        self.assertEqual(policy.natural_twenty_note([natural_only, ordinary]), "")
        self.assertEqual(policy.natural_twenty_note([]), "")

    def test_no_damage_at_all_is_not_said_to_come_from_natural_20s(self):
        nothing = d20_forecast(1, 30, 0.0)
        self.assertFalse(nothing.natural_twenty_only)
        self.assertNotIn(policy.NATURAL_TWENTY_ONLY, nothing.working())

    def test_a_cast_rolls_no_d20_and_says_nothing(self):
        """A cast's 1d6 less 6 stops gets nothing through on its dice alone,
        as the dagger's does, but it rolls no d20 to land on a 20."""
        cast = policy.Forecast(
            hit_chance=0.375,
            damage_expression="1d6",
            armour_stops=6,
            expected_damage=1.706,
        )
        self.assertFalse(cast.natural_twenty_only)
        self.assertNotIn(policy.NATURAL_TWENTY_ONLY, cast.working(" on Foe"))

    def test_the_payload_is_unchanged(self):
        """The flag is read off the figures; the payload carries the same
        fields it did."""
        self.assertNotIn("natural_twenty_only", d20_forecast(1, 6, 1.706).to_payload())


def heavy(stops: int) -> dict:
    """The fields of plate of ``stops`` stops."""
    return {"armour_tier": "Heavy", "stops": stops}


def knife_and_sword_in_close() -> BattleState:
    """The knife fighter (id 1) and the swordsman (id 2) in hand-to-hand, both
    in plate of 6 stops: the swordsman's fists, the dagger and the broadsword
    swung at range zero in close (tarmar-engine #116) land only on a natural
    20, the broadsword free on ordinary hits."""
    return held_pair({**KNIFE_FIGHTER, **heavy(6)}, {**SWORDSMAN, **heavy(6)})


def archer_held_by_a_knife(stops: int) -> BattleState:
    """tarmar-engine #89's archer (id 1) held by a quick knife fighter in
    light armour of ``stops`` stops: free, the archer shoots and steps back,
    and gets further than its fists would."""
    knife_fighter = {
        "weapon": DAGGER,
        "armour_tier": "Light",
        "stops": stops,
        "fatigue": 12,
        "movement_modifier": 1,
    }
    return held_pair(
        {"weapon": SMALL_BOW, "dexterity": 13, "strength": 11}, knife_fighter
    )


class FightForecastTest(TestCase):
    """Breaking away and drawing a dagger, through plate."""

    def test_drawing_a_dagger_through_plate(self):
        """Bare hands and the dagger both land only on a natural 20 through
        6 stops, and so does the rate of the fight the draw opens. The
        partner's Broadsword, swung at range zero in close at -4 to hit
        (tarmar-engine #116), gets through only on a natural 20 too."""
        state = held_pair({"spare_weapons": [DAGGER], **heavy(6)}, {**heavy(6)})
        draw = option(state, DRAW_DAGGER).rationale
        self.assertIn(
            "struck 0.468 a turn in close, only on a natural 20, until then. "
            "Then the Dagger strikes Partner for 0.100 a turn, only on a "
            "natural 20, where bare hands strike for 0.068, only on a natural "
            "20. So",
            draw,
        )
        self.assertIn(
            "8.412 damage over 85.470 turns = 0.098 a turn, only on a natural "
            "20. Striking bare-handed deals 5.812 in 85.470 turns",
            draw,
        )

    def test_breaking_away_from_a_knife_through_plate(self):
        """The swordsman is struck by the dagger alone in close, and once
        free the knife fighter's blows that take it back are the dagger's:
        both rates say so. What the swordsman deals free is the broadsword's,
        which gets through on ordinary hits, and says nothing. The knife
        fighter charges back into hand-to-hand the turn it is free
        (tarmar-engine #116), so the sword has one free turn to a stretch of
        rolling; DEX 13 to the knife fighter's 12, it swings first."""
        state = knife_and_sword_in_close()
        swordsman = option(state, BREAK_AWAY, actor_id=2).rationale
        self.assertIn(
            "struck 0.100 a turn in close, only on a natural 20, until then.",
            swordsman,
        )
        self.assertIn(
            "so 0.224 dealt and 0.100 taken a turn (the 0.100 only on a natural "
            "20). So",
            swordsman,
        )
        self.assertIn("= 0.224 a turn. Striking in close", swordsman)

    def test_the_knife_fighters_own_plays_and_trade(self):
        """Free, the knife fighter's own menu charges straight back into
        hand-to-hand (tarmar-engine #116), which the forecast reads as the
        pair closing again, not as a figure free that then defends."""
        knife = option(knife_and_sword_in_close(), BREAK_AWAY).rationale
        self.assertIn(
            "Once free, Figure's own menu plays CHARGE ATTACK (HTH) (0.100, only "
            "on a natural 20), which takes them back into hand-to-hand, or where "
            "Partner moves before them, 0.583 of the time, DEFEND beside Partner: "
            "1.000 free turns, 0.042 dealt and 0.730 taken in them",
            knife,
        )
        self.assertIn(
            "Figure trades worse blows (0.011 for 0.534 a turn, the 0.011 only "
            "on a natural 20) than in close (0.100 for 0.468, both only on a "
            "natural 20)",
            knife,
        )

    def test_the_strike_a_break_away_is_scaled_by(self):
        """The archer's fists through 4 stops land only on a natural 20, and
        the strike's rate it is scaled by says so; through 3 they do not."""
        self.assertIn(
            "so their strike's 0.161 a turn, only on a natural 20, counts for as "
            "much more as breaking away deals: 0.161 x 1.095 = 0.176",
            option(archer_held_by_a_knife(4), BREAK_AWAY).rationale,
        )
        self.assertIn(
            "so their strike's 0.287 a turn counts for as much more as breaking "
            "away deals: 0.287 x 1.404 = 0.403",
            option(archer_held_by_a_knife(3), BREAK_AWAY).rationale,
        )

    def test_what_an_archer_shooting_into_plate_deals_a_turn(self):
        """Free, the archer shoots and steps back until the knife fighter,
        in 6 stops, takes it back into hand-to-hand: what it deals a turn
        over that cycle is its bow's alone, which lands only on a natural
        20, and what it takes is the dagger's, which gets through."""
        self.assertIn(
            "so 0.043 dealt and 1.426 taken a turn (the 0.043 only on a "
            "natural 20). So",
            option(archer_held_by_a_knife(6), BREAK_AWAY).rationale,
        )

    def test_an_ordinary_fight_is_unchanged(self):
        """Two swordsmen in plate whose broadswords get through on ordinary
        hits: the break-away's plays and rate read as they did. In close
        each swings its sword at range zero, -4 to hit (tarmar-engine #116),
        where its fists once struck: 85.470 turns to fell the partner where
        they took 588.235."""
        state = held_pair({"spare_weapons": [DAGGER], **heavy(6)}, {**heavy(6)})
        away = option(state, BREAK_AWAY).rationale
        self.assertIn(
            "Once free, Figure's own menu plays CHARGE ATTACK (0.730), then "
            "ATTACK (0.730 a turn); Partner plays CHARGE ATTACK (0.730), then "
            "ATTACK (0.730 a turn). So Partner (40 Fatigue) falls in 56.584 "
            "turns and Figure (40 Fatigue) falls in 56.584 turns: 40 damage "
            "over 56.584 turns = 0.707 a turn. Striking in close deals 40 in "
            "85.470 turns, no more, so the rate stands: 0.707",
            away,
        )
        self.assertNotIn(policy.NATURAL_TWENTY_ONLY, away)


def play(damage: float, rate: float, blows: tuple) -> policy._Play:
    """A play aimed at a foe, with the figures and blows given."""
    return policy._Play(
        option="ONE LAST SHOT",
        damage=damage,
        rate=rate,
        closes=False,
        kites=False,
        strikes_in_close=False,
        strike_offered=None,
        damage_in_close=damage,
        blows=blows,
    )


class KeptUpTextTest(TestCase):
    """A play's figures say so where its blows land only on a natural 20,
    and a figure of 0 never does."""

    def test_a_shot_taken_once(self):
        shot = d20_forecast(1, 6, 1.706)
        self.assertEqual(
            policy._kept_up_text(play(0.085, 0.0, (shot,))),
            "ONE LAST SHOT (0.085, only on a natural 20, then 0.000 a turn)",
        )
        self.assertEqual(
            policy._kept_up_text(play(0.085, 0.085, (shot,))),
            "ONE LAST SHOT (0.085 a turn, only on a natural 20)",
        )

    def test_an_ordinary_shot(self):
        shot = d20_forecast(3, 5, 1.033)
        self.assertEqual(
            policy._kept_up_text(play(0.155, 0.0, (shot,))),
            "ONE LAST SHOT (0.155, then 0.000 a turn)",
        )
