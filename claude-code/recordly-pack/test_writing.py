import unittest
from unittest.mock import patch
import recordly as r


class Writing(unittest.TestCase):
    def setUp(self):
        self.v = dict(number=1, hook="YOUR LAPTOP CAN PLAY DRUMS WITH YOU",
                      beats=[dict(say=s) for s in ("Play a riff and your laptop adds drums.",
                            "It listens as you play.", "The drum part follows your rhythm.",
                            "It works offline on Apple silicon. Which song would you try first?")])

    def test_concrete(self):
        self.assertEqual([], r.script_issues(self.v))
        self.assertEqual([], r.opening_issues("OPENAI CUTS THE PRICE OF VOICE CALLS"))
        self.assertEqual([], r.opening_issues("YOU CAN RUN THIS MODEL OFFLINE"))
        self.assertEqual([], r.opening_issues("REGULATORS LAUNCH AN INVESTIGATION INTO BILLING"))

    def test_announcement(self):
        for line in ["Google just released its new model.", "Meet a new assistant.",
                     "Steelman Labs came out of stealth with a tiny model.",
                     "Have you ever wondered how music works?"]:
            self.assertTrue(r.opening_issues(self.v["hook"], line))
        self.assertTrue(r.opening_issues("INTRODUCING A NEW AI MODEL"))
        self.assertTrue(r.opening_issues(self.v["hook"],self.v["hook"].lower()+"."))

    def test_resolution(self):
        for line in ["Would you use this?", "It works offline. What do you think?", ""]:
            self.v["beats"][-1]["say"]=line
            self.assertTrue(r.script_issues(self.v))

    def test_protect_submission(self):
        self.v["beats"][0]["say"]="Meet the new model."
        with patch.object(r,"load",return_value={"videos":[self.v]}),patch.object(r,"call") as call:
            for args in [["check","file"],["scripts","id","file"]]:
                with self.assertRaisesRegex(SystemExit,"Beat 1"):
                    r.main(args)
            call.assert_not_called()


class Channels(unittest.TestCase):
    def test_runner_arguments_carry_the_channel(self):
        import recordly
        self.assertEqual(recordly.request_args({"channel": "vc", "funding": 6, "exits": 3, "growth": 7, "playbooks": 5, "focus": "fintech"}),
                         'channel=vc funding=6 exits=3 growth=7 playbooks=5 focus="fintech"')
        self.assertEqual(recordly.request_args({"top": 5, "hacks": 7, "repos": 7, "models": 0, "workstation": 5, "funding": 6}),
                         "top=5 hacks=7 repos=7 models=0 workstation=5")
