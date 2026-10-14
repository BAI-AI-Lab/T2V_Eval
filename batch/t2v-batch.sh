#!/bin/bash
# t2v-batch: generate the VBench suite through a model's video API and score it on every dimension.
# Installed as /usr/local/bin/t2v-batch; run `t2v-batch --help` for the commands.
exec /opt/venvs/vbench/bin/python /opt/t2v_batch/t2v_batch.py "$@"
