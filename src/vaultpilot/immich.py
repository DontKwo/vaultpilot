"""Immich Docker Compose setup, Tailscale/cloud server modes, health probe, and face lookup."""
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import urllib.request

from vaultpilot.tools import build_tool_env, resolve_tool

_LOGGER = logging.getLogger(__name__)


def _build_env_text(cloudflare_token: str = "") -> str:
    return (
        "# VaultPilot generated Immich environment\n"
        "UPLOAD_LOCATION=./library\n"
        "DB_DATA_LOCATION=./postgres\n"
        "IMMICH_VERSION=release\n"
        "DB_PASSWORD=postgres_local_vaultpilot\n"
        "DB_USERNAME=postgres\n"
        "DB_DATABASE_NAME=immich\n"
        f"CLOUDFLARE_TUNNEL_TOKEN={cloudflare_token.strip()}\n"
    )


def _upsert_env_token(env_path: Path, cloudflare_token: str) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = False
    out: list[str] = []
    for line in lines:
        if line.startswith("CLOUDFLARE_TUNNEL_TOKEN="):
            out.append(f"CLOUDFLARE_TUNNEL_TOKEN={cloudflare_token.strip()}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"CLOUDFLARE_TUNNEL_TOKEN={cloudflare_token.strip()}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


def format_docker_volume_path(archive_dir: Path) -> str:
    # Convert host path into forward-slash format compatible with Docker Desktop and POSIX.
    return archive_dir.resolve().as_posix()


def check_docker_running() -> bool:
    # Probe whether the Docker daemon is reachable and accepting container commands.
    docker_bin = resolve_tool("docker")
    if not docker_bin:
        return False
    try:
        res = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=6, check=False, env=build_tool_env())
        return res.returncode == 0
    except Exception:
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
        )
        return res.returncode == 0 and "nvidia" in res.stdout.lower()
    except Exception:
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
    ml_tag = "${IMMICH_VERSION:-release}-cuda" if enable_gpu else "${IMMICH_VERSION:-release}"
    bind_port = '"127.0.0.1:2283:2283"' if mode in {"local", "tailscale", "cloudflare"} else '"2283:2283"'

    warnings: list[str] = []
    extra_services = ""
    if mode == "cloudflare":
        if not cloudflare_token.strip():
            warnings.append("Cloudflare Zero-Port Tunnel selected without CLOUDFLARE_TUNNEL_TOKEN; set your tunnel token before starting.")
        extra_services = """
  cloudflared:
    container_name: immich_cloudflared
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
    container_name: immich_caddy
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
    compose_text = f"""name: immich

services:
  immich-server:
    container_name: immich_server
    image: ghcr.io/immich-app/immich-server:${{IMMICH_VERSION:-release}}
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
    container_name: immich_machine_learning
    image: ghcr.io/immich-app/immich-machine-learning:{ml_tag}
    volumes:
      - model-cache:/cache
    env_file:
      - .env
    restart: always
{ml_deploy}
  redis:
    container_name: immich_redis
    image: docker.io/valkey/valkey:8-bookworm
    restart: always

  database:
    container_name: immich_postgres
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
        env_path.write_text(_build_env_text(cloudflare_token), encoding="utf-8")
    elif cloudflare_token.strip():
        _upsert_env_token(env_path, cloudflare_token)
    if not sys.platform.startswith("win"):
        env_path.chmod(0o600)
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
    except Exception:
        return False


def get_tailscale_status() -> dict[str, Any]:
    # Query Tailscale CLI status and extract login URL or MagicDNS HTTPS host.
    ts_bin = resolve_tool("tailscale")
    if not ts_bin:
        return {"installed": False, "running": False, "dns_name": "", "auth_url": ""}
    try:
        res = subprocess.run([ts_bin, "status", "--json"], capture_output=True, text=True, timeout=6, check=False, env=build_tool_env())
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
    except Exception as exc:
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
    container_name: str = "immich_postgres",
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
        "FROM assets a "
        "JOIN asset_faces af ON af.\"assetId\" = a.id "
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
    except Exception:
        return {}
