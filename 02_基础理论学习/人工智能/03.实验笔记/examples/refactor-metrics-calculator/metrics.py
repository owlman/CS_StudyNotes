# -*- coding: utf-8 -*-
"""配套工程：重构实验的六项指标复算器。

用法：
    python metrics.py data/rounds.json

它把《基于现有项目的重构实验》一文里的六项指标与表 7 的六条否证条件
变成可复算的代码，方便读者用自己的数据跑同一套口径，而不是只读结论。

`FALSIFICATION_RULES` 逐条写明每个判定对应正文的哪一条判定线，
改判定线时必须同步改这里，否则脚本与正文就不是同一套口径。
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

# 正文表 7 的六条否证条件与本脚本的检查项一一对应
FALSIFICATION_RULES = (
    ("task_completion", "任务完成率：最终闭环率低于 50%"),
    ("intervention_over_5", "人工干预频率：单轮中作者的直接介入超过 5 次"),
    ("intervention_per_round_third",
     "人工干预频率：单轮介入次数超过该轮 Agent 自主完成任务数的 1/3"),
    ("author_wrote_core", "人工干预频率：出现「连续两轮由作者代写核心实现」的情况"),
    ("round_five_regression", "验证通过率：到第 5 轮回归用例仍未全部通过过一次"),
    ("final_regression", "验证通过率：最终一轮回归用例未全部通过"),
    ("defects_over_changed_lines", "新增 bug 数：单轮新增的 bug 数超过该轮改动代码行数的 1/3"),
    ("unrollbackable", "回退成本：出现任一次「无法回滚」的改动"),
    ("benefit_ratio", "收益对比：到第 13 轮时，九维度自评未高于实验前的 5.7 分"),
)

DEFAULT_META = {"baseline_commits": 0, "baseline_self_score": 5.7}


def load_experiment(path):
    """读取实验记录，返回整个 dict（含顶层元数据与 rounds 列表）。"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    rounds = data["rounds"] if isinstance(data, dict) else data
    if not isinstance(rounds, list):
        raise ValueError("rounds 必须是列表")
    return data if isinstance(data, dict) else {"rounds": rounds}


def load_rounds(path):
    """读取轮次记录，返回 list of dict。"""
    return load_experiment(path)["rounds"]


def meta_of(experiment):
    """从实验记录里取出顶层元数据，缺省项用 DEFAULT_META 兜底。"""
    meta = dict(DEFAULT_META)
    if isinstance(experiment, dict):
        for key in DEFAULT_META:
            if key in experiment:
                meta[key] = experiment[key]
    return meta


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
    """人工干预频率（全程口径）：人工介入次数 / 自主完成任务数。

    介入次数统计「拍板 / 指出错误 / 兜底代写」三类人工动作；
    自主完成任务数是 Agent 独立完成的条目数（末轮累计值）。

    注意：这是**全程**口径，表 7 的判定线用的是**单轮**口径
    （见 intervention_per_round_report），两者不是一回事。
    """
    interventions = sum(int(r.get("human_interventions", 0)) for r in rounds)
    autonomous = int(rounds[-1].get("tasks_done", 0)) if rounds else 0
    if autonomous == 0:
        return float("inf")
    return interventions / autonomous


def per_round_task_counts(rounds, key="tasks_done"):
    """逐轮自主完成任务数。

    key="tasks_done"：条目口径 —— rounds.json 里 tasks_done 是累计值，取逐轮差分；
    key="todo_items"：待办编号口径 —— 直接取该轮落地的待办编号数（对应正文表 5）。
    """
    counts = []
    if key == "tasks_done":
        prev = 0
        for r in rounds:
            cur = int(r.get("tasks_done", 0))
            counts.append(cur - prev)
            prev = cur
    else:
        for r in rounds:
            counts.append(int(r.get(key, 0)))
    return counts


def intervention_per_round_report(rounds, key="tasks_done"):
    """逐轮比对：单轮介入次数是否超过该轮自主完成任务数的 1/3。

    返回 [(轮次, 介入次数, 该轮完成任务数), ...]，只含被触发的轮次。
    """
    counts = per_round_task_counts(rounds, key)
    hits = []
    for idx, r in enumerate(rounds):
        interventions = int(r.get("human_interventions", 0))
        done = counts[idx]
        if done > 0 and interventions > done / 3.0:
            hits.append((int(r.get("round", idx + 1)), interventions, done))
    return hits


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
    """新增 bug 数：所有轮次新增 bug 之和（不做任何美化）。

    口径：按缺陷的**发现轮次**记录，只统计十四轮重构引入的缺陷；
    实验前的闪烁修复环节另有 1 处当场自愈的缺陷，不进逐轮记录。
    """
    return sum(int(r.get("new_defects", 0)) for r in rounds)


