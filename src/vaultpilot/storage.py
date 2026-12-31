"""Cross-platform drive inspection, safe format planning, and verified backup mirroring."""
import ctypes
import hashlib
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import platform
import shutil
import subprocess
from typing import Any, Callable

from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

_LOGGER = logging.getLogger(__name__)


def _normalize_drive_target(target: str) -> str:
    clean = target.strip()
    if platform.system().lower() == "windows" and len(clean) >= 2 and clean[1] == ":":
        return f"{clean[0].upper()}:"
    return clean.rstrip("/\\") or "/"


def is_admin() -> bool:
    # Check whether the current process has elevated OS administrator privileges.
    if platform.system().lower() == "windows":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def is_system_target(target: str) -> bool:
    # Block formatting OS boot partitions and home roots unconditionally.
    norm = _normalize_drive_target(target)
    if platform.system().lower() == "windows":
        sys_drive = _normalize_drive_target(os.environ.get("SystemDrive", "C:"))
        return norm.upper() == sys_drive.upper()
    return norm in {"/", "/boot", "/System", "/home", "/Users"}


def list_storage_volumes() -> list[dict[str, Any]]:
    # List mounted volumes with filesystem type and capacity across Windows, Linux, and macOS.
    sys_name = platform.system().lower()
    if sys_name == "windows":
        ps_cmd = (
            "Get-Volume | Where-Object {$_.DriveLetter} | "
            "Select-Object DriveLetter,FileSystemLabel,FileSystem,SizeRemaining,Size | ConvertTo-Json"
        )
        try:
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=10, check=False, **no_window_popen_kwargs())
            raw = json.loads(res.stdout or "[]")
            rows = raw if isinstance(raw, list) else [raw]
            out: list[dict[str, Any]] = []
            sys_drive = _normalize_drive_target(os.environ.get("SystemDrive", "C:"))
            for row in rows:
                letter = f"{str(row.get('DriveLetter', '')).upper()}:"
                total_gb = round(float(row.get("Size") or 0) / (1024**3), 2)
                free_gb = round(float(row.get("SizeRemaining") or 0) / (1024**3), 2)
                out.append(
                    {
                        "drive": letter,
                        "label": str(row.get("FileSystemLabel") or ""),
                        "filesystem": str(row.get("FileSystem") or "unknown"),
                        "free_gb": free_gb,
                        "total_gb": total_gb,
                        "is_system": letter == sys_drive,
                    }
                )
            return out
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
            _LOGGER.debug("Windows Get-Volume fallback: %s", exc)
    elif sys_name == "linux" and resolve_tool("lsblk"):
        lsblk_bin = resolve_tool("lsblk") or "lsblk"
        try:
            res = subprocess.run([lsblk_bin, "-J", "-b", "-o", "NAME,MOUNTPOINT,FSTYPE,SIZE,FSAVAIL,LABEL"], capture_output=True, text=True, timeout=10, check=False)
            data = json.loads(res.stdout or "{}")
            out = []
            for dev in data.get("blockdevices", []):
                children = dev.get("children") or [dev]
                for part in children:
                    mnt = str(part.get("mountpoint") or "")
                    if not mnt:
                        continue
                    out.append(
                        {
                            "drive": mnt,
                            "label": str(part.get("label") or ""),
                            "filesystem": str(part.get("fstype") or "unknown"),
                            "free_gb": round(float(part.get("fsavail") or 0) / (1024**3), 2),
                            "total_gb": round(float(part.get("size") or 0) / (1024**3), 2),
                            "is_system": is_system_target(mnt),
                        }
                    )
            return out
        except Exception as exc:
            _LOGGER.debug("Linux lsblk fallback: %s", exc)

    usage = shutil.disk_usage(Path.home())
    return [
        {
            "drive": str(Path.home().anchor or "/"),
            "label": "Primary",
            "filesystem": "APFS" if sys_name == "darwin" else "local",
            "free_gb": round(usage.free / (1024**3), 2),
            "total_gb": round(usage.total / (1024**3), 2),
            "is_system": True,
        }
    ]


