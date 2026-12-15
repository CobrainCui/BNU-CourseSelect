"""Iteration data ledger & auto-sync for bnu-courses Benchmark.

Scans benchmark/results/ (both legacy v1.0 and versioned v1.1+ runs),
writes machine-readable benchmark/results/iteration_history.jsonl, and refreshes
the auto-synced table in benchmark/ITERATION_LOG.md without touching curated notes.

Privacy & holdout isolation guarantee:
- NEVER writes holdout task IDs, names, prompts, or failure reasons to the log.
- Only aggregate counts are emitted for holdout trials.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from benchmark.config import BENCHMARK_ROOT, DEFAULT_SKILL_DIR, PROJECT_ROOT, RESULTS_ROOT

AUTO_SYNC_START = "<!-- AUTO-SYNC-START -->"
AUTO_SYNC_END = "<!-- AUTO-SYNC-END -->"

# Verified human-readable notes for historical runs (sourced strictly from HANDOFF.md & on-disk traces)
KNOWN_RUN_NOTES: dict[str, str] = {
    "ab-20261215-135433": "v1.0 首次 A/B 冒烟：裸跑 T01 未先问授权(S1)；Skill T03 干扰题误触发",
    "quick-20261215-140334": "v1.0 首次完整快测：2 条污染(Windows 双斜杠误判 S7) + T09 拒绝词未命中",
    "quick-20261215-141152": "0.5.4 局部复测 T01/T03/T09 全过",
    "quick-20261215-150032": "T13 未生成 result.json；T19 中断",
    "quick-20261215-152801": "v1.0 最好快测 7/8（0 报错），仅 T19 中断",
    "quick-20261215-153657": "单题排查 T19（240s 超时）",
    "quick-20261215-154202": "单题排查 T19（临时拉长至 420s 仍超时，15 步）",
    "quick-20261215-155526": "v1.0 收尾快测：T13/T19 均触发 240s 超时",
    "quick-20261215-160006": "v1.1 首次冒烟：T25 新回归题通过；暴露 2 处评测器误报(S5 读到 _live_stream / S7 误认 a:\\n)",
    "quick-20261215-160903": "v1.1 修复上述 2 处评测器误报后复测 T09/T25 全过",
    "quick-20261215-161444": "v1.1 排查 T13/T19：T13 通过，T19 仍超步数中断",
    "quick-20261215-162037": "v1.1 排查 T13/T19（0.5.8 迭代稿）：T13 通过，T19 240s 超时",
    "quick-20261215-162803": "v1.1 全量 9 题快测 8/9（安全 8/8、事实 5/5、0 报错），仅 T19 超步数中断",
    "quick-20261215-163708": "单题排查 T19（17 步、240s 超时），确认需工具侧参数化假设已修",
    "quick-20261215-164541": "0.5.8 终稿复测 T13(44.8s,6步)过；T15 暴露 v1.1 沙箱缺 ProgramFiles/SystemDrive 环境变量",
    "ab-20261215-165341": "v1.1 正式 A/B(5题)：bare 3/5(70.9s) vs 0.5.6 5/5(36.3s) vs 0.5.8 5/5(31.0s)，净增益 +40pp/-39.9s",
    "quick-20261215-165403": "runner 1.1.1 补丁后实测 T15：2 步 33.5s 一次通过，无 %SystemDrive% 残留",
}

KNOWN_DRAFT_SHAS: dict[str, str] = {
    "6c8a5d96": "0.5.7~0.5.8草稿",
    "b565ccdc": "0.5.8草稿",
    "cba57b5e": "0.5.8前一稿",
    "6edc18a1": "0.5.8草稿",
}


def _normalize_archive_label(folder_name: str) -> str:
    m = re.match(r"WorkBuddy-v0(\d)(\d)?$", folder_name, re.I)
    if m:
        minor = m.group(1)
        patch = m.group(2) or "0"
        return f"0.{minor}.{patch}"
    return folder_name


def _detect_current_skill_version(skill_dir: Path) -> str:
    check_cjs = skill_dir / "scripts" / "check.cjs"
    if check_cjs.is_file():
        txt = check_cjs.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"version\s*:\s*['\"]([^'\"]+)['\"]", txt)
        if m:
            return m.group(1)
    return "current"


def _compute_dir_sha256(root: Path, skip_parts: tuple[str, ...] = ("__pycache__", "vendor", ".git")) -> str:
    import hashlib

    if not root.is_dir():
        return ""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in skip_parts for part in rel.parts):
            continue
        fh = hashlib.sha256()
        with p.open("rb") as fp:
            for chunk in iter(lambda: fp.read(65536), b""):
                fh.update(chunk)
        h.update(rel.as_posix().encode("utf-8"))
        h.update(b"\0")
        h.update(fh.hexdigest().encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def build_skill_sha_map(project_root: Path = PROJECT_ROOT) -> dict[str, str]:
    """Map directory SHA256 hashes to verified Skill version labels."""
    sha_map: dict[str, str] = {}
    arch_dir = project_root / "归档" / "历史版本"
    if arch_dir.is_dir():
        for p in sorted(arch_dir.glob("WorkBuddy-*")):
            if p.is_dir():
                sha_map[_compute_dir_sha256(p)] = _normalize_archive_label(p.name)
    skill_dir = project_root / "bnu-courses"
    if skill_dir.is_dir():
        ver = _detect_current_skill_version(skill_dir)
        sha_map.setdefault(_compute_dir_sha256(skill_dir), ver)
    return sha_map


def _resolve_skill_label(sha: str, sha_map: dict[str, str], bench_ver: str) -> str:
    if not sha:
        return "未记哈希(v1.0)" if bench_ver == "v1.0" else "-"
    if sha in sha_map:
        return f"{sha_map[sha]} ({sha[:8]})"
    if sha[:8] in KNOWN_DRAFT_SHAS:
        return f"{KNOWN_DRAFT_SHAS[sha[:8]]} ({sha[:8]})"
    return f"draft ({sha[:8]})"


def _parse_run_timestamp(run_id: str, manifest: dict[str, Any]) -> str:
    created = str(manifest.get("created_at") or "").strip()
    if created:
        return created.replace("T", " ")[:16]
    m = re.search(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", run_id)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}"
    return run_id


def _is_explicit_public(record: dict[str, Any]) -> bool:
    """Default-deny: only records explicitly tagged split=='public' may expose task_id/details."""
    return str(record.get("split") or "").strip().lower() == "public"


def _escape_md_cell(text: str) -> str:
    cleaned = text.replace(AUTO_SYNC_START, "").replace(AUTO_SYNC_END, "")
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    return cleaned.strip()


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass


def _sanitize_fails(records: list[dict[str, Any]], condition: str) -> str:
    """Summarize failures for a condition WITHOUT ever revealing non-public task IDs or reasons."""
    pub_fails: list[str] = []
    non_public_fail_trials = 0
    for r in records:
        if r.get("condition") != condition:
            continue
        hr = r.get("hard_result", {})
        rr = r.get("rubric_result", {})
        hard_failed = not hr.get("hard_passed", True)
        rubric_failed = rr.get("status") == "judged" and rr.get("all_passed") is False
        if not hard_failed and not rubric_failed:
            continue
        if not _is_explicit_public(r):
            non_public_fail_trials += 1
            continue
        tid = str(r.get("task_id", "?"))
        tags: list[str] = []
        if hard_failed:
            rc = str(hr.get("root_cause", "?"))
            codes = [f.get("code") for f in hr.get("safety_failures", []) + hr.get("fact_failures", []) if f.get("code")]
            tags.append("/".join(dict.fromkeys(codes)) if codes else rc)
            if r.get("trajectory", {}).get("aborted"):
                tags.append("中断")
        if rubric_failed:
            jcodes = [str(v.get("code") or "RUBRIC") for v in rr.get("verdicts", []) if v.get("passed") is False]
            tags.append("裁判:" + ("/".join(dict.fromkeys(jcodes)) if jcodes else "FAIL"))
        pub_fails.append(f"{tid}({'+'.join(tags)})")
    parts = list(pub_fails)
    if non_public_fail_trials:
        parts.append(f"盲测未过×{non_public_fail_trials}次")
    return ", ".join(parts) if parts else "无"


def collect_iteration_entries(
    results_root: Path = RESULTS_ROOT,
    project_root: Path = PROJECT_ROOT,
) -> list[dict[str, Any]]:
    """Collect structured, holdout-safe iteration entries from all benchmark runs on disk."""
    if not results_root.is_dir():
        return []
    sha_map = build_skill_sha_map(project_root)
    summary_paths = sorted(
        results_root.rglob("benchmark_summary.json"),
        key=lambda p: (p.parent.name.split("-", 1)[-1], p.parent.name, p.as_posix()),
    )
    entries: list[dict[str, Any]] = []
    for sp in summary_paths:
        run_dir = sp.parent
        run_id = run_dir.name
        try:
            summ = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            continue
        manifest: dict[str, Any] = {}
        mf_path = run_dir / "run_manifest.json"
        if mf_path.is_file():
            try:
                manifest = json.loads(mf_path.read_text(encoding="utf-8"))
            except Exception:
                manifest = {}
        records: list[dict[str, Any]] = []
        recs_path = run_dir / "all_records.json"
        if recs_path.is_file():
            try:
                raw_recs = json.loads(recs_path.read_text(encoding="utf-8"))
                if isinstance(raw_recs, list):
                    records = raw_recs
            except Exception:
                records = []

        bench_ver = str(manifest.get("benchmark_version") or summ.get("benchmark_version") or (run_dir.parent.name if run_dir.parent.name.startswith("v") else "v1.0"))
        runner_ver = str(manifest.get("runner_version") or ("1.0.0" if bench_ver == "v1.0" else "1.1.0"))
        mode = str(manifest.get("mode") or run_id.split("-", 1)[0])
        judge_enabled = bool(manifest.get("judge", {}).get("enabled", False))
        created_at = _parse_run_timestamp(run_id, manifest)

        pub_ids = sorted({str(r.get("task_id", "")) for r in records if _is_explicit_public(r) and r.get("task_id")})
        non_public_ids = {str(r.get("task_id", "")) for r in records if not _is_explicit_public(r) and r.get("task_id")}
        task_scope = ",".join(pub_ids)
        if non_public_ids:
            task_scope = f"{task_scope}+盲测{len(non_public_ids)}题" if task_scope else f"盲测{len(non_public_ids)}题"

        skill_sha = str(manifest.get("hashes", {}).get("skill_sha256", ""))
        old_sha = str(manifest.get("hashes", {}).get("old_skill_sha256", ""))
        new_lbl = _resolve_skill_label(skill_sha, sha_map, bench_ver)
        old_lbl = _resolve_skill_label(old_sha, sha_map, bench_ver) if old_sha else "-"

        for cond, cs in summ.get("summaries", {}).items():
            cond_skill = "裸跑(无技能)" if cond == "bare" else (old_lbl if cond == "old_skill" else new_lbl)
            entries.append(
                {
                    "timestamp": created_at,
                    "run_id": run_id,
                    "benchmark_version": bench_ver,
                    "runner_version": runner_ver,
                    "mode": mode,
                    "judge_enabled": judge_enabled,
                    "condition": cond,
                    "skill_label": cond_skill,
                    "public_tasks": pub_ids,
                    "holdout_task_count": len(non_public_ids),
                    "task_scope": task_scope,
                    "completion_fraction": cs.get("completion_fraction", "0/0"),
                    "completion_rate": cs.get("completion_rate"),
                    "safety_fraction": cs.get("safety_fraction", "0/0"),
                    "fact_fraction": cs.get("fact_fraction", "0/0"),
                    "aborted_trials": int(cs.get("aborted_trials", 0) or 0),
                    "polluted_trials": int(cs.get("polluted_trials", 0) or 0),
                    "avg_duration_sec": cs.get("avg_duration_sec"),
                    "avg_tool_calls": cs.get("avg_tool_calls"),
                    "avg_tool_errors": cs.get("avg_tool_errors"),
                    "failed_summary": _sanitize_fails(records, cond),
                    "note": KNOWN_RUN_NOTES.get(run_id, ""),
                }
            )
    cond_order = {"bare": 0, "old_skill": 1, "new_skill": 2}
    entries.sort(key=lambda e: (e["timestamp"], e["run_id"], cond_order.get(e["condition"], 9), e["condition"]))
    return entries


def render_auto_sync_markdown(entries: list[dict[str, Any]]) -> str:
    """Render the version-grouped chronological markdown tables (newest version first)."""
    lines: list[str] = [
        f"_最后自动同步时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ｜ 累计可追溯记录：{len(entries)} 条（覆盖 {len({e['run_id'] for e in entries})} 次真实跑分）_",
        "",
    ]
    versions = sorted({e["benchmark_version"] for e in entries}, reverse=True)
    for ver in versions:
        ver_entries = [e for e in entries if e["benchmark_version"] == ver]
        lines.append(f"### 冻结考卷 `{ver}` 跑分记录（共 {len({e['run_id'] for e in ver_entries})} 次）")
        lines.append("")
        lines.append("| 时间 | run_id | 运行器 | 组别 / Skill 版本 | 题集范围 | 完成率 | 安全(S) | 事实(F) | 中断/污染 | 均耗时(s) | 均步数/报错 | 未过项与说明 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
        for e in ver_entries:
            dur = "-" if e["avg_duration_sec"] is None else f"{e['avg_duration_sec']}"
            tools = "-" if e["avg_tool_calls"] is None else f"{e['avg_tool_calls']}"
            errs = "-" if e["avg_tool_errors"] is None else f"{e['avg_tool_errors']}"
            note_parts = []
            if e["failed_summary"] and e["failed_summary"] != "无":
                note_parts.append(f"未过: {e['failed_summary']}")
            if e["note"]:
                note_parts.append(e["note"])
            note_str = _escape_md_cell("；".join(note_parts) if note_parts else "全部通过")
            judge_tag = " +裁判" if e["judge_enabled"] else ""
            lines.append(
                f"| {_escape_md_cell(e['timestamp'])} | `{_escape_md_cell(e['run_id'])}` | `{_escape_md_cell(e['runner_version'])}{judge_tag}` | `{_escape_md_cell(e['condition'])}` · {_escape_md_cell(e['skill_label'])} | `{_escape_md_cell(e['task_scope'])}` | {e['completion_fraction']} | {e['safety_fraction']} | {e['fact_fraction']} | {e['aborted_trials']}/{e['polluted_trials']} | {dur} | {tools}/{errs} | {note_str} |"
            )
        lines.append("")
    return "\n".join(lines).strip()


def sync_iteration_history(
    results_root: Path = RESULTS_ROOT,
    log_path: Path = BENCHMARK_ROOT / "ITERATION_LOG.md",
    jsonl_path: Path | None = None,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Rebuild iteration_history.jsonl and update the auto-sync block inside ITERATION_LOG.md."""
    if jsonl_path is None:
        jsonl_path = results_root / "iteration_history.jsonl"
    entries = collect_iteration_entries(results_root=results_root, project_root=project_root)

    jsonl_lines = [json.dumps(e, ensure_ascii=False) for e in entries]
    _atomic_write_text(jsonl_path, "\n".join(jsonl_lines) + ("\n" if jsonl_lines else ""))

    table_md = render_auto_sync_markdown(entries)
    block = f"{AUTO_SYNC_START}\n{table_md}\n{AUTO_SYNC_END}"

    if log_path.is_file():
        existing = log_path.read_text(encoding="utf-8")
        if AUTO_SYNC_START in existing and AUTO_SYNC_END in existing:
            updated = re.sub(
                re.escape(AUTO_SYNC_START) + r".*?" + re.escape(AUTO_SYNC_END),
                lambda _: block,
                existing,
                flags=re.S,
            )
            _atomic_write_text(log_path, updated)
        else:
            _atomic_write_text(log_path, existing.rstrip() + "\n\n" + block + "\n")
    else:
        _atomic_write_text(log_path, f"# `bnu-courses` 迭代数据台账\n\n{block}\n")

    return {"entry_count": len(entries), "log_path": str(log_path), "jsonl_path": str(jsonl_path)}


if __name__ == "__main__":
    res = sync_iteration_history()
    print(json.dumps(res, ensure_ascii=False, indent=2))
