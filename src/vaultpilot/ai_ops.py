"""AI processing stages: rclone source pull, Whisper video transcription, and Ollama VLM."""
import base64
import gc
import importlib
import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.request

from PIL import Image

from vaultpilot.config import AppConfig, load_prompts
from vaultpilot.db import ArchiveDatabase

_LOGGER = logging.getLogger(__name__)


def _find_ollama_bin() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        cand = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
        if cand.is_file():
            return str(cand)
    return None


def list_ollama_models(ollama_url: str, timeout_sec: float = 0.5) -> tuple[bool, list[str]]:
    # Probe Ollama /api/tags and return (is_running, installed_model_names).
    try:
        req = urllib.request.Request(f"{ollama_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [str(item.get("name", "")) for item in payload.get("models", []) if item.get("name")]
        return True, models
    except Exception as exc:
        _LOGGER.debug("Ollama tags check failed: %s", exc)
        return False, []


def ensure_ollama_running(ollama_url: str, timeout_sec: float = 12.0) -> dict[str, Any]:
    # Ensure local Ollama service is reachable, starting detached ollama serve if installed.
    running, models = list_ollama_models(ollama_url)
    if running:
        return {"ok": True, "running": True, "models": models, "started": False}
    ollama_bin = _find_ollama_bin()
    if not ollama_bin:
        return {"ok": False, "running": False, "models": [], "message": "Ollama binary not installed."}
    kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([ollama_bin, "serve"], **kwargs)
    except Exception as exc:
        return {"ok": False, "running": False, "models": [], "message": str(exc)}
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        time.sleep(0.5)
        running, models = list_ollama_models(ollama_url)
        if running:
            return {"ok": True, "running": True, "models": models, "started": True}
    return {"ok": False, "running": False, "models": [], "message": "Timed out waiting for ollama serve."}


def _model_matches(target: str, installed: list[str]) -> bool:
    norm = target if ":" in target else f"{target}:latest"
    return any(item == target or item == norm for item in installed)


def ensure_ollama_model(
    ollama_url: str,
    model_name: str,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Auto-pull the target Ollama vision model locally when missing from /api/tags.
    state = ensure_ollama_running(ollama_url)
    if not state.get("running"):
        return {"ok": False, "pulled": False, "model": model_name, "message": state.get("message", "Ollama unavailable.")}
    if _model_matches(model_name, list(state.get("models", []))):
        return {"ok": True, "pulled": False, "already_present": True, "model": model_name}
    if on_progress:
        on_progress(f"Pulling local Ollama model {model_name}...")
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/pull",
        data=json.dumps({"name": model_name, "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        status_text = str(body.get("status", "success"))
        if on_progress:
            on_progress(f"Ollama pull {model_name}: {status_text}")
        return {"ok": True, "pulled": True, "model": model_name, "status": status_text}
    except Exception as exc:
        return {"ok": False, "pulled": False, "model": model_name, "message": str(exc)}


def ensure_whisper_model(model_name: str, on_progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    # Pre-cache faster-whisper weights locally so video transcription works offline.
    if importlib.util.find_spec("faster_whisper") is None:
        return {"ok": False, "model": model_name, "message": "faster-whisper Python package is not installed."}
    if on_progress:
        on_progress(f"Preparing faster-whisper weights ({model_name})...")
    whisper_mod = importlib.import_module("faster_whisper")
    model = None
    try:
        download_fn = getattr(whisper_mod, "download_model", None)
        if callable(download_fn):
            local_path = str(download_fn(model_name))
            return {"ok": True, "model": model_name, "path": local_path}
        model = whisper_mod.WhisperModel(model_name, device="cpu", compute_type="int8")
        return {"ok": True, "model": model_name, "path": "cached"}
    except Exception as exc:
        return {"ok": False, "model": model_name, "message": str(exc)}
    finally:
        if model is not None:
            del model
            gc.collect()


def run_rclone_pull(remote: str, dest_dir: Path, on_progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    # Stream cloud remote files straight to destination drive without caching on system disk.
    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        return {"ok": False, "message": "rclone binary not found on PATH."}
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        rclone_bin,
        "copy",
        remote,
        str(dest_dir),
        "--transfers",
        "4",
        "--checkers",
        "8",
        "--retries",
        "10",
        "--low-level-retries",
        "20",
        "--stats",
        "10s",
        "--stats-one-line",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last_line = ""
    assert proc.stdout is not None
    for line in proc.stdout:
        stripped = line.strip()
        if stripped:
            last_line = stripped
            if on_progress:
                on_progress(stripped)
    code = proc.wait()
    return {"ok": code == 0, "returncode": code, "last_line": last_line}


def extract_video_keyframes(video_path: Path, cache_dir: Path, max_frames: int = 6) -> list[Path]:
    # Extract representative scene-change frames or uniform fallback frames into cache_dir.
    if not shutil.which("ffmpeg"):
        return []
    cache_dir.mkdir(parents=True, exist_ok=True)
    pattern = cache_dir / f"{video_path.stem}_kf_%03d.jpg"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            "select='gt(scene,0.3)',scale='min(896,iw)':-2",
            "-vsync",
            "vfr",
            "-frames:v",
            str(max_frames),
            str(pattern),
        ],
        capture_output=True,
        timeout=120,
        check=False,
    )
    frames = sorted(cache_dir.glob(f"{video_path.stem}_kf_*.jpg"))
    if not frames:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(video_path), "-vf", "fps=1/20,scale='min(896,iw)':-2", "-frames:v", str(max_frames), str(pattern)],
            capture_output=True,
            timeout=120,
            check=False,
        )
        frames = sorted(cache_dir.glob(f"{video_path.stem}_kf_*.jpg"))
    return frames[:max_frames]


def _format_srt_ts(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    hrs, rem = divmod(ms_total, 3600000)
    mins, rem = divmod(rem, 60000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def run_stage3_whisper(cfg: AppConfig, archive_dir: Path, db: ArchiveDatabase) -> dict[str, int]:
    # Transcribe all un-transcribed videos sequentially, then release GPU VRAM.
    if not cfg.enable_whisper or not shutil.which("ffmpeg"):
        return {"transcribed": 0}
    if importlib.util.find_spec("faster_whisper") is None:
        return {"transcribed": 0, "skipped_missing_whisper": 1}

    whisper_mod = importlib.import_module("faster_whisper")
    rows = db.list_pending_whisper()
    if not rows:
        return {"transcribed": 0}

    use_cuda = shutil.which("nvidia-smi") is not None
    device = "cuda" if use_cuda else "cpu"
    compute_type = "float16" if use_cuda else "int8"
    model = whisper_mod.WhisperModel(cfg.whisper_model, device=device, compute_type=compute_type)
    cache_dir = cfg.resolved_work_dir() / "audio_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    count = 0

    try:
        for row in rows:
            ctrl = db.get_control()
            if ctrl.get("stop_requested"):
                break
            rel = str(row["rel_path"])
            video_path = archive_dir / rel
            wav_path = cache_dir / f"{Path(rel).stem}.wav"
            try:
                res = subprocess.run(
                    ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
                    capture_output=True,
                    timeout=300,
                    check=False,
                )
                if res.returncode != 0 or not wav_path.is_file():
                    db.set_whisper_result(rel, "", error_code="ffmpeg_audio_extract")
                    continue
                segments, _ = model.transcribe(str(wav_path), vad_filter=True)
                srt_lines: list[str] = []
                text_parts: list[str] = []
                for idx, seg in enumerate(segments, start=1):
                    text = seg.text.strip()
                    if not text:
                        continue
                    text_parts.append(text)
                    srt_lines.append(f"{idx}\n{_format_srt_ts(seg.start)} --> {_format_srt_ts(seg.end)}\n{text}\n")
                if srt_lines:
                    srt_path = Path(f"{video_path}.srt")
                    tmp_srt = Path(f"{video_path}.srt.tmp")
                    tmp_srt.write_text("\n".join(srt_lines), encoding="utf-8")
                    tmp_srt.replace(srt_path)
                db.set_whisper_result(rel, " ".join(text_parts), error_code="")
                count += 1
            except Exception as exc:
                _LOGGER.debug("Whisper error on %s: %s", rel, exc)
                db.set_error_code(rel, "whisper_runtime_error")
            finally:
                wav_path.unlink(missing_ok=True)
    finally:
        del model
        gc.collect()
    return {"transcribed": count}


def encode_image_resized_b64(img_path: Path, max_dim: int = 896) -> str:
    # Resize image in RAM without modifying original file bytes and return base64 JPEG.
    with Image.open(img_path) as img:
        rgb = img.convert("RGB")
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def call_ollama_vlm(
    ollama_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    images_b64: list[str],
    num_ctx: int = 4096,
) -> dict[str, Any]:
    # Call local Ollama chat endpoint enforcing JSON output.
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.2, "num_ctx": num_ctx},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt, "images": images_b64},
        ],
    }
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = body.get("message", {}).get("content", "{}")
    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("VLM response is not a JSON object.")
    return parsed