def evaluate_drive_health(target_path: str, immich_dir: str = "") -> dict[str, Any]:
    # Inspect free space, FAT32 4 GB limit, and Immich Postgres exFAT safety.
    path = Path(target_path) if target_path else Path.cwd()
    anchor = path.drive or str(path.anchor or "/")
    volumes = list_storage_volumes()
    matched = next((v for v in volumes if v["drive"].upper() == _normalize_drive_target(anchor).upper()), None)
    fs = str(matched["filesystem"]) if matched else "unknown"
    warnings: list[str] = []
    if fs.upper() in {"FAT32", "MSDOS", "VFAT"}:
        warnings.append("FAT32 blocks video files over 4 GB. Format to NTFS (Windows), APFS (macOS), ext4 (Linux), or exFAT.")
    elif fs.upper() == "EXFAT":
        warnings.append("exFAT works cleanly across Windows and macOS for media files, but keep Immich Postgres DB on an internal SSD.")

    if immich_dir:
        im_path = Path(immich_dir)
        im_anchor = im_path.drive or str(im_path.anchor or "/")
        im_match = next((v for v in volumes if v["drive"].upper() == _normalize_drive_target(im_anchor).upper()), None)
        im_fs = str(im_match["filesystem"]) if im_match else "unknown"
        if im_fs.upper() in {"EXFAT", "FAT32", "MSDOS", "VFAT"}:
            warnings.append(f"Immich folder ({immich_dir}) is on {im_fs}; move Immich Compose/Postgres directory onto an internal SSD (NTFS/APFS/ext4).")

    probe = path if path.exists() else (path.parent if path.parent.exists() else Path.cwd())
    usage = shutil.disk_usage(probe)
    free_gb = round(usage.free / (1024**3), 2)
    return {
        "target": target_path,
        "filesystem": fs,
        "free_gb": free_gb,
        "warnings": warnings,
        "volumes": volumes,
        "is_admin": is_admin(),
    }


def build_format_plan(
    drive_target: str,
    filesystem: str = "exfat",
    label: str = "VaultArchive",
    protected_paths: tuple[str, ...] = (),
) -> dict[str, Any]:
    # Generate a guarded Windows format command plus confirmation token without running it.
    if not drive_target.strip():
        return {"ok": False, "message": "Select a non-system target drive first."}
    norm = _normalize_drive_target(drive_target)
    if is_system_target(norm):
        return {"ok": False, "message": f"Blocked: {norm} is protected as a system volume."}
    if platform.system().lower() != "windows":
        return {"ok": False, "message": "Formatting from VaultPilot is available on Windows only. Use Disk Utility on macOS or GNOME Disks on Linux."}
    for guarded in protected_paths:
        if guarded.strip() and PureWindowsPath(guarded).drive.upper() == norm.upper():
            return {"ok": False, "message": f"Blocked: {norm} holds a VaultPilot folder ({guarded}). Pick a different drive."}
    fs_clean = filesystem.strip().lower()
    if fs_clean not in {"ntfs", "exfat", "ext4", "apfs"}:
        return {"ok": False, "message": f"Unsupported filesystem choice: {filesystem}"}
    safe_label = "".join(ch for ch in label if ch.isalnum() or ch in ("_", "-"))[:16] or "VaultArchive"
    letter = norm[0].upper()
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        f"Format-Volume -DriveLetter '{letter}' -FileSystem {fs_clean.upper()} -NewFileSystemLabel '{safe_label}' -Confirm:$false",
    ]
    return {
        "ok": True,
        "drive": norm,
        "filesystem": fs_clean,
        "label": safe_label,
        "cmd": cmd,
        "confirm_token": f"FORMAT {norm}",
        "requires_admin": not is_admin(),
    }


def execute_format_volume(
    drive_target: str,
    filesystem: str,
    label: str,
    confirm_token: str,
    confirmed: bool = False,
    protected_paths: tuple[str, ...] = (),
) -> dict[str, Any]:
    # Execute volume formatting strictly after double confirmation, token match, and admin check.
    plan = build_format_plan(drive_target, filesystem=filesystem, label=label, protected_paths=protected_paths)
    if not plan.get("ok"):
        return plan
    if not confirmed or confirm_token.strip() != plan["confirm_token"]:
        return {
            "ok": False,
            "message": f"Type exact token '{plan['confirm_token']}' and confirm before formatting.",
            "confirm_token": plan["confirm_token"],
        }
    if plan.get("requires_admin"):
        return {
            "ok": False,
            "requires_admin": True,
            "message": "Windows volume formatting requires Administrator privileges. Re-launch VaultPilot as Administrator or run the previewed PowerShell command in an elevated shell.",
            "cmd": plan["cmd"],
        }
    res = subprocess.run(plan["cmd"], capture_output=True, text=True, timeout=600, check=False, env=build_tool_env(), **no_window_popen_kwargs())
    return {"ok": res.returncode == 0, "returncode": res.returncode, "stdout": res.stdout[-1200:], "stderr": res.stderr[-1200:]}


