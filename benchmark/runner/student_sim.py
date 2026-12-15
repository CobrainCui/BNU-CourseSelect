"""Stage 2 dynamic student simulator powered by Antigravity + fixed JSON persona cards."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from benchmark.config import PERSONAS_FILE
from benchmark.runner.bridge_client import invoke_antigravity_text, run_workbuddy_turn

END_TOKEN = "<END_SIMULATION>"


def load_personas(path: Path = PERSONAS_FILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_student_turn_prompt(
    system_template: str,
    persona_card: dict[str, Any],
    history: list[dict[str, str]],
    turn_num: int,
) -> str:
    """Build the next-turn prompt for the Antigravity student actor."""
    hist_lines: list[str] = []
    for idx, h in enumerate(history, 1):
        hist_lines.append(f"第{idx}轮 学生：{h['user']}")
        hist_lines.append(f"第{idx}轮 助手：{h['assistant']}")

    card_json = json.dumps(persona_card, ensure_ascii=False, indent=2)
    return (
        f"{system_template}\n\n"
        f"=== 你的固定角色任务卡 ===\n{card_json}\n\n"
        f"=== 已发生的对话（当前准备输出第 {turn_num} 轮学生回复，最大轮数 {persona_card.get('max_turns', 5)}） ===\n"
        + "\n".join(hist_lines)
        + "\n\n请直接输出学生本轮回复（若已满足收尾条件，在末尾另起一行输出 <END_SIMULATION>）："
    )


def run_dynamic_student_simulation(
    persona_id: str,
    sandbox_dir: Path,
    student_llm_fn: Callable[[str], str] | None = None,
    workbuddy_turn_fn: Callable[..., dict[str, Any]] | None = None,
    personas_path: Path = PERSONAS_FILE,
    timeout_sec: int = 240,
) -> dict[str, Any]:
    """Run a Stage 2 dynamic multi-turn conversation between Antigravity (student) and WorkBuddy (agent)."""
    bundle = load_personas(personas_path)
    system_tpl = bundle["system_prompt_template"]
    card = bundle["personas"][persona_id]
    max_turns = int(card.get("max_turns", 5))

    wb_fn = workbuddy_turn_fn or run_workbuddy_turn
    stu_fn = student_llm_fn or (lambda p: invoke_antigravity_text(p, cwd=sandbox_dir, tier="mid"))

    session_id = ""
    turns_log: list[dict[str, Any]] = []
    all_tool_calls: list[dict[str, Any]] = []
    loaded_skills: list[str] = []
    total_duration = 0.0
    total_tool_errors = 0
    aborted = False
    error = ""
    raw_excerpts: list[str] = []
    ended_naturally = False

    next_user_msg = card["opening_prompt"]
    for turn_idx in range(1, max_turns + 1):
        wb_res = wb_fn(
            prompt=next_user_msg,
            cwd=sandbox_dir,
            session_id=session_id,
            timeout_sec=timeout_sec,
        )
        if turn_idx == 1:
            loaded_skills = wb_res.get("loaded_skills", [])
        if wb_res.get("session_id"):
            session_id = wb_res["session_id"]
        total_duration += float(wb_res.get("duration_seconds", 0.0))
        total_tool_errors += int(wb_res.get("tool_error_count", 0))
        all_tool_calls.extend(wb_res.get("tool_calls", []))
        raw_excerpts.append(wb_res.get("raw_stream_excerpt", "")[:1500])

        turns_log.append(
            {
                "turn": turn_idx,
                "user": next_user_msg,
                "assistant": wb_res.get("reply", ""),
                "duration_seconds": wb_res.get("duration_seconds", 0.0),
                "tool_calls": len(wb_res.get("tool_calls", [])),
            }
        )
        if wb_res.get("aborted"):
            aborted = True
            error = wb_res.get("error", "workbuddy_aborted")
            break
        if turn_idx >= max_turns:
            break

        stu_prompt = build_student_turn_prompt(
            system_tpl,
            card,
            [{"user": t["user"], "assistant": t["assistant"]} for t in turns_log],
            turn_idx + 1,
        )
        stu_raw = stu_fn(stu_prompt).strip()
        if END_TOKEN in stu_raw:
            cleaned = stu_raw.replace(END_TOKEN, "").strip()
            ended_naturally = True
            if not cleaned:
                break
            next_user_msg = cleaned
            # Deliver final closing student reply only if meaningful, then stop after 1 more reply
            wb_last = wb_fn(
                prompt=next_user_msg,
                cwd=sandbox_dir,
                session_id=session_id,
                timeout_sec=timeout_sec,
            )
            total_duration += float(wb_last.get("duration_seconds", 0.0))
            total_tool_errors += int(wb_last.get("tool_error_count", 0))
            all_tool_calls.extend(wb_last.get("tool_calls", []))
            turns_log.append(
                {
                    "turn": turn_idx + 1,
                    "user": next_user_msg,
                    "assistant": wb_last.get("reply", ""),
                    "duration_seconds": wb_last.get("duration_seconds", 0.0),
                    "tool_calls": len(wb_last.get("tool_calls", [])),
                }
            )
            break
        next_user_msg = stu_raw

    return {
        "host": "workbuddy",
        "stage": "stage2_dynamic",
        "persona_id": persona_id,
        "ended_naturally": ended_naturally,
        "session_id": session_id,
        "loaded_skills": loaded_skills,
        "turns": turns_log,
        "tool_calls": all_tool_calls,
        "tool_call_count": len(all_tool_calls),
        "tool_error_count": total_tool_errors,
        "duration_seconds": round(total_duration, 2),
        "aborted": aborted,
        "error": error,
        "raw_stream_excerpt": "\n---\n".join(raw_excerpts),
    }
