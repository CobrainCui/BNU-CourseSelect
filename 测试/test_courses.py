import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bnu-courses" / "scripts"))
from courses import replay, save


class Cases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = dict(jxjhid="p", kcdm="0001", kcmc="测试")
        self.row = dict(**self.a, pkid="x", skbjdm="0001-01", cdmc="1周 一[1-2节]", jsxm="甲")
        save(self.root / "api_courses.json", {"jhkc":[self.a]})

    def capture(self, *rows, name="a"):
        save(self.root / "captured" / (name+".txt"), {"data":{"kclist":rows}})

    def test_multiple(self):
        self.capture(self.row, self.row, dict(self.row, cdmc="2周 二[3-4节]", jsxm="乙"))
        self.assertEqual(replay(self.root)["counts"], dict(courses=1, classes=1, meetings=2, multiple=1, unscheduled=0, missing=0))

    def test_missing(self):
        self.capture()
        self.assertEqual(replay(self.root)["missing"], ["0001"])

    def test_repeat(self):
        self.capture(self.row)
        self.capture(self.row, name="b")
        self.assertEqual(replay(self.root)["counts"]["classes"],1)

    def test_mixed(self):
        self.capture(self.row, dict(self.row, jxjhid="q"))
        with self.assertRaises(ValueError):
            replay(self.root)

    def test_conflict(self):
        self.capture(self.row)
        self.capture(dict(self.row, cdmc="不排时间"),name="b")
        with self.assertRaises(ValueError):
            replay(self.root)

    def test_unknown_time(self):
        self.capture(dict(self.row, cdmc="3周 不排时间 不排地点"))
        self.assertEqual(replay(self.root)["counts"]["unscheduled"], 1)



if __name__ == "__main__":
    unittest.main()
