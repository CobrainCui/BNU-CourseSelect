# 输入契约
所有任务只在指定路径上运行。跨专业、年级按本人方案设定，不沿用别人的模块。课程号、班号用字符串，保留开头的零。

- RUN import "文件.xlsx" "新目录" 支持 classes/courses 与 教学班详情/课程总表/教学大纲全文，或对应 CSV。未识别表头先按教学班逐行转录，不能凭空补齐。时间例 1-8周 一[3-4节]，多段拆多行，整班合并判冲突。
- RUN plan "方案.pdf" "教学班.xlsx" "已修.csv" "规则与偏好.json" "新输出目录" [--old "旧结果/result.json"] 支持在末尾加 `--old`（或直接传位置参数）复用本地缓存。
- RUN draft "方案.pdf" "教学班.xlsx" "新输出目录" (--history "已修.csv" | --assume-through N) [--semester M] [--blocked "1-18周 三[5-8节]"] [--soft ...] [--dislike 早八] [--max-credits 18] [--old "旧结果/result.json"]。缺规则 JSON 时一步生成草案骨架并输出 draft-profile.json/schedule.md/reply.md/result.json；--assume-through 仅排除第 1..N 学期明确标为定向数字的必修课，不计入真实已修且不核销毕业总分。
- RUN extract "方案.pdf" "新目录" 可再传扫描坐标 JSON。无文字层先查看定位图。按页配置 {"4":{"header_top":0.08,"body_top":0.15,"body_end":0.92,"rows":36,"boundaries":[0.40,0.45,0.5,0.55,0.6,0.65,0.7,0.75,0.8]}}。坐标为页面比例，示例不可照抄。200dpi 切片后本地逐片核对。非等高表须另按真实行界核对。手工校订副本格式 {"total":10,"records":[{"code":"ABC01","name":"样例","credit":2,"category":"专业必修课","module":"基础","page":1,"windows":{"2":{"type":"定向数字","value":"2"}}}],"issues":[]}。弹性打勾用 √。不要把周学时当学分。
- 已修文件含 课程代码、课程名称、学分、学期、状态（已修/在修）。学期用从入学起算的序号。JSON 为对象数组，code/name/credit/semester/status，状态 done/taking。字段不清保留待核实。成绩、姓名、学号均不需要。
- 规则与偏好文件示意，字段值要按每份方案重建。targets 是互不重复的叶子模块下限；不要再加父模块。subtotals 用于核对小计。split 只在方案明确给出课程组对应关系时使用。按代码限定 module、name、credit、semester，不得跨模块随意抵扣。
~~~json
{"semester":4,"targets":{"基础":8,"专业选修":2},"subtotals":{"专业":{"total":10,"modules":["基础","专业选修"]}},"guide":[6,10],"max_credits":8,"required":[],"blocked":["1-16周 一[1-2节]"],"soft":["1-16周 五[9-10节]"],"prefer":[],"avoid_tags":[],"dislike":["早八"],"reach":[],"backup":[],"exclude":[],"lock":[],"cross":[],"approval_modules":[],"approved":[],"uncertainties":[],"split":{},"review":{},"syllabus":{}}
~~~
- required 必修补充，prefer 排序，reach 冲刺，backup 平替，cross 未开放，approved 已审批，均为课程代码数组。approval_modules 为需审批模块。exclude 可填课程或班级代码，lock 仅完整班级代码。blocked 硬排除，soft 仅提示。avoid_tags 排除证据命中的属性，dislike 软偏好。review、syllabus 只填以课程号为键的客观考核段落。涉及背诵/内容重复须对照提供的大纲做比对。缺大纲不声称不存在某类考核。rules_confirmed 仅人工确认规则后设 true。
- 学分区间按冲刺全落空到全中计算；平替不叠加。时间按周次交集，分周互斥不冲突。网课同步与跨校区通勤另核对。对未完成必修，逐一核对 rejected 和各班具体时间。对后续定向候选必须核算剩余缺口，不能承诺一定开放。后续调课检查 delta 和 locked。
