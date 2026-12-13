#!/usr/bin/env bash
# =============================================================================
# run_all.sh —— run_all.ps1 的 Linux / macOS 等价实现
#
# 一键基准：OpenVINO(NPU/GPU/CPU) + Ollama(CPU/iGPU)
#
# 用法：
#   ./run_all.sh                                  # 全跑，默认模型
#   ./run_all.sh --skip-ollama                    # 只测 OpenVINO 三设备
#   ./run_all.sh --skip-npu                       # 跳过 NPU（首跑编译很慢）
#   ./run_all.sh --ollama-model qwen3:8b --runs 3 --max-tokens 128
#
# 与 run_all.ps1 的行为对齐：
#   * 参数命名从 PowerShell 风格（-SkipOllama）改成 GNU 长选项（--skip-ollama）
#   * 解释器优先级：--python 显式指定 > 本目录 .venv/bin/python > 报错并给建环境命令
#   * 清掉 ALL_PROXY / all_proxy（socks 代理会让 httpx 抛 socksio ImportError）
#   * 跑完打印 results/history.jsonl 的累计历史汇总
#
# 注意：
#   * Linux 下没有 .venv/Scripts/python.exe 这回事，脚本按 .venv/bin/python 探测
#   * Linux 上若 NPU 不可用（驱动缺失），用 --skip-npu 只跑 GPU,CPU
#   * Ollama 需要已在 PATH 中（ollama_bench.py 找不到时会提示用 --ollama 指定）
# =============================================================================

set -uo pipefail

# ---------------------------------------------------------------- 颜色输出
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
    C_RESET=$'\033[0m'; C_CYAN=$'\033[36m'; C_GREEN=$'\033[32m'
    C_YELLOW=$'\033[33m'; C_RED=$'\033[31m'; C_DIM=$'\033[90m'
else
    C_RESET=''; C_CYAN=''; C_GREEN=''; C_YELLOW=''; C_RED=''; C_DIM=''
fi

usage() {
    cat <<'EOF'
用法: ./run_all.sh [选项]

  --python PATH         指定 Python 解释器；不传则自动用 .venv/bin/python
  --ov-model ID        OpenVINO 模型（默认 OpenVINO/Qwen2.5-1.5B-instruct-int4-ov）
  --ollama-model ID    Ollama 模型（默认 qwen3:8b）
  --runs N              正式计时轮数（默认 3）
  --max-tokens N        每轮生成 token 上限（默认 128）
  --skip-ollama         跳过 Ollama 部分
  --skip-npu            OpenVINO 只用 GPU,CPU
  -h, --help            显示本帮助

示例:
  ./run_all.sh --skip-npu
  ./run_all.sh --runs 5 --max-tokens 512
  ./run_all.sh --ov-model OpenVINO/Qwen3-1.7B-int4-ov --skip-npu
  ./run_all.sh --ollama-model qwen2.5:14b
EOF
}

die() {
    printf '%s错误:%s %s\n' "$C_RED" "$C_RESET" "$1" >&2
    exit 1
}

# ---------------------------------------------------------------- 参数解析
PYTHON=""
OV_MODEL="OpenVINO/Qwen2.5-1.5B-instruct-int4-ov"
OLLAMA_MODEL="qwen3:8b"
RUNS=3
MAX_TOKENS=128
SKIP_OLLAMA=0
SKIP_NPU=0

while [ $# -gt 0 ]; do
    case "$1" in
        --python)          PYTHON="${2:-}"; shift 2 ;;
        --python=*)        PYTHON="${1#*=}"; shift ;;
        --ov-model)        OV_MODEL="${2:-}"; shift 2 ;;
        --ov-model=*)      OV_MODEL="${1#*=}"; shift ;;
        --ollama-model)    OLLAMA_MODEL="${2:-}"; shift 2 ;;
        --ollama-model=*)  OLLAMA_MODEL="${1#*=}"; shift ;;
        --runs)            RUNS="${2:-}"; shift 2 ;;
        --runs=*)          RUNS="${1#*=}"; shift ;;
        --max-tokens)      MAX_TOKENS="${2:-}"; shift 2 ;;
        --max-tokens=*)    MAX_TOKENS="${1#*=}"; shift ;;
        --skip-ollama)     SKIP_OLLAMA=1; shift ;;
        --skip-npu)        SKIP_NPU=1; shift ;;
        -h|--help)         usage; exit 0 ;;
        *)                 die "未知参数: $1（用 --help 看用法）" ;;
    esac
done

