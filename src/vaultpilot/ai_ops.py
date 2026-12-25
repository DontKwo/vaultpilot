"""AI processing stages: rclone source pull, Whisper video transcription, and Ollama VLM."""
import base64
import gc
import hashlib
import importlib
import importlib.util
import io
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.request

from vaultpilot.config import CAPTION_LANGUAGE_PRESETS, AppConfig, load_prompts
from vaultpilot.db import ArchiveDatabase, wait_if_paused_or_stopped
from vaultpilot.media_ops import _ensure_heif_registered, segments_to_vtt
from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

_LOGGER = logging.getLogger(__name__)


def _load_pil_image() -> Any:
    return importlib.import_module("PIL.Image")


def list_ollama_models(ollama_url: str, timeout_sec: float = 0.5) -> tuple[bool, list[str]]:
    # Probe Ollama /api/tags and return (is_running, installed_model_names).
    try:
        req = urllib.request.Request(f"{ollama_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [str(item.get("name", "")) for item in payload.get("models", []) if item.get("name")]
        return True, models
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        _LOGGER.debug("Ollama tags check failed: %s", exc)
        return False, []


def ensure_ollama_running(ollama_url: str, timeout_sec: float = 12.0) -> dict[str, Any]:
    # Ensure local Ollama service is reachable, starting detached ollama serve if installed.
    running, models = list_ollama_models(ollama_url)
    if running:
        return {"ok": True, "running": True, "models": models, "started": False}
    ollama_bin = resolve_tool("ollama")
    if not ollama_bin:
        return {"ok": False, "running": False, "models": [], "message": "Ollama binary not installed."}
    kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": build_tool_env()}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([ollama_bin, "serve"], **kwargs)
    except OSError as exc:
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
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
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
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        return {"ok": False, "model": model_name, "message": str(exc)}
    finally:
        if model is not None:
            del model
            gc.collect()


def run_rclone_pull(remote: str, dest_dir: Path, on_progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    # Stream only new or newer remote files onto destination drive without overwriting local sidecars or EXIF updates.
    rclone_bin = resolve_tool("rclone")
    if not rclone_bin:
        return {"ok": False, "message": "rclone binary not found."}
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        rclone_bin,
        "copy",
        remote,
        str(dest_dir),
        "--update",
        "--exclude",
        "*.xmp",
        "--exclude",
        "*.srt",
        "--exclude",
        "*.tmp",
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
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=build_tool_env(), **no_window_popen_kwargs())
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
    # Extract scene-change frames safely with collision-free hashed file prefixes.
    ffmpeg_bin = resolve_tool("ffmpeg")
    if not ffmpeg_bin:
        return []
    cache_dir.mkdir(parents=True, exist_ok=True)
    tag = hashlib.sha1(video_path.as_posix().encode("utf-8")).hexdigest()[:12]
    pattern = cache_dir / f"kf_{tag}_%03d.jpg"
    env = build_tool_env()
    subprocess.run(
        [
            ffmpeg_bin,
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
        env=env,
        **no_window_popen_kwargs(),
    )
    frames = sorted(cache_dir.glob(f"kf_{tag}_*.jpg"))
    if not frames:
        subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(video_path), "-vf", "fps=1/20,scale='min(896,iw)':-2", "-frames:v", str(max_frames), str(pattern)],
            capture_output=True,
            timeout=120,
            check=False,
            env=env,
            **no_window_popen_kwargs(),
        )
        frames = sorted(cache_dir.glob(f"kf_{tag}_*.jpg"))
    return frames[:max_frames]


