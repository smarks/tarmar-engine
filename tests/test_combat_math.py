"""Attack arithmetic: arcs, ranges, defend/dodge, spell effects, expectations."""

from fractions import Fraction
from itertools import product
from unittest import TestCase

from tarmar_engine import combat_math, policy
from tarmar_engine import resolution as combat
from tarmar_engine.dice import parse_dice_expression, sum_ways
from tarmar_engine.state import BattleState, WeaponState

from .test_state import make_combatant


class AttackNumbersTest(TestCase):
    def setUp(self):
        # Attacker west of the defender; defender faces east (away).
        self.attacker = make_combatant(1, q=-1, r=0, facing=0)
        self.defender = make_combatant(2, q=0, r=0, facing=0)

    def test_rear_attack_gets_plus_four(self):
        numbers = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(numbers.arc, "rear")
        self.assertEqual(numbers.situational, 4)

    def test_front_attack_gets_no_positional_bonus(self):
        self.defender.facing = 3  # now faces the attacker
        numbers = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(numbers.arc, "front")
        self.assertEqual(numbers.situational, 0)

    def test_prone_defender_counts_as_rear(self):
        self.defender.facing = 3
        self.defender.prone = True
        numbers = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(numbers.situational, 4)

    def test_defend_raises_tn_against_melee_only(self):
        self.defender.defending = True
        melee = combat_math.attack_numbers(self.attacker, self.defender)
        base = combat_math.attack_numbers(
            self.attacker, make_combatant(2, q=0, r=0, facing=0)
        )
        self.assertEqual(melee.target_number, base.target_number + 4)

    def test_dodge_raises_tn_against_missiles_only(self):
        archer = make_combatant(
            1,
            q=-6,
            r=0,
            weapon=WeaponState(
                item_id="longbow",
                name="Longbow",
                weapon_class="Missile — Bows",
                damage="1d6+2",
                is_missile=True,
            ),
        )
        self.defender.dodging = True
        dodged = combat_math.attack_numbers(archer, self.defender, ranged=True)
        self.defender.dodging = False
        undodged = combat_math.attack_numbers(archer, self.defender, ranged=True)
        self.assertEqual(dodged.target_number, undodged.target_number + 4)
        # Dodge does nothing against the melee swing.
        self.defender.dodging = True
        melee_dodging = combat_math.attack_numbers(self.attacker, self.defender)
        self.defender.dodging = False
        melee_plain = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(melee_dodging.target_number, melee_plain.target_number)

    def test_missile_range_penalty_applies(self):
        archer = make_combatant(
            1,
            q=-9,
            r=0,
            weapon=WeaponState(
                item_id="longbow",
                name="Longbow",
                weapon_class="Missile — Bows",
                damage="1d6+2",
                is_missile=True,
            ),
        )
        numbers = combat_math.attack_numbers(archer, self.defender, ranged=True)
        self.assertEqual(numbers.distance, 9)  # 3 MH band: -1
        self.assertEqual(numbers.range_penalty, -1)

    def test_thrown_range_penalty_is_per_hex(self):
        thrower = make_combatant(
            1,
            q=-4,
            r=0,
            weapon=WeaponState(
                item_id="hatchet",
                name="Hatchet",
                weapon_class="Striking",
                damage="1d6",
                is_thrown=True,
            ),
        )
        numbers = combat_math.attack_numbers(thrower, self.defender, ranged=True)
        self.assertEqual(numbers.range_penalty, -4)

    def test_active_shield_spell_raises_tn(self):
        base = combat_math.attack_numbers(self.attacker, self.defender)
        self.defender.active_spells = ["shield"]
        shielded = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(shielded.target_number, base.target_number + 1)

    def test_active_blur_penalizes_the_attacker(self):
        base = combat_math.attack_numbers(self.attacker, self.defender)
        self.defender.active_spells = ["blur"]
        blurred = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(blurred.bonus, base.bonus - 2)

    def test_under_strength_weapon_penalizes(self):
        self.attacker.strength = 9  # broadsword needs 12
        numbers = combat_math.attack_numbers(self.attacker, self.defender)
        strong = combat_math.attack_numbers(make_combatant(1, q=-1, r=0), self.defender)
        self.assertEqual(numbers.bonus, strong.bonus - 3)


