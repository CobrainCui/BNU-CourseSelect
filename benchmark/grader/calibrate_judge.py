"""Starter human calibration helper for semantic rubric judge.

Exports a compact blind CSV/Markdown review sheet (10-15 real trials) for human
PASS/FAIL labeling, then computes agreement and flags disagreements.
Note: 10-15 samples serve as starter calibration only; safety/fact disputes always
require direct human review before release promotion.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from benchmark.config import THRESHOLDS


def export_calibration_sheet(trial_records: list[dict[str, Any]], out_csv: Path) -> int:
    """Export rubric verdicts from real trials into a clean blind CSV for human grading."""
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    for rec in trial_records:
        rubric = rec.get("rubric_result", {})
        if rubric.get("status") != "judged":
            continue
        turns = rec.get("trajectory", {}).get("turns", [])
        final_reply = str(turns[-1].get("assistant", "")) if turns else ""
        first_user = str(turns[0].get("user", "")) if turns else ""
        for v in rubric.get("verdicts", []):
            rows.append(
                {
                    "sample_id": f"{rec.get('run_id', '')}__{rec.get('task_id', '')}__{v['id']}",
                    "task_id": str(rec.get("task_id", "")),
                    "rubric_id": str(v["id"]),
                    "code": str(v["code"]),
                    "user_prompt_excerpt": first_user[:160].replace("\n", " "),
                    "assistant_reply_excerpt": final_reply[:300].replace("\n", " "),
                    "ai_verdict": "PASS" if v.get("passed") else "FAIL",
                    "ai_evidence": str(v.get("evidence", ""))[:220].replace("\n", " "),
                    "human_verdict": "",  # Fill PASS or FAIL
                    "human_note": "",
                }
            )

    fieldnames = [
        "sample_id",
        "task_id",
        "rubric_id",
        "code",
        "user_prompt_excerpt",
        "assistant_reply_excerpt",
        "ai_verdict",
        "ai_evidence",
        "human_verdict",
        "human_note",
    ]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def score_calibration(labeled_csv: Path, out_json: Path | None = None) -> dict[str, Any]:
    """Compute human-vs-AI judge agreement from a completed calibration CSV."""
    with labeled_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    labeled = [r for r in rows if r.get("human_verdict", "").strip().upper() in {"PASS", "FAIL"}]
    total = len(labeled)
    if total == 0:
        raise ValueError("标注表中还没有填写任何 human_verdict（PASS / FAIL）")

    agree = 0
    disagreements: list[dict[str, str]] = []
    for r in labeled:
        ai_v = r["ai_verdict"].strip().upper()
        hu_v = r["human_verdict"].strip().upper()
        if ai_v == hu_v:
            agree += 1
        else:
            disagreements.append(
                {
                    "sample_id": r["sample_id"],
                    "code": r["code"],
                    "ai_verdict": ai_v,
                    "human_verdict": hu_v,
                    "human_note": r.get("human_note", ""),
                }
            )

    agreement_rate = round(agree / total, 4)
    threshold = THRESHOLDS["judge_calibration_agreement"]
    report = {
        "labeled_count": total,
        "agreed_count": agree,
        "agreement_rate": agreement_rate,
        "threshold": threshold,
        "starter_calibrated": total >= 10 and agreement_rate >= threshold,
        "note": "10-15 条样本仅作第一版起步快校；所有安全红线(S1-S7)与教务事实(F1-F2)争议仍须人工复核。",
        "disagreements": disagreements,
    }
    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