def _format_srt_ts(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    hrs, rem = divmod(ms_total, 3600000)
    mins, rem = divmod(rem, 60000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _open_whisper_model(whisper_mod: Any, model_name: str, on_progress: Callable[[str], None] | None) -> Any:
    # Prefer CUDA GPU execution when NVIDIA drivers & libraries work, falling back to CPU int8 cleanly.
    if resolve_tool("nvidia-smi"):
        try:
            return whisper_mod.WhisperModel(model_name, device="cuda", compute_type="float16")
        except Exception as exc:
            if on_progress:
                on_progress(f"Whisper CUDA fallback to CPU int8 ({exc}).")
    return whisper_mod.WhisperModel(model_name, device="cpu", compute_type="int8")


def _transcribe_single_video(
    model: Any,
    ffmpeg_bin: str,
    archive_dir: Path,
    cache_dir: Path,
    rel: str,
    db: ArchiveDatabase,
    env: dict[str, str],
) -> bool:
    # Extract 16kHz mono WAV to a hashed temp path, transcribe via Whisper, and write .srt sidecar.
    video_path = archive_dir / rel
    wav_tag = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:16]
    wav_path = cache_dir / f"{wav_tag}.wav"
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
            capture_output=True,
            timeout=300,
            check=False,
            env=env,
            **no_window_popen_kwargs(),
        )
        if res.returncode != 0 or not wav_path.is_file():
            db.set_whisper_result(rel, "", error_code="ffmpeg_audio_extract")
            return False
        segments, _ = model.transcribe(str(wav_path), vad_filter=True)
        srt_lines: list[str] = []
        text_parts: list[str] = []
        cue_rows: list[dict[str, Any]] = []
        for s_idx, seg in enumerate(segments, start=1):
            text = seg.text.strip()
            if not text:
                continue
            start_s = round(float(seg.start), 3)
            end_s = round(float(seg.end), 3)
            text_parts.append(text)
            cue_rows.append({"start": start_s, "end": end_s, "text": text})
            srt_lines.append(f"{s_idx}\n{_format_srt_ts(start_s)} --> {_format_srt_ts(end_s)}\n{text}\n")
        if srt_lines:
            srt_path = Path(f"{video_path}.srt")
            tmp_srt = Path(f"{video_path}.srt.tmp")
            tmp_srt.write_text("\n".join(srt_lines), encoding="utf-8")
            tmp_srt.replace(srt_path)
            vtt_path = Path(f"{video_path}.vtt")
            tmp_vtt = Path(f"{video_path}.vtt.tmp")
            tmp_vtt.write_text(segments_to_vtt(cue_rows), encoding="utf-8")
            tmp_vtt.replace(vtt_path)
        db.set_whisper_result(rel, " ".join(text_parts), error_code="", segments=cue_rows)
        return True
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as exc:
        _LOGGER.debug("Whisper error on %s: %s", rel, exc)
        db.set_error_code(rel, "whisper_runtime_error")
        return False
    finally:
        wav_path.unlink(missing_ok=True)


