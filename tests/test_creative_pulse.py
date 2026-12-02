#!/usr/bin/env python3
"""creative_pulse.py tests: header dates, the 90-day rule, plan bounds and the private log. Temp home only."""
import contextlib
import datetime
import importlib.util
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402

ENV = ModuleEnv.temp_home()
ENV.install(globals())
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("creative_pulse", ROOT / "scripts" / "creative_pulse.py")
CP = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CP)


class PulseTests(unittest.TestCase):
    def setUp(self):
        CP.pulse_log().unlink(missing_ok=True)

    def test_header_dates(self):
        self.assertEqual(CP.header_date(CP.LIBRARY), datetime.date(2026, 11, 27))
        self.assertEqual(CP.header_date(CP.STUDY), datetime.date(2026, 12, 1))
        self.assertIsNone(CP.header_date(ROOT / "no-such-file.md"))

    def test_due_rule(self):
        d = datetime.date(2026, 12, 1)
        self.assertFalse(CP.status(d + datetime.timedelta(days=90))["due"])
        self.assertTrue(CP.status(d + datetime.timedelta(days=91))["due"])
        self.assertIn("no schedule is set", CP.format_status(CP.status(d)))

    def test_log_resets_the_clock_and_is_private(self):
        self.assertIsNone(CP.log_date())
        path = CP.log("checked two references")
        self.assertTrue(str(path).startswith(ENV["FILM_EDITOR_HOME"]))
        self.assertEqual(CP.log_date(), datetime.date.today())
        later = datetime.date.today() + datetime.timedelta(days=60)
        self.assertFalse(CP.status(later)["due"])

    def test_plan_is_bounded(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(CP.main(["plan"]), 0)
            self.assertEqual(CP.main(["log", "--note", "x"]), 0)
        text = out.getvalue()
        for needle in ("2 existing", "at most 3", "at most 2", "[obs]", "[meas]", "[inf]", "cartography"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
