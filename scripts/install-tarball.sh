#!/usr/bin/env bash
# Portable tarball installer/updater: auto-detects existing installs, supports
# user-specified file or folder search, and updates in place without cloning or wiping.
set -euo pipefail

APP_NAME="VaultPilot"
PRIMARY_BIN="VaultPilot"
BIN_NAMES="VaultPilot vaultpilot-worker"
CLI_LINK_NAME="vaultpilot"
DEFAULT_PREFIX="${HOME}/.local/opt/${APP_NAME}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${DEFAULT_PREFIX}"
EXISTING_PATH=""
SEARCH_DIR=""
LINK_CLI=1
ASSUME_YES=0
UNINSTALL=0
UPDATE_ONLY=0

usage() {
    cat <<EOF
Usage: ./install.sh [options]

  --prefix DIR        Fresh install folder (default: ${DEFAULT_PREFIX})
  --existing PATH     Existing executable or install directory to update in place
  --search DIR        Folder to search for an existing ${PRIMARY_BIN} installation
  --no-cli-link       Do not create/update ~/.local/bin/${CLI_LINK_NAME}
  --uninstall         Remove ~/.local/bin/${CLI_LINK_NAME} and fresh-installed copy
  -y, --yes           Non-interactive; auto-update if detected, else install to prefix
  -h, --help          Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --prefix) PREFIX="${2:?--prefix requires a directory}"; shift 2 ;;
        --existing) EXISTING_PATH="${2:?--existing requires a path}"; shift 2 ;;
        --search) SEARCH_DIR="${2:?--search requires a directory}"; shift 2 ;;
        --no-cli-link) LINK_CLI=0; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        -y|--yes) ASSUME_YES=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "[ERROR] Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

resolve_path() {
    local target="$1"
    if command -v readlink >/dev/null 2>&1 && readlink -f "$target" >/dev/null 2>&1; then
        readlink -f "$target"
    elif command -v python3 >/dev/null 2>&1; then
        python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$target"
    else
        printf '%s\n' "$target"
    fi
}

search_folder_for_install() {
    local root="$1"
    [ -d "$root" ] || return 1
    local found=""
    for bin in $BIN_NAMES; do
        found="$(find "$root" -maxdepth 5 -type f -name "$bin" 2>/dev/null | head -n 1 || true)"
        if [ -n "$found" ] && [ -f "$found" ]; then
            dirname "$(resolve_path "$found")"
            return 0
        fi
    done
    return 1
}

inspect_candidate() {
    local cand="$1"
    [ -n "$cand" ] || return 1
    if [ -f "$cand" ]; then
        local resolved_file
        resolved_file="$(resolve_path "$cand")"
        local base
        base="$(basename "$resolved_file")"
        for bin in $BIN_NAMES "$CLI_LINK_NAME"; do
            if [ "$base" = "$bin" ] && [ "$(dirname "$resolved_file")" != "$SCRIPT_DIR" ]; then
                dirname "$resolved_file"
                return 0
            fi
        done
    elif [ -d "$cand" ]; then
        for bin in $BIN_NAMES; do
            if [ -f "$cand/$bin" ] && [ "$(resolve_path "$cand")" != "$SCRIPT_DIR" ]; then
                resolve_path "$cand"
                return 0
            fi
        done
    fi
    return 1
}

detect_existing_install() {
    local cmd_path=""
    for bin in "$CLI_LINK_NAME" $BIN_NAMES; do
        cmd_path="$(command -v "$bin" 2>/dev/null || true)"
        if [ -n "$cmd_path" ]; then
            local found_dir
            if found_dir="$(inspect_candidate "$cmd_path")"; then
                printf '%s\n' "$found_dir"
                return 0
            fi
        fi
    done

    for candidate in \
        "${HOME}/.local/bin/${CLI_LINK_NAME}" \
        "${HOME}/.local/bin/${PRIMARY_BIN}" \
        "${HOME}/.local/opt/${APP_NAME}" \
        "${HOME}/.local/share/${APP_NAME}" \
        "/opt/${APP_NAME}" \
        "/usr/local/opt/${APP_NAME}" \
        "/usr/local/bin/${CLI_LINK_NAME}" \
        "/Applications/${APP_NAME}.app/Contents/MacOS" \
        "${HOME}/Applications/${APP_NAME}.app/Contents/MacOS"; do
        local found_dir
        if found_dir="$(inspect_candidate "$candidate")"; then
            printf '%s\n' "$found_dir"
            return 0
        fi
    done

    for app_dir in "${HOME}/.local/share/applications" "/usr/share/applications"; do
        [ -d "$app_dir" ] || continue
        local desktop_exec=""
        desktop_exec="$(grep -Rho "^Exec=.*${PRIMARY_BIN}" "$app_dir" 2>/dev/null | head -n 1 | sed 's/^Exec=//; s/ .*//' || true)"
        if [ -n "$desktop_exec" ]; then
            local found_dir
            if found_dir="$(inspect_candidate "$desktop_exec")"; then
                printf '%s\n' "$found_dir"
                return 0
            fi
        fi
    done
    return 1
}