def _render_user_prompt(template: str, rel_path: str, date_iso: str, people: list[str], transcript: str) -> str:
    # Substitute placeholders safely without interpreting JSON braces inside template.
    out = template.replace("{rel_path}", rel_path)
    out = out.replace("{date_iso}", date_iso or "unknown")
    out = out.replace("{people}", ", ".join(people) if people else "none")
    return out.replace("{transcript}", (transcript[:1200] if transcript else "none"))


def run_stage4_vlm(cfg: AppConfig, archive_dir: Path, db: ArchiveDatabase, people_map: dict[str, list[str]] | None = None) -> dict[str, int]:
    # Run local VLM captioning sequentially with checkpointing and pause/stop checks.
    prompts = load_prompts(cfg)
    rows = db.list_pending_vlm()
    if rows:
        ensure_ollama_model(cfg.ollama_url, cfg.vlm_model)
    kf_cache = cfg.resolved_work_dir() / "keyframes_cache"
    completed = 0
    avg_ms = float(db.get_control().get("avg_vlm_ms", 0.0) or 0.0)

    for row in rows:
        while db.get_control().get("paused"):
            if db.get_control().get("stop_requested"):
                return {"captioned": completed}
            time.sleep(1.0)
        if db.get_control().get("stop_requested"):
            break

        rel = str(row["rel_path"])
        full = archive_dir / rel
        people = (people_map or {}).get(rel) or json.loads(row["people_json"] or "[]")
        if people:
            db.set_people_json(rel, people)

        t0 = time.monotonic()
        temp_frames: list[Path] = []
        try:
            if row["media_type"] == "image":
                imgs_b64 = [encode_image_resized_b64(full, max_dim=cfg.vlm_max_dim)]
            else:
                temp_frames = extract_video_keyframes(full, kf_cache, max_frames=4)
                if not temp_frames:
                    db.set_error_code(rel, "video_keyframe_empty")
                    continue
                imgs_b64 = [encode_image_resized_b64(fp, max_dim=cfg.vlm_max_dim) for fp in temp_frames]

            user_prompt = _render_user_prompt(
                prompts["user_prompt"],
                rel_path=rel,
                date_iso=str(row["date_iso"] or ""),
                people=people,
                transcript=str(row["transcript_text"] or ""),
            )
            vlm_obj = call_ollama_vlm(
                cfg.ollama_url,
                cfg.vlm_model,
                prompts["system_prompt"],
                user_prompt,
                imgs_b64,
                num_ctx=cfg.vlm_num_ctx,
            )
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            avg_ms = elapsed_ms if avg_ms <= 0 else (0.85 * avg_ms + 0.15 * elapsed_ms)
            db.set_control_avg_vlm_ms(avg_ms)
            db.set_vlm_result(rel, json.dumps(vlm_obj))
            completed += 1
        except json.JSONDecodeError:
            db.set_error_code(rel, "vlm_json_parse_error")
        except Exception as exc:
            _LOGGER.debug("VLM error on %s: %s", rel, exc)
            db.set_error_code(rel, "vlm_request_error")
        finally:
            for fp in temp_frames:
                fp.unlink(missing_ok=True)
    return {"captioned": completed}
