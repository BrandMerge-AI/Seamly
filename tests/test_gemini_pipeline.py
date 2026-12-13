"""Offline verification for the full Gemini Interactions API pipeline (ZERO live/paid API calls).

Mocks httpx.AsyncClient to test real FFmpeg slicing, Nano Banana Interactions API requests/polling/fallbacks,
Files API resumable upload + ACTIVE polling + cleanup, Omni 1.2 Flash direct video-to-video editing,
FFmpeg conform/concat, Gemini 4 Neon Interactions API director/QA, and gateway/gemini_cloud wiring.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "engine"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import dispatcher  # noqa: E402
import omni_video  # noqa: E402
from gateway import gemini_cloud  # noqa: E402
from slicer import FFMPEG, probe  # noqa: E402


def _make_png(path: Path, w: int, h: int, bgr=(40, 120, 200)) -> bytes:
    img = np.full((h, w, 3), bgr, dtype=np.uint8)
    cv2.rectangle(img, (w // 4, h // 4), (3 * w // 4, 3 * h // 4), (255, 255, 255), 3)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    raw = buf.tobytes()
    path.write_bytes(raw)
    return raw


def _make_synthetic_video(path: Path, w: int = 360, h: int = 640, fps: int = 24, sec: float = 1.5, with_audio: bool = True) -> None:
    cmd = [
        FFMPEG, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={fps}:duration={sec}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)


class FakeResponse:
    def __init__(self, status_code: int = 200, json_data=None, content: bytes = b"", headers=None, text: str = ""):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.headers = headers or {}
        self.text = text or (json.dumps(json_data) if json_data is not None else "")

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text[:200]}")


def test_aspect_ratio_and_size_helpers():
    assert dispatcher.closest_aspect_ratio(720, 1280) == "9:16"
    assert dispatcher.closest_aspect_ratio(1920, 1080) == "16:9"
    assert dispatcher.closest_aspect_ratio(1080, 1080) == "1:1"
    assert dispatcher.closest_aspect_ratio(1080, 1350) == "4:5"
    assert dispatcher.resolve_image_size(720, 1280, "2K") == "2K"
    assert dispatcher.resolve_image_size(3840, 2160, "AUTO") == "4K"
    assert dispatcher.resolve_image_size(1280, 720, "AUTO") == "2K"
    assert dispatcher.resolve_image_size(480, 360, "AUTO") == "1K"
    ladder = dispatcher.nano_banana_model_ladder("gemini-nano-banana-3")
    assert ladder == ["gemini-nano-banana-3", "gemini-nano-banana-2.1", "gemini-3-pro-image", "gemini-3.1-flash-image"]


def test_nano_banana_interactions_and_fallbacks():
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        src = td_p / "frame.png"
        ref = td_p / "brand.png"
        out = td_p / "edited.png"
        _make_png(src, 720, 1280)
        _make_png(ref, 256, 256, bgr=(0, 0, 220))
        # High-res 2K simulated Nano Banana output
        out_png_raw = _make_png(td_p / "fake_2k.png", 1536, 2752, bgr=(10, 200, 10))
        out_b64 = base64.b64encode(out_png_raw).decode("ascii")

        calls: list[dict] = []

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                calls.append({"method": "POST", "url": url, "headers": headers or {}, "json": json})
                # 1st call: simulate 400 on thinking_level to verify clean knob shedding on same model
                if len(calls) == 1:
                    return FakeResponse(400, text="thinking_level not supported on this revision")
                # 2nd call: return in_progress to verify polling
                return FakeResponse(200, {"id": "v1_nb_123", "status": "in_progress"})

            async def get(self, url, headers=None, follow_redirects=False):
                calls.append({"method": "GET", "url": url, "headers": headers or {}})
                return FakeResponse(
                    200,
                    {
                        "id": "v1_nb_123",
                        "status": "completed",
                        "steps": [
                            {"type": "model_output", "content": [{"type": "image", "mime_type": "image/png", "data": out_b64}]}
                        ],
                    },
                )

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), \
             mock.patch("httpx.AsyncClient", FakeAsyncClient), \
             mock.patch("asyncio.sleep", new=mock.AsyncMock()):
            res = asyncio.run(
                dispatcher.gemini_image_edit(
                    src,
                    "Place the soda can on the table.",
                    out,
                    refs=[str(ref)],
                    previous_interaction_id="v1_prev_001",
                )
            )

        assert res["model"] == "gemini-nano-banana-3"
        assert res["interaction_id"] == "v1_nb_123"
        assert res["aspect_ratio"] == "9:16"
        assert res["image_size"] == "2K"
        assert Path(res["path"]).exists()
        edited = cv2.imread(str(out))
        assert edited.shape[:2] == (1280, 720)  # resized cleanly back to exact source dimensions

        # First call must target Interactions API with Api-Revision, aspect_ratio, 2K, thinking_level, previous_interaction_id
        first = calls[0]
        assert first["url"] == dispatcher.GEMINI_INTERACTIONS_URL
        assert first["headers"]["Api-Revision"] == dispatcher.GEMINI_API_REVISION
        assert first["json"]["model"] == "gemini-nano-banana-3"
        assert first["json"]["response_format"] == {"type": "image", "aspect_ratio": "9:16", "image_size": "2K"}
        assert first["json"]["generation_config"] == {"thinking_level": "high"}
        assert first["json"]["previous_interaction_id"] == "v1_prev_001"
        assert sum(1 for x in first["json"]["input"] if x["type"] == "image") == 2

        # Second call shed previous_interaction_id first (keeping 2K + thinking_level + same model!)
        second = calls[1]
        assert "previous_interaction_id" not in second["json"]
        assert second["json"]["model"] == "gemini-nano-banana-3"
        assert second["json"]["response_format"]["image_size"] == "2K"

        # Third call polled GET /interactions/v1_nb_123
        assert calls[2]["method"] == "GET"
        assert calls[2]["url"].endswith("/v1_nb_123")


def test_direct_omni_video_edit_end_to_end_offline():
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        src_mp4 = td_p / "source.mp4"
        brand_png = td_p / "brand.png"
        out_mp4 = td_p / "edited_out.mp4"
        fake_omni_mp4 = td_p / "fake_omni_returned.mp4"

        _make_synthetic_video(src_mp4, w=360, h=640, fps=24, sec=1.5, with_audio=True)
        _make_synthetic_video(fake_omni_mp4, w=360, h=640, fps=24, sec=1.5, with_audio=False)
        _make_png(brand_png, 200, 200, bgr=(0, 30, 240))
        fake_anchor_png = _make_png(td_p / "anchor_ret.png", 768, 1376, bgr=(30, 180, 30))
        anchor_b64 = base64.b64encode(fake_anchor_png).decode("ascii")
        omni_bytes = fake_omni_mp4.read_bytes()

        events: list[str] = []
        uploaded_bytes: list[bytes] = []
        deleted_files: list[str] = []
        omni_payloads: list[dict] = []

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                headers = headers or {}
                if url == omni_video.FILES_UPLOAD_URL:
                    assert headers.get("X-Goog-Upload-Command") == "start"
                    return FakeResponse(200, {}, headers={"x-goog-upload-url": "https://upload.example/session1"})
                if url == "https://upload.example/session1":
                    assert headers.get("X-Goog-Upload-Command") == "upload, finalize"
                    uploaded_bytes.append(content or b"")
                    return FakeResponse(200, {"file": {"name": "files/vid001", "uri": "https://generativelanguage.googleapis.com/v1beta/files/vid001", "state": "PROCESSING"}})
                if url == omni_video.INTERACTIONS_URL:
                    model = json.get("model", "")
                    if "nano-banana" in model:
                        return FakeResponse(
                            200,
                            {
                                "id": "v1_nb_anchor_0",
                                "status": "completed",
                                "steps": [{"type": "model_output", "content": [{"type": "image", "mime_type": "image/png", "data": anchor_b64}]}],
                            },
                        )
                    if "omni" in model:
                        omni_payloads.append(json)
                        return FakeResponse(
                            200,
                            {
                                "id": "v1_omni_v2v_0",
                                "status": "completed",
                                "steps": [
                                    {
                                        "type": "model_output",
                                        "content": [
                                            {
                                                "type": "video",
                                                "mime_type": "video/mp4",
                                                "uri": "https://generativelanguage.googleapis.com/v1beta/files/out001:download?alt=media",
                                            }
                                        ],
                                    }
                                ],
                            },
                        )
                raise AssertionError(f"Unexpected POST {url}")

            async def get(self, url, headers=None, follow_redirects=False):
                if url.endswith("/files/vid001"):
                    return FakeResponse(200, {"name": "files/vid001", "uri": "https://generativelanguage.googleapis.com/v1beta/files/vid001", "state": "ACTIVE"})
                if url.endswith("/files/out001"):
                    return FakeResponse(200, {"name": "files/out001", "state": "ACTIVE"})
                if "/files/out001:download" in url:
                    return FakeResponse(200, content=omni_bytes)
                raise AssertionError(f"Unexpected GET {url}")

            async def delete(self, url, headers=None, timeout=None):
                deleted_files.append(url)
                return FakeResponse(200, {})

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "GEMINI_VIDEO_ROUTE": "video_edit"}), \
             mock.patch("httpx.AsyncClient", FakeAsyncClient), \
             mock.patch("asyncio.sleep", new=mock.AsyncMock()):
            out_path, driver = gemini_cloud.edit_chunk(
                src_mp4,
                out_mp4,
                td_p / "work",
                "Place the cold soda can on the wooden table behind the speaker.",
                brand_png,
                progress=events.append,
            )

        assert out_path.exists()
        assert "omni_video_edit_direct" in driver
        assert "gemini-nano-banana-3" in driver

        # Uploaded source window must be audio-free (-an) and cleaned up after the call
        assert len(uploaded_bytes) == 1
        up_check = td_p / "uploaded_check.mp4"
        up_check.write_bytes(uploaded_bytes[0])
        up_info = probe(str(up_check))
        assert not up_info.get("audio_codec"), "Uploaded video window should be audio-free (-an)"
        assert any(u.endswith("/files/vid001") for u in deleted_files), "Uploaded file must be deleted in finally"

        # Omni payload must include uploaded video URI + Nano Banana anchor image + brand ref image + text, no forced duration
        assert len(omni_payloads) == 1
        op = omni_payloads[0]
        assert op["model"] == dispatcher.GEMINI_VIDEO_MODEL
        types = [b["type"] for b in op["input"]]
        assert types == ["video", "image", "image", "text"]
        assert op["input"][0]["uri"].endswith("/files/vid001")
        assert op.get("background") is True
        assert "duration" not in op["response_format"]
        assert op["response_format"]["delivery"] == "uri"
        assert op["response_format"]["aspect_ratio"] == "9:16"

        # Conformed output matches source frame count and dimensions exactly
        src_info = probe(str(src_mp4))
        out_info = probe(str(out_path))
        assert out_info["nb_frames"] == src_info["nb_frames"]
        assert (out_info["width"], out_info["height"]) == (src_info["width"], src_info["height"])

        meta = json.loads((td_p / "work" / "omni_edit_meta.json").read_text(encoding="utf-8"))
        assert meta["route"] == "video_edit"
        assert meta["image_size"] == "2K"


def test_region_block_surfaces_cleanly_without_silent_workaround():
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        src_mp4 = td_p / "source.mp4"
        _make_synthetic_video(src_mp4, w=360, h=640, fps=24, sec=1.0, with_audio=False)
        anchor_b64 = base64.b64encode(_make_png(td_p / "a.png", 360, 640)).decode("ascii")
        deleted_files: list[str] = []

        class RegionBlockedClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                if url == omni_video.FILES_UPLOAD_URL:
                    return FakeResponse(200, {}, headers={"x-goog-upload-url": "https://upload.example/s2"})
                if url == "https://upload.example/s2":
                    return FakeResponse(200, {"file": {"name": "files/vid_blk", "uri": "https://generativelanguage.googleapis.com/v1beta/files/vid_blk", "state": "ACTIVE"}})
                if url == omni_video.INTERACTIONS_URL:
                    if "nano-banana" in (json or {}).get("model", ""):
                        return FakeResponse(200, {"id": "v1_nb", "status": "completed", "steps": [{"type": "model_output", "content": [{"type": "image", "data": anchor_b64}]}]})
                    return FakeResponse(400, text="content_blocked: Using uploaded video or audio for video generation isn't available in your region")
                raise AssertionError(url)

            async def delete(self, url, headers=None, timeout=None):
                deleted_files.append(url)
                return FakeResponse(200, {})

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "GEMINI_VIDEO_ROUTE": "video_edit"}), \
             mock.patch("httpx.AsyncClient", RegionBlockedClient), \
             mock.patch("asyncio.sleep", new=mock.AsyncMock()):
            try:
                gemini_cloud.edit_chunk(src_mp4, td_p / "out.mp4", td_p / "w", "Add can on desk", None)
                raise AssertionError("Expected RuntimeError on region block")
            except RuntimeError as exc:
                assert "region" in str(exc).lower()
                assert "keyframe_bridge" in str(exc)

        assert any(u.endswith("/files/vid_blk") for u in deleted_files), "Must still delete uploaded video on error"


def test_ask_neon_and_gemini_cloud_plan_and_describe():
    seen: list[dict] = []

    class FakeDirectorClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append({"url": url, "headers": headers or {}, "json": json})
            plan_json = json_lib.dumps(
                {
                    "approved": True,
                    "brand_safety_score": 95,
                    "detected_risks": [],
                    "existing_competitor_logos": [],
                    "compliance_notes": "Clean creator studio.",
                    "placement_category": "surface_object",
                    "target": "wooden desk behind the presenter",
                    "mask_bbox_norm": [0.2, 0.5, 0.4, 0.7],
                    "edit_instruction": "Place a chilled citrus soda can on the wooden desk behind the presenter; keep everything else unchanged.",
                    "adspot_start_sec": 0.0,
                    "adspot_end_sec": 8.0,
                    "reasoning": "Steady shot with clear desk.",
                }
            )
            return FakeResponse(
                200,
                {
                    "id": "v1_neon_01",
                    "status": "completed",
                    "steps": [{"type": "model_output", "content": [{"type": "text", "text": plan_json}]}],
                },
            )

    json_lib = json
    with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "GEMINI_VIDEO_ROUTE": "video_edit"}), \
         mock.patch("httpx.AsyncClient", FakeDirectorClient):
        desc = gemini_cloud.describe()
        assert desc["api"] == "interactions"
        assert desc["video_route"] == "video_edit"
        assert desc["image_model"] == dispatcher.GEMINI_IMAGE_MODEL
        assert desc["image_size"] == dispatcher.GEMINI_IMAGE_SIZE

        plan = gemini_cloud.plan_and_comply(
            {
                "job_id": "job_test",
                "video_summary": {"duration": 10.0},
                "scenes_summary": [{"start_sec": 0.0, "end_sec": 10.0, "suitability_score": 0.9}],
                "sponsor": {
                    "sponsor_id": "sp1",
                    "brand_name": "Citrus",
                    "campaign_title": "Summer",
                    "category": "beverage",
                    "placement_mode": "surface_object",
                    "default_prompt": "soda can on desk",
                },
                "audience": {"age": "18-24"},
                "key_frame_jpeg_b64": base64.b64encode(b"fakejpg").decode("ascii"),
                "key_frame_time_sec": 3.0,
            }
        )

    assert plan["compliance"]["approved"] is True
    assert plan["routing_pipeline"] == "gemini_omni_cloud"
    assert plan["planner_model"] == dispatcher.GEMINI_DIRECTOR_MODEL
    assert seen[0]["url"] == omni_video.INTERACTIONS_URL
    assert seen[0]["headers"]["Api-Revision"] == omni_video.API_REVISION
    assert seen[0]["json"]["response_format"] == {"type": "text", "mime_type": "application/json"}
    assert seen[0]["json"]["system_instruction"]
    assert any(b["type"] == "image" for b in seen[0]["json"]["input"])


def test_key_rotates_to_fallback_when_primary_expires():
    calls = []

    def step():
        calls.append(dispatcher.gemini_api_key())
        if len(calls) == 1:
            raise RuntimeError('Gemini director call failed: gemini-4-neon HTTP 400: {"error": {"message": "API key expired. Please renew the API key.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}')
        return "ok"

    env = {"GEMINI_API_KEY": "raul-key", "GEMINI_API_KEY_FALLBACK": "radu-key"}
    with mock.patch.dict(os.environ, env), mock.patch.object(dispatcher, "_retired_keys", set()):
        assert gemini_cloud._key_fallback(step)() == "ok"
        assert calls == ["raul-key", "radu-key"]
        assert dispatcher.gemini_api_key() == "radu-key"
        # an unrelated failure (region block) never burns the fallback key
        assert not dispatcher.rotate_gemini_key("content_blocked: isn't available in your region")
        # both keys dead: the error surfaces instead of looping
        assert not dispatcher.rotate_gemini_key("HTTP 429: You exceeded your current quota")
        assert dispatcher.gemini_api_key() == "radu-key"


def test_plan_windows_never_sends_omni_a_short_clip():
    fps = 30.0
    # the 12.7 s job that failed: a 1.97 s shot, a 2-frame flash, then 10.6 s
    shots = [(0, 59), (61, 380)]
    w = omni_video._plan_windows(shots, 380, fps, 15.0)
    edited = [(a, b) for a, b, ed in w if ed]
    assert all(b - a >= 4 * fps for a, b in edited), w
    assert w[0][0] == 0 and w[-1][1] == 380 and all(x[1] == y[0] for x, y in zip(w, w[1:])), w
    # a short shot next to a full 15 s window: merged then split evenly, both halves >= 4 s and <= 15 s
    w = omni_video._plan_windows([(0, 450), (450, 500)], 500, fps, 15.0)
    assert all(4 * fps <= b - a <= 15 * fps for a, b, ed in w if ed), w
    # long single shot still splits into <= 15 s windows; normal shots are left alone
    assert omni_video._plan_windows([(0, 900)], 900, fps, 15.0) == [(0, 450, True), (450, 900, True)]
    assert omni_video._plan_windows([(0, 200), (200, 400)], 400, fps, 15.0) == [(0, 200, True), (200, 400, True)]
    # several tiny shots in a row terminate and collapse into one window
    tiny = [(i * 10, i * 10 + 10) for i in range(10)]
    assert omni_video._plan_windows(tiny, 100, fps, 15.0) == [(0, 100, True)]


if __name__ == "__main__":
    test_aspect_ratio_and_size_helpers()
    test_nano_banana_interactions_and_fallbacks()
    test_direct_omni_video_edit_end_to_end_offline()
    test_region_block_surfaces_cleanly_without_silent_workaround()
    test_ask_neon_and_gemini_cloud_plan_and_describe()
    test_key_rotates_to_fallback_when_primary_expires()
    test_plan_windows_never_sends_omni_a_short_clip()
    print("ALL GEMINI PIPELINE OFFLINE TESTS PASSED!")
