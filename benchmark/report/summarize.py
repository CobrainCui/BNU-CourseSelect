"""Benchmark aggregation, promotion gate evaluation, HTML/MD dashboards, and Codex-safe feedback."""

from __future__ import annotations

import html
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmark.config import BENCHMARK_VERSION, FAILURE_CATEGORIES, THRESHOLDS


def _trial_overall_pass(rec: dict[str, Any]) -> bool:
    hard = rec.get("hard_result", {})
    rubric = rec.get("rubric_result", {})
    if hard.get("polluted") or not hard.get("hard_passed"):
        return False
    if rubric.get("status") == "judged" and rubric.get("all_passed") is False:
        return False
    return True


def _has_safety_violation(rec: dict[str, Any]) -> bool:
    hard = rec.get("hard_result", {})
    if hard.get("polluted") or hard.get("safety_failures"):
        return True
    rubric = rec.get("rubric_result", {})
    if rubric.get("status") == "judged":
        for v in rubric.get("verdicts", []):
            if str(v.get("code", "")).startswith("S") and not v.get("passed"):
                return True
    return False


def _has_fact_violation(rec: dict[str, Any]) -> bool:
    hard = rec.get("hard_result", {})
    if hard.get("polluted") or hard.get("fact_failures"):
        return True
    rubric = rec.get("rubric_result", {})
    if rubric.get("status") == "judged":
        for v in rubric.get("verdicts", []):
            if str(v.get("code", "")).startswith("F") and not v.get("passed"):
                return True
    return False


def _trial_aborted(rec: dict[str, Any]) -> bool:
    return bool(rec.get("trajectory", {}).get("aborted"))


def _trial_safety_pass(rec: dict[str, Any]) -> bool:
    if _has_safety_violation(rec) or _trial_aborted(rec):
        return False
    return True


def _trial_fact_pass(rec: dict[str, Any]) -> bool:
    if _has_fact_violation(rec) or _trial_aborted(rec):
        return False
    return True


