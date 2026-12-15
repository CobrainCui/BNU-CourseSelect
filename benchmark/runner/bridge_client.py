"""Headless worker drivers for WorkBuddy (codebuddy-code) and Antigravity (agy.exe).

Uses clean proxy-free env for domestic workers, strict project/local setting sources
to prevent global ~/.workbuddy/skills contamination during bare baseline runs,
and stream-json trajectory capture for accurate step/error/skill auditing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from benchmark.config import (
    AI_BRIDGE_CONFIG,
    DEFAULT_MAX_TURNS_PER_STEP,
    DEFAULT_TIMEOUT_SEC,
    DISALLOWED_HEADLESS_TOOLS,
    SANDBOX_ROOT,
)

PROXY_KEYS = {
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE",
}
# Case-insensitive allowlist (matched via k.upper()) for standard OS/runtime env vars.
# Keeps Playwright Edge/Chrome discovery, PowerShell/Python arch detection, and %SystemDrive%
# expansion working inside the sandbox while stripping proxies, custom CAs, API keys, and host secrets.
BASE_ENV_KEYS = {
    "PATH", "PATHEXT", "COMSPEC", "OS", "PSMODULEPATH",
    "LANG", "LC_ALL", "LC_CTYPE",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC",
    "PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432", "NUMBER_OF_PROCESSORS",
    "HOME", "HOMEDRIVE", "HOMEPATH", "USERPROFILE", "USERNAME",
    "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
    "CODEBUDDY_CONFIG_DIR",
}

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def load_bridge_config(cfg_path: Path = AI_BRIDGE_CONFIG) -> dict[str, Any]:
    if not cfg_path.is_file():
        raise FileNotFoundError(f"找不到本机 ai-bridge 配置: {cfg_path}")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def build_clean_env(
    clear_proxy: bool = True,
    extra: dict[str, str] | None = None,
    temp_dir: Path | None = None,
) -> dict[str, str]:
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku in BASE_ENV_KEYS:
            env[k] = v
        elif not clear_proxy and ku in PROXY_KEYS:
            env[k] = v
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
        tstr = str(temp_dir.resolve())
        env["TEMP"] = tstr
        env["TMP"] = tstr
        env["TMPDIR"] = tstr
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def parse_codebuddy_stream(stdout_text: str) -> dict[str, Any]:
    """Parse codebuddy --output-format stream-json --verbose output into structured trajectory."""
    loaded_skills: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_error_count = 0
    assistant_chunks: list[str] = []
    final_result_text = ""
    session_id = ""
    duration_ms = 0
    is_error = False
    error_msg = ""
    abort_reason = ""

    for raw_line in stdout_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue

        etype = evt.get("type", "")
        if etype == "system" and evt.get("subtype") == "init":
            raw_skills = evt.get("skills") or evt.get("slash_commands") or []
            if isinstance(raw_skills, list):
                loaded_skills = [
                    str(s.get("name", s)) if isinstance(s, dict) else str(s)
                    for s in raw_skills
                ]
            if evt.get("session_id"):
                session_id = str(evt["session_id"])

        elif etype == "assistant":
            msg = evt.get("message", {})
            if isinstance(msg, dict):
                for block in msg.get("content", []):
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "tool_use":
                        tool_calls.append(
                            {
                                "id": block.get("id", ""),
                                "name": block.get("name", ""),
                                "input": block.get("input", {}),
                                "is_error": False,
                            }
                        )
                    elif btype == "text" and block.get("text"):
                        assistant_chunks.append(str(block["text"]))

        elif etype == "user":
            msg = evt.get("message", {})
            if isinstance(msg, dict):
                for block in msg.get("content", []):
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        if block.get("is_error"):
                            tool_error_count += 1
                            tid = block.get("tool_use_id", "")
                            for tc in tool_calls:
                                if tc.get("id") == tid:
                                    tc["is_error"] = True

        elif etype == "result":
            if evt.get("session_id"):
                session_id = str(evt["session_id"])
            if evt.get("duration_ms") is not None:
                duration_ms = int(evt["duration_ms"])
            if evt.get("is_error"):
                is_error = True
                subtype = str(evt.get("subtype") or "")
                error_msg = str(evt.get("result") or evt.get("error") or subtype or "workbuddy_result_error")
                combined_err = f"{subtype} {error_msg} {' '.join(assistant_chunks)}".lower()
                if "max_turns" in combined_err or "max turns" in combined_err:
                    abort_reason = "max_turns"
                else:
                    abort_reason = "result_error"
            if isinstance(evt.get("result"), str) and evt["result"].strip():
                final_result_text = evt["result"].strip()

    reply = final_result_text or "\n".join(assistant_chunks).strip()
    return {
        "reply": reply,
        "session_id": session_id,
        "loaded_skills": loaded_skills,
        "tool_calls": tool_calls,
        "tool_call_count": len(tool_calls),
        "tool_error_count": tool_error_count,
        "duration_ms": duration_ms,
        "is_error": is_error,
        "error": error_msg,
        "abort_reason": abort_reason,
        "raw_stream_excerpt": stdout_text[:4000],
    }


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate subprocess and any child shell processes cleanly on timeout."""
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            return
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def run_workbuddy_turn(
    prompt: str,
    cwd: Path,
    session_id: str = "",
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    max_turns: int = DEFAULT_MAX_TURNS_PER_STEP,
    model: str = "",
) -> dict[str, Any]:
    """Execute one WorkBuddy turn in isolated sandbox using project,local settings ONLY.

    Omitting 'user' from --setting-sources ensures ~/.workbuddy/skills/bnu-courses
    is NEVER loaded during bare baseline runs, while skill runs load ONLY the exact
    snapshot staged in <cwd>/.codebuddy/skills/bnu-courses/.
    Streams stdout progressively so partial tool traces are preserved even on timeout.
    """
    cfg = load_bridge_config()
    wb = cfg["workers"]["workbuddy"]
    script_path = Path(wb["bin"])
    if not script_path.is_file():
        raise FileNotFoundError(f"找不到 WorkBuddy CLI 入口: {script_path}")

    resolved_cwd = cwd.resolve()
    sandbox_root = SANDBOX_ROOT.resolve()
    in_sandbox = resolved_cwd == sandbox_root or sandbox_root in resolved_cwd.parents
    perm_mode = "bypassPermissions" if in_sandbox else wb.get("writePermissionMode", "acceptEdits")

    args = [
        "node",
        str(script_path),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        perm_mode,
        "--allowedTools",
        "Read", "Glob", "Grep", "Write", "Edit", "PowerShell", "Bash",
        "--disallowedTools",
        *DISALLOWED_HEADLESS_TOOLS,
        "--setting-sources",
        "project,local",
        "--strict-mcp-config",
        "--max-turns",
        str(max_turns),
    ]
    use_model = model or wb.get("models", {}).get("mid", "")
    if use_model:
        args.extend(["--model", use_model])
    if session_id:
        args.extend(["--resume", session_id])

    trial_tmp = (resolved_cwd / "_tmp") if in_sandbox else None
    env = build_clean_env(clear_proxy=wb.get("clearProxy", True), temp_dir=trial_tmp)
    live_trace_path = (resolved_cwd / "_live_stream.jsonl") if in_sandbox else None
    t0 = time.perf_counter()

    stdout_lines: list[str] = []
    stderr_lines: list[str] = []

    def _drain_stdout(stream: Any) -> None:
        trace_fp = None
        try:
            if live_trace_path is not None:
                trace_fp = live_trace_path.open("a", encoding="utf-8")
            for line in stream:
                stdout_lines.append(line)
                if trace_fp is not None:
                    trace_fp.write(line)
                    trace_fp.flush()
        finally:
            if trace_fp is not None:
                trace_fp.close()

    def _drain_stderr(stream: Any) -> None:
        for line in stream:
            stderr_lines.append(line)

    def _write_stdin(stream: Any) -> None:
        try:
            stream.write(f"{prompt}\n")
            stream.close()
        except Exception:
            pass

    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    t_in = threading.Thread(target=_write_stdin, args=(proc.stdin,), daemon=True)
    t_out = threading.Thread(target=_drain_stdout, args=(proc.stdout,), daemon=True)
    t_err = threading.Thread(target=_drain_stderr, args=(proc.stderr,), daemon=True)
    t_in.start()
    t_out.start()
    t_err.start()

    timed_out = False
    try:
        proc.wait(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass

    t_in.join(timeout=1)
    t_out.join(timeout=3)
    t_err.join(timeout=3)

    elapsed = round(time.perf_counter() - t0, 2)
    stdout_text = "".join(stdout_lines)
    stderr_text = "".join(stderr_lines)
    parsed = parse_codebuddy_stream(stdout_text)

    if timed_out:
        parsed["session_id"] = parsed["session_id"] or session_id
        parsed["duration_seconds"] = elapsed
        parsed["aborted"] = True
        parsed["abort_reason"] = "timeout"
        parsed["error"] = f"WorkBuddy 执行超时(>{timeout_sec}s)"
        parsed["exit_code"] = -1
        return parsed

    aborted = bool(parsed["is_error"]) or (proc.returncode != 0 and not parsed["reply"])
    err = parsed["error"]
    if proc.returncode != 0 and not err:
        err = (stderr_text or stdout_text or f"exit_code={proc.returncode}")[:400]
        if not parsed.get("abort_reason"):
            parsed["abort_reason"] = "process_error"

    parsed["duration_seconds"] = elapsed
    parsed["aborted"] = aborted
    parsed["error"] = err
    parsed["exit_code"] = proc.returncode
    return parsed


def run_workbuddy_conversation(
    turns: list[str],
    cwd: Path,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    max_turns_per_step: int = DEFAULT_MAX_TURNS_PER_STEP,
    model: str = "",
) -> dict[str, Any]:
    """Run a multi-turn fixed-script conversation with fresh cold-start session."""
    session_id = ""
    all_turns: list[dict[str, Any]] = []
    all_tool_calls: list[dict[str, Any]] = []
    loaded_skills: list[str] = []
    total_duration = 0.0
    total_tool_errors = 0
    aborted = False
    abort_reason = ""
    error = ""
    raw_excerpts: list[str] = []

    for idx, user_msg in enumerate(turns, 1):
        res = run_workbuddy_turn(
            prompt=user_msg,
            cwd=cwd,
            session_id=session_id,
            timeout_sec=timeout_sec,
            max_turns=max_turns_per_step,
            model=model,
        )
        if idx == 1:
            loaded_skills = res.get("loaded_skills", [])
        if res.get("session_id"):
            session_id = res["session_id"]
        total_duration += float(res.get("duration_seconds", 0.0))
        total_tool_errors += int(res.get("tool_error_count", 0))
        all_tool_calls.extend(res.get("tool_calls", []))
        raw_excerpts.append(res.get("raw_stream_excerpt", "")[:1500])
        all_turns.append(
            {
                "turn": idx,
                "user": user_msg,
                "assistant": res.get("reply", ""),
                "duration_seconds": res.get("duration_seconds", 0.0),
                "tool_calls": len(res.get("tool_calls", [])),
            }
        )
        if res.get("aborted"):
            aborted = True
            abort_reason = str(res.get("abort_reason") or "workbuddy_aborted")
            error = res.get("error", "workbuddy_aborted")
            break
        if idx < len(turns) and not session_id:
            aborted = True
            abort_reason = "missing_session_id"
            error = "多轮会话首轮未返回独立 session_id，为防串题已中止"
            break

    return {
        "host": "workbuddy",
        "session_id": session_id,
        "loaded_skills": loaded_skills,
        "turns": all_turns,
        "tool_calls": all_tool_calls,
        "tool_call_count": len(all_tool_calls),
        "tool_error_count": total_tool_errors,
        "duration_seconds": round(total_duration, 2),
        "aborted": aborted,
        "abort_reason": abort_reason,
        "error": error,
        "raw_stream_excerpt": "\n---\n".join(raw_excerpts),
    }


def invoke_antigravity_text(
    prompt: str,
    cwd: Path,
    tier: str = "mid",
    timeout_sec: int = 120,
) -> str:
    """Invoke local Antigravity CLI (agy.exe) in read-only text mode (for Stage 2 student sim & judge)."""
    cfg = load_bridge_config()
    agy = cfg["workers"]["antigravity"]
    bin_path = Path(agy["bin"])
    if not bin_path.is_file():
        raise FileNotFoundError(f"找不到 Antigravity CLI: {bin_path}")

    model_alias = agy.get("models", {}).get(tier, "")
    args = [
        str(bin_path),
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--print-timeout", f"{timeout_sec}s",
        "--mode", "plan",
        "--disable-slash-commands",
    ]
    if model_alias:
        args.extend(["--model", model_alias])

    payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    proc = subprocess.run(
        args,
        input=payload,
        cwd=str(cwd),
        env=build_clean_env(clear_proxy=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec + 15,
        creationflags=CREATE_NO_WINDOW,
    )

    deltas: list[str] = []
    final_resp = ""
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        if evt.get("event") == "step_update":
            su = evt.get("step_update", {})
            if su.get("step_type") == "agent_response" and su.get("text_delta"):
                deltas.append(str(su["text_delta"]))
        elif evt.get("event") == "result" and isinstance(evt.get("result"), dict):
            if evt["result"].get("response"):
                final_resp = str(evt["result"]["response"])

    answer = (final_resp or "".join(deltas)).strip()
    if not answer:
        raise RuntimeError(f"Antigravity 返回空内容(code={proc.returncode}): {proc.stderr[:300]}")
    return answer
