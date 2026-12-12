"""Real-ESRGAN x2 worker (runs in envs/venv_esrgan, launched by dispatcher.upscale_esrgan).

Upscales a folder of PNG frames (the 832x480 VACE patch) 2x in fp16 via spandrel.

    python run_esrgan.py --in-dir frames/ --out-dir frames_2x/
"""
import argparse
import time
from pathlib import Path

import cv2
import numpy as np
import torch

ENGINE = Path(__file__).resolve().parents[1]
WEIGHTS = ENGINE / "weights" / "RealESRGAN_x2plus.pth"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    files = sorted(Path(a.in_dir).glob("*.png"))
    if not files:
        raise SystemExit(f"no PNGs in {a.in_dir}")
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)

    from spandrel import ModelLoader
    torch.backends.cudnn.benchmark = True  # every frame has the same size
    model = ModelLoader().load_from_file(str(WEIGHTS)).cuda().eval()
    model.model.to(memory_format=torch.channels_last)  # ~17% faster fp16 convs (tensor cores)
    half = model.supports_half
    if half:
        model.half()
    dtype = torch.float16 if half else torch.float32

    with torch.inference_mode():
        for f in files:
            img = cv2.cvtColor(cv2.imread(str(f)), cv2.COLOR_BGR2RGB)
            x = (torch.from_numpy(img).permute(2, 0, 1)[None].cuda().to(dtype) / 255).contiguous(
                memory_format=torch.channels_last)
            y = model(x).clamp_(0, 1)[0].permute(1, 2, 0).float().mul_(255).round_().byte().cpu().numpy()
            cv2.imwrite(str(Path(a.out_dir) / f.name), cv2.cvtColor(y, cv2.COLOR_RGB2BGR))
    print(f"esrgan: {len(files)} frames x{model.scale} ({img.shape[1]}x{img.shape[0]} -> {y.shape[1]}x{y.shape[0]}), "
          f"fp16={half}, peak VRAM {torch.cuda.max_memory_allocated() / 2**20:.0f} MB")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.1f}s")