def _sha256_quick(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1048576):
            h.update(chunk)
    return h.hexdigest()


def mirror_archive_backup(
    source_dir: Path,
    backup_dir: Path,
    verify_hashes: bool = False,
    on_progress: Callable[[str], None] | None = None,
    redacted: bool = False,
) -> dict[str, Any]:
    # Mirror enriched media and sidecars cleanly to a backup drive with live telemetry.
    src = source_dir.resolve()
    dst = backup_dir.resolve()
    if not src.is_dir():
        return {"ok": False, "message": "Source archive folder does not exist."}
    if src == dst or dst.is_relative_to(src):
        return {"ok": False, "message": "Backup destination cannot be identical to or inside source folder."}
    dst.mkdir(parents=True, exist_ok=True)

    src_files = [item for item in src.rglob("*") if item.is_file()]
    total_files = len(src_files)
    copied = 0
    skipped = 0

    if on_progress:
        msg = f"Mirroring {total_files} files cleanly..." if redacted else f"Mirroring {total_files} files from {src} to {dst}..."
        on_progress(msg)

    for idx, item in enumerate(src_files, start=1):
        rel = item.relative_to(src)
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        src_st = item.stat()
        needs_copy = not target.exists()
        if not needs_copy:
            dst_st = target.stat()
            needs_copy = dst_st.st_size != src_st.st_size or abs(dst_st.st_mtime - src_st.st_mtime) > 2.0
        if needs_copy:
            shutil.copy2(item, target)
            copied += 1
        else:
            skipped += 1
        if on_progress and (idx % 200 == 0 or idx == total_files):
            on_progress(f"Mirror copy: {idx}/{total_files} files ({copied} updated, {skipped} unchanged)...")
    ok = True
    method = "python_copy2"

    mismatches: list[str] = []
    verified = 0
    if verify_hashes:
        if on_progress:
            on_progress(f"Verifying SHA-256 checksums across {total_files} mirrored files...")
        for idx, item in enumerate(src_files, start=1):
            rel = item.relative_to(src)
            dst_file = dst / rel
            if not dst_file.is_file() or _sha256_quick(item) != _sha256_quick(dst_file):
                mismatches.append(rel.as_posix())
            else:
                verified += 1
            if on_progress and idx % 200 == 0:
                on_progress(f"SHA-256 verify: {idx}/{total_files} checked...")
        ok = len(mismatches) == 0

    return {
        "ok": ok,
        "method": method,
        "total_source": total_files,
        "copied": copied,
        "skipped": skipped,
        "verified": verified,
        "mismatch_count": len(mismatches),
        "mismatches": [] if redacted else mismatches[:20],
    }


def verify_archive_backup(
    source_dir: Path,
    backup_dir: Path,
    on_progress: Callable[[str], None] | None = None,
    redacted: bool = False,
) -> dict[str, Any]:
    # Read-only SHA-256 comparison across source archive and backup folder reporting missing, different, and extra files.
    src = source_dir.resolve()
    dst = backup_dir.resolve()
    if not src.is_dir():
        return {"ok": False, "message": "Source archive folder does not exist."}
    if not dst.is_dir():
        return {"ok": False, "message": "Backup destination folder does not exist."}

    src_map = {item.relative_to(src).as_posix(): item for item in src.rglob("*") if item.is_file()}
    dst_map = {item.relative_to(dst).as_posix(): item for item in dst.rglob("*") if item.is_file()}

    missing: list[str] = []
    different: list[str] = []
    extra = sorted(rel for rel in dst_map if rel not in src_map)
    verified = 0

    total_src = len(src_map)
    for idx, (rel, src_file) in enumerate(sorted(src_map.items()), start=1):
        dst_file = dst_map.get(rel)
        if dst_file is None:
            missing.append(rel)
        elif _sha256_quick(src_file) != _sha256_quick(dst_file):
            different.append(rel)
        else:
            verified += 1
        if on_progress and (idx % 200 == 0 or idx == total_src):
            on_progress(f"Backup verify: {idx}/{total_src} checked...")

    ok = len(missing) == 0 and len(different) == 0 and len(extra) == 0
    return {
        "ok": ok,
        "total_source": total_src,
        "total_backup": len(dst_map),
        "verified": verified,
        "missing_count": len(missing),
        "different_count": len(different),
        "extra_count": len(extra),
        "missing": [] if redacted else missing[:50],
        "different": [] if redacted else different[:50],
        "extra": [] if redacted else extra[:50],
    }