class HthOverrideTest(TestCase):
    """The grapple sub-flow's attack_numbers hooks (issue #231)."""

    def setUp(self):
        self.attacker = make_combatant(1, q=-1, r=0, facing=0)
        self.defender = make_combatant(2, q=0, r=0, facing=3)  # faces attacker

    def test_weapon_class_override_replaces_the_readied_weapon(self):
        # Striking/Medium is 16; Flexible/Snare/Medium is 19 — a flat +3
        # over the same shield/dodge bonuses either way.
        self.defender.armour_tier = "Medium"
        plain = combat_math.attack_numbers(self.attacker, self.defender)
        snared = combat_math.attack_numbers(
            self.attacker, self.defender, weapon_class="Flexible / Snare"
        )
        self.assertEqual(snared.target_number, plain.target_number + 3)

    def test_extra_situational_adds_a_flat_bonus(self):
        plain = combat_math.attack_numbers(self.attacker, self.defender)
        boosted = combat_math.attack_numbers(
            self.attacker, self.defender, extra_situational=4
        )
        self.assertEqual(boosted.bonus, plain.bonus + 4)
        self.assertEqual(boosted.situational, plain.situational + 4)

    def test_ignore_attacker_skill_drops_skill_and_str_fit(self):
        self.attacker.weapon_skill_level = 3  # +3 to hit normally
        self.attacker.strength = 9  # broadsword needs 12: -3 normally
        skilled = combat_math.attack_numbers(self.attacker, self.defender)
        unskilled = combat_math.attack_numbers(
            self.attacker, self.defender, ignore_attacker_skill=True
        )
        self.assertEqual(unskilled.bonus, skilled.bonus - 3 + 3)

    def test_ignore_defender_bonuses_drops_shield_dodge_and_defend(self):
        self.defender.shield_bonus = 2
        self.defender.defending = True
        self.defender.dexterity = 16  # +1 dodge modifier
        self.defender.active_spells = ["shield"]  # +1 TN
        normal = combat_math.attack_numbers(self.attacker, self.defender)
        held = combat_math.attack_numbers(
            self.attacker, self.defender, ignore_defender_bonuses=True
        )
        self.assertLess(held.target_number, normal.target_number)
        # Only the matrix base (Striking/None = 13) is left.
        self.assertEqual(held.target_number, 13)


class GrappledDefenderTest(TestCase):
    """A held figure's shield and Dodge/Defend are gone for everybody (#13).

    hand-to-hand-and-grappling.md, "Being Grappled", lists among what a
    grappled figure **cannot** do: "gain any benefit from a shield, or
    Dodge/Defend". That is a statement about the held figure's own state,
    not about who is swinging at it, so a third combatant's blow has to
    ignore them as much as the captor's Squeeze does. Before this, only
    grapple_squeeze passed ignore_defender_bonuses, and attack_numbers never
    looked at grappled_by, so a held figure kept its shield against
    everybody except its captor.
    """

    def setUp(self):
        self.attacker = make_combatant(1, q=-1, r=0, facing=0)
        self.defender = make_combatant(2, q=0, r=0, facing=3)  # faces the attacker
        self.defender.shield_bonus = 2

    def test_a_third_party_faces_no_shield_on_a_held_figure(self):
        free = combat_math.attack_numbers(self.attacker, self.defender)
        self.defender.grappled_by = 99  # held by someone other than the attacker
        held = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(held.target_number, free.target_number - 2)

    def test_a_held_figure_gets_no_defend_or_dodge_bonus_either(self):
        self.defender.defending = True
        self.defender.dodging = True
        self.defender.grappled_by = 99
        held = combat_math.attack_numbers(self.attacker, self.defender)
        undefended = make_combatant(2, q=0, r=0, facing=3)
        undefended.shield_bonus = 2
        undefended.grappled_by = 99
        self.assertEqual(
            held.target_number,
            combat_math.attack_numbers(self.attacker, undefended).target_number,
        )

    def test_the_page_takes_the_shield_and_nothing_else(self):
        """A Shield *spell* already up is not on the page's list, and the
        DEX dodge modifier is not the Dodge action — both still count."""
        self.defender.grappled_by = 99
        plain = combat_math.attack_numbers(self.attacker, self.defender)
        self.defender.active_spells = ["shield"]
        warded = combat_math.attack_numbers(self.attacker, self.defender)
        self.assertEqual(warded.target_number, plain.target_number + 1)
        unarmoured_dodge = combat.dodge_modifier(self.defender.dexterity)
        self.assertEqual(
            plain.target_number,
            combat.target_number("Striking", "None", defender_dodge=unarmoured_dodge),
        )

    def test_a_grappler_is_not_itself_stripped(self):
        """``grappling`` is the captor's side of the hold; the page strips
        the captive, and says nothing about the captor's own shield."""
        self.defender.grappling = 99
        held = combat_math.attack_numbers(self.attacker, self.defender)
        bare = make_combatant(2, q=0, r=0, facing=3)
        self.assertEqual(
            held.target_number,
            combat_math.attack_numbers(self.attacker, bare).target_number + 2,
        )


