#!/bin/bash
# VBench env setup, step 2: build detectron2 (CUDA 12.1, conda gcc 11), install VBench (editable), env activation hooks
set -euxo pipefail
ENV=/opt/venvs/vbench; PY=$ENV/bin/python
set +u; source /opt/miniforge3/bin/activate $ENV; set -u
export CUDA_HOME=$ENV
export CPATH=$ENV/targets/x86_64-linux/include${CPATH:+:$CPATH}
export LIBRARY_PATH=$ENV/targets/x86_64-linux/lib:$ENV/lib${LIBRARY_PATH:+:$LIBRARY_PATH}
export TORCH_CUDA_ARCH_LIST="8.9" FORCE_CUDA=1 MAX_JOBS=48
echo "CC=${CC:-unset} CXX=${CXX:-unset}"; nvcc --version | tail -2
# detectron2 from official GitHub source (codeload tarball, pinned commit recorded)
mkdir -p /opt/src && cd /opt/src
if [ ! -d detectron2 ]; then
  SHA=$(curl -fsS -m 60 https://api.github.com/repos/facebookresearch/detectron2/commits/main | $PY -c "import json,sys;print(json.load(sys.stdin)['sha'])")
  curl -fL --retry 5 -m 1800 -o d2.tgz https://codeload.github.com/facebookresearch/detectron2/tar.gz/$SHA
  mkdir detectron2 && tar xzf d2.tgz -C detectron2 --strip-components=1 && rm d2.tgz
  echo "facebookresearch/detectron2@$SHA" > detectron2/SOURCE_COMMIT.txt
fi
cat detectron2/SOURCE_COMMIT.txt
uv pip install --python $PY --no-build-isolation ./detectron2
$PY -c "import detectron2, detectron2._C as C; from detectron2.layers import ROIAlign, nms; print('detectron2', detectron2.__version__, 'cuda ops ok')"
# VBench itself (editable, deps already installed in step 1)
cd /opt/VBench && uv pip install --python $PY --no-build-isolation --no-deps -e .
# ViCLIP needs the CLIP BPE vocab; copy it from the installed openai-clip package
CLIPDIR=$($PY -c "import clip,os;print(os.path.dirname(clip.__file__))")
mkdir -p /opt/vbench_cache/ViCLIP && cp -n $CLIPDIR/bpe_simple_vocab_16e6.txt.gz /opt/vbench_cache/ViCLIP/
# activation hooks: shared model cache + offline HF (all weights are local)
mkdir -p $ENV/etc/conda/activate.d $ENV/etc/conda/deactivate.d
cat > $ENV/etc/conda/activate.d/zz_vbench.sh <<'A'
export VBENCH_CACHE_DIR=/opt/vbench_cache
export TORCH_HOME=/opt/vbench_cache/torch
export HF_HOME=/opt/vbench_cache/hf
export HF_ENDPOINT=https://hf-mirror.com
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
A
cat > $ENV/etc/conda/deactivate.d/zz_vbench.sh <<'D'
unset VBENCH_CACHE_DIR TORCH_HOME HF_HOME HF_ENDPOINT HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
D
which vbench
echo STEP2_DONE
