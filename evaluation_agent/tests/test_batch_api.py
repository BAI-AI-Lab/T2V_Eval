"""Offline checks of the web UI's batch API (no server, no subprocess runs): run names that could escape the runs
directory, the run phase a stopped judge leaves, the judge a resumed run keeps, and the judge's key surviving model
edits."""
import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="t2v_webui_test_")
for k, sub in (("T2V_RUNS_DIR", "runs"), ("T2V_MODELS_DIR", "models"), ("T2V_JUDGES_DIR", "judges")):
    os.environ[k] = os.path.join(TMP, sub)
    os.makedirs(os.environ[k])
os.environ["T2V_SECRETS"] = os.path.join(TMP, "secrets.env")
os.environ["T2V_MODEL_EXAMPLE"] = os.path.join(TMP, "example.json")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "webui"))
import batch_api  # noqa: E402
import model_config  # noqa: E402

RUNS, MODELS, JUDGES = (os.environ[k] for k in ("T2V_RUNS_DIR", "T2V_MODELS_DIR", "T2V_JUDGES_DIR"))
batch_api.active = lambda run: False  # no processes in this test


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w"))


def main():
    # run names: "." and ".." must not reach os.path.join(RUNS, name) (rmtree of the parent directory)
    for bad in ("..", ".", ".hidden", "a/b", ""):
        assert not batch_api.SAFE.match(bad) and not model_config.SAFE.match(bad), bad
    assert batch_api.SAFE.match("kling-4.0_core_t2v") and batch_api.SAFE.match("_x")
    assert batch_api.delete_run({"run": ".."})[0] == 404 and os.path.isdir(TMP)

    # options: a core set defaults to 4 videos per prompt; a resumed run keeps the judge it was created with
    write(os.path.join(MODELS, "m.json"), {"adapter": "openai", "base_url": "http://x", "model": "m"})
    for j in ("deepseek-flash", "other"):
        write(os.path.join(JUDGES, j + ".json"), {"model": j, "api_key_env": "DEEPSEEK_API_KEY"})
    write(os.path.join(RUNS, "r1", "run.json"), {"run": "r1", "model": "m", "suite": "t2v", "judge": "other",
                                                 "scorer": "judge", "samples": 4})
    run, args = batch_api.options({"model": "m", "suite": "t2v", "prompts": "core_t2v_v2", "run": "r1"})
    assert args[args.index("--samples") + 1] == "4" and args[args.index("--judge") + 1] == "other", args
    # starting a judged run without the judge's key is refused before anything is paid for
    code, body = batch_api.start({"model": "m", "suite": "t2v", "prompts": "core_t2v_v2", "run": "r1"})
    assert code == 400 and "DEEPSEEK_API_KEY" in body["error"], (code, body)

    # a judge that stopped on its balance is not "done", and its reason is shown
    write(os.path.join(RUNS, "r1", "generate_status.json"), {"done": 80, "total": 80})
    write(os.path.join(RUNS, "r1", "report.json"), {"standard": False, "overall": {"total": 0.5}})
    write(os.path.join(RUNS, "r1", "judge_status.json"), {"judge": "other", "state": "stopped", "done": 23,
                                                          "total": 80, "fatal": "judge account out of balance"})
    s = batch_api._summary("r1")
    assert s["phase"] == "stopped" and "balance" in s["fatal"] and s["judge_name"] == "other", s
    write(os.path.join(RUNS, "r1", "judge_status.json"), {"judge": "other", "state": "partial", "done": 80, "total": 80})
    assert batch_api._summary("r1")["phase"] == "partial"
    write(os.path.join(RUNS, "r1", "judge_status.json"), {"judge": "other", "state": "done", "done": 80, "total": 80})
    assert batch_api._summary("r1")["phase"] == "done"

    # a model must neither take over nor delete the judge's key
    model_config._write_secret("DEEPSEEK_API_KEY", "sk-judge-key")
    write(os.environ["T2V_MODEL_EXAMPLE"], {"adapter": "openai", "request_format": "multipart", "t2v": {}, "i2v": {}})
    code, body = model_config.save({"name": "deepseek", "base_url": "https://api.example.com/v1", "model": "v",
                                    "request_format": "json", "concurrency": 2, "price_per_video": 1,
                                    "avg_seconds_per_video": 60, "api_key": "sk-video-key"})
    assert code == 200, (code, body)
    var = json.load(open(os.path.join(MODELS, "deepseek.json")))["api_key_env"]
    assert var != "DEEPSEEK_API_KEY", var
    assert model_config.delete({"name": "deepseek"})[0] == 200
    assert "DEEPSEEK_API_KEY=sk-judge-key" in open(os.environ["T2V_SECRETS"]).read()
    print("web UI batch API checks passed")


if __name__ == "__main__":
    main()