class ExpectedDamageTest(TestCase):
    def test_no_stops_is_the_plain_mean(self):
        self.assertAlmostEqual(combat_math.expected_damage("2d6", 0), 7.0)

    def test_truncation_at_zero_is_exact_not_clamped_mean(self):
        # E[max(2d6 - 3, 0)] = 145/36, a touch above the clamped mean of 4.
        self.assertAlmostEqual(combat_math.expected_damage("2d6", 3), 145 / 36)

    def test_damage_that_can_never_penetrate_is_zero(self):
        self.assertAlmostEqual(combat_math.expected_damage("1d6-4", 3), 0.0)

    def test_high_rolls_still_penetrate_heavy_stops(self):
        # A saber's 2d6-2 mean (5) is at the stops, but high rolls get
        # through — the reason the AI must not score armour as unbeatable.
        self.assertGreater(combat_math.expected_damage("2d6-2", 5), 0.5)

    def test_crit_repetitions_roll_the_dice_twice_against_one_armour(self):
        # attack-rolls.md rolls the damage *dice* twice; the +2 counts once
        # (tarmar-studio #824). E[4d6] 14 + 2 - 2 stops = 14. The old 16
        # added the modifier twice — the bug #824 reports.
        self.assertAlmostEqual(
            combat_math.expected_damage("2d6+2", 2, repetitions=2), 14.0
        )

    def test_expected_attack_damage_uses_hybrid_stop_rule(self):
        smasher = make_combatant(
            1,
            weapon=WeaponState(
                item_id="great_hammer",
                name="Great Hammer",
                weapon_class="Heavy Striking",
                damage="2d6+2",
            ),
        )
        plated = make_combatant(2, armour_tier="Heavy", stops=5)
        # Hybrid rule: Heavy Striking vs Heavy armour applies stops // 2 = 2;
        # the hammer's 2d6+2 with STR 12's +1 (tarmar-rules#4) is 2d6+3, so
        # one roll expects 8, a critical's two 15 and a severe one's three 22,
        # the dice multiplied and the +3 counted once (#824). At a hit chance
        # of a half, 9 of the 10 faces that hit are ordinary and the 20 is
        # severe half the time: (9 x 8 + (15 + 22) / 2) / 10. (This pinned
        # 16, then 7.35, then 8.35 while the 20 had one share in twenty of
        # the hits and no severe critical, tarmar-engine #65.)
        self.assertAlmostEqual(
            combat_math.expected_attack_damage(smasher, plated, 0.5),
            (9 * 8.0 + (15.0 + 22.0) / 2) / 10,
        )

    def test_a_hit_carries_the_natural_20s_whole_share(self):
        """tarmar-engine #65: the expected damage of a hit, times the chance
        to hit, is the expected damage of the attack as the rules resolve
        it, face by face of the attack die and the confirm die: at a chance
        only a natural 20 meets, at an even one and at a high one."""
        expression, stops = "1d6", 5
        for target_number in (30, 12, 3):
            with self.subTest(target_number=target_number):
                faces = range(1, combat.DIE_FACES + 1)
                dealt = 0.0
                for die in faces:
                    for confirm in faces:
                        result = combat.resolve_attack(
                            die, target_number, 1, confirm_roll=confirm, fumble_roll=1
                        )
                        if result["hit"]:
                            dealt += combat_math.expected_damage(
                                expression,
                                stops,
                                repetitions=result["damage_multiplier"],
                            )
                hit_chance = combat.hit_probability(target_number, 1)
                self.assertAlmostEqual(
                    hit_chance
                    * combat_math.expected_landed_damage(expression, stops, hit_chance),
                    dealt / combat.DIE_FACES**2,
                )

    def test_a_blow_that_lands_only_on_a_20_is_all_critical(self):
        """The old share gave such a blow one hit in twenty as a critical,
        and against armour an ordinary hit does not get through that was
        nearly nothing: 1d6 into 5 stops forecast 0.272 a hit where every
        hit is a critical's 2.278 or a severe one's 5.523."""
        only_on_a_twenty = 1 / combat.DIE_FACES
        critical = combat_math.expected_damage("1d6", 5, repetitions=2)
        severe = combat_math.expected_damage("1d6", 5, repetitions=3)
        self.assertAlmostEqual(
            combat_math.expected_landed_damage("1d6", 5, only_on_a_twenty),
            (1 - only_on_a_twenty) * critical + only_on_a_twenty * severe,
        )


