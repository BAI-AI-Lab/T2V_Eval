#!/bin/bash
# Open-EA (the fully local Evaluation Agent) on this server.
#   open_ea.sh start                 start EA-3B (planner) + Qwen2.5-3B-Instruct (prompt picker) with vLLM, both on GPU $LLM_GPU
#   open_ea.sh ask "<question>" [model]   run one evaluation on GPU $EVAL_GPU (default model: modelscope-official)
#                                    EA_RUNNER=harness (default): t2v_agent.py, random sampling + confidence intervals
#                                    EA_RUNNER=upstream: the original eval_agent_for_vbench_open.py, for comparison
#   open_ea.sh stop                  stop both vLLM servers and free the GPU
#   open_ea.sh status
set -euo pipefail
LLM_GPU="${LLM_GPU:-0}"
EVAL_GPU="${EVAL_GPU:-1}"
ROOT=/opt/Evaluation-Agent
LOG=/var/log/open-ea

up() { curl -sf -m 5 "http://127.0.0.1:$1/v1/models" > /dev/null; }

serve() {  # role model_dir port
  if up "$3"; then echo "$1 already up on :$3"; return; fi
  (cd "$ROOT" && PATH=/opt/venvs/vllm/bin:$PATH CUDA_VISIBLE_DEVICES=$LLM_GPU HF_HUB_OFFLINE=1 \
     GPU_MEMORY_UTILIZATION=0.4 OPEN_EA_MODEL="$2" \
     setsid nohup bash scripts/serve_open_ea.sh "$1" > "$LOG/vllm_$1.log" 2>&1 &)
  for i in $(seq 1 120); do
    up "$3" && { echo "$1 ready on :$3 (log $LOG/vllm_$1.log)"; return; }
    sleep 5
  done
  echo "$1 did not come up; see $LOG/vllm_$1.log" >&2
  exit 1
}

case "${1:-}" in
  start)
    # one at a time: vLLM sizes its memory pool from what is free when it starts
    serve planner /opt/models/ea-3b-tab 12333
    serve prompt /opt/models/Qwen2.5-3B-Instruct 12334
    ;;
  ask)
    up 12333 && up 12334 || { echo "servers are not up; run: $0 start" >&2; exit 1; }
    set +u  # conda's activate hooks read unset variables
    source /opt/miniforge3/bin/activate /opt/venvs/vbench
    set -u
    cd "$ROOT/eval_agent"
    case "${EA_RUNNER:-harness}" in
      harness) script=t2v_agent.py ;;
      upstream) script=eval_agent_for_vbench_open.py ;;
      *) echo "EA_RUNNER must be harness or upstream" >&2; exit 1 ;;
    esac
    CUDA_VISIBLE_DEVICES=$EVAL_GPU python "$script" --user_query "$2" --model "${3:-modelscope-official}"
    ;;
  stop)
    pkill -f "vllm serve /opt/models/" && echo stopped || echo "nothing running"
    ;;
  status)
    for p in 12333 12334; do up $p && echo ":$p up" || echo ":$p down"; done
    ;;
  *)
    sed -n '2,7p' "$0"; exit 2
    ;;
esac
