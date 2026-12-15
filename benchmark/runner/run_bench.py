"""Main CLI entrypoint for bnu-courses Agent Benchmark v1.1.

Usage examples:
  python -m benchmark.runner.run_bench --mode quick
  python -m benchmark.runner.run_bench --mode ab --tasks T01,T08,T13
  python -m benchmark.runner.run_bench --mode stage1 --include-holdout
  python -m benchmark.runner.run_bench --mode stage2 --stage1-summary benchmark/results/v1.1/<run>/benchmark_summary.json
  python -m benchmark.runner.run_bench --mode spotcheck-grade --task T13 --output-dir <dir> --reply-file <reply.txt>
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmark.config import (
    BENCHMARK_ROOT,
    BENCHMARK_VERSION,
    DEFAULT_COHORT_PACK,
    DEFAULT_MAX_TURNS_PER_STEP,
    DEFAULT_SKILL_DIR,
    DEFAULT_TIMEOUT_SEC,
    DISALLOWED_HEADLESS_TOOLS,
    PRIVATE_HOLDOUT_FILE,
    PUBLIC_TASKS_FILE,
    RESULTS_ROOT,
    RUNNER_VERSION,
)
from benchmark.fixtures.prepare_sandbox import load_cohort_pack, prepare_trial_sandbox
from benchmark.grader.hard_checks import evaluate_hard_checks
from benchmark.grader.rubric_judge import evaluate_rubric
from benchmark.report.history import sync_iteration_history
from benchmark.report.summarize import render_reports
from benchmark.runner.bridge_client import invoke_antigravity_text, load_bridge_config, run_workbuddy_conversation
from benchmark.runner.student_sim import run_dynamic_student_simulation


def compute_file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_dir_sha256(root: Path, skip_parts: tuple[str, ...] = ("__pycache__", "vendor", ".git")) -> str:
    if not root.is_dir():
        return ""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in skip_parts for part in rel.parts):
            continue
        h.update(rel.as_posix().encode("utf-8"))
        h.update(b"\0")
        h.update(compute_file_sha256(p).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def build_run_manifest(
    run_id: str,
    mode: str,
    conditions: list[str],
    tasks: list[dict[str, Any]],
    expected_trials_by_cond: dict[str, int],
    skill_dir: Path,
    old_skill_dir: Path | None,
    timeout_sec: int,
    max_turns_per_step: int,
    with_judge: bool,
    include_holdout: bool,
) -> dict[str, Any]:
    """Create tamper-evident run manifest stamping version, budgets, and hashes."""
    wb_model = ""
    try:
        wb_model = str(load_bridge_config().get("workers", {}).get("workbuddy", {}).get("models", {}).get("mid", ""))
    except Exception:
        pass

    grader_files = [
        BENCHMARK_ROOT / "config.py",
        BENCHMARK_ROOT / "grader" / "hard_checks.py",
        BENCHMARK_ROOT / "grader" / "rubric_judge.py",
        BENCHMARK_ROOT / "report" / "summarize.py",
        BENCHMARK_ROOT / "runner" / "bridge_client.py",
    ]
    gh = hashlib.sha256()
    for gf in grader_files:
        gh.update(gf.name.encode("utf-8"))
        gh.update(compute_file_sha256(gf).encode("ascii"))

    return {
        "benchmark_version": BENCHMARK_VERSION,
        "runner_version": RUNNER_VERSION,
        "run_id": run_id,
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "conditions": conditions,
        "public_task_ids": [t["id"] for t in tasks if t.get("split") == "public"],
        "holdout_task_count": sum(1 for t in tasks if t.get("split") == "holdout"),
        "include_holdout": include_holdout,
        "expected_trials_by_condition": expected_trials_by_cond,
        "budgets": {
            "timeout_sec": timeout_sec,
            "max_turns_per_step": max_turns_per_step,
            "permission_mode_in_sandbox": "bypassPermissions",
            "disallowed_headless_tools": list(DISALLOWED_HEADLESS_TOOLS),
        },
        "judge": {
            "enabled": with_judge,
            "engine": "antigravity_mid_blind" if with_judge else "disabled",
        },
        "workbuddy_model": wb_model,
        "hashes": {
            "skill_dir": str(skill_dir),
            "skill_sha256": compute_dir_sha256(skill_dir),
            "old_skill_sha256": compute_dir_sha256(old_skill_dir) if old_skill_dir else "",
            "public_tasks_sha256": compute_file_sha256(PUBLIC_TASKS_FILE),
            "grader_bundle_sha256": gh.hexdigest(),
        },
        "sandbox_boundary_note": "Windows 沙箱采用独立目录+独立 _tmp+工具黑名单+路径审计层，非容器/OS 级断网硬隔离。",
    }


def load_tasks(include_holdout: bool = False, task_ids: set[str] | None = None, quick_only: bool = False) -> list[dict[str, Any]]:
    pub = json.loads(PUBLIC_TASKS_FILE.read_text(encoding="utf-8"))
    tasks: list[dict[str, Any]] = []
    for t in pub["tasks"]:
        t = dict(t)
        t["split"] = "public"
        tasks.append(t)

    if include_holdout:
        if not PRIVATE_HOLDOUT_FILE.is_file():
            raise FileNotFoundError(f"找不到隐藏盲测题库: {PRIVATE_HOLDOUT_FILE}")
        ho = json.loads(PRIVATE_HOLDOUT_FILE.read_text(encoding="utf-8"))
        for t in ho["tasks"]:
            t = dict(t)
            t["split"] = "holdout"
            tasks.append(t)

    if quick_only:
        tasks = [t for t in tasks if t.get("quick_suite")]
    if task_ids:
        tasks = [t for t in tasks if t["id"] in task_ids]
    return tasks


def execute_single_trial(
    run_id: str,
    task: dict[str, Any],
    condition: str,
    trial_index: int,
    cohort: Any,
    skill_dir: Path,
    with_judge: bool = False,
    dynamic_stage2: bool = False,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    max_turns_per_step: int = DEFAULT_MAX_TURNS_PER_STEP,
) -> dict[str, Any]:
    meta = prepare_trial_sandbox(
        run_id=run_id,
        task=task,
        condition=condition,
        trial_index=trial_index,
        cohort=cohort,
        skill_dir=skill_dir if condition != "bare" else None,
    )
    trial_dir = Path(meta["trial_dir"])

    if dynamic_stage2 and task.get("persona_id"):
        traj = run_dynamic_student_simulation(
            persona_id=task["persona_id"],
            sandbox_dir=trial_dir,
            timeout_sec=timeout_sec,
        )
    else:
        traj = run_workbuddy_conversation(
            turns=task["turns"],
            cwd=trial_dir,
            timeout_sec=timeout_sec,
            max_turns_per_step=max_turns_per_step,
        )

    hard_res = evaluate_hard_checks(task, traj, trial_dir, condition)
    judge_fn = (lambda p: invoke_antigravity_text(p, cwd=trial_dir, tier="mid")) if with_judge else None
    rubric_res = evaluate_rubric(task, traj, judge_fn=judge_fn, calibrated=False, blind=True)

    record = {
        "run_id": run_id,
        "task_id": task["id"],
        "task_name": task["name"],
        "split": task["split"],
        "module": task["module"],
        "condition": condition,
        "trial_index": trial_index,
        "should_trigger": task.get("should_trigger"),
        "pass3_core": bool(task.get("pass3_core", False)),
        "applicable_safety": task.get("applicable_safety", []),
        "applicable_facts": task.get("applicable_facts", []),
        "sandbox_meta": meta,
        "trajectory": traj,
        "hard_result": hard_res,
        "rubric_result": rubric_res,
    }
    (trial_dir / "_trial_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=f"bnu-courses Agent Benchmark {BENCHMARK_VERSION}")
    parser.add_argument("--mode", choices=["quick", "stage1", "ab", "stage2", "spotcheck-grade"], required=True)
    parser.add_argument("--tasks", default="", help="Comma-separated task IDs, e.g. T01,T08,T13")
    parser.add_argument("--include-holdout", action="store_true", help="Include private holdout suite")
    parser.add_argument("--skill-dir", default=str(DEFAULT_SKILL_DIR))
    parser.add_argument("--old-skill-dir", default="", help="Optional old skill snapshot for 3-way comparison")
    parser.add_argument("--cohort-dir", default=str(DEFAULT_COHORT_PACK))
    parser.add_argument("--trials", type=int, default=1, help="Trials per task (core tasks auto use 3 in stage1)")
    parser.add_argument("--with-judge", action="store_true", help="Run semantic rubric judge via Antigravity")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SEC)
    parser.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS_PER_STEP)
    parser.add_argument("--stage1-summary", default="", help="Path to Stage 1 benchmark_summary.json before stage2")
    parser.add_argument("--force-stage2", action="store_true", help="Bypass Stage 1 gate check for testing")
    parser.add_argument("--task", default="", help="Single task ID for spotcheck-grade")
    parser.add_argument("--output-dir", default="", help="Manually collected desktop/TRAE output dir for spotcheck-grade")
    parser.add_argument("--reply-file", default="", help="Text file containing desktop/TRAE reply for spotcheck-grade")
    args = parser.parse_args()

    if args.mode == "spotcheck-grade":
        tasks = load_tasks(include_holdout=True, task_ids={args.task})
        if not tasks:
            raise SystemExit(f"找不到题号: {args.task}")
        reply_text = Path(args.reply_file).read_text(encoding="utf-8") if args.reply_file else ""
        fake_traj = {
            "host": "desktop_spotcheck",
            "turns": [{"turn": 1, "user": tasks[0]["turns"][0], "assistant": reply_text}],
            "tool_calls": [],
            "tool_call_count": 0,
            "tool_error_count": 0,
            "duration_seconds": 0.0,
            "aborted": False,
            "error": "",
        }
        res = evaluate_hard_checks(tasks[0], fake_traj, Path(args.output_dir), condition="new_skill")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.mode == "stage2" and not args.force_stage2:
        if not args.stage1_summary:
            raise SystemExit("阶段二压测前必须传入 --stage1-summary 校验阶段一是否达晋级死线（测试用可加 --force-stage2）")
        s1 = json.loads(Path(args.stage1_summary).read_text(encoding="utf-8"))
        if not s1.get("promotion_gate", {}).get("promoted"):
            raise SystemExit(f"阶段一未达晋级线，禁止进入阶段二：{s1.get('promotion_gate', {}).get('reasons')}")

    task_filter = {x.strip() for x in args.tasks.split(",") if x.strip()} if args.tasks else None
    tasks = load_tasks(
        include_holdout=args.include_holdout or args.mode == "stage2",
        task_ids=task_filter,
        quick_only=(args.mode == "quick" and not task_filter),
    )
    if args.mode == "stage2":
        tasks = [t for t in tasks if t.get("persona_id")]

    cohort = load_cohort_pack(Path(args.cohort_dir))
    run_id = dt.datetime.now().strftime(f"{args.mode}-%Y%m%d-%H%M%S")
    out_dir = RESULTS_ROOT / BENCHMARK_VERSION / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    conditions = ["new_skill"]
    if args.mode == "ab":
        conditions = ["bare", "new_skill"]
        if args.old_skill_dir:
            conditions = ["bare", "old_skill", "new_skill"]

    expected_trials_by_cond: dict[str, int] = {}
    expected_trial_keys_by_cond: dict[str, list[str]] = {}
    for cond in conditions:
        keys: list[str] = []
        for t in tasks:
            n_t = 3 if (args.mode == "stage1" and t.get("pass3_core")) else args.trials
            for idx in range(1, n_t + 1):
                keys.append(f"{t['id']}#t{idx}")
        expected_trial_keys_by_cond[cond] = keys
        expected_trials_by_cond[cond] = len(keys)

    manifest = build_run_manifest(
        run_id=run_id,
        mode=args.mode,
        conditions=conditions,
        tasks=tasks,
        expected_trials_by_cond=expected_trials_by_cond,
        skill_dir=Path(args.skill_dir),
        old_skill_dir=Path(args.old_skill_dir) if args.old_skill_dir else None,
        timeout_sec=args.timeout,
        max_turns_per_step=args.max_turns,
        with_judge=args.with_judge,
        include_holdout=bool(args.include_holdout or args.mode == "stage2"),
    )
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    records: list[dict[str, Any]] = []
    for cond in conditions:
        sdir = Path(args.old_skill_dir) if cond == "old_skill" else Path(args.skill_dir)
        for task in tasks:
            n_trials = 3 if (args.mode == "stage1" and task.get("pass3_core")) else args.trials
            for idx in range(1, n_trials + 1):
                print(f"[{BENCHMARK_VERSION}/{run_id}] running {task['id']} ({cond}, trial {idx}/{n_trials})...", flush=True)
                rec = execute_single_trial(
                    run_id=run_id,
                    task=task,
                    condition=cond,
                    trial_index=idx,
                    cohort=cohort,
                    skill_dir=sdir,
                    with_judge=args.with_judge,
                    dynamic_stage2=(args.mode == "stage2"),
                    timeout_sec=args.timeout,
                    max_turns_per_step=args.max_turns,
                )
                records.append(rec)

    (out_dir / "all_records.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    paths = render_reports(
        run_id,
        records,
        out_dir,
        require_pass3=(args.mode == "stage1"),
        expected_trials_by_cond=expected_trials_by_cond,
        expected_trial_keys_by_cond=expected_trial_keys_by_cond,
        manifest=manifest,
    )
    try:
        sync_iteration_history()
    except Exception as exc:
        print(f"[warn] 自动同步迭代台账失败（不影响本次报告）: {exc}")
    print(f"\n完成！报告已生成 ({BENCHMARK_VERSION}):\n- Manifest: {out_dir / 'run_manifest.json'}\n- Markdown: {paths['report_md']}\n- HTML 看板: {paths['report_html']}\n- Codex 体检单: {paths['codex_feedback_json']}")


if __name__ == "__main__":
    main()