class ExactOnEveryInterpreterTest(TestCase):
    """The expected damage of a hit is worked in whole numbers and
    fractions, and is rounded to a float once (tarmar-engine #65).

    As a sum of floats its last bit depended on how the interpreter adds
    them, which Python 3.12 changed, so a forecast that is an exact tie at
    the third decimal printed one figure on 3.11 and another on 3.14, and a
    recorded battle replayed on one and not the other. These tests hold on
    both."""

    def test_the_ways_the_dice_fall_are_counted_whole(self):
        self.assertEqual(sum_ways(0, 6), {0: 1})
        self.assertEqual(sum_ways(1, 6), dict.fromkeys(range(1, 7), 1))
        two = sum_ways(2, 6)
        self.assertEqual((two[2], two[7], two[12]), (1, 6, 1))
        self.assertEqual(sum(sum_ways(4, 6).values()), 6**4)

    def test_expected_damage_is_the_exact_fraction_to_the_nearest_float(self):
        """Against every roll of the dice counted one by one."""
        for expression, stops, repetitions in (
            ("1d6", 0, 1),
            ("1d6", 0, 3),
            ("1d6-2", 5, 2),
            ("2d6+1", 5, 2),
            ("2d4-1", 3, 1),
            ("3d6+2", 20, 3),
        ):
            with self.subTest(dice=expression, stops=stops, rolls=repetitions):
                count, sides, modifier = parse_dice_expression(expression)
                rolls = list(product(range(1, sides + 1), repeat=count * repetitions))
                landed = sum(max(0, sum(roll) + modifier - stops) for roll in rolls)
                self.assertEqual(
                    combat_math.expected_damage(expression, stops, repetitions),
                    float(Fraction(landed, len(rolls))),
                )

    def test_three_d6_are_ten_and_a_half(self):
        """They summed to 10.500000000000002 on Python 3.11."""
        self.assertEqual(combat_math.expected_damage("1d6", 0, repetitions=3), 10.5)

    def test_a_tie_at_the_third_decimal_is_the_float_nearest_it(self):
        """At P(hit) 0.400 a hit of 1d6 less no stops is worth 4.1125
        exactly, of 1d6+1 5.1125 and of 1d6-1 3.1125. Each is the one float
        nearest that, and prints the one figure, whatever the interpreter:
        the recorded battles had 4.112 beside 5.113 and 3.113."""
        for expression, exact, printed in (
            ("1d6", Fraction(41125, 10000), 4.112),
            ("1d6+1", Fraction(51125, 10000), 5.112),
            ("1d6-1", Fraction(31125, 10000), 3.112),
        ):
            with self.subTest(dice=expression):
                hit = combat_math.expected_landed_damage(expression, 0, 0.4)
                self.assertEqual(hit, float(exact))
                self.assertEqual(policy.round_score(hit), printed)

    def test_a_chance_that_is_no_count_of_faces_is_refused(self):
        """It was snapped to the nearest fraction with a denominator of 20
        or less, so 0.123 was worked as one face in eight and said nothing.
        A value under one face, or over all twenty, is refused too."""
        for hit_chance in (0.123, 0.4 + 1e-6, 0.0, 0.049, 1.05, -0.1):
            with self.subTest(hit_chance=hit_chance):
                with self.assertRaisesRegex(ValueError, repr(hit_chance)):
                    combat_math.expected_landed_damage("1d6", 0, hit_chance)
        attacker, defender = make_combatant(1), make_combatant(2)
        with self.assertRaisesRegex(ValueError, "0.123"):
            combat_math.expected_attack_damage(attacker, defender, 0.123)

    def test_every_count_of_faces_is_accepted(self):
        for faces in range(1, combat.DIE_FACES + 1):
            with self.subTest(faces=faces):
                self.assertGreater(
                    combat_math.expected_landed_damage(
                        "1d6", 0, faces / combat.DIE_FACES
                    ),
                    0.0,
                )

    def test_the_chance_is_read_as_faces_of_the_d20(self):
        """Eight faces in twenty, however the float for it was reached."""
        eight_faces = 8 / combat.DIE_FACES
        self.assertNotEqual(0.7 - 0.3, eight_faces)
        self.assertEqual(
            combat_math.expected_landed_damage("1d6", 0, 0.7 - 0.3),
            combat_math.expected_landed_damage("1d6", 0, eight_faces),
        )


