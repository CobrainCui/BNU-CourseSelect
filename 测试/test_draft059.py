import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bnu-courses" / "scripts"))

import pipeline  # noqa: E402
import start  # noqa: E402


def sample_plan():
    return dict(
        total=20,
        issues=[],
        clause_pages={"1": "mock"},
        records=[
            dict(
                code="REQ1",
                name="早期必修",
                credit=2.0,
                category="专业必修课",
                module="专业基础",
                windows={"2": {"type": "定向数字", "value": "2"}},
                page=1,
                row=1,
            ),
            dict(
                code="OPT1",
                name="早期选修",
                credit=2.0,
                category="专业选修课",
                module="专业选修",
                windows={"2": {"type": "定向数字", "value": "2"}},
                page=1,
                row=2,
            ),
            dict(
                code="FLEX1",
                name="弹性必修",
                credit=2.0,
                category="专业必修课",
                module="专业基础",
                windows={"2": {"type": "弹性打勾", "value": "√"}, "6": {"type": "弹性打勾", "value": "√"}},
                page=1,
                row=3,
            ),
            dict(
                code="CUR6",
                name="本期定向必修",
                credit=3.0,
                category="专业必修课",
                module="专业核心",
                windows={"6": {"type": "定向数字", "value": "3"}},
                page=1,
                row=4,
            ),
            dict(
                code="SPAN56",
                name="跨学期必修",
                credit=2.0,
                category="专业必修课",
                module="专业基础",
                windows={"5": {"type": "定向数字", "value": "2"}, "6": {"type": "定向数字", "value": "2"}},
                page=1,
                row=5,
            ),
            dict(
                code="ELE6",
                name="本期可选课",
                credit=2.0,
                category="专业选修课",
                module="专业选修",
                windows={"6": {"type": "定向数字", "value": "2"}},
                page=1,
                row=6,
            ),
        ],
    )


def sample_raw():
    return dict(
        source="workbook",
        term="mock",
        counts=dict(courses=5, classes=6, meetings=6, multiple=0, unscheduled=0, missing=0),
        missing=[],
        issues=[],
        sheets={"课程": 6},
        courses=[
            dict(
                code="REQ1",
                name="早期必修",
                credit=2.0,
                classes={"REQ1-01": dict(code="REQ1-01", limit="30", label="", meetings=[dict(time="1-16周 二[3-4节]", teacher="甲")])},
            ),
            dict(
                code="FLEX1",
                name="弹性必修",
                credit=2.0,
                classes={"FLEX1-01": dict(code="FLEX1-01", limit="30", label="", meetings=[dict(time="1-16周 四[3-4节]", teacher="乙")])},
            ),
            dict(
                code="CUR6",
                name="本期定向必修",
                credit=3.0,
                classes={
                    "CUR6-01": dict(code="CUR6-01", limit="30", label="", meetings=[dict(time="1-16周 一[1-2节]", teacher="丙")]),
                    "CUR6-02": dict(code="CUR6-02", limit="30", label="", meetings=[dict(time="1-16周 二[5-6节]", teacher="丁")]),
                },
            ),
            dict(
                code="SPAN56",
                name="跨学期必修",
                credit=2.0,
                classes={"SPAN56-01": dict(code="SPAN56-01", limit="30", label="", meetings=[dict(time="1-16周 五[3-4节]", teacher="戊")])},
            ),
            dict(
                code="ELE6",
                name="本期可选课",
                credit=2.0,
                classes={"ELE6-01": dict(code="ELE6-01", limit="30", label="", meetings=[dict(time="1-16周 三[5-6节]", teacher="己")])},
            ),
        ],
    )