if [ "$UNINSTALL" -eq 1 ]; then
    existing="$(detect_existing_install || true)"
    rm -f "${HOME}/.local/bin/${CLI_LINK_NAME}"
    if [ -n "$existing" ] && [ "$existing" != "$SCRIPT_DIR" ]; then
        rm -rf "$existing"
        echo "Removed ${APP_NAME} from ${existing}."
    fi
    exit 0
fi

TARGET=""
if [ -n "$EXISTING_PATH" ]; then
    TARGET="$(inspect_candidate "$EXISTING_PATH" || true)"
    if [ -z "$TARGET" ]; then
        echo "[ERROR] No existing ${APP_NAME} installation found at: ${EXISTING_PATH}" >&2
        exit 1
    fi
    UPDATE_ONLY=1
elif [ -n "$SEARCH_DIR" ]; then
    TARGET="$(search_folder_for_install "$SEARCH_DIR" || true)"
    if [ -z "$TARGET" ]; then
        echo "[ERROR] No existing ${APP_NAME} binary found under folder: ${SEARCH_DIR}" >&2
        exit 1
    fi
    UPDATE_ONLY=1
else
    DETECTED="$(detect_existing_install || true)"
    if [ -n "$DETECTED" ]; then
        if [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ]; then
            read -r -p "Existing ${APP_NAME} detected at ${DETECTED}. Update in place? [Y/n]: " reply
            case "${reply:-y}" in
                [Yy]*) TARGET="$DETECTED"; UPDATE_ONLY=1 ;;
                *)
                    read -r -p "Specify another executable path or folder to search (or leave blank to cancel): " custom_path
                    if [ -z "$custom_path" ]; then
                        echo "Update cancelled."
                        exit 0
                    fi
                    TARGET="$(inspect_candidate "$custom_path" || search_folder_for_install "$custom_path" || true)"
                    if [ -z "$TARGET" ]; then
                        echo "[ERROR] No existing ${APP_NAME} installation found at ${custom_path}" >&2
                        exit 1
                    fi
                    UPDATE_ONLY=1
                    ;;
            esac
        else
            TARGET="$DETECTED"
            UPDATE_ONLY=1
        fi
    elif [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ]; then
        read -r -p "No ${APP_NAME} install auto-detected. Enter existing file path or folder to search (blank = fresh install to ${PREFIX}): " custom_path
        if [ -n "$custom_path" ]; then
            TARGET="$(inspect_candidate "$custom_path" || search_folder_for_install "$custom_path" || true)"
            if [ -z "$TARGET" ]; then
                echo "[ERROR] No existing ${APP_NAME} installation found at ${custom_path}" >&2
                exit 1
            fi
            UPDATE_ONLY=1
        else
            TARGET="$PREFIX"
        fi
    else
        TARGET="$PREFIX"
    fi
fi

mkdir -p "$TARGET"
if [ "$UPDATE_ONLY" -eq 1 ]; then
    echo "Updating existing ${APP_NAME} installation in place at ${TARGET} (preserving existing data/config)..."
else
    echo "Installing ${APP_NAME} to ${TARGET}..."
fi

if [ "$(resolve_path "$TARGET")" != "$(resolve_path "$SCRIPT_DIR")" ]; then
    for item in "$SCRIPT_DIR"/*; do
        [ -e "$item" ] || continue
        base="$(basename "$item")"
        [ "$base" = "install.sh" ] && continue
        if [ -d "$item" ]; then
            mkdir -p "$TARGET/$base"
            cp -a "$item/." "$TARGET/$base/"
        else
            tmp_target="$TARGET/.${base}.tmp.$$"
            cp -a "$item" "$tmp_target"
            mv -f "$tmp_target" "$TARGET/$base"
        fi
    done
fi

for bin in $BIN_NAMES; do
    if [ -f "$TARGET/$bin" ]; then
        chmod +x "$TARGET/$bin"
    fi
done

if [ "$LINK_CLI" -eq 1 ] && [ -f "$TARGET/$PRIMARY_BIN" ] && [ "$(resolve_path "$TARGET")" != "$(resolve_path "${HOME}/.local/bin")" ]; then
    mkdir -p "${HOME}/.local/bin"
    ln -sf "$TARGET/$PRIMARY_BIN" "${HOME}/.local/bin/${CLI_LINK_NAME}"
fi

if [ "$UPDATE_ONLY" -eq 1 ]; then
    echo "${APP_NAME} updated in place at ${TARGET}."
else
    echo "${APP_NAME} installed at ${TARGET}."
fi
