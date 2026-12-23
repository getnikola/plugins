import unittest

from v8.plandalf.plandalf import render, settings


class Tests(unittest.TestCase):
    def test_inputs(self):
        for host in [
            "a..plandalf.dev",
            "x.plandalf.dev:80",
            "plandalf.dev",
            "evil.org",
            "a-.plandalf.dev",
        ]:
            with self.assertRaises(ValueError):
                settings({"PLANDALF_HOST": host})
        for args in [
            [],
            ["../a"],
            ["https://x/"],
            ["a", "timer=<x>"],
            ["a", "mode=no"],
            ["a", "frame=bar"],
        ]:
            with self.assertRaises(ValueError):
                render(["plandalf-buy", *args], "live")

    def test_escape(self):
        result = render(
            [
                "plandalf-buy",
                "https://example.org/o/course/?x=2",
                'css=a" onclick="x',
                "label=<script>",
                "timer=spring",
            ],
            "test",
        )
        for expected in [
            "&lt;script&gt;",
            'present="course"',
            'mode="test"',
            'apply-promo="spring"',
            "&quot;",
        ]:
            self.assertIn(expected, result)
        self.assertNotIn('onclick="', result)
        self.assertIn("mount=", render(["plandalf-checkout", "a"], "live"))
        self.assertIn("promo=", render(["plandalf-timer", "a"], "live"))


if __name__ == "__main__":
    unittest.main()
