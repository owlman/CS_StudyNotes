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


def _rounds():
    return metrics.load_rounds(DATA)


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


def test_test_pass_rate_uses_last_round_only():
    rounds = _rounds()
    assert metrics.test_pass_rate(rounds) == 1.0
    # 用例数逐轮扩充，跨轮不可比
    totals = [int(r["tests_total"]) for r in rounds if r["tests_total"] > 0]
    assert totals == sorted(totals)
    assert totals[0] == 44 and totals[-1] == 86


def test_introduced_defects_total_is_one():
    rounds = _rounds()
    assert metrics.introduced_defects(rounds) == 1


def test_rollback_cost_reports_commits_and_clean_build():
    rounds = _rounds()
    cost = metrics.rollback_cost(rounds)
    assert cost["commits"] == 44, cost
    assert cost["clean_build_seconds"] == 12


def test_benefit_ratio_keeps_both_measurements():
    rounds = _rounds()
    ratio = metrics.benefit_ratio(rounds)
    # 早期测法 62 倍，第 14 轮测法 140 倍，取更大的那个
    assert 139 < ratio < 141, ratio


def test_no_falsification_condition_is_triggered():
    rounds = _rounds()
    triggered = metrics.check_falsification(rounds)
    assert triggered == [], triggered


def test_falsification_triggers_when_completion_drops():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[-1] = dict(broken[-1], tasks_done=10)
    triggered = metrics.check_falsification(broken)
    assert any("闭环率" in t for t in triggered), triggered


def test_falsification_triggers_on_round_five_regression():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[4] = dict(broken[4], tests_passed=40)
    triggered = metrics.check_falsification(broken)
    assert any("第 5 轮" in t for t in triggered), triggered


def test_falsification_triggers_on_defect_overflow():
    rounds = _rounds()
    broken = [dict(r) for r in rounds]
    broken[2] = dict(broken[2], new_defects=100, changed_lines=10)
    triggered = metrics.check_falsification(broken)
    assert any("新增 bug" in t for t in triggered), triggered


def test_compute_all_covers_six_metrics():
    rounds = _rounds()
    result = metrics.compute_all(rounds)
    assert set(result) == set(metrics.METRIC_NAMES)
    assert len(metrics.METRIC_NAMES) == 6


def test_data_file_is_valid_json():
    with open(DATA, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["project"] == "owlman/Tetris"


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
