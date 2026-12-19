# BNU-CourseSelect

北师大选课辅助 Skill 与端到端 Agent Benchmark。当前 Skill **0.6.13（Windows 直连内测）**，非学校官方工具，不支持 WebVPN，不代登或代选。[内测安装、变更与验证范围](RELEASE-0.6.13.md)。

下方 Benchmark 数据为此前公开开发快照（Skill **0.5.10** / Benchmark **v1.1.1**）。0.6.13 的真机采集及排课实测不等于重跑该 Benchmark。

## 项目结构
- [bnu-courses/SKILL.md](bnu-courses/SKILL.md)：Skill、授权边界、只读采集与本地课表规划；不代登、不代选、不写入教务系统。
- [benchmark/README.md](benchmark/README.md)：评测方法、公开题、基线、评分、运行与晋级门槛。
- [benchmark/ITERATION_LOG.md](benchmark/ITERATION_LOG.md)：真实迭代数据与失败记录。
- [benchmark/CHANGELOG.md](benchmark/CHANGELOG.md)：评测器变更及原因。
- [HANDOFF.md](HANDOFF.md)：Skill 迭代过程、修复、验证与剩余问题。
- 测试/：代码级回归测试；pack.py：打包工具。

## 阶段性结果
- v1.1 五道公开题 A/B：裸跑 3/5，旧 Skill 0.5.6 为 5/5，0.5.8 为 5/5；平均耗时 70.88s / 36.32s / 31.03s。
- v1.1 / runner 1.1.1，0.5.9 的十道公开快测 10/10；未开启语义裁判，不能视为最终验收。
- v1.1.1，0.5.10 修复凭据安全提示后，T09 开启语义裁判复测 1/1。全量盲测、阶段二及跨专业覆盖仍未完成。

## 复现与边界
在项目根目录运行 `python -m unittest discover -s benchmark/tests -v` 进行 Benchmark 离线单测。实际端到端运行需要本机支持的 Agent 宿主、桥接配置和脱敏的本地课程底座，详见 benchmark 文档。第三方组件保留原许可证；项目采用 MIT License。

公开版本不包含本人实测、私人盲测、原始对话/工具轨迹、真实个人课程表、账号凭据、历史安装目录或私有课程底座。benchmark/results 仅发布公开试跑的汇总与 manifest（本机目录字段已脱敏），不代表原始日志已经公开。不同冻结版本不得直接比较；真实结果以对应 run_id 和哈希为准。
