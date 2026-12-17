"""Regression guard: recorded battles must log what they logged.

The True Magic work (tarmar-engine #77) rebuilds a cast out of pieces a
working shares. ``tests/event_stream_scenarios.py`` holds the battles and
says how the fixture was recorded (on v0.9.21, and again for #79's
narrower counter menu, #92's compass points, #90's DEFEND and DODGE
threats, tarmar-rules#4's STR damage bonus, twice for #88's MOVE and
DISENGAGE scores, #115's MOVE for a figure with no weapon in hand,
#116's CHARGE ATTACK into hand-to-hand, #97's moves ending at a bearing,
tarmar-studio #248's survival-save payloads, #368's bursting Ball
and its price, #372's Heal and Shield on a friend, #140's charge at a
figure about to step back, and tarmar-studio #385's push that ends
hand-to-hand);
each is run here on the current engine and compared event for event, a
decision's whole menu included, and by the state it ends in.
"""

import hashlib
import json
from unittest import TestCase

from .event_stream_scenarios import BATTLES, FIXTURE, digest, recording, run
from .replay_scenarios import without_strength_damage

RECORDED: dict[str, dict] = json.loads(FIXTURE.read_text())

#: SHA-256 of the recording without tarmar-rules#4's STR damage bonus, every
#: battle's recording keyed by battle and serialized as
#: :func:`recordings_hash` does. It is the #90 recording as the changes below
#: left it, each in what ``event_stream_scenarios`` names and nowhere else:
#: MOVE and DISENGAGE scored by what they buy, which tarmar-engine #88
#: recorded on the engine before the bonus
#: (b98aaf61308d00440018e13428284331372741bc3091945390a4185b3dd2f070); then
#: #88's MOVE for a figure with a missile weapon in hand
#: (41669fd3938c68dc9818e245bc5186dade9e28a61473bbeb4ddf56ddd475a1c7); then
#: tarmar-engine #115's MOVE for a figure with no weapon in hand
#: (f62d06729669133862cf31e38ee86306a47677c74ed896c8c50eb1482181bcf6); then
#: #115's MOVE that scores nothing coming after its equals, and its MOVE on
#: a figure's last Fatigue
#: (cbf50c6113a862d4584c1283e8db0965f317c395209f7fe7bf09809973189019); then
#: tarmar-engine #65's expected damage of a hit, the natural 20 counted for
#: its whole share of the hits
#: (b6d7ea38e24cb2c46e83250a9302a723faa74480ce8c8d29022c5392b691b518); then
#: tarmar-engine #89's DODGE, priced by the shots it guards against
#: (806c4330f3f791524080569e74410d91b077e916202c6e3ac2b5c5032e681f71); then
#: the expected damage of a hit worked exactly, which moved the one figure
#: that is a tie at the third decimal
#: (15ba52a67e9c7b1758351681e46162f62933d7dda9d275f79c9ca5391a1ee3d7); then
#: tarmar-engine #116's free hands, the strike and the charge into close
#: offered to a figure holding a weapon that is no dagger, and the battle
#: added for its anchor roll
#: (15152a70d87afdee29a028857b5a39fb8d299f271f23978f63de6d25540a94fa); then
#: #116's SHEATHE WEAPON, w and x on the menus
#: (7ece598e19a9307f8619a8b04f676d2d5ad1c321100f0c73ec1292208e03ebca); then
#: tarmar-engine #97's moves ending at a bearing and tarmar-studio #248's
#: survival-save payloads, merged onto #116 for v0.9.31 and recorded
#: together once. (Each alone, on the engine before #116, had hashed to
#: dfccd8a303f2e48583682619dd2d3b5177af8a30785eacacbaf5af583bf10b43 and
#: d5d2b49cb0d913498ec11303e3a6cfb29e3402e024f46d49d8c2a6dc0ef2cd35.)
#: (01bed94ad831a3cec600b20d317516f1247b6f43436fbfbf89edd9a33f174f12); then
#: tarmar-studio #368's Ball, which bursts and scatters, and the battle added
#: for its anchor roll
#: (405f3cfe22209c34b9848f14048453f8a264009d7bc14172e0060338ba7c5067); then
#: #368's price for a Ball
#: (f97bc31dc1c4e466ba986b7dff427ae9260645065a598bf75b7aaf9bbc26ebd7); then
#: tarmar-studio #372's Heal on a friend, and the battle added for its anchor
#: roll (5e89a414d292c1753741507ea18cd779c9581094e327a5e3649f310dcda95e55);
#: then #372's Shield, and the battle added for it
#: (0dbc54f5c93c8405992ebeeb65fb46a545cc1afaa228731ffc2beda5deb8cebe); then
#: tarmar-studio #363's payloads that tell how a roll came out
#: (21820d29e60e5a06c1d8dfeb66379a6b4addec268e7cf8046c74910360618484); then
#: v0.9.33's fuller words for a DODGE
#: (b0893b7133cc791e93af82f36972d69c79e8a3a42012be66004b97280d4cd04f); then
#: #372's Heal that wakes a friend, and the two battles added for it
#: (f3832933e8e0abda3400804767ef14594323b09b535a052a80aa678df5f5e4e6); then
#: tarmar-studio #369's STEP INSIDE, on one menu of teams-mages-lifted on seed
#: 2, whose draw then lands elsewhere
#: (b25d9a9311c61d983f61c516b1c9bf5aa6ddfb801f678a04138d19b706e55a91); then the
#: two battles added for it
#: (feb084380c1be0c1d94c386df2f19ef38f3590b6fcd13feeafb82f5819daebc4); then the
#: words for where a Ball bursts
#: (413a687861a1a8520cb0cb133aae0f7f6428c3fa2e4860659960ac8a278c9001); then
#: v0.9.34's "they" for a figure
#: (ebd4c1cf4a4ac0e9d0efcfbbdf321f20b78c22a3f00d99ef2f2e320a81ec805c); then
#: v0.9.35's "and" between names
#: (bae82fa8272c78abec08e6e307bccc9a83f168a67a1b158a3a615447ddc9bf54); then
#: tarmar-studio #403's Ball that no armour stops, with the words for that, and
#: the two battles added for the friend a Heal wakes
#: (9526cab90d551d717b1538f28e62ea39de80e47e93a863615850c3c6717e2055); then
#: tarmar-engine #140's charge at a figure about to step back
#: (443c2516f21866db005d36e68a1b43fe1a1f10c62bd494269f75355227897d87); then
#: tarmar-studio #385's push that ends hand-to-hand. The last
#: twenty-four were measured against the recording before them with the term
#: held at 0. (The #90 recording itself hashed to
#: abd1f844dd2fff591e02dbf11b1331689c109d85eba2ff4e9c580aa0d012a7c5.)
RECORDING_BEFORE_STRENGTH_DAMAGE_SHA256 = (
    "ed3d9e1d9dc290f41f9cc20ac28e4078127ec76630f2e1515f045f4e4ccf4658"
)