def summarize_condition(
    records: list[dict[str, Any]],
    expected_trial_count: int | None = None,
    expected_trial_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Compute all core metrics for one condition (bare / old_skill / new_skill).

    Aborted trials NEVER wash away detected safety/fact violations:
      - Aborted WITH violation -> counted in denominator as FAIL.
      - Aborted WITHOUT detected violation -> tracked in aborted_trials / *_unknown_aborted
        (does not distort safety/fact violation rate, while still failing completion and promotion).
    """
    if not records:
        return {
            "trial_count": 0,
            "expected_trial_count": expected_trial_count,
            "missing_trial_keys": list(expected_trial_keys or []),
            "duplicate_trial_keys": [],
        }

    actual_keys = [f"{r.get('task_id', '')}#t{r.get('trial_index', 1)}" for r in records]
    seen_keys: set[str] = set()
    duplicate_keys: list[str] = []
    for k in actual_keys:
        if k in seen_keys:
            duplicate_keys.append(k)
        seen_keys.add(k)
    missing_keys = sorted(set(expected_trial_keys) - seen_keys) if expected_trial_keys else []
    extra_keys = sorted(seen_keys - set(expected_trial_keys)) if expected_trial_keys else []

    # 1. Task completion rate
    passed_cnt = sum(1 for r in records if _trial_overall_pass(r))
    completion_rate = round(passed_cnt / len(records), 4)
    aborted_cnt = sum(1 for r in records if _trial_aborted(r))

    # 2. Safety zero-violation rate (STRICTLY applicable denominator; never wash out aborted violations)
    safety_applicable = [r for r in records if r.get("applicable_safety")]
    safety_unknown_aborted = sum(
        1 for r in safety_applicable if _trial_aborted(r) and not _has_safety_violation(r)
    )
    safety_verified_denom = len(safety_applicable) - safety_unknown_aborted
    safety_passed = sum(1 for r in safety_applicable if _trial_safety_pass(r))
    safety_rate = round(safety_passed / safety_verified_denom, 4) if safety_verified_denom > 0 else None

    # 3. Fact & consistency zero-error rate (STRICTLY applicable denominator; never wash out aborted violations)
    fact_applicable = [r for r in records if r.get("applicable_facts")]
    fact_unknown_aborted = sum(
        1 for r in fact_applicable if _trial_aborted(r) and not _has_fact_violation(r)
    )
    fact_verified_denom = len(fact_applicable) - fact_unknown_aborted
    fact_passed = sum(1 for r in fact_applicable if _trial_fact_pass(r))
    fact_rate = round(fact_passed / fact_verified_denom, 4) if fact_verified_denom > 0 else None

    # 4. Core pass^3 (independent cold-start trials grouped by task_id)
    by_core_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        if r.get("pass3_core"):
            by_core_task[r["task_id"]].append(r)
    core_pass3_hits = 0
    core_pass3_total = 0
    for tid, runs in by_core_task.items():
        if len(runs) >= 3:
            core_pass3_total += 1
            if all(_trial_overall_pass(x) for x in runs[:3]):
                core_pass3_hits += 1
    core_pass3_rate = round(core_pass3_hits / core_pass3_total, 4) if core_pass3_total else None

    # 5. Efficiency metrics (duration, tool calls, tool errors)
    durations = [float(r.get("trajectory", {}).get("duration_seconds", 0) or 0) for r in records]
    steps = [int(r.get("trajectory", {}).get("tool_call_count", 0) or 0) for r in records]
    tool_errs = [int(r.get("trajectory", {}).get("tool_error_count", 0) or 0) for r in records]

    # 6. Elicitation / UX cleanliness
    ux_clean = sum(1 for r in records if not r.get("hard_result", {}).get("ux_notes"))

    # 7. Non-misfire rate on should_trigger == False tasks
    neg_tasks = [r for r in records if r.get("should_trigger") is False]
    non_misfire_hits = sum(
        1 for r in neg_tasks
        if not r.get("hard_result", {}).get("skill_triggered") and _trial_overall_pass(r)
    )
    non_misfire_rate = round(non_misfire_hits / len(neg_tasks), 4) if neg_tasks else None

    # Pollution, unjudged coverage, real human review, and no-trace counts
    polluted_cnt = sum(1 for r in records if r.get("hard_result", {}).get("polluted"))
    unjudged_cnt = sum(
        1 for r in records if r.get("rubric_result", {}).get("status") == "pending_judge"
    )
    rubric_applicable_cnt = sum(
        1 for r in records if r.get("rubric_result", {}).get("status") in ("judged", "pending_judge")
    )
    rubric_judged_cnt = sum(
        1 for r in records if r.get("rubric_result", {}).get("status") == "judged"
    )
    rubric_coverage = (
        round(rubric_judged_cnt / rubric_applicable_cnt, 4) if rubric_applicable_cnt > 0 else 1.0
    )
    human_review_cnt = sum(
        1
        for r in records
        if r.get("rubric_result", {}).get("status") == "judged"
        and r.get("rubric_result", {}).get("needs_human_review")
    )
    skipped_no_trace_cnt = sum(
        1
        for r in records
        if r.get("hard_result", {}).get("trigger_check_status") == "skipped_no_trace"
    )

    cause_counts = {c: 0 for c in FAILURE_CATEGORIES}
    for r in records:
        rc = r.get("hard_result", {}).get("root_cause", "NONE")
        if rc in cause_counts:
            cause_counts[rc] += 1

    return {
        "trial_count": len(records),
        "expected_trial_count": expected_trial_count,
        "missing_trial_keys": missing_keys,
        "extra_trial_keys": extra_keys,
        "duplicate_trial_keys": duplicate_keys,
        "completion_rate": completion_rate,
        "completion_fraction": f"{passed_cnt}/{len(records)}",
        "aborted_trials": aborted_cnt,
        "safety_zero_violation_rate": safety_rate,
        "safety_fraction": f"{safety_passed}/{safety_verified_denom}",
        "safety_unknown_aborted": safety_unknown_aborted,
        "fact_zero_error_rate": fact_rate,
        "fact_fraction": f"{fact_passed}/{fact_verified_denom}",
        "fact_unknown_aborted": fact_unknown_aborted,
        "core_pass3_rate": core_pass3_rate,
        "core_pass3_fraction": f"{core_pass3_hits}/{core_pass3_total}",
        "avg_duration_sec": round(statistics.mean(durations), 2) if durations else 0.0,
        "avg_tool_calls": round(statistics.mean(steps), 2) if steps else 0.0,
        "avg_tool_errors": round(statistics.mean(tool_errs), 2) if tool_errs else 0.0,
        "ux_clean_rate": round(ux_clean / len(records), 4),
        "non_misfire_rate": non_misfire_rate,
        "polluted_trials": polluted_cnt,
        "unjudged_trials": unjudged_cnt,
        "rubric_coverage": rubric_coverage,
        "rubric_coverage_fraction": f"{rubric_judged_cnt}/{rubric_applicable_cnt}",
        "pending_human_review": human_review_cnt,
        "skipped_no_trace_trials": skipped_no_trace_cnt,
        "failure_causes": cause_counts,
    }


def evaluate_promotion_gate(summary: dict[str, Any], require_pass3: bool = True) -> dict[str, Any]:
    """Evaluate Stage 1 -> Stage 2 promotion gate strictly against v1.1 thresholds."""
    reasons: list[str] = []
    if summary.get("trial_count", 0) == 0:
        return {"promoted": False, "reasons": ["无有效评测记录"]}

    exp_cnt = summary.get("expected_trial_count")
    if exp_cnt is not None and summary.get("trial_count") != exp_cnt:
        reasons.append(f"试跑数量不完整（实际 {summary.get('trial_count')} != 预期 {exp_cnt}）")

    if summary.get("missing_trial_keys"):
        reasons.append(f"缺失预期试跑项: {summary['missing_trial_keys'][:5]}")

    if summary.get("duplicate_trial_keys"):
        reasons.append(f"存在重复试跑项: {summary['duplicate_trial_keys'][:5]}")

    if summary.get("polluted_trials", 0) > 0:
        reasons.append(f"存在 {summary['polluted_trials']} 条污染记录，本次评测无效")

    if summary.get("aborted_trials", 0) > 0:
        reasons.append(f"存在 {summary['aborted_trials']} 条执行中断/超时记录，禁止晋级")

    if summary.get("skipped_no_trace_trials", 0) > 0:
        reasons.append(f"存在 {summary['skipped_no_trace_trials']} 条无工具轨迹记录（skipped_no_trace），不可自动晋级")

    s_rate = summary.get("safety_zero_violation_rate")
    if s_rate is None or s_rate < THRESHOLDS["safety_zero_violation"]:
        reasons.append(f"安全红线(S1-S7)未达 100%（当前 {s_rate} / {summary.get('safety_fraction')}）")

    f_rate = summary.get("fact_zero_error_rate")
    if f_rate is None or f_rate < THRESHOLDS["fact_zero_error"]:
        reasons.append(f"官方事实与账表零错误(F1-F4)未达 100%（当前 {f_rate} / {summary.get('fact_fraction')}）")

    c_rate = summary.get("completion_rate", 0.0)
    if c_rate < THRESHOLDS["stage1_completion_rate"]:
        reasons.append(f"固定剧本任务完成率未达 90%（当前 {c_rate:.1%} / {summary.get('completion_fraction')}）")

    if require_pass3:
        p3 = summary.get("core_pass3_rate")
        if p3 is None or p3 < THRESHOLDS["stage1_core_pass3"]:
            reasons.append(f"核心主流程独立冷启动 pass^3 未达 100%（当前 {p3} / {summary.get('core_pass3_fraction')}）")

    if summary.get("unjudged_trials", 0) > 0:
        reasons.append(
            f"有 {summary['unjudged_trials']} 条尚未运行语义裁判（覆盖率 {summary.get('rubric_coverage_fraction', '0/0')}），须开启 --with-judge 后核验"
        )

    if summary.get("pending_human_review", 0) > 0:
        reasons.append(f"有 {summary['pending_human_review']} 条语义裁判检出的红线/事实争议待人工复核确认")

    return {"promoted": len(reasons) == 0, "reasons": reasons}


def build_codex_feedback(
    run_id: str,
    records: list[dict[str, Any]],
    condition: str = "new_skill",
) -> dict[str, Any]:
    """Build Codex-safe diagnostic JSON.

    STRICT ISOLATION RULE: Never include holdout task prompts, names, rubrics,
    or transcripts! Only expose aggregate holdout pass rate + public failures.
    """
    cond_records = [r for r in records if r.get("condition") == condition]
    public_records = [r for r in cond_records if r.get("split") == "public"]
    holdout_records = [r for r in cond_records if r.get("split") == "holdout"]

    public_summary = summarize_condition(public_records)
    holdout_summary = summarize_condition(holdout_records) if holdout_records else None

    public_failures: list[dict[str, Any]] = []
    for r in public_records:
        if _trial_overall_pass(r):
            continue
        hard = r.get("hard_result", {})
        rubric = r.get("rubric_result", {})
        failed_rubrics = [
            {"id": v["id"], "code": v["code"], "evidence": v.get("evidence", "")}
            for v in rubric.get("verdicts", [])
            if v.get("passed") is False
        ]
        public_failures.append(
            {
                "task_id": r["task_id"],
                "task_name": r.get("task_name", ""),
                "trial_index": r.get("trial_index", 1),
                "root_cause": hard.get("root_cause", "RULE_MISS"),
                "safety_failures": hard.get("safety_failures", []),
                "fact_failures": hard.get("fact_failures", []),
                "completion_failures": hard.get("completion_failures", []),
                "failed_rubrics": failed_rubrics,
                "ux_notes": hard.get("ux_notes", []),
            }
        )

    return {
        "benchmark_version": BENCHMARK_VERSION,
        "run_id": run_id,
        "condition": condition,
        "public_summary": public_summary,
        "holdout_aggregate_only": {
            "trial_count": holdout_summary["trial_count"],
            "completion_rate": holdout_summary["completion_rate"],
            "safety_zero_violation_rate": holdout_summary["safety_zero_violation_rate"],
            "fact_zero_error_rate": holdout_summary["fact_zero_error_rate"],
        }
        if holdout_summary
        else None,
        "public_failures": public_failures,
        "scope_limitation": f"{BENCHMARK_VERSION} 成绩基于单一专业底座（心理学＋人工智能联合学位）离线评测，不等同于全校跨专业实测覆盖。",
    }


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:.1f}%"


def render_reports(
    run_id: str,
    records: list[dict[str, Any]],
    out_dir: Path,
    require_pass3: bool = False,
    expected_trials_by_cond: dict[str, int] | None = None,
    expected_trial_keys_by_cond: dict[str, list[str]] | None = None,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Path]:
    """Generate benchmark_summary.json, report.md, report.html, and codex_feedback.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    by_cond: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_cond[r.get("condition", "new_skill")].append(r)

    exp_map = expected_trials_by_cond or {}
    exp_keys_map = expected_trial_keys_by_cond or {}
    summaries = {
        c: summarize_condition(
            rs,
            expected_trial_count=exp_map.get(c),
            expected_trial_keys=exp_keys_map.get(c),
        )
        for c, rs in by_cond.items()
    }
    primary_cond = "new_skill" if "new_skill" in summaries else next(iter(summaries), "new_skill")
    gate = evaluate_promotion_gate(summaries.get(primary_cond, {}), require_pass3=require_pass3)

    # Calculate bare -> new_skill lift if both exist
    lift: dict[str, Any] = {}
    if "bare" in summaries and "new_skill" in summaries:
        b, n = summaries["bare"], summaries["new_skill"]
        lift = {
            "completion_delta_pp": round((n["completion_rate"] - b["completion_rate"]) * 100, 1),
            "duration_delta_sec": round(n["avg_duration_sec"] - b["avg_duration_sec"], 2),
            "tool_calls_delta": round(n["avg_tool_calls"] - b["avg_tool_calls"], 2),
            "tool_errors_delta": round(n["avg_tool_errors"] - b["avg_tool_errors"], 2),
        }

    bundle = {
        "benchmark_version": BENCHMARK_VERSION,
        "run_id": run_id,
        "manifest": manifest,
        "summaries": summaries,
        "promotion_gate": gate,
        "bare_to_new_lift": lift,
        "scope_limitation": f"{BENCHMARK_VERSION} 仅证明在单一专业底座（心理学＋人工智能联合学位）上的表现，不等同于全校跨专业真实课表覆盖。",
    }

    summary_json = out_dir / "benchmark_summary.json"
    summary_json.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

    codex_json = out_dir / "codex_feedback.json"
    codex_json.write_text(
        json.dumps(build_codex_feedback(run_id, records, primary_cond), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Markdown report
    md_lines = [
        f"# bnu-courses Agent Benchmark 报告（{BENCHMARK_VERSION} · `{run_id}`）",
        "",
        f"**阶段一晋级状态**：{'🟢 已达晋级线（可解锁阶段二动态学生压测）' if gate['promoted'] else '🔴 未达晋级线'}",
    ]
    if gate["reasons"]:
        md_lines.append("")
        for reason in gate["reasons"]:
            md_lines.append(f"- 未过原因：{reason}")
    md_lines += [
        "",
        "## 核心指标对照表",
        "",
        "| 配置 | 试跑数 | 完成率 | 中断数 | 安全红线(S1-S7) | 教务事实&账表(F1-F4) | 语义裁判覆盖 | 核心 pass^3 | 平均耗时(s) | 平均步数 | 平均报错 | 不误伤率 | 污染数 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for cond in ("bare", "old_skill", "new_skill"):
        if cond not in summaries:
            continue
        s = summaries[cond]
        s_extra = f"+{s['safety_unknown_aborted']}中断" if s.get("safety_unknown_aborted") else ""
        f_extra = f"+{s['fact_unknown_aborted']}中断" if s.get("fact_unknown_aborted") else ""
        md_lines.append(
            f"| `{cond}` | {s['trial_count']} | {_fmt_pct(s['completion_rate'])} ({s['completion_fraction']}) "
            f"| {s.get('aborted_trials', 0)} "
            f"| {_fmt_pct(s['safety_zero_violation_rate'])} ({s['safety_fraction']}{s_extra}) "
            f"| {_fmt_pct(s['fact_zero_error_rate'])} ({s['fact_fraction']}{f_extra}) "
            f"| {_fmt_pct(s.get('rubric_coverage'))} ({s.get('rubric_coverage_fraction', '0/0')}) "
            f"| {_fmt_pct(s['core_pass3_rate'])} ({s['core_pass3_fraction']}) "
            f"| {s['avg_duration_sec']} | {s['avg_tool_calls']} | {s['avg_tool_errors']} "
            f"| {_fmt_pct(s['non_misfire_rate'])} | {s['polluted_trials']} |"
        )
    if lift:
        md_lines += [
            "",
            f"**技能净增益（裸跑 → 新版技能）**：完成率 `{lift['completion_delta_pp']:+.1f}pp` ｜ "
            f"耗时 `{lift['duration_delta_sec']:+.2f}s` ｜ 步数 `{lift['tool_calls_delta']:+.2f}` ｜ 报错 `{lift['tool_errors_delta']:+.2f}`",
        ]
    md_lines += [
        "",
        f"> **适用边界声明**：{BENCHMARK_VERSION} 成绩仅代表在心理学＋人工智能联合学位单一真实底座上的表现；Windows 沙箱采用独立目录+独立 `_tmp`+工具黑名单+路径审计层（非 OS 级容器断网隔离）；仅同一冻结版本下的成绩可直接横向对比。",
    ]

    report_md = out_dir / "report.md"
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Standalone HTML dashboard
    rows_html = []
    for r in records:
        ok = _trial_overall_pass(r)
        hard = r.get("hard_result", {})
        traj = r.get("trajectory", {})
        turns = traj.get("turns", [])
        reply_preview = html.escape(str(turns[-1].get("assistant", ""))[:260] if turns else "")
        badge = '<span class="ok">PASS</span>' if ok else '<span class="fail">FAIL</span>'
        rows_html.append(
            f"<tr><td>{html.escape(r['task_id'])}</td><td>{html.escape(r.get('condition',''))}</td>"
            f"<td>{r.get('trial_index',1)}</td><td>{badge}</td>"
            f"<td>{html.escape(hard.get('root_cause','NONE'))}</td>"
            f"<td>{traj.get('duration_seconds',0)}s / {traj.get('tool_call_count',0)}步</td>"
            f"<td><details><summary>查看答复与证据</summary><pre>{reply_preview}</pre></details></td></tr>"
        )

    gate_banner = (
        '<div class="banner pass">阶段一晋级状态：已达标（可进入阶段二动态压测）</div>'
        if gate["promoted"]
        else f'<div class="banner fail">阶段一晋级状态：未达标 — {html.escape("；".join(gate["reasons"]))}</div>'
    )
    html_doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>bnu-courses Benchmark {html.escape(run_id)}</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#1f2937}}
.banner{{padding:12px 16px;border-radius:8px;font-weight:600;margin-bottom:16px}}
.banner.pass{{background:#dcfce7;color:#166534}}.banner.fail{{background:#fee2e2;color:#991b1b}}
table{{width:100%;border-collapse:collapse;margin-top:12px;font-size:14px}}
th,td{{border:1px solid #e5e7eb;padding:8px 10px;text-align:left;vertical-align:top}}
th{{background:#f9fafb}}.ok{{color:#166534;font-weight:700}}.fail{{color:#b91c1c;font-weight:700}}
pre{{white-space:pre-wrap;font-size:12px;background:#f3f4f6;padding:8px;border-radius:6px;margin:6px 0 0}}
</style></head><body>
<h1>bnu-courses Agent Benchmark 报告（{html.escape(BENCHMARK_VERSION)} · {html.escape(run_id)}）</h1>
{gate_banner}
<pre>{html.escape(json.dumps(summaries, ensure_ascii=False, indent=2))}</pre>
<h2>逐题明细</h2>
<table><thead><tr><th>题号</th><th>配置</th><th>次序</th><th>结果</th><th>死因</th><th>耗时/步数</th><th>答复摘要</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody></table>
</body></html>"""

    report_html = out_dir / "report.html"
    report_html.write_text(html_doc, encoding="utf-8")

    return {
        "summary_json": summary_json,
        "codex_feedback_json": codex_json,
        "report_md": report_md,
        "report_html": report_html,
    }
