#!/bin/bash
# VBench env setup, step 1: miniforge + conda env (py3.10, CUDA 12.1 build tools, gcc 11) + torch 2.4.1 cu121 + requirements
set -euxo pipefail
export PIP_INDEX_URL=https://mirrors.bfsu.edu.cn/pypi/web/simple UV_INDEX_URL=https://mirrors.bfsu.edu.cn/pypi/web/simple UV_HTTP_TIMEOUT=300 UV_CONCURRENT_DOWNLOADS=8
if [ ! -x /opt/miniforge3/bin/conda ]; then
  curl -fL --retry 5 -o /tmp/miniforge.sh https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/Miniforge3-Linux-x86_64.sh
  bash /tmp/miniforge.sh -b -p /opt/miniforge3
  rm -f /tmp/miniforge.sh
fi
cat > /opt/miniforge3/.condarc <<'RC'
channels:
  - conda-forge
custom_channels:
  conda-forge: https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud
show_channel_urls: true
auto_activate_base: false
RC
if [ ! -x /opt/venvs/vbench/bin/python ]; then
  /opt/miniforge3/bin/mamba create -y -p /opt/venvs/vbench python=3.10 \
    cuda-version=12.1 cuda-nvcc cuda-cudart-dev cuda-cccl cuda-nvtx-dev libcublas-dev libcusparse-dev libcusolver-dev libcurand-dev \
    gcc_linux-64=11 gxx_linux-64=11 ninja git wget unzip
fi
PY=/opt/venvs/vbench/bin/python
cat > /opt/venvs/vbench/pip.conf <<'PC'
[global]
index-url = https://mirrors.bfsu.edu.cn/pypi/web/simple
PC
uv pip install --python $PY "torch==2.4.1" "torchvision==0.19.1"
$PY -c "import torch;print('torch',torch.__version__,'cuda',torch.version.cuda,'gpus',torch.cuda.device_count())"
uv pip install --python $PY "torch==2.4.1" "torchvision==0.19.1" Pillow "numpy<2.0.0" matplotlib "timm>=0.9,<=1.0.12" wheel cython tensorboard scipy opencv-python scikit-learn scikit-image openai-clip decord requests pyyaml easydict pyiqa lvis "fairscale>=0.4.4" fvcore urllib3 boto3 omegaconf "transformers==4.33.2" pycocoevalcap "setuptools<70" modelscope
$PY -c "import torch, decord, clip, pyiqa, transformers, timm; print('imports ok', transformers.__version__, timm.__version__, pyiqa.__version__)"
echo STEP1_DONE
