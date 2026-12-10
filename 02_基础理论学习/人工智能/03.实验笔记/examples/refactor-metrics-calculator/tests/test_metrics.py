# -*- coding: utf-8 -*-
"""配套工程的单元测试：python tests/test_metrics.py（不依赖 pytest）。"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import metrics  # noqa: E402

DATA = os.path.join(ROOT, "data", "rounds.json")


def _experiment():
    return metrics.load_experiment(DATA)


def _rounds():
    return _experiment()["rounds"]


def _meta():
    return metrics.meta_of(_experiment())


def test_load_rounds_returns_14_rounds():
    rounds = _rounds()
    assert len(rounds) == 14, "实验期应有 14 轮"
    assert rounds[0]["round"] == 1
    assert rounds[-1]["round"] == 14


def test_task_completion_counts_done_over_total():
    rounds = _rounds()
    rate = metrics.task_completion(rounds)
    # 38 项待办里完成 37 项（第 13 项音效未做）
    assert 0.97 < rate < 0.98, rate


def test_human_intervention_is_ratio_not_raw_count():
    rounds = _rounds()
    ratio = metrics.human_intervention(rounds)
    assert 0 < ratio < 1.0, ratio
    # 单轮介入次数不超过 5 次
    assert max(int(r["human_interventions"]) for r in rounds) <= 5
    # 14 轮合计 12 次介入
    assert sum(int(r["human_interventions"]) for r in rounds) == 12


def test_per_round_task_counts_has_two_calibers():
    rounds = _rounds()
    # 条目口径：tasks_done 是累计值，逐轮差分
    item_counts = metrics.per_round_task_counts(rounds, "tasks_done")
    assert sum(item_counts) == 37, item_counts
    # 待办编号口径：对应正文表 5，逐轮合计 39 项
    todo_counts = metrics.per_round_task_counts(rounds, "todo_items")
    assert sum(todo_counts) == 39, todo_counts


def test_test_pass_rate_uses_last_round_only():
    rounds = _rounds()
    assert metrics.test_pass_rate(rounds) == 1.0
    # 用例数逐轮扩充，跨轮不可比
    totals = [int(r["tests_total"]) for r in rounds if r["tests_total"] > 0]
    assert totals == sorted(totals)
    assert totals[0] == 44 and totals[-1] == 86


def test_introduced_defects_total_is_five():
    rounds = _rounds()
    assert metrics.introduced_defects(rounds) == 5
    # 按发现轮次记录：第 9 轮 1 处、第 13 轮 2 处、第 14 轮 2 处
    by_round = {int(r["round"]): int(r["new_defects"]) for r in rounds}
    assert by_round[9] == 1 and by_round[13] == 2 and by_round[14] == 2, by_round


def test_rollback_cost_reports_commits_and_clean_build():
    rounds = _rounds()
    cost = metrics.rollback_cost(rounds, _meta())
    # 仓库累计 44 个提交，其中 4 个是实验前的基线提交
    assert cost["commits"] == 44, cost
    assert cost["baseline_commits"] == 4, cost
    assert cost["experiment_commits"] == 40, cost
    assert cost["clean_build_seconds"] == 12


def test_benefit_ratio_keeps_both_measurements():
    rounds = _rounds()
    ratio = metrics.benefit_ratio(rounds)
    # 早期测法 62 倍，第 14 轮测法 140 倍，取更大的那个
    assert 139 < ratio < 141, ratio


def test_only_per_round_intervention_rule_is_triggered():
    """表 7 的单轮 1/3 口径被数据触发，其余判定线未触发。

    这是本仓库最重要的一条断言：它把「本次实验在人工干预频率这一项
    没过关」这个结论钉死，防止以后有人悄悄改判定线让它变成通过。
    """
    rounds = _rounds()
    triggered = metrics.check_falsification(rounds, _meta())
    assert len(triggered) == 1, triggered
    assert "三分之一" in triggered[0], triggered


def test_falsification_triggers_when_completion_drops():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[-1] = dict(broken[-1], tasks_done=10)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("闭环率" in t for t in triggered), triggered


def test_falsification_triggers_on_round_five_regression():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[4] = dict(broken[4], tests_passed=40)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("第 5 轮" in t for t in triggered), triggered


def test_falsification_triggers_on_defect_overflow():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[2] = dict(broken[2], new_defects=100, changed_lines=10)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("新增 bug" in t for t in triggered), triggered


def test_falsification_triggers_on_unrollbackable_change():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[6] = dict(broken[6], rollback_failures=1)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("无法回滚" in t for t in triggered), triggered


def test_falsification_triggers_when_self_score_not_above_baseline():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[12] = dict(broken[12], self_score=5.2)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("自评" in t for t in triggered), triggered


def test_falsification_triggers_on_author_wrote_core():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[3] = dict(broken[3], author_wrote_core=True)
    broken[4] = dict(broken[4], author_wrote_core=True)
    triggered = metrics.check_falsification(broken, _meta())
    assert any("代写核心实现" in t for t in triggered), triggered


def test_compute_all_covers_six_metrics():
    rounds = _rounds()
    result = metrics.compute_all(rounds, _meta())
    assert set(result) == set(metrics.METRIC_NAMES)
    assert len(metrics.METRIC_NAMES) == 6


def test_every_falsification_rule_is_implemented():
    """表 7 的每条判定线都要有对应实现，不能只写一半。"""
    source = open(os.path.join(ROOT, "metrics.py"), encoding="utf-8").read()
    for key, text in metrics.FALSIFICATION_RULES:
        assert key in source, "判定线 %s（%s）在 metrics.py 里找不到对应实现" % (key, text)


def test_data_file_is_valid_json():
    with open(DATA, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["project"] == "owlman/Tetris"
    assert data["baseline_commits"] == 4
    assert data["baseline_self_score"] == 5.7


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS %s" % fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL %s: %s" % (fn.__name__, e))
    print("%d passed, %d failed" % (len(fns) - failed, failed))
    raise SystemExit(1 if failed else 0)