def recordings_hash(recordings: dict[str, dict]) -> str:
    """SHA-256 of recordings keyed by battle, keys sorted, as JSON."""
    serialized = json.dumps(recordings, sort_keys=True)
    return hashlib.sha256(serialized.encode()).hexdigest()


def first_divergence(recorded: dict, replayed: dict) -> str | None:
    """``None`` when a battle logs what it logged when recorded, else the first
    event that differs, or the difference in what it ended as."""
    before_events = recorded["events"]
    after_events = replayed["events"]
    for index, (before, after) in enumerate(
        zip(before_events, after_events, strict=False)
    ):
        if before != after:
            return f"event {index}: {before[:2]} became {after[:2]}"
    if len(before_events) != len(after_events):
        return f"{len(before_events)} events recorded, {len(after_events)} replayed"
    if recorded["final_state"] != replayed["final_state"]:
        return "every event matches, and the battle ends in a different state"
    return None


class EventStreamRegressionTest(TestCase):
    def test_every_recorded_battle_logs_what_it_did_when_recorded(self):
        self.assertEqual(set(RECORDED), {battle.key for battle in BATTLES})
        for battle in BATTLES:
            with self.subTest(battle=battle.key):
                self.assertIsNone(
                    first_divergence(RECORDED[battle.key], recording(battle))
                )

    def test_with_the_strength_term_at_zero_the_battles_log_the_recording_before_it(
        self,
    ):
        # The re-record for tarmar-rules#4 changed the STR damage term and
        # nothing else: held at 0, every battle logs what the recording
        # before the bonus holds once #88's, #115's, #65's, #89's and #116's
        # changes, #97's movement lines, tarmar-studio #248's survival-save
        # payloads, #368's Ball, #372's Heal and Shield, #363's outcomes and
        # the words for a DODGE, the Heal that wakes a friend, and #369's STEP
        # INSIDE, are in it
        # (the constant says how that is known), event for event, and ends
        # as it did.
        with without_strength_damage():
            recordings = {battle.key: recording(battle) for battle in BATTLES}
        self.assertEqual(
            recordings_hash(json.loads(json.dumps(recordings))),
            RECORDING_BEFORE_STRENGTH_DAMAGE_SHA256,
        )

    def test_a_changed_event_is_caught(self):
        # The comparison is by digest of the whole event: one payload value
        # changed, with the message as it was, is a divergence.
        battle = BATTLES[0]
        events, _final_state = run(battle)
        changed = json.loads(json.dumps(events[5]))
        changed["payload"] = {**changed.get("payload", {}), "changed": True}
        replayed = recording(battle)
        self.assertEqual(replayed["events"][5][2], digest(events[5]))
        replayed["events"][5][2] = digest(changed)
        self.assertEqual(
            first_divergence(RECORDED[battle.key], replayed),
            f"event 5: {replayed['events'][5][:2]} became {replayed['events'][5][:2]}",
        )

    def test_the_battles_make_every_kind_of_cast(self):
        """What the guard covers: the armed battles between them push,
        borrow, counter, press again, lose control and anchor."""
        payloads = [
            event.get("payload") or {} for battle in BATTLES for event in run(battle)[0]
        ]
        casts = [payload for payload in payloads if "casting_roll" in payload]

        def events_with(key: str) -> int:
            return sum(1 for payload in payloads if payload.get(key))

        self.assertGreater(len(casts), 200)
        for outcome in (True, False):
            self.assertTrue(any(cast["success"] is outcome for cast in casts))
        for key in ("push_mana", "borrowed", "lifted_bounds"):
            with self.subTest(cast_with=key):
                self.assertTrue(any(cast.get(key) for cast in casts))
        for key in (
            "spell_countered",
            "counter_result",
            "counter_taken_at_cast",
            "contest_ended",
            "debt_roll",
            "debt_failure",
            "control_band",
            "runaway_begins",
            "effect_bonus",
            "healed",
            "active",
        ):
            with self.subTest(event_with=key):
                self.assertGreater(events_with(key), 0)
        self.assertTrue(
            any("healed" in payload and "target" in payload for payload in payloads),
            "no Heal on a friend",
        )
        for mark in ("active", "ended"):
            self.assertTrue(
                any(mark in payload and "target" in payload for payload in payloads),
                f"no friend's Shield {mark}",
            )
        for got_in in (True, False):
            self.assertTrue(
                any(payload.get("stepped_inside") is got_in for payload in payloads),
                f"no STEP INSIDE with stepped_inside {got_in}",
            )
        purposes = {payload.get("purpose") for payload in payloads}
        self.assertLessEqual(
            {"casting", "control", "counter", "debt", "spell aim", "anchor"}, purposes
        )