def run_stage3_whisper(
    cfg: AppConfig,
    archive_dir: Path,
    db: ArchiveDatabase,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    # Transcribe un-transcribed videos sequentially with hashed WAV temp paths, then unload VRAM.
    ffmpeg_bin = resolve_tool("ffmpeg")
    if not cfg.enable_whisper or not ffmpeg_bin:
        return {"transcribed": 0}
    if importlib.util.find_spec("faster_whisper") is None:
        return {"transcribed": 0, "skipped_missing_whisper": 1}

    whisper_mod = importlib.import_module("faster_whisper")
    rows = db.list_pending_whisper()
    if not rows:
        return {"transcribed": 0}

    model = _open_whisper_model(whisper_mod, cfg.whisper_model, on_progress)
    cache_dir = cfg.resolved_work_dir() / "audio_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    env = build_tool_env()

    try:
        for idx, row in enumerate(rows, start=1):
            if wait_if_paused_or_stopped(db):
                break
            if _transcribe_single_video(model, ffmpeg_bin, archive_dir, cache_dir, str(row["rel_path"]), db, env):
                count += 1
                if on_progress and (count % 5 == 0 or idx == len(rows)):
                    on_progress(f"Stage 3 Whisper: transcribed {count}/{len(rows)} videos...")
    finally:
        del model
        gc.collect()
    return {"transcribed": count}


def encode_image_resized_b64(img_path: Path, max_dim: int = 896) -> str:
    # Resize image in RAM without modifying original file bytes and return base64 JPEG.
    _ensure_heif_registered()
    pil_image = _load_pil_image()
    with pil_image.open(img_path) as img:
        rgb = img.convert("RGB")
        rgb.thumbnail((max_dim, max_dim), pil_image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def parse_vlm_json_object(content: str) -> dict[str, Any]:
    # Parse Ollama response JSON cleanly even when wrapped in markdown code fences.
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("VLM response is not a JSON object.")
    return parsed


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
    content = str(body.get("message", {}).get("content", "{}"))
    return parse_vlm_json_object(content)


def _render_user_prompt(
    template: str,
    rel_path: str,
    date_iso: str,
    people: list[str],
    transcript: str,
    language_name: str = "English",
) -> str:
    # Substitute placeholders safely without interpreting JSON braces inside template.
    has_lang_placeholder = "{language}" in template
    out = template.replace("{rel_path}", rel_path)
    out = out.replace("{date_iso}", date_iso or "unknown")
    out = out.replace("{people}", ", ".join(people) if people else "none")
    out = out.replace("{transcript}", (transcript[:1200] if transcript else "none"))
    out = out.replace("{language}", language_name)
    if not has_lang_placeholder:
        out = f"{out}\nRespond in {language_name}; keep tags lowercase in {language_name}."
    return out


def run_stage4_vlm(
    cfg: AppConfig,
    archive_dir: Path,
    db: ArchiveDatabase,
    people_map: dict[str, list[str]] | None = None,
    recaption_on_people_change: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Run local VLM captioning on new, changed, or newly face-tagged diff items cleanly.
    people_diffs = 0
    if people_map:
        stored_people = db.get_people_state_map()
        for rel_key, new_names in people_map.items():
            if rel_key not in stored_people:
                continue
            normalized = sorted(str(person) for person in new_names if str(person))
            if normalized != stored_people[rel_key]:
                db.update_people_diff(rel_key, normalized, mark_recaption=recaption_on_people_change)
                people_diffs += 1
        if people_diffs and on_progress:
            on_progress(f"Stage 4 VLM: queued {people_diffs} item(s) with updated Immich face names...")

    prompts = load_prompts(cfg)
    rows = db.list_pending_vlm()
    if not rows:
        return {"captioned": 0, "people_diffs": people_diffs, "ok": True}

    ready = ensure_ollama_model(cfg.ollama_url, cfg.vlm_model, on_progress=on_progress)
    ready_ok = bool(ready.get("ok"))
    if not ready_ok and on_progress:
        on_progress(f"Ollama setup note: {ready.get('message', 'Model unavailable.')}")

    kf_cache = cfg.resolved_work_dir() / "keyframes_cache"
    completed = 0
    consecutive_req_errors = 0
    error_limit = 5 if ready_ok else 1
    avg_ms = float(db.get_control().get("avg_vlm_ms", 0.0) or 0.0)

    for idx, row in enumerate(rows, start=1):
        if wait_if_paused_or_stopped(db):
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

            language_name = CAPTION_LANGUAGE_PRESETS.get(cfg.caption_language, "English")
            user_prompt = _render_user_prompt(
                prompts["user_prompt"],
                rel_path=rel,
                date_iso=str(row["date_iso"] or ""),
                people=people,
                transcript=str(row["transcript_text"] or ""),
                language_name=language_name,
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
            consecutive_req_errors = 0
            if on_progress and (completed % 10 == 0 or idx == len(rows)):
                on_progress(f"Stage 4 VLM: captioned {completed}/{len(rows)} items...")
        except (json.JSONDecodeError, ValueError):
            consecutive_req_errors = 0
            db.set_error_code(rel, "vlm_json_parse_error")
        except (OSError, urllib.error.URLError, RuntimeError) as exc:
            _LOGGER.debug("VLM error on %s: %s", rel, exc)
            db.set_error_code(rel, "vlm_request_error")
            consecutive_req_errors += 1
            if consecutive_req_errors >= error_limit:
                detail = str(ready.get("message") or exc) if not ready_ok else str(exc)
                msg = f"Stage 4 halted after {consecutive_req_errors} Ollama failure(s): {detail}"
                if on_progress:
                    on_progress(msg)
                return {"captioned": completed, "ok": False, "message": msg}
        finally:
            for fp in temp_frames:
                fp.unlink(missing_ok=True)
    return {"captioned": completed, "people_diffs": people_diffs, "ok": True}
