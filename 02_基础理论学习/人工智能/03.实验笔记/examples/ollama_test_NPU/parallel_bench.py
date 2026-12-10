#!/usr/bin/env python3
"""Ollama 并发扩展性压测 —— 量化 `OLLAMA_NUM_PARALLEL` 对吞吐的实际影响。

为什么单独写一个脚本:
    `ollama_bench.py` 测的是「单个请求在 CPU / iGPU 上能跑多快」，
    而 `OLLAMA_NUM_PARALLEL` 改的是**服务端同时处理几个请求**，
    这两者必须分别在各自的实例上测：`OLLAMA_NUM_PARALLEL` 只在 serve 启动时生效，
    运行期无法切换，所以每个档位都要重启一次隔离实例。

三个测量口径:
    1. 单请求 tok/s   —— 并发 1 时的 decode 吞吐（`eval_count / eval_duration`）
    2. 聚合 tok/s     —— N 个请求同时发出时，总输出 token ÷ 墙钟时间
    3. 排队比         —— 并发数 > NUM_PARALLEL 时的总耗时 ÷ 单请求耗时，
                         用来验证「排队制」而不是「抢占制」

每档都会记录 `size_vram`: 这是判断 iGPU 档位**是否真的把权重搬进了显存**的唯一硬证据。
如果 `size_vram` 为 0 却仍然跑在 igpu 实例上，说明 Vulkan 后端没真正生效，
那一档的数字应视为无效（会静默退化成 CPU 后端）。

用法示例:
    python parallel_bench.py --model llama3.2:3b --rounds 2
    python parallel_bench.py --modes igpu --parallel-levels 1 2 4
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


# ---------------------------------------------------------------- venv 自举
# 本目录若存在 .venv，自动把自己重新执行到该解释器里（与 ollama_bench.py 一致）。
# 必须放在 import ollama_bench 之前：ollama_bench.py 在模块级会调用它自己的
# _ensure_venv()，而那个函数 execv 的是 **ollama_bench.py 自己**（用的是它的
# __file__）。若不先把 BENCH_IN_VENV 置 1，import 就会把整个进程替换成
# "ollama_bench.py + 本脚本的命令行参数"，于是报
# "unrecognized arguments: --modes ..."。
def _ensure_venv() -> None:
    if os.environ.get("BENCH_IN_VENV") == "1":
        return
    venv_py = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not venv_py.exists():
        return
    try:
        if Path(sys.executable).resolve() == venv_py.resolve():
            return
    except OSError:
        return
    os.environ["BENCH_IN_VENV"] = "1"
    sys.stderr.write(f"[venv] 已切换到项目虚拟环境: {venv_py}\n")
    sys.stderr.flush()
    sys.stdout.flush()
    os.execv(str(venv_py), [str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]])


_ensure_venv()

from ollama_bench import (  # noqa: E402
    MODES,
    find_models_dir,
    find_ollama,
    http_json,
    ps_info,
    unload,
    wait_ready,
)

RESULTS_DIR = HERE / "results"

DEFAULT_MODEL = "llama3.2:3b"
DEFAULT_PROMPT = "用一句话解释什么是 NPU（神经网络处理单元）。"


class Server:
    """带指定 NUM_PARALLEL 的隔离 ollama serve（用完即回收）。"""

    def __init__(self, exe: Path, port: int, mode: str, parallel: int,
                 context_length: int, models_dir: Path | None):
        self.exe = exe
        self.port = port
        self.mode = mode
        self.parallel = parallel
        self.context_length = context_length
        self.models_dir = models_dir
        self.proc: subprocess.Popen | None = None
        self.log_path = HERE / "logs" / f"parallel-{port}-{mode}-p{parallel}.log"

    def __enter__(self) -> "Server":
        env = os.environ.copy()
        env["OLLAMA_HOST"] = f"127.0.0.1:{self.port}"
        env["OLLAMA_IGPU_ENABLE"] = "1" if self.mode == "igpu" else "0"
        env["OLLAMA_NUM_PARALLEL"] = str(self.parallel)
        env["OLLAMA_CONTEXT_LENGTH"] = str(self.context_length)
        env.pop("ALL_PROXY", None)
        env.pop("all_proxy", None)
        if self.models_dir:
            env["OLLAMA_MODELS"] = str(self.models_dir)

        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open("w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(
            [str(self.exe), "serve"],
            stdout=self._log, stderr=subprocess.STDOUT,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        if not wait_ready(self.port, timeout=90):
            tail = "".join(self._log.readlines()[-8:])
            self.__exit__(None, None, None)
            raise RuntimeError(
                f"端口 {self.port} 的 serve 未就绪"
                f"（mode={self.mode}, NUM_PARALLEL={self.parallel}）\n"
                f"--- 日志尾部 ---\n{tail}")
        return self

    def __exit__(self, *exc) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        try:
            self._log.close()
        except Exception:
            pass


def ensure_model(port: int, model: str) -> None:
    """就绪后确认模型可见，避免后续 /api/generate 返回误解性的 404。"""
    import urllib.request

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags", timeout=15) as resp:
        tags = json.loads(resp.read().decode("utf-8"))
    names = {m.get("name") or m.get("model") for m in tags.get("models", [])}
    if model not in names:
        shown = ", ".join(sorted(n for n in names if n)) or "（空）"
        raise RuntimeError(
            f"serve 看不到模型 '{model}'。可用: {shown}\n"
            f"多半是 OLLAMA_MODELS 指错了目录。")


def generate_once(port: int, model: str, prompt: str,
                  num_predict: int, temperature: float = 0.0,
                  retries: int = 3) -> dict:
    """发一次生成请求。

    与 `ollama_bench.generate_once` 的差别只有两处，都为对齐正文表格的口径：
      - `temperature` 默认 0（`ollama_bench` 里固定 0.3，会引入采样噪声）
      - `num_ctx` 显式下发，与 `OLLAMA_CONTEXT_LENGTH` 保持一致

    带重试：Windows 上刚启动的实例偶发把连接直接掐掉
    （`ConnectionResetError: [WinError 10054]`），
    一次网络层抖动不应该让整档数据作废。
    """
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_predict": num_predict,
            "temperature": temperature,
            "num_ctx": context_length_of(port),
        },
    }
    url = f"http://127.0.0.1:{port}/api/generate"
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return http_json(url, payload)
        except (ConnectionError, OSError) as exc:
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"请求重试 {retries} 次仍失败: {last_exc}")


def context_length_of(port: int) -> int:
    """从运行中的 serve 读回实际生效的上下文长度（读不到就退回 4096）。"""
    try:
        for m in http_json(f"http://127.0.0.1:{port}/api/ps", timeout=10).get("models", []):
            if m.get("size_vram") is not None and m.get("model_info"):
                info = m["model_info"]
                for key in ("llama3.2.context_length", "llama.context_length",
                            "qwen3.context_length", "qwen2.context_length"):
                    if key in info:
                        return int(info[key])
    except Exception:
        pass
    return 4096


def measure_one(port: int, model: str, prompt: str, num_predict: int) -> dict:
    """发一个请求，返回该请求的 decode 吞吐与墙钟耗时。"""
    t0 = time.perf_counter()
    r = generate_once(port, model, prompt, num_predict)
    wall = time.perf_counter() - t0
    eval_count = r.get("eval_count", 0) or 0
    eval_ns = r.get("eval_duration", 0) or 0
    return {
        "output_tokens": eval_count,
        "decode_tok_per_s": (eval_count / (eval_ns / 1e9)) if eval_ns else 0.0,
        "wall_seconds": wall,
    }


def measure_concurrent(port: int, model: str, prompt: str,
                       num_predict: int, concurrency: int) -> dict:
    """并发发 `concurrency` 个请求，返回聚合吞吐与总墙钟。

    聚合 tok/s 用**各请求 decode 吞吐之和**，与单请求口径一致
    （`eval_count / eval_duration`）。
    端到端口径（总 token ÷ 总墙钟）另行记录为 `aggregate_e2e_tok_per_s`：
    它把 prefill 与调度开销算了进来，与 decode 吞吐不是一回事，
    两者混用会得出 “iGPU 并发扩展比只有 0.46×” 这种假象。
    """
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(
            lambda _: measure_one(port, model, prompt, num_predict),
            range(concurrency)))
    wall = time.perf_counter() - t0
    total_tokens = sum(r["output_tokens"] for r in results)
    decode_sum = sum(r["decode_tok_per_s"] for r in results)
    return {
        "concurrency": concurrency,
        "total_output_tokens": total_tokens,
        "aggregate_tok_per_s": decode_sum,
        "aggregate_e2e_tok_per_s": total_tokens / wall if wall else 0.0,
        "wall_seconds": wall,
        "per_request_decode_tok_per_s": [
            round(r["decode_tok_per_s"], 2) for r in results],
    }


def bench_level(exe: Path, port: int, mode: str, model: str, parallel: int,
                rounds: int, num_predict: int, prompt: str,
                context_length: int, models_dir) -> dict:
    """在 `OLLAMA_NUM_PARALLEL=parallel` 的隔离实例上跑完一组测量。"""
    label = MODES[mode]["label"]
    print(f"\n{'=' * 74}")
    print(f"[{mode}] NUM_PARALLEL={parallel} —— {label}（端口 {port}，"
          f"CONTEXT_LENGTH={context_length}）")
    print(f"{'=' * 74}")

    with Server(exe, port, mode, parallel, context_length, models_dir) as srv:
        ensure_model(port, model)
        unload(port, model)
        measure_one(port, model, prompt, num_predict)  # 预热，不计入结果

        mem = ps_info(port)
        print(f"[{mode}] size={mem['size_bytes'] / 2**30:.2f} GiB  "
              f"size_vram={mem['size_vram'] / 2**30:.2f} GiB  on_gpu={mem['on_gpu']}")

        singles, concurrents = [], []
        for r in range(rounds):
            s = measure_one(port, model, prompt, num_predict)
            singles.append(s)
            print(f"[{mode}] P={parallel} round{r + 1} 单请求: "
                  f"{s['output_tokens']} tok -> {s['decode_tok_per_s']:.2f} tok/s "
                  f"(wall {s['wall_seconds']:.2f}s)")

            c = measure_concurrent(port, model, prompt, num_predict, parallel)
            concurrents.append(c)
            print(f"[{mode}] P={parallel} round{r + 1} 并发{parallel}: "
                  f"聚合 {c['aggregate_tok_per_s']:.2f} tok/s（decode 之和）"
                  f" / 端到端 {c['aggregate_e2e_tok_per_s']:.2f} tok/s"
                  f"（总 {c['total_output_tokens']} tok / wall {c['wall_seconds']:.2f}s）")

        # 排队验证：并发数 = 4 × NUM_PARALLEL 时，总耗时应接近线性放大
        overload_conc = parallel * 4
        overload = measure_concurrent(port, model, prompt, num_predict, overload_conc)
        single_wall = statistics.fmean(s["wall_seconds"] for s in singles)
        print(f"[{mode}] P={parallel} 排队验证: 并发{overload_conc} 墙钟 "
              f"{overload['wall_seconds']:.2f}s = 单请求 {single_wall:.2f}s 的 "
              f"{overload['wall_seconds'] / single_wall:.2f} 倍")

        single_tps = [s["decode_tok_per_s"] for s in singles]
        agg_tps = [c["aggregate_tok_per_s"] for c in concurrents]
        agg_e2e = [c["aggregate_e2e_tok_per_s"] for c in concurrents]
        base_single = statistics.fmean(single_tps)

        return {
            "mode": mode,
            "label": label,
            "num_parallel": parallel,
            "context_length": context_length,
            "on_gpu": mem["on_gpu"],
            "size_gib": round(mem["size_bytes"] / 2**30, 2),
            "size_vram_gib": round(mem["size_vram"] / 2**30, 2),
            "single_decode_tok_per_s": [round(x, 2) for x in single_tps],
            "single_avg_tok_per_s": round(base_single, 2),
            "aggregate_tok_per_s": [round(x, 2) for x in agg_tps],
            "aggregate_avg_tok_per_s": round(statistics.fmean(agg_tps), 2),
            "aggregate_e2e_avg_tok_per_s": round(statistics.fmean(agg_e2e), 2),
            "speedup_vs_single": round(statistics.fmean(agg_tps) / base_single, 2)
            if base_single else 0.0,
            "overload": {
                "concurrency": overload_conc,
                "wall_seconds": round(overload["wall_seconds"], 2),
                "ratio_vs_single": round(overload["wall_seconds"] / single_wall, 2),
            },
            "rounds": rounds,
        }


def main() -> int:
    ap = argparse.ArgumentParser(description="Ollama NUM_PARALLEL 并发扩展性压测")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--modes", nargs="+", default=["cpu", "igpu"], choices=["cpu", "igpu"])
    ap.add_argument("--parallel-levels", nargs="+", type=int, default=[1, 2, 4])
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--max-tokens", type=int, default=128)
    ap.add_argument("--context-length", type=int, default=4096)
    ap.add_argument("--port", type=int, default=11500)
    ap.add_argument("--models-dir", default=None)
    ap.add_argument("--ollama", default=None)
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args()

    exe = Path(args.ollama) if args.ollama else find_ollama()
    models_dir = find_models_dir(args.models_dir)
    print(f"[ollama] {exe}")
    print(f"[models] OLLAMA_MODELS = {models_dir}")

    payload = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "engine": "ollama",
        "script": "parallel_bench.py",
        "model": args.model,
        "max_tokens": args.max_tokens,
        "prompt": args.prompt,
        "context_length": args.context_length,
        "results": [],
        "failures": [],
    }

    port = args.port
    for mode in args.modes:
        for parallel in args.parallel_levels:
            try:
                payload["results"].append(
                    bench_level(exe, port, mode, args.model, parallel,
                                args.rounds, args.max_tokens, args.prompt,
                                args.context_length, models_dir))
            except Exception as exc:  # noqa: BLE001
                msg = f"{type(exc).__name__}: {exc}"
                payload["failures"].append({
                    "mode": mode, "num_parallel": parallel, "error": msg})
                print(f"[error] {mode} P={parallel} 失败: {msg}")
            finally:
                port += 1

    print(f"\n{'=' * 74}\n汇总\n{'=' * 74}")
    print(f"{'后端':<8}{'P':>4}{'单请求 tok/s':>16}{'聚合 tok/s':>14}"
          f"{'端到端 tok/s':>14}{'扩展比':>10}{'size_vram':>12}")
    for r in payload["results"]:
        print(f"{r['mode']:<8}{r['num_parallel']:>4}"
              f"{r['single_avg_tok_per_s']:>16.2f}"
              f"{r['aggregate_avg_tok_per_s']:>14.2f}"
              f"{r['aggregate_e2e_avg_tok_per_s']:>14.2f}"
              f"{r['speedup_vs_single']:>9.2f}x"
              f"{r['size_vram_gib']:>10.2f} GiB")

    if not payload["results"]:
        print("[error] 没有任何档位测试成功")
        return 1

    if not args.no_save:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = RESULTS_DIR / f"parallel-{stamp}.json"
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print(f"[save] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
