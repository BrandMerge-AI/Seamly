"""Run: python tests/test_planner_model.py
Planner model choice (VLM_MODEL / --vlm-model), LM Studio GPU offload fallback for models bigger than VRAM,
and the /health planner info. Fakes `lms` and LM Studio's model list: no LM Studio needed."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import radu_heavy_node_16gb_vram.vram_guard as vg  # noqa: E402
from radu_heavy_node_16gb_vram.server import HeavyNodeService  # noqa: E402
from radu_heavy_node_16gb_vram.vlm_director import VLMDirector  # noqa: E402

MODELS = [  # shape of LM Studio's /api/v0/models
    {"id": "qwen/qwen3-vl-8b", "type": "vlm", "state": "not-loaded"},
    {"id": "qwen4-35b-a3b-obliterated", "type": "vlm", "state": "not-loaded"},
    {"id": "supergemma4-26b-uncensored-v2", "type": "llm", "state": "not-loaded"},
    {"id": "text-embedding-nomic", "type": "embeddings", "state": "not-loaded"},
]


def director(pref: str) -> VLMDirector:
    d = VLMDirector(preferred_model=pref)
    d.client.list_models_detailed = lambda: MODELS
    return d


# model choice: a part of the id picks the model; its vision flag comes from LM Studio's type
assert director("35b")._pick_model_id(True) == ("qwen4-35b-a3b-obliterated", True)
assert director("supergemma4")._pick_model_id(True) == ("supergemma4-26b-uncensored-v2", False)
assert director("auto")._pick_model_id(True) == ("qwen/qwen3-vl-8b", True)  # unchanged default
assert director("no-such-model")._pick_model_id(True) == ("qwen/qwen3-vl-8b", True)  # unknown name: auto

# GPU offload: "max" first, then LM Studio's own split if the model doesn't fit; "auto"/ratio as asked
calls = []


def fake_run(args, returncodes):
    def run(cmd, **_):
        calls.append(cmd[1:])
        rc = returncodes.pop(0) if cmd[1] == "load" else 0
        return SimpleNamespace(returncode=rc, stdout="", stderr="out of memory" if rc else "")
    return run


vg._lms_bin = lambda: "lms"
for offload, rcs, want_loads, ok in [
    ("max", [1, 0], [["--gpu", "max"], []], True),   # 35B: doesn't fit fully -> split
    ("max", [0], [["--gpu", "max"]], True),          # 8B: fits
    ("auto", [0], [[]], True),
    ("0.6", [0], [["--gpu", "0.6"]], True),
    ("max", [1, 1], [["--gpu", "max"], []], False),  # both fail -> REST fallback (no server here) -> False
]:
    calls.clear()
    vg.os.environ["LMS_GPU_OFFLOAD"] = offload
    vg.subprocess.run = fake_run(None, list(rcs))
    got = vg.load_lm_studio_model_on_gpu("m", base_url="http://127.0.0.1:9")
    loads = [c[2:-3] for c in calls if c[0] == "load"]  # strip "load m" ... "-c 16384 -y"
    assert calls[0] == ["unload", "--all"] and loads == want_loads and got == ok, (offload, calls, got)
vg.subprocess.run = subprocess.run
vg.os.environ.pop("LMS_GPU_OFFLOAD")

# /health tells which model plans and whether it can see frames
svc = HeavyNodeService.__new__(HeavyNodeService)
svc.director = director("supergemma4")
info = svc._planner_info(True)
assert info["planner_model"] == "supergemma4-26b-uncensored-v2" and info["planner_has_vision"] is False, info
assert svc._planner_info(False) == {"planner_model": None, "planner_has_vision": False}
print("planner model ok")
