"""Grounded-SAM 2 worker (runs in envs/venv_sam2, launched by dispatcher.segment_sam2).

GroundingDINO finds `--prompt` on frame 0 (skipped if `--box` is given), SAM 2.1 propagates the
object mask through the clip. Writes a per-frame binary mask video (same size/fps/frame count as
the input) and a JSON with per-frame boxes.

    python run_sam2.py --video proxy_slice.mp4 --prompt "table" --out-mask m.mp4 --out-json m.json
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import torch

ENGINE = Path(__file__).resolve().parents[1]
SAM2_CKPT = ENGINE / "weights" / "sam2.1_hiera_small.pt"
SAM2_CFG = "configs/sam2.1/sam2.1_hiera_s.yaml"  # resolved inside the sam2 package
_DINO_LOCAL = ENGINE / "weights" / "grounding-dino-tiny"  # offline copy; else fetched from the Hub
DINO_ID = str(_DINO_LOCAL) if (_DINO_LOCAL / "model.safetensors").exists() else "IDEA-Research/grounding-dino-tiny"


def detect(frame_bgr: np.ndarray, prompt: str, threshold: float) -> dict | None:
    from PIL import Image
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    proc = AutoProcessor.from_pretrained(DINO_ID)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(DINO_ID).to("cuda").eval()
    img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
    text = prompt.lower().strip().rstrip(".") + "."  # GroundingDINO wants lowercase, '.'-terminated
    inputs = proc(images=img, text=text, return_tensors="pt").to("cuda")
    with torch.inference_mode():
        out = model(**inputs)
    res = proc.post_process_grounded_object_detection(out, inputs.input_ids, threshold=threshold,
                                                      text_threshold=threshold, target_sizes=[img.size[::-1]])[0]
    if len(res["scores"]) == 0 and threshold > 0.18:
        res = proc.post_process_grounded_object_detection(out, inputs.input_ids, threshold=0.18,
                                                          text_threshold=0.18, target_sizes=[img.size[::-1]])[0]
    del model, out, inputs
    torch.cuda.empty_cache()  # free DINO before SAM 2 loads
    if len(res["scores"]) == 0:
        return None
    i = int(res["scores"].argmax())
    x0, y0, x1, y1 = (float(v) for v in res["boxes"][i])
    return {"box_xyxy": [x0, y0, x1, y1], "score": float(res["scores"][i]), "label": str(res["text_labels"][i])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--prompt", default="", help="object to find with GroundingDINO")
    ap.add_argument("--box", help="x,y,w,h on frame 0: skips GroundingDINO")
    ap.add_argument("--threshold", type=float, default=0.3)
    ap.add_argument("--out-mask", required=True)
    ap.add_argument("--out-json", required=True)
    a = ap.parse_args()
    if not a.box and not a.prompt:
        sys.exit("need --prompt or --box")

    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    with tempfile.TemporaryDirectory() as frames_dir:
        n = 0
        while (ok := cap.read())[0]:
            if n == 0:
                first = ok[1]
            cv2.imwrite(f"{frames_dir}/{n:05d}.jpg", ok[1], [cv2.IMWRITE_JPEG_QUALITY, 95])  # SAM 2 reads a jpg folder
            n += 1
        cap.release()
        if n == 0:
            sys.exit(f"cannot read {a.video}")
        h, w = first.shape[:2]

        if a.box:
            x, y, bw, bh = (float(v) for v in a.box.split(","))
            det = {"box_xyxy": [x, y, x + bw, y + bh], "score": 1.0, "label": "given box"}
        else:
            det = detect(first, a.prompt, a.threshold)
            if det is None:
                print(f"no '{a.prompt}' found on frame 0", file=sys.stderr)
                sys.exit(2)

        from sam2.build_sam import build_sam2_video_predictor
        predictor = build_sam2_video_predictor(SAM2_CFG, str(SAM2_CKPT), device="cuda")
        masks = [None] * n
        # bf16 + offloaded frames/state: ~2GB VRAM for a 5s 720p clip
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            state = predictor.init_state(frames_dir, offload_video_to_cpu=True, offload_state_to_cpu=True)
            predictor.add_new_points_or_box(state, frame_idx=0, obj_id=1, box=np.float32(det["box_xyxy"]))
            for idx, _, logits in predictor.propagate_in_video(state):
                masks[idx] = (logits[0, 0] > 0).cpu().numpy()

    vw = cv2.VideoWriter(a.out_mask, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    boxes = []
    for m in masks:
        m8 = (m * 255).astype(np.uint8)
        vw.write(cv2.cvtColor(m8, cv2.COLOR_GRAY2BGR))
        ys, xs = np.nonzero(m)
        boxes.append([int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
                     if len(xs) else None)
    vw.release()
    Path(a.out_json).write_text(json.dumps({
        "width": w, "height": h, "fps": fps, "frames": n, "detection": det, "boxes": boxes,
        "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 2**20)}))
    print(f"sam2: {n} frames, peak VRAM {torch.cuda.max_memory_allocated() / 2**20:.0f} MB")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.1f}s")
