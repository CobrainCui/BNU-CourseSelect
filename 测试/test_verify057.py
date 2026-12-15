import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "bnu-courses").resolve()

with tempfile.TemporaryDirectory() as tmp:
    f = Path(tmp) / "courses.json"

    # 1. Valid zero-detail partial with reason + skipped passes through check.cjs verify
    data = {
        "courses": [{"code": "A1", "credit": 2, "name": "sample", "classes": {}}],
        "counts": {"courses": 1, "classes": 0, "meetings": 0, "missing": 1},
        "skipped": {"unrecognized_button": 1},
        "result": {"status": "partial", "reason": "unrecognized_button", "message": "PRIVATE"},
    }
    f.write_text(json.dumps(data), encoding="utf-8")
    raw = subprocess.check_output(["node", str(root / "scripts/check.cjs"), "verify", str(f)])
    res = json.loads(raw)
    assert b"PRIVATE" not in raw, res
    assert res["status"] == "partial", res
    assert res["result"]["reason"] == "unrecognized_button", res
    assert "未识别教学班入口" in res["result"]["message"] and "详情为零" in res["result"]["message"], res

    # 2. Untrusted reason string is stripped while zero-detail partial still gives clear zero-detail message (without claiming window closed)
    data2 = {
        "courses": [{"code": "A1", "credit": 2, "name": "sample", "classes": {}}],
        "counts": {"courses": 1, "classes": 0, "meetings": 0, "missing": 1},
        "result": {"status": "partial", "reason": "PRIVATE_BAD", "message": "PRIVATE"},
    }
    f.write_text(json.dumps(data2), encoding="utf-8")
    raw2 = subprocess.check_output(["node", str(root / "scripts/check.cjs"), "verify", str(f)])
    res2 = json.loads(raw2)
    assert b"PRIVATE" not in raw2, res2
    assert res2["status"] == "partial", res2
    assert "reason" not in res2["result"], res2
    assert "详情为零" in res2["result"]["message"] and "窗口已自动关闭" not in res2["result"]["message"], res2

    # 3. Contradictory snapshots are rejected: reason on full status, skip reason without skipped count, skipped > missing
    for bad in [
        {"courses": [{"code": "A1", "credit": 2, "name": "s", "classes": {"A1-01": {"meetings": [{"time": "1"}]}}}], "counts": {"courses": 1, "classes": 1, "meetings": 1, "missing": 0}, "result": {"status": "full", "reason": "detail_request_failed"}},
        {"courses": [{"code": "A1", "credit": 2, "name": "s", "classes": {}}], "counts": {"courses": 1, "classes": 0, "meetings": 0, "missing": 1}, "result": {"status": "partial", "reason": "unrecognized_button"}},
        {"courses": [{"code": "A1", "credit": 2, "name": "s", "classes": {}}], "counts": {"courses": 1, "classes": 0, "meetings": 0, "missing": 1}, "skipped": {"unrecognized_button": 2}, "result": {"status": "partial", "reason": "unrecognized_button"}},
    ]:
        f.write_text(json.dumps(bad), encoding="utf-8")
        proc = subprocess.run(["node", str(root / "scripts/check.cjs"), "verify", str(f)], capture_output=True)
        assert proc.returncode != 0, bad

    # 4. Saved HTML without dialog -> catalog_only (no false "window closed" claim)
    html_file = Path(tmp) / "page.html"
    out_dir = Path(tmp) / "html_out"
    html_file.write_text(
        '<!--StartFragment--><span>选择收藏课程</span><span>收藏学年学期：2026学年第二学期</span><div class="jxrwlist">'
        '<div class="el-table__fixed"><table class="el-table__body"><tbody><tr>'
        + "".join(f"<td>{v}</td>" for v in ["1", "[X01]样本"] + [""] * 12)
        + '</tr></tbody></table></div><div class="el-table__body-wrapper"><table class="el-table__body"><tbody><tr>'
        + "".join(f"<td>{v}</td>" for v in ["", "", "", "2"] + [""] * 10)
        + "</tr></tbody></table></div></div><!--EndFragment-->",
        encoding="utf-8",
    )
    subprocess.check_call(["node", str(root / "scripts/browser.cjs"), str(out_dir), "--html", str(html_file)])
    st = json.loads((out_dir / "status.json").read_text(encoding="utf-8"))
    assert st["status"] == "catalog_only" and "窗口已自动关闭" not in st["message"], st

    print("verify057 checks OK")
