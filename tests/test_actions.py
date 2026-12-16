"""The action-options catalog: letters, IMPLEMENTED, and legal_actions()."""

from unittest import TestCase

from tarmar_engine import actions


class ImplementedLettersTest(TestCase):
    def test_grapple_letters_are_implemented_and_documented(self):
        self.assertLessEqual({"o", "t", "v"}, actions.IMPLEMENTED)
        self.assertLessEqual(actions.IMPLEMENTED, set(actions.ALL_OPTIONS))

    def test_draw_dagger_is_implemented(self):
        # Was test_draw_dagger_remains_unimplemented, which pinned the gap
        # tarmar-studio #822 reports ("no DRAW DAGGER option either"): u now
        # readies a dagger in hand-to-hand, with e/m/q beside it (#780), and
        # never for a held figure (tarmar-engine #102).
        self.assertIn("u", actions.IMPLEMENTED)


class GrappleActionDictsTest(TestCase):
    def test_grappled_actions_reuse_the_real_letters_where_the_page_says_to(self):
        self.assertEqual(actions.GRAPPLED_ACTIONS["v"], "STRUGGLE FREE")
        self.assertEqual(actions.GRAPPLED_ACTIONS["t"], "STRIKE BACK")
        self.assertIn("hold_still", actions.GRAPPLED_ACTIONS)

    def test_a_held_figure_readies_no_weapon(self):
        # hand-to-hand-and-grappling.md: a held figure cannot "ready a new
        # weapon"; beyond the three, only a cast (tarmar-engine #102).
        self.assertEqual(actions.GRAPPLED_EXTRA_ACTIONS, {"r": "CAST SPELL"})

    def test_grappler_actions_have_no_lettered_equivalent(self):
        self.assertEqual(
            set(actions.GRAPPLER_ACTIONS), {"maintain", "squeeze", "release"}
        )
        # None of these tokens collide with a real action-options.md letter.
        self.assertFalse(set(actions.GRAPPLER_ACTIONS) & set(actions.ALL_OPTIONS))


class LegalActionsGrappleTest(TestCase):
    def test_can_grapple_appends_o_last(self):
        letters = actions.legal_actions(
            engaged=True,
            prone=False,
            has_missile=False,
            has_spells=False,
            has_melee_target=True,
            can_grapple=True,
        )
        self.assertEqual(letters, ["j", "k", "n", "o"])

    def test_can_grapple_false_omits_o(self):
        letters = actions.legal_actions(
            engaged=True,
            prone=False,
            has_missile=False,
            has_spells=False,
            has_melee_target=True,
        )
        self.assertNotIn("o", letters)

    def test_o_never_offered_while_disengaged(self):
        letters = actions.legal_actions(
            engaged=False,
            prone=False,
            has_missile=False,
            has_spells=False,
            has_melee_target=True,
            can_grapple=True,
        )
        self.assertNotIn("o", letters)


class ChargeIntoHandToHandMenuTest(TestCase):
    """tarmar-engine #116: row b's CHARGE ATTACK ending in an HTH strike is
    its own key, "CHARGE ATTACK (HTH)", shown under b."""

    DISENGAGED = {
        "engaged": False,
        "prone": False,
        "has_missile": False,
        "has_spells": False,
        "has_melee_target": True,
    }

    def test_named_and_keyed_as_a_variant_of_b(self):
        self.assertEqual(actions.CHARGE_HTH_OPTION, "charge_hth")
        self.assertEqual(
            actions.MOVE_VARIANTS[actions.CHARGE_HTH_OPTION], "CHARGE ATTACK (HTH)"
        )
        self.assertNotIn(actions.CHARGE_HTH_OPTION, actions.ALL_OPTIONS)
        self.assertEqual(
            actions.option_name(actions.yield_key(actions.CHARGE_HTH_OPTION)),
            "CHARGE ATTACK (HTH) (YIELD: MOVE IN FINAL MOVEMENT)",
        )

    def test_appended_after_every_historic_key_and_yielded_last(self):
        letters = actions.legal_actions(
            **self.DISENGAGED,
            can_pick_up=True,
            can_charge_hth=True,
            with_yields=True,
        )
        self.assertEqual(
            letters,
            [
                "a",
                "b",
                "c",
                "q",
                "charge_hth",
                "a_yield",
                "b_yield",
                "c_yield",
                "charge_hth_yield",
            ],
        )
        self.assertEqual(actions.YIELDABLE[-1], actions.CHARGE_HTH_OPTION)

    def test_offered_only_when_asked_and_only_disengaged(self):
        self.assertNotIn(
            actions.CHARGE_HTH_OPTION, actions.legal_actions(**self.DISENGAGED)
        )
        for situation in (
            {"engaged": True},
            {"prone": True},
            {"in_hth": True},
        ):
            with self.subTest(situation=situation):
                self.assertNotIn(
                    actions.CHARGE_HTH_OPTION,
                    actions.legal_actions(
                        **{**self.DISENGAGED, **situation}, can_charge_hth=True
                    ),
                )

    def test_it_closes_into_hand_to_hand(self):
        self.assertIn(actions.CHARGE_HTH_OPTION, actions.CLOSING_INTO_HTH_OPTIONS)
        self.assertEqual(
            actions.CLOSING_INTO_HTH_OPTIONS,
            frozenset(
                {"o", "t", actions.CHARGE_HTH_OPTION, actions.STEP_INSIDE_OPTION}
            ),
        )