def rollback_cost(rounds, meta=None):
    """回退成本：以 commit 为单位的回退粒度 + 干净 clone 构建耗时（秒）。

    commits 是仓库累计提交数，逐轮求和含实验前的基线提交；
    experiment_commits 扣掉基线后才是实验期的提交数。
    """
    meta = meta or {}
    commits = sum(int(r.get("commits", 0)) for r in rounds)
    baseline = int(meta.get("baseline_commits", 0))
    clean_build = max((float(r.get("clean_build_seconds", 0)) for r in rounds), default=0.0)
    return {
        "commits": commits,
        "baseline_commits": baseline,
        "experiment_commits": commits - baseline,
        "clean_build_seconds": clean_build,
    }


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


def compute_all(rounds, meta=None):
    """返回六项指标的计算结果（键名与 METRIC_NAMES 对应）。"""
    return {
        "task_completion": task_completion(rounds),
        "human_intervention": human_intervention(rounds),
        "test_pass_rate": test_pass_rate(rounds),
        "introduced_defects": introduced_defects(rounds),
        "rollback_cost": rollback_cost(rounds, meta),
        "benefit_ratio": benefit_ratio(rounds),
    }


def check_falsification(rounds, meta=None):
    """按正文的否证条件逐条检查，返回被触发的条件列表。

    判定线来自正文《实验分析》一节的「否证条件的补充与判定线」（表 7），
    这里是它的代码版本，逐条对应关系见 FALSIFICATION_RULES。
    """
    meta = meta or {}
    triggered = []
    m = compute_all(rounds, meta)

    if m["task_completion"] < 0.5:
        triggered.append("任务完成率：最终闭环率低于 50%")

    if any(int(r.get("human_interventions", 0)) > 5 for r in rounds):
        triggered.append("人工干预频率：存在单轮作者直接介入超过 5 次的轮次")

    hits_item = intervention_per_round_report(rounds, "tasks_done")
    hits_todo = intervention_per_round_report(rounds, "todo_items")
    if hits_item:
        detail = "、".join("第 %d 轮（%d 次 / %d 项）" % h for h in hits_item)
        extra = ""
        if hits_todo:
            extra = "；按待办编号口径则为 " + "、".join("第 %d 轮" % h[0] for h in hits_todo)
        triggered.append(
            "人工干预频率：存在单轮介入次数超过该轮自主完成任务数三分之一的轮次 —— "
            "按条目口径为 " + detail + extra
        )

    if any(
        rounds[i].get("author_wrote_core") and rounds[i + 1].get("author_wrote_core")
        for i in range(len(rounds) - 1)
    ):
        triggered.append("人工干预频率：出现连续两轮由作者代写核心实现的情况")

    fifth = rounds[4] if len(rounds) >= 5 else None
    if fifth is not None:
        if int(fifth.get("tests_passed", 0)) != int(fifth.get("tests_total", 0)):
            triggered.append("验证通过率：第 5 轮回归未全部通过")

    for r in rounds:
        changed = int(r.get("changed_lines", 0))
        defects = int(r.get("new_defects", 0))
        if changed > 0 and defects > changed / 3.0:
            triggered.append("新增 bug 数：存在单轮新增 bug 数超过改动代码行数三分之一的轮次")
            break

    if sum(int(r.get("rollback_failures", 0)) for r in rounds) > 0:
        triggered.append("回退成本：出现过无法回滚的改动")

    if m["test_pass_rate"] < 1.0:
        triggered.append("验证通过率：最终一轮回归未全部通过")

    baseline_score = float(meta.get("baseline_self_score", DEFAULT_META["baseline_self_score"]))
    if len(rounds) >= 13:
        score = rounds[12].get("self_score")
        if score is not None and float(score) <= baseline_score:
            triggered.append("收益对比：第 13 轮九维度自评未高于实验前的 %.1f 分" % baseline_score)

    return triggered


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    experiment = load_experiment(argv[1])
    rounds = experiment["rounds"] if isinstance(experiment, dict) else experiment
    meta = meta_of(experiment)
    result = compute_all(rounds, meta)
    print("六项指标：")
    for k in METRIC_NAMES:
        print("  %-22s %s" % (k, result[k]))
    triggered = check_falsification(rounds, meta)
    print("否证条件：")
    if triggered:
        for t in triggered:
            print("  [触发] %s" % t)
    else:
        print("  六条均未触发")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