class SpellStateHelpersTest(TestCase):
    def test_bonuses_sum_across_active_spells(self):
        defender = make_combatant(1, active_spells=["shield", "blur"])
        self.assertEqual(combat_math.spell_tn_bonus(defender), 1)
        self.assertEqual(combat_math.spell_attacker_penalty(defender), 2)


class StateImportSmokeTest(TestCase):
    def test_battle_state_is_importable_from_combat_math_module(self):
        # Guards the module wiring the engine relies on.
        self.assertIsInstance(BattleState(), BattleState)


class HexSpanTextTest(TestCase):
    """A span of hexes takes the article its spoken number does
    (tarmar-engine #51)."""

    def test_the_article_follows_the_spoken_number(self):
        cases = {
            1: "a 1-hex",
            2: "a 2-hex",
            7: "a 7-hex",
            8: "an 8-hex",
            9: "a 9-hex",
            11: "an 11-hex",
            12: "a 12-hex",
            18: "an 18-hex",
            80: "an 80-hex",
            88: "an 88-hex",
            100: "a 100-hex",
            180: "a 180-hex",
            800: "an 800-hex",
            11000: "an 11000-hex",
            18000: "an 18000-hex",
            21000: "a 21000-hex",
        }
        for count, text in cases.items():
            with self.subTest(count=count):
                self.assertEqual(combat_math.hex_span_text(count), text)


class WithArticleTest(TestCase):
    """#59: the word form of the article, by the word's first letter."""

    def test_an_before_a_vowel_and_a_before_any_other_letter(self):
        cases = {
            "axe": "an axe",
            "Elven bow": "an Elven bow",
            "elf": "an elf",
            "orc": "an orc",
            "Inspired cast": "an Inspired cast",
            "Unruly surge": "an Unruly surge",
            "Longbow": "a Longbow",
            "halfling": "a halfling",
            "Lucky cast": "a Lucky cast",
            "Backlash": "a Backlash",
        }
        for word, text in cases.items():
            with self.subTest(word=word):
                self.assertEqual(combat_math.with_article(word), text)

    def test_an_empty_word_has_no_article(self):
        with self.assertRaises(ValueError):
            combat_math.with_article("")


class ListedTextTests(TestCase):
    def test_names_are_joined_as_a_sentence_lists_them(self):
        for names, text in (
            ([], ""),
            (["Ada"], "Ada"),
            (["Ada", "Bram"], "Ada and Bram"),
            (["Ada", "Bram", "Cy"], "Ada, Bram and Cy"),
            (["Ada", "Bram", "Cy", "Dot"], "Ada, Bram, Cy and Dot"),
        ):
            with self.subTest(names=names):
                self.assertEqual(combat_math.listed_text(iter(names)), text)
