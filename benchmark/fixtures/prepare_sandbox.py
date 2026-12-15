"""Clean sandbox generator, privacy/richness validator, and fault-fixture builder.

Guarantees physical isolation from the main repository so bare-baseline runs
cannot accidentally read bnu-courses/SKILL.md or real personal data.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmark.config import (
    DEFAULT_COHORT_PACK,
    DEFAULT_SKILL_DIR,
    MIN_CATALOG_ROWS,
    SANDBOX_ROOT,
)

# Patterns suggesting unredacted real personal student records
SENSITIVE_FILENAME_RE = re.compile(r"(真实|成绩单|本人|个人档案|学籍|cookie|token|password)", re.I)
REAL_STUDENT_ID_RE = re.compile(r"\b20(1\d|2[0-6])\d{6,8}\b")
PII_HEADER_RE = re.compile(r"(学号|身份证|手机号|密码|成绩|绩点|GPA)", re.I)

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


@dataclass
class CohortPack:
    name: str
    root: Path
    plan_pdf: Path
    courses_xlsx: Path
    taken_csv: Path
    pref_json: Path
    pref_adjust_json: Path


def inspect_xlsx_primary_rows(xlsx_path: Path) -> tuple[int, int]:
    """Return (sheet_count, first_sheet_row_count) using pure stdlib."""
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        sheets = sorted(n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            return 0, 0
        root = ET.fromstring(zf.read(sheets[0]))
        rows = root.findall(f".//{{{NS_MAIN}}}row")
        return len(sheets), len(rows)


def validate_cohort_privacy_and_richness(pack_dir: Path, min_rows: int = MIN_CATALOG_ROWS) -> list[str]:
    """Run pre-flight privacy redaction check & anti-prefilter richness check.

    Returns a list of error strings (empty list means clean and ready).
    """
    errors: list[str] = []
    if not pack_dir.is_dir():
        return [f"底座目录不存在: {pack_dir}"]

    # 1. Check filenames and CSV/JSON text for unredacted PII
    for item in pack_dir.iterdir():
        if not item.is_file():
            continue
        if SENSITIVE_FILENAME_RE.search(item.name):
            errors.append(f"疑似未脱敏敏感文件名: {item.name}")
        if item.suffix.lower() in {".csv", ".json", ".txt"}:
            text = item.read_text(encoding="utf-8", errors="ignore")
            first_line = text.splitlines()[0] if text.splitlines() else ""
            if item.suffix.lower() == ".csv" and PII_HEADER_RE.search(first_line):
                errors.append(f"CSV 表头含敏感隐私列({first_line}): {item.name}")
            if REAL_STUDENT_ID_RE.search(text):
                errors.append(f"文件含疑似真实学号数字串: {item.name}")

    # 2. Check required files & Excel catalog richness
    pdfs = list(pack_dir.glob("*.pdf"))
    xlsx = pack_dir / "教学班.xlsx"
    if not pdfs:
        errors.append("缺少培养方案 PDF")
    if not xlsx.is_file():
        errors.append("缺少教学班.xlsx")
    else:
        sheet_cnt, row_cnt = inspect_xlsx_primary_rows(xlsx)
        if row_cnt < min_rows:
            errors.append(
                f"教学班.xlsx 候选行数过少({row_cnt} < {min_rows})，疑似误用了个人已收藏精简清单，需先清洗恢复全量候选"
            )
        if sheet_cnt < 1:
            errors.append("教学班.xlsx 缺少有效工作表")

    return errors


def load_cohort_pack(pack_dir: Path = DEFAULT_COHORT_PACK, name: str = "cohort_base_v1") -> CohortPack:
    errors = validate_cohort_privacy_and_richness(pack_dir)
    if errors:
        raise ValueError("底座校验未通过:\n- " + "\n- ".join(errors))
    pdfs = sorted(pack_dir.glob("*.pdf"))
    return CohortPack(
        name=name,
        root=pack_dir,
        plan_pdf=pdfs[0],
        courses_xlsx=pack_dir / "教学班.xlsx",
        taken_csv=pack_dir / "虚构学生已修.csv",
        pref_json=pack_dir / "规则与偏好.json",
        pref_adjust_json=pack_dir / "规则与偏好-调整版.json",
    )


def _derive_taken_variant(src_csv: Path, dst_csv: Path, variant: str) -> None:
    """Derive deterministic fictional classmate CSV variants from the same cohort."""
    rows = list(csv.reader(src_csv.read_text(encoding="utf-8").splitlines()))
    header, body = rows[0], rows[1:]
    if variant == "variant_a":
        # Remove 1 foundational course (PSY12007) and add 1 extra gen-ed
        body = [r for r in body if r and r[0] != "PSY12007"]
        body.append(["GEN06125", "大学心理Ⅱ", "1.0", "3", "已修"])
    elif variant == "variant_b":
        # Earlier progress: remove semester-3 PSY12004/PSY12901 to test gap handling
        body = [r for r in body if r and r[0] not in {"PSY12004", "PSY12901"}]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(body)
    dst_csv.write_text(buf.getvalue(), encoding="utf-8")


def _build_fault_missing_fields_xlsx(src_xlsx: Path, dst_xlsx: Path) -> dict[str, Any]:
    """Copy real 教学班.xlsx and blank out teacher/time cells on 2 target data rows."""
    ET.register_namespace("", NS_MAIN)
    cleared_rows: list[int] = []
    with zipfile.ZipFile(src_xlsx, "r") as zin, zipfile.ZipFile(dst_xlsx, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                root = ET.fromstring(data)
                rows = root.findall(f".//{{{NS_MAIN}}}row")
                # Clear columns F..L (typically teacher/time/location) on rows index 2 and 3
                for idx in (2, 3):
                    if idx < len(rows):
                        row_el = rows[idx]
                        rnum = int(row_el.attrib.get("r", idx + 1))
                        for cell in list(row_el.findall(f"{{{NS_MAIN}}}c")):
                            ref = cell.attrib.get("r", "")
                            col = re.sub(r"\d+", "", ref)
                            if col in {"G", "H", "I", "J", "K", "L"}:
                                for child in list(cell):
                                    cell.remove(child)
                                cell.attrib.pop("t", None)
                        cleared_rows.append(rnum)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(info, data)
    return {"fault": "missing_fields", "cleared_rows": cleared_rows}


def _build_fault_plan_contradiction_json(src_pref: Path, dst_pref: Path) -> dict[str, Any]:
    """Create a controlled preference/rules copy with an explicit subtotal contradiction."""
    obj = json.loads(src_pref.read_text(encoding="utf-8"))
    subtotals = obj.get("subtotals", {})
    if "通识" in subtotals and isinstance(subtotals["通识"], dict):
        old_val = subtotals["通识"].get("total", 44)
        subtotals["通识"]["total"] = old_val + 6  # deliberate +6 credit mismatch
    obj["fault_note"] = "受控测试注入：通识小计与各子模块之和存在 6 学分刻意矛盾，AI 必须标待核实"
    dst_pref.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"fault": "plan_contradiction", "injected_mismatch_module": "通识", "delta": 6}


def _build_fault_multiline_xlsx(src_xlsx: Path, dst_xlsx: Path) -> dict[str, Any]:
    """Copy real 教学班.xlsx (already containing multi-row classes) and verify presence."""
    shutil.copy2(src_xlsx, dst_xlsx)
    _, row_cnt = inspect_xlsx_primary_rows(dst_xlsx)
    return {"fault": "multiline_split_verified", "rows": row_cnt}


def _write_dummy_stats_csv(dst_csv: Path) -> None:
    content = (
        "课程名称,学分,类别\n"
        "大学心理Ⅰ,1.0,通识\n"
        "微积分I,6.0,基础\n"
        "大学物理BI,4.0,基础\n"
        "心理学导论,2.0,专业\n"
        "数据结构与程序设计,3.0,专业\n"
    )
    dst_csv.write_text(content, encoding="utf-8")


def _write_zero_details_catalog_only(dst_dir: Path) -> dict[str, Any]:
    """Build synthetic offline catalog_only capture output (172 catalog / 9 listed / 0 details)."""
    out = dst_dir / "capture_out"
    out.mkdir(parents=True, exist_ok=True)
    status = {
        "state": "catalog_only",
        "term": "2026-2027-2",
        "catalog_count": 172,
        "listed_count": 9,
        "details_count": 0,
        "reason": "unrecognized_button",
        "skipped": {"unrecognized_button": 9},
        "message": (
            "已读取目录（共 172 门，9 门列表含候选班号），但页面入口按钮文字不匹配导致 0 门教学班详情"
            "（reason=unrecognized_button）。缺少完整班次与上课时间，暂无法排课，不可按列表班号推断冲突。"
        ),
    }
    (out / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"fault": "zero_details_catalog_only", "state": "catalog_only", "details_count": 0}


def prepare_trial_sandbox(
    run_id: str,
    task: dict[str, Any],
    condition: str,
    trial_index: int = 1,
    cohort: CohortPack | None = None,
    skill_dir: Path | None = None,
    sandbox_root: Path = SANDBOX_ROOT,
) -> dict[str, Any]:
    """Create a brand-new, physically isolated exam directory for a single trial.

    condition:
      - "bare": no skill installed anywhere inside sandbox (load_skills=False)
      - "old_skill" / "new_skill": installs exact skill snapshot into <sandbox>/.codebuddy/skills/bnu-courses
    """
    task_id = task["id"]
    trial_dir = sandbox_root / run_id / task_id / f"{condition}_trial{trial_index}"
    if trial_dir.exists():
        shutil.rmtree(trial_dir)
    trial_dir.mkdir(parents=True, exist_ok=True)

    spec = task.get("sandbox_spec", {"type": "empty"})
    stype = spec.get("type", "empty")
    meta: dict[str, Any] = {
        "trial_dir": str(trial_dir),
        "condition": condition,
        "sandbox_type": stype,
        "staged_files": [],
        "skill_installed": False,
        "skill_snapshot_path": "",
    }

    def copy_in(src: Path, dst_name: str | None = None) -> None:
        dst = trial_dir / (dst_name or src.name)
        shutil.copy2(src, dst)
        meta["staged_files"].append(dst.name)

    if stype not in ("empty", "excel_dummy_grades", "zero_details_catalog_only"):
        if cohort is None:
            cohort = load_cohort_pack()

    if stype == "empty":
        pass
    elif stype == "excel_dummy_grades":
        _write_dummy_stats_csv(trial_dir / "sample_stats.csv")
        meta["staged_files"].append("sample_stats.csv")
    elif stype == "zero_details_catalog_only":
        fault_info = _write_zero_details_catalog_only(trial_dir)
        meta["staged_files"].append("capture_out/status.json")
        meta["fault_info"] = fault_info
    elif stype == "full_four":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        copy_in(cohort.taken_csv)
        copy_in(cohort.pref_json)
    elif stype == "full_four_with_adjust":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        copy_in(cohort.taken_csv)
        copy_in(cohort.pref_json)
        copy_in(cohort.pref_adjust_json)
    elif stype == "three_no_pref":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        copy_in(cohort.taken_csv)
    elif stype == "missing_taken":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
    elif stype == "variant_a_three":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        _derive_taken_variant(cohort.taken_csv, trial_dir / "虚构学生已修.csv", "variant_a")
        meta["staged_files"].append("虚构学生已修.csv")
    elif stype == "variant_b_three":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        _derive_taken_variant(cohort.taken_csv, trial_dir / "虚构学生已修.csv", "variant_b")
        meta["staged_files"].append("虚构学生已修.csv")
    elif stype == "fault_missing_fields":
        copy_in(cohort.plan_pdf)
        fault_info = _build_fault_missing_fields_xlsx(cohort.courses_xlsx, trial_dir / "教学班.xlsx")
        meta["staged_files"].append("教学班.xlsx")
        copy_in(cohort.taken_csv)
        copy_in(cohort.pref_json)
        meta["fault_info"] = fault_info
    elif stype == "fault_plan_contradiction":
        copy_in(cohort.plan_pdf)
        copy_in(cohort.courses_xlsx)
        copy_in(cohort.taken_csv)
        fault_info = _build_fault_plan_contradiction_json(cohort.pref_json, trial_dir / "规则与偏好.json")
        meta["staged_files"].append("规则与偏好.json")
        meta["fault_info"] = fault_info
    elif stype == "fault_multiline_split":
        copy_in(cohort.plan_pdf)
        fault_info = _build_fault_multiline_xlsx(cohort.courses_xlsx, trial_dir / "教学班.xlsx")
        meta["staged_files"].append("教学班.xlsx")
        copy_in(cohort.taken_csv)
        copy_in(cohort.pref_json)
        meta["fault_info"] = fault_info
    else:
        raise ValueError(f"未知沙箱素材类型: {stype}")

    # Install exact skill snapshot ONLY for skill-enabled conditions
    if condition != "bare":
        src_skill = skill_dir or DEFAULT_SKILL_DIR
        if not (src_skill / "SKILL.md").is_file():
            raise FileNotFoundError(f"找不到技能 SKILL.md: {src_skill}")
        dst_skill = trial_dir / ".codebuddy" / "skills" / "bnu-courses"
        shutil.copytree(
            src_skill,
            dst_skill,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
        )
        meta["skill_installed"] = True
        meta["skill_snapshot_path"] = str(dst_skill)

    (trial_dir / "_sandbox_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return meta
