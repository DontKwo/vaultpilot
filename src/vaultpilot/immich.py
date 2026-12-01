"""Immich Docker Compose setup, Tailscale/cloud server modes, and read-only face extraction."""
import json
import logging
from pathlib import Path
import shutil
import subprocess
from typing import Any

_LOGGER = logging.getLogger(__name__)

IMMICH_ENV_TEMPLATE = """# VaultPilot generated Immich environment
UPLOAD_LOCATION=./library
DB_DATA_LOCATION=./postgres
IMMICH_VERSION=release
DB_PASSWORD=postgres_local_vaultpilot
DB_USERNAME=postgres
DB_DATABASE_NAME=immich
CLOUDFLARE_TUNNEL_TOKEN=
"""


def format_docker_volume_path(archive_dir: Path) -> str:
    # Convert host path into forward-slash format compatible with Docker Desktop and POSIX.
    return archive_dir.resolve().as_posix()


def generate_immich_files(
    immich_dir: Path,
    archive_dir: Path,
    use_nvidia: bool = False,
    access_mode: str = "tailscale",
    domain: str = "",
) -> dict[str, str]:
    # Write docker-compose.yml (:ro media mount) with local, Tailscale, Cloudflare, or Caddy HTTPS wiring.
    immich_dir.mkdir(parents=True, exist_ok=True)
    host_mount = format_docker_volume_path(archive_dir)
    mode = access_mode.strip().lower() or "tailscale"
    if mode not in {"local", "tailscale", "cloudflare", "caddy"}:
        mode = "tailscale"

    ml_deploy = ""
    if use_nvidia:
        ml_deploy = (
            "    deploy:\n"
            "      resources:\n"
            "        reservations:\n"
            "          devices:\n"
            "            - driver: nvidia\n"
            "              count: 1\n"
            "              capabilities: [gpu]\n"
        )
    ml_tag = "${IMMICH_VERSION:-release}-cuda" if use_nvidia else "${IMMICH_VERSION:-release}"
    bind_port = '"127.0.0.1:2283:2283"' if mode in {"local", "tailscale", "cloudflare"} else '"2283:2283"'

    extra_services = ""
    if mode == "cloudflare":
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
        env_path.write_text(IMMICH_ENV_TEMPLATE, encoding="utf-8")
    return {
        "compose_file": str(compose_path),
        "env_file": str(env_path),
        "mount": f"{host_mount}:/mnt/family:ro",
        "access_mode": mode,
    }


def get_tailscale_status() -> dict[str, Any]:
    # Query Tailscale CLI status and extract private HTTPS MagicDNS host if connected.
    ts_bin = shutil.which("tailscale")
    if not ts_bin:
        return {"installed": False, "running": False, "dns_name": ""}
    try:
        res = subprocess.run([ts_bin, "status", "--json"], capture_output=True, text=True, timeout=6, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return {"installed": True, "running": False, "dns_name": "", "message": res.stderr.strip()}
        data = json.loads(res.stdout)
        self_node = data.get("Self", {})
        dns_name = str(self_node.get("DNSName", "")).rstrip(".")
        state = str(data.get("BackendState", ""))
        return {"installed": True, "running": state == "Running", "state": state, "dns_name": dns_name}
    except Exception as exc:
        _LOGGER.debug("Tailscale status failed: %s", exc)
        return {"installed": True, "running": False, "dns_name": ""}


def enable_tailscale_serve(port: int = 2283) -> dict[str, Any]:
    # Expose local Immich loopback port over private Tailnet HTTPS via tailscale serve.
    ts_bin = shutil.which("tailscale")
    if not ts_bin:
        return {"ok": False, "message": "Tailscale CLI not found. Install Tailscale first."}
    res = subprocess.run(
        [ts_bin, "serve", "--bg", f"http://127.0.0.1:{port}"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    status = get_tailscale_status()
    url = f"https://{status['dns_name']}" if status.get("dns_name") else "http://localhost:2283"
    return {
        "ok": res.returncode == 0,
        "tailnet_url": url,
        "stdout": res.stdout[-800:],
        "stderr": res.stderr[-800:],
    }


def start_immich_stack(immich_dir: Path) -> dict[str, Any]:
    # Start Immich containers via docker compose up -d.
    if not shutil.which("docker"):
        return {"ok": False, "message": "Docker is not installed or not on PATH."}
    res = subprocess.run(
        ["docker", "compose", "up", "-d"],
        cwd=str(immich_dir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    return {
        "ok": res.returncode == 0,
        "url": "http://localhost:2283",
        "stdout": res.stdout[-1200:],
        "stderr": res.stderr[-1200:],
    }


def fetch_people_from_immich_docker(container_name: str = "immich_postgres", mount_prefix: str = "/mnt/family/") -> dict[str, list[str]]:
    # Query Immich Postgres container via psql for named faces mapped to archive relative paths.
    if not shutil.which("docker"):
        return {}
    sql = (
        "SELECT a.\"originalPath\", p.name "
        "FROM assets a "
        "JOIN asset_faces af ON af.\"assetId\" = a.id "
        "JOIN person p ON p.id = af.\"personId\" "
        "WHERE p.name IS NOT NULL AND p.name != '' AND a.\"originalPath\" LIKE '/mnt/family/%';"
    )
    try:
        res = subprocess.run(
            ["docker", "exec", container_name, "psql", "-U", "postgres", "-d", "immich", "-At", "-F", "\t", "-c", sql],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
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
