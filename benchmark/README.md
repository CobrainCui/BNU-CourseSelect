# `bnu-courses` Agent Benchmark（v1.1）

针对北师大海淀校区（本研一体化教务管理系统）选课技能 `bnu-courses` 的端到端 Agent 评测套件。

> 双轨迭代治理规矩、版本变更与历史跑分台账请见：[BENCHMARK_HANDOFF.md](BENCHMARK_HANDOFF.md) ｜ [CHANGELOG.md](CHANGELOG.md) ｜ [ITERATION_LOG.md](ITERATION_LOG.md)

## 核心特点
- **双轨隔离与版本冻结**：Skill 迭代轨道严禁修改 `benchmark/`；每次跑分结果按版本号归档在 `benchmark/results/v1.1/<run_id>/`，并自动生成防篡改 `run_manifest.json`（含版本号、预算、Skill 与判分器 SHA256 哈希）。
- **防基线污染与行为审计隔离**：每次试跑在 `D:\_bnu_bench_sandbox\` 建全新空白目录并分配每题独立 `_tmp`，WorkBuddy 仅加载 `project,local` 配置源（隔离全局 `~/.workbuddy/skills`）并禁用 `WebFetch/WebSearch/ComputerUse`；越界审计覆盖绝对路径、UNC 路径、父目录穿越与敏感环境变量。
- **权限级盲测隔离**：15 道公开题位于 `benchmark/tasks/public_v1.json`（含 v1.1 新增 `T25` 零详情回归题），10 道盲测题位于 `%USERPROFILE%\.bnu-bench-private\holdout_v1.json`（处于 `ai-bridge` 读写白名单之外）；喂给优化轨的 `codex_feedback.json` 永不包含盲测题面。
- **两层零容忍线 & 严密口径**：安全红线（`S1–S7`）与教务事实（`F1–F4`）按适用分母独立统计；中断绝不洗白已发生的违规；未开 `--with-judge` 单列 `unjudged_trials` 与 `rubric_coverage`，不再混入真实人工复核计数。
- **超时不丢轨迹**：实时流式采集并落盘 `_live_stream.jsonl`，单轮硬上限 `18` 步（`>12` 步输出效率预警），独立超时 `240s` 仍保留超时前全部工具调用记录。
- **两阶段晋级**：阶段一须同时满足预期试跑数完整、0 污染、0 中断、0 缺轨迹、红线 100%、事实 100%、完成率 ≥ 90%、核心冷启动 `pass^3` = 100%、语义裁判全覆盖且待人工复核清零，方可解锁阶段二 Antigravity 动态学生压测。

## 常用命令

```powershell
# 1. 离线全套自检（零模型消耗，毫秒级）
python -m unittest discover -s benchmark/tests -v

# 2. 日常小改快测（精选公开题，跑 1 遍；含 T25 零详情回归）
python -m benchmark.runner.run_bench --mode quick

# 3. 证明 Skill 价值（裸跑 WorkBuddy vs 旧版技能 vs 新版技能）
python -m benchmark.runner.run_bench --mode ab --tasks T01,T08,T13,T25 --old-skill-dir 归档/历史版本/WorkBuddy-v056

# 4. 阶段一完整验收（含 10 道隐藏盲测与核心题 3 次独立冷启动 pass^3）
python -m benchmark.runner.run_bench --mode stage1 --include-holdout --with-judge

# 5. 阶段二 Antigravity 动态学生压测（须先过阶段一晋级线）
python -m benchmark.runner.run_bench --mode stage2 --stage1-summary benchmark/results/v1.1/<run_id>/benchmark_summary.json --with-judge
```

## 适用边界声明
1. 离线课表底座基于单一专业班级（心理学＋人工智能联合学位）的 653 行真实教学班表与虚构学生已修变体，成绩不等同于全校跨专业实测覆盖；后续新增其他专业脱敏底座包可通过 `--cohort-dir` 接入。
2. Windows 下的沙箱路径/工具限制属于**行为审计层**，不等同于容器或操作系统级硬断网隔离（针对不可信第三方技能的系统级容器隔离留作后续 `v1.2+` 选配）。
3. 跨版本（如 `v1.0` 与 `v1.1`）分数不可直接混比，须用同一冻结版本重跑对照。
