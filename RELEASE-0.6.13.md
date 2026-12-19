## 0.6.13 直连内测
面向北京师范大学海淀校区本科生。学生自主开发，羽涅科技维护，非学校官方工具。

- 在 WorkBuddy 的技能管理中导入 `bnu-courses-0.6.13-market.zip`；该 ZIP 是本地导入包，不表示已上架官方市场。学号、密码和验证码只在学校登录页本人填写，不要发给任何助手。
- 登录并进入选课列表后，Skill 只读采集各门课及教学班详情，再按你的偏好试排。它不会替你选课、收藏、退课或提交。
- 本版只支持直连，不支持校外 WebVPN。直连失败请停止重试，或提供本地已有的课程材料走离线流程。
- 修正了班级详情续行遗漏：当同一班的时间、周次、教师或地点分多行显示，采集保留各时间段，不把空白重复字段当成缺数据。
- 真机验收：Windows WorkBuddy 5.13.2 从教务直连采集 171/171 门课程、351 个教学班、712 条上课安排，详情零缺失；同一批真实数据和合成培养方案/已修记录/偏好在本地生成了 9 门、14.25 学分的草案。独立复核未发现时段冲突或禁排时段违规。
- 验收范围：一次直连端到端实测，不代表 0.6.13 重跑了旧的 41 轮 Benchmark，也不证明 WebVPN 或所有专业、环境兼容。合成培养方案的毕业总学分未作学校规则确认。
- 反馈：https://v.wjx.cn/vm/O6By8Dt.aspx。报告问题只需提供版本、直连环境、卡在哪一步及脱敏错误，不要附学号、课表截图或登录信息。

EN: An unofficial course-planning skill for Haidian-campus undergraduates at Beijing Normal University. It reads course and teaching-section information after you sign in yourself and builds a sample schedule locally. It does not enroll in, favorite, drop, or submit courses. This beta supports direct access only; campus WebVPN is not supported.