class DraftTests(unittest.TestCase):
    def test_assume_through_strict_isolation_and_prefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "plan.pdf"
            xlsx = root / "courses.xlsx"
            pdf.write_bytes(b"%PDF")
            xlsx.write_bytes(b"PK")
            out = root / "out1"

            def fake_cached(p, c, old, out_dir, prepare):
                pipeline.new_dir(out_dir)
                return sample_plan(), sample_raw(), None, bool(old)

            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                rc = start.main([
                    "draft", str(pdf), str(xlsx), str(out),
                    "--assume-through", "5",
                    "--blocked", "1-18周 三[5-8节]",
                    "--dislike", "早八",
                ])
            self.assertEqual(rc, 0)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertTrue(res["draft"])
            self.assertEqual(res["semester"], "6")
            # Only REQ1 is strictly <= 5 fixed compulsory; OPT1 (elective), FLEX1 (√), SPAN56 (<=6) must NOT be assumed.
            self.assertEqual(res["assumed"], ["REQ1"])
            # Real done/taking credits must remain 0.
            for b in res["ledger"].values():
                self.assertEqual(b["done"], 0)
                self.assertEqual(b["taking"], 0)
                self.assertIsNone(b["target"])
                self.assertIsNone(b["future_gap"])
            selected_groups = {x["group"] for x in res["selected"]}
            # Blocked Wed afternoon excludes ELE6-01; dislike 早八 picks CUR6-02 over CUR6-01; REQ1 skipped; SPAN56 still included.
            self.assertIn("CUR6-02", selected_groups)
            self.assertNotIn("CUR6-01", selected_groups)
            self.assertNotIn("ELE6-01", selected_groups)
            self.assertNotIn("REQ1-01", selected_groups)
            self.assertIn("SPAN56-01", selected_groups)
            sched = (out / "schedule.md").read_text(encoding="utf-8")
            reply = (out / "reply.md").read_text(encoding="utf-8")
            self.assertIn("草案·待核实", sched)
            self.assertIn("待核实", sched)
            self.assertIn("假设已修", sched)
            self.assertIn("【草案·待核实】", reply)
            self.assertIn("前5学期", reply)

    def test_history_inference_and_zero_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "plan.pdf"
            xlsx = root / "courses.xlsx"
            csv_path = root / "done.csv"
            pdf.write_bytes(b"%PDF")
            xlsx.write_bytes(b"PK")
            csv_path.write_text("课程代码,课程名称,学分,学期,状态\nREQ1,早期必修,2,2,已修\nOPT1,早期选修,2,2,已修\n", encoding="utf-8")

            def fake_cached(p, c, old, out_dir, prepare):
                pipeline.new_dir(out_dir)
                return sample_plan(), sample_raw(), None, bool(old)

            out = root / "out_hist"
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                rc = start.main(["draft", str(pdf), str(xlsx), str(out), "--history", str(csv_path)])
            self.assertEqual(rc, 0)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["semester"], "3")
            self.assertEqual(res["ledger"]["专业基础"]["done"], 2.0)

            out_sem6 = root / "out_hist6"
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                rc = start.main(["draft", str(pdf), str(xlsx), str(out_sem6), "--history", str(csv_path), "--semester", "6"])
            self.assertEqual(rc, 0)
            res6 = json.loads((out_sem6 / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res6["semester"], "6")
            self.assertEqual(res6["ledger"]["专业基础"]["done"], 2.0)

            # Ambiguous taking rows without --semester must fail explicitly
            csv_ambig = root / "ambig.csv"
            csv_ambig.write_text("课程代码,课程名称,学分,学期,状态\nREQ1,早期必修,2,5,在修\n", encoding="utf-8")
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                with self.assertRaises(ValueError):
                    start.main(["draft", str(pdf), str(xlsx), str(root / "out_ambig"), "--history", str(csv_ambig)])

            # Missing semester on a done row without --semester must fail explicitly
            csv_missing = root / "missing_sem.csv"
            csv_missing.write_text("课程代码,课程名称,学分,学期,状态\nREQ1,早期必修,2,2,已修\nOPT1,早期选修,2,,已修\n", encoding="utf-8")
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                with self.assertRaises(ValueError):
                    start.main(["draft", str(pdf), str(xlsx), str(root / "out_miss"), "--history", str(csv_missing)])

            # NaN max-credits must fail explicitly
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                with self.assertRaises(ValueError):
                    start.main(["draft", str(pdf), str(xlsx), str(root / "out_nan"), "--assume-through", "5", "--max-credits", "nan"])

            # --old preserves previous lock when adding a new --lock
            out_prev = root / "out_prev"
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                start.main(["draft", str(pdf), str(xlsx), str(out_prev), "--assume-through", "5", "--lock", "CUR6-02"])
            out_next = root / "out_next"
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                start.main(["draft", str(pdf), str(xlsx), str(out_next), "--assume-through", "5", "--old", str(out_prev / "result.json"), "--lock", "SPAN56-01"])
            res_next = json.loads((out_next / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res_next["locked"], ["CUR6-02", "SPAN56-01"])

            # Zero-selected case when semester 8 has no courses
            out_zero = root / "out_zero"
            with patch.object(pipeline, "cached_sources", side_effect=fake_cached), patch.object(start, "load_deps"):
                start.main([
                    "draft", str(pdf), str(xlsx), str(out_zero),
                    "--assume-through", "7", "--semester", "8",
                ])
            res_zero = json.loads((out_zero / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(len(res_zero["selected"]), 0)
            reply_zero = (out_zero / "reply.md").read_text(encoding="utf-8")
            self.assertIn("暂未排出课表", reply_zero)
            self.assertIn("【草案·待核实】", reply_zero)


if __name__ == "__main__":
    unittest.main()
