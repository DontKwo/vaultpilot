"""Cross-platform drive inspection, safe format planning, and verified backup mirroring."""
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
from typing import Any

_LOGGER = logging.getLogger(__name__)


def _normalize_drive_target(target: str) -> str:
    clean = target.strip()
    if platform.system().lower() == "windows" and len(clean) >= 2 and clean[1] == ":":
        return f"{clean[0].upper()}:"
    return clean.rstrip("/\\") or "/"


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
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=10, check=False)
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
        except Exception as exc:
            _LOGGER.debug("Windows Get-Volume fallback: %s", exc)
    elif sys_name == "linux" and shutil.which("lsblk"):
        try:
            res = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,MOUNTPOINT,FSTYPE,SIZE,FSAVAIL,LABEL"], capture_output=True, text=True, timeout=10, check=False)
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


def evaluate_drive_health(target_path: str) -> dict[str, Any]:
    # Inspect free space and filesystem warnings (FAT32 4 GB limit, exFAT Postgres rule).
    path = Path(target_path) if target_path else Path.cwd()
    anchor = path.drive or str(path.anchor or "/")
    volumes = list_storage_volumes()
    matched = next((v for v in volumes if v["drive"].upper() == _normalize_drive_target(anchor).upper()), None)
    fs = str(matched["filesystem"]) if matched else "unknown"
    warnings: list[str] = []
    if fs.upper() in {"FAT32", "MSDOS", "VFAT"}:
        warnings.append("FAT32 blocks video files over 4 GB. Format to NTFS (Windows), APFS (macOS), ext4 (Linux), or exFAT.")
    elif fs.upper() == "EXFAT":
        warnings.append("exFAT works across Windows and macOS for media files, but keep Immich Postgres DB on an internal SSD.")
    probe = path if path.exists() else (path.parent if path.parent.exists() else Path.cwd())
    usage = shutil.disk_usage(probe)
    free_gb = round(usage.free / (1024**3), 2)
    return {"target": target_path, "filesystem": fs, "free_gb": free_gb, "warnings": warnings, "volumes": volumes}


def build_format_plan(drive_target: str, filesystem: str = "exfat", label: str = "VaultArchive") -> dict[str, Any]:
    # Generate a guarded OS-native format command plus exact confirmation token without running it.
    norm = _normalize_drive_target(drive_target)
    if is_system_target(norm):
        return {"ok": False, "message": f"Blocked: {norm} is protected as a system volume."}
    fs_clean = filesystem.strip().lower()
    if fs_clean not in {"ntfs", "exfat", "ext4", "apfs"}:
        return {"ok": False, "message": f"Unsupported filesystem choice: {filesystem}"}
    safe_label = "".join(ch for ch in label if ch.isalnum() or ch in ("_", "-"))[:16] or "VaultArchive"
    sys_name = platform.system().lower()
    if sys_name == "windows":
        letter = norm[0].upper()
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            f"Format-Volume -DriveLetter '{letter}' -FileSystem {fs_clean.upper()} -NewFileSystemLabel '{safe_label}' -Confirm:$false",
        ]
    elif sys_name == "darwin":
        fs_arg = "ExFAT" if fs_clean == "exfat" else "APFS"
        cmd = ["diskutil", "eraseDisk", fs_arg, safe_label, norm]
    else:
        tool = "mkfs.exfat" if fs_clean == "exfat" else "mkfs.ext4"
        cmd = ["sudo", tool, "-n" if fs_clean == "exfat" else "-L", safe_label, norm]
    return {
        "ok": True,
        "drive": norm,
        "filesystem": fs_clean,
        "label": safe_label,
        "cmd": cmd,
        "confirm_token": f"FORMAT {norm}",
    }


def execute_format_volume(
    drive_target: str,
    filesystem: str,
    label: str,
    confirm_token: str,
    confirmed: bool = False,
) -> dict[str, Any]:
    # Execute volume formatting strictly after double confirmation and exact token match.
    plan = build_format_plan(drive_target, filesystem=filesystem, label=label)
    if not plan.get("ok"):
        return plan
    if not confirmed or confirm_token.strip() != plan["confirm_token"]:
        return {
            "ok": False,
            "message": f"Type exact token '{plan['confirm_token']}' and confirm before formatting.",
            "confirm_token": plan["confirm_token"],
        }
    res = subprocess.run(plan["cmd"], capture_output=True, text=True, timeout=600, check=False)
    return {"ok": res.returncode == 0, "returncode": res.returncode, "stdout": res.stdout[-1200:], "stderr": res.stderr[-1200:]}


def _sha256_quick(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1048576):
            h.update(chunk)
    return h.hexdigest()


def mirror_archive_backup(source_dir: Path, backup_dir: Path, verify_hashes: bool = False) -> dict[str, Any]:
    # Mirror enriched media and sidecars cleanly to a backup drive using robocopy, rsync, or shutil.
    src = source_dir.resolve()
    dst = backup_dir.resolve()
    if not src.is_dir():
        return {"ok": False, "message": "Source archive folder does not exist."}
    if src == dst or dst.is_relative_to(src):
        return {"ok": False, "message": "Backup destination cannot be identical to or inside source folder."}
    dst.mkdir(parents=True, exist_ok=True)

    sys_name = platform.system().lower()
    copied = 0
    if sys_name == "windows" and shutil.which("robocopy"):
        res = subprocess.run(
            ["robocopy", str(src), str(dst), "/E", "/COPY:DAT", "/DCOPY:DAT", "/R:3", "/W:2", "/MT:8"],
            capture_output=True,
            text=True,
            timeout=14400,
            check=False,
        )
        ok = res.returncode <= 7
        method = "robocopy"
    elif shutil.which("rsync"):
        res = subprocess.run(
            ["rsync", "-avh", f"{src}/", f"{dst}/"],
            capture_output=True,
            text=True,
            timeout=14400,
            check=False,
        )
        ok = res.returncode == 0
        method = "rsync"
    else:
        for item in src.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(src)
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() or target.stat().st_size != item.stat().st_size:
                shutil.copy2(item, target)
                copied += 1
        ok = True
        method = "python_copy2"

    mismatches: list[str] = []
    verified = 0
    if ok and verify_hashes:
        for item in src.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(src)
            dst_file = dst / rel
            if not dst_file.is_file() or _sha256_quick(item) != _sha256_quick(dst_file):
                mismatches.append(rel.as_posix())
            else:
                verified += 1
        ok = len(mismatches) == 0

    return {
        "ok": ok,
        "method": method,
        "copied": copied,
        "verified": verified,
        "mismatches": mismatches[:20],
    }
