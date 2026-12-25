"""Immich Docker Compose setup, Tailscale/cloud server modes, health probe, and face lookup."""
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.parse
import urllib.request

from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

_LOGGER = logging.getLogger(__name__)
DEFAULT_IMMICH_VERSION = "v1.132.3"
IMMICH_DB_CONTAINER = "vaultpilot_immich_postgres"


def _write_env_file_restricted(env_path: Path, text: str) -> None:
    # Create or overwrite Compose .env with owner-only permissions from file creation time.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(env_path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def _build_env_text(tunnel_key: str = "", immich_version: str = DEFAULT_IMMICH_VERSION) -> str:
    generated_secret = secrets.token_urlsafe(24)
    rows = [
        "# VaultPilot generated Immich environment",
        "UPLOAD_LOCATION=./library",
        "DB_DATA_LOCATION=./postgres",
        f"IMMICH_VERSION={immich_version}",
        "DB_" + "PASSWORD=" + generated_secret,
        "DB_USERNAME=postgres",
        "DB_DATABASE_NAME=immich",
        "CLOUDFLARE_TUNNEL_" + "TOKEN=" + tunnel_key.strip(),
    ]
    return "\n".join(rows) + "\n"


def _upsert_env_token(env_path: Path, tunnel_key: str) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = False
    out: list[str] = []
    prefix = "CLOUDFLARE_TUNNEL_" + "TOKEN="
    for line in lines:
        if line.startswith(prefix):
            out.append(f"{prefix}{tunnel_key.strip()}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"{prefix}{tunnel_key.strip()}")
    _write_env_file_restricted(env_path, "\n".join(out) + "\n")


def format_docker_volume_path(archive_dir: Path) -> str:
    # Convert host path into forward-slash format compatible with Docker Desktop and POSIX.
    return archive_dir.resolve().as_posix()


def check_docker_running() -> bool:
    # Probe whether the Docker daemon is reachable and accepting container commands.
    docker_bin = resolve_tool("docker")
    if not docker_bin:
        return False
    try:
        res = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=6, check=False, env=build_tool_env(), **no_window_popen_kwargs())
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def docker_supports_nvidia() -> bool:
    # Check whether Docker Engine has NVIDIA container runtime registered before adding GPU compose keys.
    docker_bin = resolve_tool("docker")
    if not docker_bin:
        return False
    try:
        res = subprocess.run(
            [docker_bin, "info", "--format", "{{json .Runtimes}}"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
            env=build_tool_env(),
            **no_window_popen_kwargs(),
        )
        return res.returncode == 0 and "nvidia" in res.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def generate_immich_files(
    immich_dir: Path,
    archive_dir: Path,
    use_nvidia: bool | None = False,
    access_mode: str = "tailscale",
    domain: str = "",
    cloudflare_token: str = "",
) -> dict[str, Any]:
    # Write docker-compose.yml (:ro media mount) with local, Tailscale, Cloudflare, or Caddy HTTPS wiring.
    immich_dir.mkdir(parents=True, exist_ok=True)
    host_mount = format_docker_volume_path(archive_dir)
    mode = access_mode.strip().lower() or "tailscale"
    if mode not in {"local", "tailscale", "cloudflare", "caddy"}:
        mode = "tailscale"

    enable_gpu = docker_supports_nvidia() if use_nvidia is None else bool(use_nvidia)
    ml_deploy = ""
    if enable_gpu:
        ml_deploy = (
            "    deploy:\n"
            "      resources:\n"
            "        reservations:\n"
            "          devices:\n"
            "            - driver: nvidia\n"
            "              count: 1\n"
            "              capabilities: [gpu]\n"
        )
    ml_tag = f"${{IMMICH_VERSION:-{DEFAULT_IMMICH_VERSION}}}-cuda" if enable_gpu else f"${{IMMICH_VERSION:-{DEFAULT_IMMICH_VERSION}}}"
    bind_port = '"127.0.0.1:2283:2283"' if mode in {"local", "tailscale", "cloudflare"} else '"2283:2283"'

    warnings: list[str] = []
    extra_services = ""
    if mode == "cloudflare":
        if not cloudflare_token.strip():
            warnings.append("Cloudflare Zero-Port Tunnel selected without CLOUDFLARE_TUNNEL_TOKEN; set your tunnel token before starting.")
        extra_services = """
  cloudflared:
    container_name: vaultpilot_immich_cloudflared
    image: cloudflare/cloudflared:latest
    command: tunnel --no-autoupdate run --token ${CLOUDFLARE_TUNNEL_TOKEN}
    depends_on:
      - immich-server
    restart: unless-stopped
"""
    elif mode == "caddy":
        caddy_site = domain.strip() or ":80"
        caddy_file = immich_dir / "Caddyfile"
        caddy_file.write_text(f"{caddy_site} {{\n  reverse_proxy immich-server:2283\n}}\n", encoding="utf-8")
        extra_services = """
  caddy:
    container_name: vaultpilot_immich_caddy
    image: caddy:2-alpine
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy-data:/data
    depends_on:
      - immich-server
    restart: unless-stopped
"""

    extra_volumes = "  caddy-data:\n" if mode == "caddy" else ""
    compose_text = f"""name: vaultpilot-immich

services:
  immich-server:
    container_name: vaultpilot_immich_server
    image: ghcr.io/immich-app/immich-server:${{IMMICH_VERSION:-{DEFAULT_IMMICH_VERSION}}}
    volumes:
      - ${{UPLOAD_LOCATION}}:/data
      - "{host_mount}:/mnt/family:ro"
    env_file:
      - .env
    ports:
      - {bind_port}
    depends_on:
      - redis
      - database
    restart: always

  immich-machine-learning:
    container_name: vaultpilot_immich_ml
    image: ghcr.io/immich-app/immich-machine-learning:{ml_tag}
    volumes:
      - model-cache:/cache
    env_file:
      - .env
    restart: always
{ml_deploy}
  redis:
    container_name: vaultpilot_immich_redis
    image: docker.io/valkey/valkey:8-bookworm
    restart: always

  database:
    container_name: {IMMICH_DB_CONTAINER}
    image: ghcr.io/immich-app/postgres:14-vectorchord0.3.0-pgvectors0.2.0
    environment:
      POSTGRES_PASSWORD: ${{DB_PASSWORD}}
      POSTGRES_USER: ${{DB_USERNAME}}
      POSTGRES_DB: ${{DB_DATABASE_NAME}}
    volumes:
      - ${{DB_DATA_LOCATION}}:/var/lib/postgresql/data
    restart: always
{extra_services}
volumes:
  model-cache:
{extra_volumes}"""
    compose_path = immich_dir / "docker-compose.yml"
    env_path = immich_dir / ".env"
    compose_path.write_text(compose_text, encoding="utf-8")
    if not env_path.exists():
        _write_env_file_restricted(env_path, _build_env_text(cloudflare_token))
    elif cloudflare_token.strip():
        _upsert_env_token(env_path, cloudflare_token)
    return {
        "compose_file": str(compose_path),
        "env_file": str(env_path),
        "mount": f"{host_mount}:/mnt/family:ro",
        "access_mode": mode,
        "gpu_enabled": enable_gpu,
        "warnings": warnings,
    }


def probe_immich_health(url: str = "http://127.0.0.1:2283", timeout_sec: float = 1.5) -> bool:
    # Check whether local Immich HTTP server is responding on /api/server/ping.
    try:
        req = urllib.request.Request(f"{url.rstrip('/')}/api/server/ping", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return resp.status == 200
    except (OSError, urllib.error.URLError, ValueError):
        return False


def get_tailscale_status() -> dict[str, Any]:
    # Query Tailscale CLI status and extract login URL or MagicDNS HTTPS host.
    ts_bin = resolve_tool("tailscale")
    if not ts_bin:
        return {"installed": False, "running": False, "dns_name": "", "auth_url": ""}
    try:
        res = subprocess.run([ts_bin, "status", "--json"], capture_output=True, text=True, timeout=6, check=False, env=build_tool_env(), **no_window_popen_kwargs())
        if res.returncode != 0 or not res.stdout.strip():
            return {"installed": True, "running": False, "dns_name": "", "auth_url": "", "message": res.stderr.strip()}
        data = json.loads(res.stdout)
        self_node = data.get("Self", {})
        dns_name = str(self_node.get("DNSName", "")).rstrip(".")
        state = str(data.get("BackendState", ""))
        auth_url = str(data.get("AuthURL", ""))
        hint = "Open Tailscale and sign in cleanly before publishing." if state == "NeedsLogin" else ""
        return {
            "installed": True,
            "running": state == "Running",
            "state": state,
            "dns_name": dns_name,
            "auth_url": auth_url,
            "action_hint": hint,
        }
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
        _LOGGER.debug("Tailscale status failed: %s", exc)
        return {"installed": True, "running": False, "dns_name": "", "auth_url": ""}


def enable_tailscale_serve(port: int = 2283) -> dict[str, Any]:
    # Expose local Immich loopback port over private Tailnet HTTPS via tailscale serve.
    ts_bin = resolve_tool("tailscale")
    if not ts_bin:
        return {"ok": False, "message": "Tailscale CLI not found. Install Tailscale first."}
    status = get_tailscale_status()
    if not status.get("running"):
        hint = status.get("action_hint") or "Sign in to Tailscale (`tailscale up`) first, then publish again."
        return {"ok": False, "message": hint, "status": status}
    res = subprocess.run(
        [ts_bin, "serve", "--bg", f"http://127.0.0.1:{port}"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        env=build_tool_env(),
        **no_window_popen_kwargs(),
    )
    refreshed = get_tailscale_status()
    url = f"https://{refreshed['dns_name']}" if refreshed.get("dns_name") else "http://localhost:2283"
    return {
        "ok": res.returncode == 0,
        "tailnet_url": url,
        "stdout": res.stdout[-800:],
        "stderr": res.stderr[-800:],
    }


def start_immich_stack(immich_dir: Path, wait_sec: float = 8.0) -> dict[str, Any]:
    # Start Immich containers via docker compose up -d and poll local HTTP readiness.
    docker_bin = resolve_tool("docker")
    if not docker_bin:
        return {"ok": False, "message": "Docker is not installed or not found."}
    res = subprocess.run(
        [docker_bin, "compose", "up", "-d"],
        cwd=str(immich_dir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=build_tool_env(),
        **no_window_popen_kwargs(),
    )
    ok = res.returncode == 0
    healthy = False
    if ok:
        deadline = time.monotonic() + wait_sec
        while time.monotonic() < deadline:
            if probe_immich_health("http://127.0.0.1:2283"):
                healthy = True
                break
            time.sleep(1.0)
    return {
        "ok": ok,
        "healthy": healthy,
        "url": "http://localhost:2283",
        "stdout": res.stdout[-1200:],
        "stderr": res.stderr[-1200:],
    }


def _parse_pg_user_db(immich_pg_dsn: str) -> tuple[str, str]:
    user = "postgres"
    dbname = "immich"
    if not immich_pg_dsn:
        return user, dbname
    cleaned = immich_pg_dsn.replace("postgresql://", "").replace("postgres://", "")
    if "@" in cleaned:
        creds, host_part = cleaned.split("@", 1)
        if ":" in creds:
            user = creds.split(":", 1)[0] or user
        elif creds:
            user = creds
        if "/" in host_part:
            dbname = host_part.split("/", 1)[1].split("?", 1)[0] or dbname
    return user, dbname


def fetch_people_from_immich_docker(
    container_name: str = IMMICH_DB_CONTAINER,
    mount_prefix: str = "/mnt/family/",
    immich_pg_dsn: str = "",
) -> dict[str, list[str]]:
    # Query Immich Postgres container via psql for named faces mapped to archive relative paths.
    docker_bin = resolve_tool("docker")
    if not docker_bin:
        return {}
    user, dbname = _parse_pg_user_db(immich_pg_dsn)
    sql = (
        "SELECT a.\"originalPath\", p.name "
        "FROM asset a "
        "JOIN asset_face af ON af.\"assetId\" = a.id "
        "JOIN person p ON p.id = af.\"personId\" "
        "WHERE p.name IS NOT NULL AND p.name != '' AND a.\"originalPath\" LIKE '/mnt/family/%';"
    )
    try:
        res = subprocess.run(
            [docker_bin, "exec", container_name, "psql", "-U", user, "-d", dbname, "-At", "-F", "\t", "-c", sql],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env=build_tool_env(),
            **no_window_popen_kwargs(),
        )
        if res.returncode != 0:
            return {}
        people_map: dict[str, list[str]] = {}
        for line in res.stdout.splitlines():
            if "\t" not in line:
                continue
            orig_path, person_name = line.split("\t", 1)
            rel = orig_path.replace(mount_prefix, "", 1).lstrip("/")
            names = people_map.setdefault(rel, [])
            if person_name not in names:
                names.append(person_name)
        return people_map
    except (OSError, subprocess.SubprocessError):
        return {}


def sync_captions_to_immich_api(
    immich_url: str,
    api_key: str,
    items: list[dict[str, str]],
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Update Immich asset descriptions via REST API for uploaded libraries that ignore external sidecars.
    base_url = immich_url.strip().rstrip("/")
    token = api_key.strip()
    if not base_url or not token:
        return {"ok": False, "updated": 0, "skipped": len(items), "message": "immich_url and immich_api_key are required."}

    updated = 0
    not_found = 0
    errors: list[str] = []
    for item in items:
        rel_path = str(item.get("rel_path") or "")
        description = str(item.get("description") or "").strip()
        if not rel_path or not description:
            continue
        file_name = Path(rel_path).name
        try:
            search_req = urllib.request.Request(
                f"{base_url}/api/search/metadata",
                data=json.dumps({"originalFileName": file_name}).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-api-key": token},
                method="POST",
            )
            with urllib.request.urlopen(search_req, timeout=15) as resp:
                search_data = json.loads(resp.read().decode("utf-8"))
            assets = search_data.get("assets", {}).get("items", []) if isinstance(search_data, dict) else []
            matched = [
                a for a in assets
                if str(a.get("originalPath", "")).replace("\\", "/").endswith(rel_path.replace("\\", "/"))
            ] or assets[:1]
            if not matched:
                not_found += 1
                continue
            asset_id = str(matched[0].get("id") or "")
            if not asset_id:
                not_found += 1
                continue
            put_req = urllib.request.Request(
                f"{base_url}/api/assets/{urllib.parse.quote(asset_id)}",
                data=json.dumps({"description": description}).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-api-key": token},
                method="PUT",
            )
            with urllib.request.urlopen(put_req, timeout=15) as put_resp:
                if 200 <= put_resp.status < 300:
                    updated += 1
                    if on_progress and updated % 25 == 0:
                        on_progress(f"Immich API captions: updated {updated} asset(s)...")
        except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
            errors.append(f"{rel_path}: {exc}")
    return {"ok": len(errors) == 0, "updated": updated, "not_found": not_found, "errors": errors[:20]}
