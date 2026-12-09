#!/usr/bin/env python3
"""工程自检（离线）：校验 `results/` 里的原始记录与 README 的实测基线是否对得上。

为什么需要它：
本工程的「结论」全都来自 `results/*.json` 里的实测数字，而这些数字又被手抄进了
README 的基线表格。人工同步迟早会漂 —— 改了 JSON 没改表格（或反过来），
读者按 README 复算就会得到不一样的数。这个测试把「文档 ↔ 原始数据」锁在一起。

它不需要 GPU / NPU / Ollama 服务，纯离线跑：
    .venv\\Scripts\\python.exe -m pytest -q test_results_integrity.py

覆盖四件事：
1. `results/*.json` 的结构与内部数值自洽（`tok_per_s` ≈ `tokens / seconds`）；
2. `results/history.jsonl` 每行都是合法 JSON 且字段齐全；
3. README 两套实测基线（OpenVINO 三设备 / Ollama 两模式）能用原始记录复算出来；
4. 两个 bench 脚本的 CLI 参数仍然可用（`--help` 返回 0）。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
README = ROOT / "README.md"

# README「实测基线」表里写死的数值 → 对应的原始记录文件
# OpenVINO 侧：Qwen2.5-1.5B-int4-ov，--runs 3 --warmups 1 --max-tokens 128，两次独立复测
OV_BASELINE = {
    "ov-20261116-122314.json": {"GPU": 57.61, "CPU": 46.45, "NPU": 24.52},
    "ov-20261116-122744.json": {"GPU": 59.73, "CPU": 47.31, "NPU": 24.83},
}
# Ollama 侧：qwen3:8b（64 token × 2 轮 / 128 token × 3 轮）与 qwen3-coder:30b（128 token × 3 轮）
OLLAMA_BASELINE = {
    "ollama-20261115-140953.json": {"cpu": 9.66, "igpu": 13.91},
    "ollama-20261116-122647.json": {"cpu": 10.30, "igpu": 18.61},
    "ollama-20261116-122915.json": {"cpu": 9.74, "igpu": 18.71},
    "ollama-20261208-134830.json": {"cpu": 17.90, "igpu": 27.79},
}


def _load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def _ov_files():
    return sorted(RESULTS.glob("ov-*.json"))


def _ollama_files():
    return sorted(RESULTS.glob("ollama-*.json"))


# ---------------------------------------------------------------- 1. 结构与数值自洽
@pytest.mark.parametrize("path", _ov_files(), ids=lambda p: p.name)
def test_ov_result_schema(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("timestamp", "engine", "model", "max_tokens", "env", "results"):
        assert key in data, f"{path.name} 缺顶层字段 {key}"
    assert data["results"], f"{path.name} 没有结果记录"
    for item in data["results"]:
        assert item["device"] in ("CPU", "GPU", "NPU")
        assert len(item["runs"]) >= 1
        for run in item["runs"]:
            assert run["tokens"] > 0 and run["seconds"] > 0
            # tok_per_s 应与 tokens / seconds 基本吻合（脚本统计口径留了一点余量）
            expect = run["tokens"] / run["seconds"]
            assert abs(run["tok_per_s"] - expect) / run["tok_per_s"] < 0.02, (
                f"{path.name} {item['device']} 第 {run['run']} 轮 tok_per_s 与 tokens/seconds 不符"
            )
        avg = sum(r["tok_per_s"] for r in item["runs"]) / len(item["runs"])
        assert abs(item["avg_tok_per_s"] - avg) < 0.01, f"{path.name} {item['device']} 均值不符"


@pytest.mark.parametrize("path", _ollama_files(), ids=lambda p: p.name)
def test_ollama_result_schema(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("timestamp", "model", "max_tokens", "env", "results"):
        assert key in data, f"{path.name} 缺顶层字段 {key}"
    for item in data["results"]:
        assert item["mode"] in ("cpu", "igpu")
        assert len(item["runs"]) >= 1
        for run in item["runs"]:
            assert run["output_tokens"] > 0
            assert run["gen_tok_per_s"] > 0
        avg = sum(r["gen_tok_per_s"] for r in item["runs"]) / len(item["runs"])
        assert abs(item["avg_gen_tok_per_s"] - avg) < 0.01, f"{path.name} {item['mode']} 均值不符"


def test_history_jsonl_is_valid() -> None:
    lines = (RESULTS / "history.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines, "history.jsonl 是空的"
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"history.jsonl 第 {i} 行不是合法 JSON：{exc}") from exc
        assert {"ts", "engine", "model", "results"} <= set(rec), f"history.jsonl 第 {i} 行字段不全"


# ---------------------------------------------------------------- 2. README ↔ 原始数据
@pytest.mark.parametrize("name,expected", sorted(OV_BASELINE.items()))
def test_ov_baseline_matches_readme(name: str, expected: dict) -> None:
    data = _load(name)
    by_device = {item["device"]: item["avg_tok_per_s"] for item in data["results"]}
    for device, want in expected.items():
        assert device in by_device, f"{name} 里没有 {device} 的结果"
        assert round(by_device[device], 2) == want, (
            f"{name} 的 {device} 均值是 {by_device[device]:.3f}，README 写的是 {want}"
        )


@pytest.mark.parametrize("name,expected", sorted(OLLAMA_BASELINE.items()))
def test_ollama_baseline_matches_readme(name: str, expected: dict) -> None:
    data = _load(name)
    by_mode = {item["mode"]: item["avg_gen_tok_per_s"] for item in data["results"]}
    for mode, want in expected.items():
        assert mode in by_mode, f"{name} 里没有 {mode} 的结果"
        assert round(by_mode[mode], 2) == want, (
            f"{name} 的 {mode} 均值是 {by_mode[mode]:.3f}，README 写的是 {want}"
        )


def test_readme_keeps_the_same_numbers() -> None:
    """README 表格里的关键数字也锁住 —— 防止只改 JSON 不改文档（或反之）。"""
    text = README.read_text(encoding="utf-8")
    for frag in (
        "57.61 / 59.73",   # OpenVINO GPU 两次复测
        "46.45 / 47.31",   # OpenVINO CPU 两次复测
        "24.52 / 24.83",   # OpenVINO NPU 两次复测
        "9.74 / 10.30",    # Ollama CPU（128 token × 3 轮）
        "18.61 / 18.71",   # Ollama iGPU（128 token × 3 轮）
        "13.91",           # Ollama iGPU（64 token × 2 轮）
        "27.79",           # Ollama qwen3-coder:30b iGPU
    ):
        assert frag in text, f"README 里找不到实测基线片段：{frag}"


def test_history_baseline_matches_readme() -> None:
    """README「B. OpenVINO/Qwen3-1.7B-int4-ov」一节的数据来自 history.jsonl 首行。"""
    first = json.loads((RESULTS / "history.jsonl").read_text(encoding="utf-8").splitlines()[0])
    by_device = {item["device"]: item["avg_tok_per_s"] for item in first["results"]}
    assert round(by_device["CPU"], 2) == 38.95
    assert round(by_device["GPU"], 2) == 54.83


# ---------------------------------------------------------------- 3. CLI 仍可用
@pytest.mark.parametrize("script,flag", [("ov_bench.py", "--device"), ("ollama_bench.py", "--mode")])
def test_bench_script_cli_is_intact(script: str, flag: str) -> None:
    path = ROOT / script
    assert path.exists(), f"缺少脚本 {script}"
    # 脚本内部把 stdout 重设为 UTF-8（Windows 控制台默认 GBK 会乱码），
    # 所以这里必须按 UTF-8 解码，否则父进程解码会直接抛 UnicodeDecodeError。
    proc = subprocess.run(
        [sys.executable, str(path), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, f"{script} --help 返回码 {proc.returncode}\n{proc.stderr[-500:]}"
    assert flag in proc.stdout, f"{script} --help 输出里没有 {flag}"
