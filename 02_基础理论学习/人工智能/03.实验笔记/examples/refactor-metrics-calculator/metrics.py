# -*- coding: utf-8 -*-
"""配套工程：重构实验的六项指标复算器。

用法：
    python metrics.py data/rounds.json

它把《基于现有项目的重构实验》一文里的六项指标变成可复算的代码，
方便读者用自己的数据跑同一套口径，而不是只读结论。
"""

from __future__ import annotations

import json
import sys

METRIC_NAMES = (
    "task_completion",
    "human_intervention",
    "test_pass_rate",
    "introduced_defects",
    "rollback_cost",
    "benefit_ratio",
)


def load_rounds(path):
    """读取轮次记录，返回 list of dict。"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    rounds = data["rounds"] if isinstance(data, dict) else data
    if not isinstance(rounds, list):
        raise ValueError("rounds 必须是列表")
    return rounds


def task_completion(rounds):
    """任务完成率：末轮累计完成条目数 / 待办总条目数。

    轮次记录里的 tasks_done 是累计值，tasks_total 只在最后一轮给出，
    因此取末轮的两个数，而不是把各轮相加。
    """
    if not rounds:
        return 0.0
    last = rounds[-1]
    total = int(last.get("tasks_total", 0))
    done = int(last.get("tasks_done", 0))
    if total == 0:
        return 0.0
    return done / total


def human_intervention(rounds):
    """人工干预频率：人工介入次数 / 自主完成任务数。

    介入次数统计「拍板 / 指出错误 / 兜底代写」三类人工动作；
    自主完成任务数是 Agent 独立完成的条目数。
    """
    interventions = sum(int(r.get("human_interventions", 0)) for r in rounds)
    autonomous = int(rounds[-1].get("tasks_done", 0)) if rounds else 0
    if autonomous == 0:
        return float("inf")
    return interventions / autonomous


def test_pass_rate(rounds):
    """验证通过率：最后一个轮次的通过数 / 该轮用例总数。

    只取最后一轮是有意为之：用例集会随实验扩充，跨轮直接相比不可比，
    这一条与正文《适用范围》里的声明一致。
    """
    if not rounds:
        return 0.0
    last = rounds[-1]
    total = int(last.get("tests_total", 0))
    if total == 0:
        return 0.0
    return int(last.get("tests_passed", 0)) / total


def introduced_defects(rounds):
    """新增 bug 数：所有轮次新增 bug 之和（不做任何美化）。"""
    return sum(int(r.get("new_defects", 0)) for r in rounds)


def rollback_cost(rounds):
    """回退成本：以 commit 为单位的回退粒度 + 干净 clone 构建耗时（秒）。"""
    commits = sum(int(r.get("commits", 0)) for r in rounds)
    clean_build = max((float(r.get("clean_build_seconds", 0)) for r in rounds), default=0.0)
    return {"commits": commits, "clean_build_seconds": clean_build}


def benefit_ratio(rounds):
    """收益对比：脏矩形重绘相对全量重绘的加速倍数。"""
    best = None
    for r in rounds:
        full = float(r.get("full_repaint_ms", 0) or 0)
        dirty = float(r.get("dirty_repaint_ms", 0) or 0)
        if full > 0 and dirty > 0:
            ratio = full / dirty
            best = ratio if best is None else max(best, ratio)
    return best or 0.0


def compute_all(rounds):
    """返回六项指标的计算结果（键名与 METRIC_NAMES 对应）。"""
    return {
        "task_completion": task_completion(rounds),
        "human_intervention": human_intervention(rounds),
        "test_pass_rate": test_pass_rate(rounds),
        "introduced_defects": introduced_defects(rounds),
        "rollback_cost": rollback_cost(rounds),
        "benefit_ratio": benefit_ratio(rounds),
    }


def check_falsification(rounds):
    """按正文的否证条件逐条检查，返回被触发的条件列表。

    判定线来自《实验分析》一节的「否证条件补充」（表 4），这里是它的代码版本。
    """
    triggered = []
    m = compute_all(rounds)

    if m["task_completion"] < 0.5:
        triggered.append("闭环率低于 50%")

    single_round = [r for r in rounds if int(r.get("human_interventions", 0)) > 5]
    if single_round:
        triggered.append("存在单轮人工介入超过 5 次的轮次")
    if m["human_intervention"] > 1.0 / 3.0:
        triggered.append("人工介入频率超过自主完成任务数的三分之一")

    fifth = rounds[4] if len(rounds) >= 5 else None
    if fifth is not None:
        if int(fifth.get("tests_passed", 0)) != int(fifth.get("tests_total", 0)):
            triggered.append("第 5 轮回归未全部通过")

    for r in rounds:
        changed = int(r.get("changed_lines", 0))
        defects = int(r.get("new_defects", 0))
        if changed > 0 and defects > changed / 3.0:
            triggered.append("存在单轮新增 bug 数超过改动代码行数三分之一的轮次")
            break

    if m["introduced_defects"] > 0 and not m["rollback_cost"]["commits"]:
        triggered.append("出现过无法回滚的改动")

    if m["test_pass_rate"] < 1.0:
        triggered.append("最终回归未全通过")

    return triggered


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    rounds = load_rounds(argv[1])
    result = compute_all(rounds)
    print("六项指标：")
    for k in METRIC_NAMES:
        print("  %-22s %s" % (k, result[k]))
    triggered = check_falsification(rounds)
    print("否证条件：")
    if triggered:
        for t in triggered:
            print("  [触发] %s" % t)
    else:
        print("  六条均未触发")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
