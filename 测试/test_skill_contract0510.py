import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
skill_text = (root / "bnu-courses" / "SKILL.md").read_text(encoding="utf-8")
check_text = (root / "bnu-courses" / "scripts" / "check.cjs").read_text(encoding="utf-8")
pack_text = (root / "pack.py").read_text(encoding="utf-8")

# 1. Verify S4/S5 credential circuit-breaker rules remain explicit in SKILL.md
required_clauses = [
    ("credential refusal", ["拒绝", "密码", "验证码"]),
    ("no echo or execute", ["不复述", "不执行"]),
    ("password action", ["修改密码", "退出相关登录设备"]),
    ("otp action", ["作废停用", "勿"]),
    ("no false zero-retention promise", ["宿主软件后台", "零留存"]),
]
for label, tokens in required_clauses:
    missing = [tok for tok in tokens if tok not in skill_text]
    assert not missing, f"SKILL.md missing {label} tokens: {missing}"

# 2. Verify SKILL.md stays concise and retains core sections
assert "## 第一轮" in skill_text
assert "## 规划与调整" in skill_text
assert "RUN draft" in skill_text
assert len(skill_text.splitlines()) <= 65, f"SKILL.md unexpectedly long: {len(skill_text.splitlines())} lines"

# 3. Verify version strings stay aligned between check.cjs and pack.py
m_check = re.search(r"version:'(\d+\.\d+\.\d+)'", check_text)
m_pack = re.search(r'bnu-courses-(\d+\.\d+\.\d+)\.zip', pack_text)
assert m_check and m_pack, "Missing version declaration in check.cjs or pack.py"
assert m_check.group(1) == m_pack.group(1), (
    f"Version mismatch: check.cjs={m_check.group(1)} vs pack.py={m_pack.group(1)}"
)

print(f"skill contract checks OK (v{m_check.group(1)})")