# ---------------------------------------------------------------- 准备工作目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR" || die "无法进入脚本目录: $SCRIPT_DIR"

# socks 代理会让 httpx 抛 socksio ImportError，必须在起进程前清掉
unset ALL_PROXY all_proxy
export HF_HUB_DISABLE_TELEMETRY=1

# ---------------------------------------------------------------- 解析 Python 解释器
# 优先级：--python 显式指定 > 本目录 .venv/bin/python > 报错
# （venv 是跨平台目录名，Windows 上是 .venv\Scripts\python.exe，Linux 上是 .venv/bin/python）
VENV_PY="$SCRIPT_DIR/.venv/bin/python"
if [ -z "$PYTHON" ]; then
    if [ -x "$VENV_PY" ]; then
        PYTHON="$VENV_PY"
    else
        cat >&2 <<EOF
未找到虚拟环境: $VENV_PY
请先执行:
    uv venv --python 3.14 .venv
    uv pip install --python .venv/bin/python -r requirements.txt
（或显式指定解释器: --python /path/to/python）
EOF
        exit 1
    fi
fi

if [ ! -x "$PYTHON" ]; then
    # 允许写成 "python3" 这类靠 PATH 解析的名字
    if command -v "$PYTHON" >/dev/null 2>&1; then
        PYTHON="$(command -v "$PYTHON")"
    else
        die "找不到 Python: $PYTHON（用 --python 指定）"
    fi
fi

# ---------------------------------------------------------------- 跑步骤
STEP_FAILED=0

print_rule() {
    printf '%s%s%s\n' "$1" "$(printf '=%.0s' {1..72})" "$C_RESET"
}

run_step() {
    local title="$1"; shift
    printf '\n'
    print_rule "$C_CYAN"
    printf '%s  %s%s\n' "$C_CYAN" "$title" "$C_RESET"
    print_rule "$C_CYAN"
    local rc=0
    "$@" || rc=$?
    printf '%s  -> exit code: %s%s\n' "$C_DIM" "$rc" "$C_RESET"
    if [ "$rc" -ne 0 ]; then
        STEP_FAILED=$((STEP_FAILED + 1))
    fi
}

START_TS=$(date +%s)

# ---------------- OpenVINO ----------------
if [ "$SKIP_NPU" -eq 1 ]; then
    OV_DEVICES="GPU,CPU"
else
    OV_DEVICES="all"
fi
run_step "OpenVINO GenAI  ($OV_DEVICES)" \
    "$PYTHON" -u ov_bench.py --device "$OV_DEVICES" --model "$OV_MODEL" \
    --runs "$RUNS" --max-tokens "$MAX_TOKENS"

# ---------------- Ollama ----------------
if [ "$SKIP_OLLAMA" -eq 0 ]; then
    run_step "Ollama  CPU vs iGPU  ($OLLAMA_MODEL)" \
        "$PYTHON" -u ollama_bench.py --model "$OLLAMA_MODEL" \
        --runs "$RUNS" --max-tokens "$MAX_TOKENS"
fi

# ---------------- 汇总 ----------------
END_TS=$(date +%s)
ELAPSED_MIN=$(awk "BEGIN{printf \"%.1f\", ($END_TS - $START_TS) / 60}")
printf '\n'
print_rule "$C_GREEN"
printf '%s  全部完成，总耗时 %s 分钟%s\n' "$C_GREEN" "$ELAPSED_MIN" "$C_RESET"
print_rule "$C_GREEN"

if [ -f "results/history.jsonl" ]; then
    printf '\n%s历史记录（results/history.jsonl）：%s\n' "$C_YELLOW" "$C_RESET"
    # 用项目自己的解释器解析，避免额外依赖 jq
    "$PYTHON" - <<'PYEOF'
import json

path = "results/history.jsonl"
try:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            parts = []
            for r in o.get("results", []) or []:
                key = r.get("device") or r.get("mode") or "?"
                parts.append("%s=%s" % (key, r.get("avg_tok_per_s")))
            print("%-20s  %-16s  %-34s  %s" % (
                o.get("ts", ""), o.get("engine", ""), o.get("model", ""),
                "  ".join(parts)))
except FileNotFoundError:
    pass
PYEOF
fi

if [ "$STEP_FAILED" -ne 0 ]; then
    printf '\n%s有 %d 个步骤返回非零退出码，请检查上面的输出。%s\n' \
        "$C_RED" "$STEP_FAILED" "$C_RESET" >&2
    exit 1
fi
exit 0
