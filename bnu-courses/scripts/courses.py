"""Local BNU course snapshot. No credentials, network or third-party modules."""
import argparse
import json
import os
import tempfile
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(f.name, path)


def replay(root):
    require((root / "captured").is_dir(), "缺少 captured 目录")
    catalog = read(root / "api_courses.json")["jhkc"]
    courses = {}
    for row in catalog:
        key = row["jxjhid"]
        require(key and key not in courses and row["kcdm"], "课程计划标识缺失或重复")
        courses[key] = dict(code=row["kcdm"], name=row["kcmc"], credit=row.get("zxf"),
                            category=row.get("kclbmc"), nature=row.get("kcsxmc"),
                            department=row.get("kkdwmc"), classes={})
    require(courses, "空课程目录")
    seen = {}
    for file in sorted((root / "captured").glob("*.txt")):
        payload = read(file)["data"]
        rows = payload["kclist"]
        if not rows:
            continue
        plan = rows[0]["jxjhid"]
        require(plan in courses, "存在其他课程目录的响应")
        course = courses[plan]
        groups = {}
        for row in rows:
            require(row["jxjhid"] == plan and row["kcdm"] == course["code"], "课程错配")
            cid = row["pkid"]
            require(cid and row["skbjdm"], "班号缺失")
            require(seen.setdefault(cid, plan) == plan, "班级归属冲突")
            group = groups.setdefault(cid, dict(code=row["skbjdm"], label=row.get("skbjmc"), meetings=[]))
            require(group["code"] == row["skbjdm"], "班号不一致")
            meeting = dict(time=row["cdmc"], teacher=row.get("jsxm"), form=row.get("skfsmc"),
                           weeks=row.get("zcxl"), weekday=row.get("zj"), periods=row.get("jcxl"))
            if meeting not in group["meetings"]:
                group["meetings"].append(meeting)
        require(not course["classes"] or course["classes"] == groups, "重复响应不一致，请核对批次")
        course["classes"] = groups
    data = snapshot(list(courses.values()), "local-replay")
    data.update(term=None, scope="本地历史目录，学期待核对")
    return data


def snapshot(courses, source):
    classes = [g for c in courses for g in c["classes"].values()]
    meetings = [m for g in classes for m in g["meetings"]]
    missing = [c["code"] for c in courses if not c["classes"]]
    counts = dict(courses=len(courses), classes=len(classes), meetings=len(meetings),
                  multiple=sum(len(g["meetings"]) > 1 for g in classes),
                  unscheduled=sum(not m["time"] or "不排时间" in m["time"] for m in meetings),
                  missing=len(missing))
    return dict(source=source, counts=counts, missing=missing, courses=courses)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = replay(args.source)
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    save(args.output / "courses.json", result)
    print(json.dumps(result["counts"]))
    return 2 if result["missing"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
