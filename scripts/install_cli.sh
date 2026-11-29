#!/usr/bin/env bash
set -e

# SAFi CLI Standalone Installer
# Installs only the lightweight CLI client (No Docker, No Database required).

INSTALL_DIR="${HOME}/.local/share/safi-cli"
BIN_DIR="${HOME}/.local/bin"

echo "=== SAFi: The governance gateway for AI agents — CLI Installer ==="


# 1. Check Python 3
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 is required but not installed." >&2
    exit 1
fi

PYTHON_BIN=$(command -v python3)
PYTHON_VERSION=$("${PYTHON_BIN}" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "Detected Python: ${PYTHON_VERSION} (${PYTHON_BIN})"

# 2. Prepare directories
mkdir -p "${INSTALL_DIR}"
mkdir -p "${BIN_DIR}"

# Determine source directory (if run from git clone or standalone)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "${SCRIPT_DIR}")"

if [ -d "${REPO_DIR}/safi_cli" ]; then
    echo "Installing safi_cli from local tree..."
    rm -rf "${INSTALL_DIR}/safi_cli"
    cp -r "${REPO_DIR}/safi_cli" "${INSTALL_DIR}/"
    if [ -f "${REPO_DIR}/scripts/setup_ssh_key.sh" ]; then
        cp "${REPO_DIR}/scripts/setup_ssh_key.sh" "${INSTALL_DIR}/setup_ssh_key.sh"
        chmod +x "${INSTALL_DIR}/setup_ssh_key.sh"
    fi
else
    SAFI_BRANCH="${SAFI_BRANCH:-main}"
    echo "Downloading safi_cli package from repository (${SAFI_BRANCH} branch)..."
    rm -rf "${INSTALL_DIR}/safi_cli"
    TMP_DIR=$(mktemp -d)
    if command -v git &>/dev/null; then
        git clone --depth 1 --branch "${SAFI_BRANCH}" https://github.com/jnamaya/SAFi.git "${TMP_DIR}/safi-repo"
        SRC_REPO="${TMP_DIR}/safi-repo"
    else
        echo "git not found — downloading archive with Python..."
        "${PYTHON_BIN}" - "${SAFI_BRANCH}" "${TMP_DIR}" << 'PYEOF'
import io, os, sys, tarfile, urllib.request
branch, tmp_dir = sys.argv[1], sys.argv[2]
url = f"https://github.com/jnamaya/SAFi/archive/refs/heads/{branch}.tar.gz"
req = urllib.request.Request(url, headers={"User-Agent": "safi-cli-installer"})
with urllib.request.urlopen(req, timeout=60) as resp:
    data = resp.read()
with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
    tf.extractall(tmp_dir)
PYEOF
        SRC_REPO=$(find "${TMP_DIR}" -maxdepth 1 -mindepth 1 -type d | head -n 1)
    fi
    cp -r "${SRC_REPO}/safi_cli" "${INSTALL_DIR}/"
    if [ -f "${SRC_REPO}/scripts/setup_ssh_key.sh" ]; then
        cp "${SRC_REPO}/scripts/setup_ssh_key.sh" "${INSTALL_DIR}/setup_ssh_key.sh"
        chmod +x "${INSTALL_DIR}/setup_ssh_key.sh"
    fi
    rm -rf "${TMP_DIR}"
fi

# 3. Check & Install system packages (ssh, sshpass, nmap, jq, curl, ping, dig, rsync, bubblewrap, python3-venv)
echo "Checking operational system packages..."
PKGS=()
for tool in ssh sshpass nmap jq curl ping dig rsync bwrap; do
    case "$tool" in
        ping)  pkg="iputils-ping" ;;
        dig)   pkg="dnsutils" ;;
        bwrap)
            [ "$(uname -s)" = "Linux" ] || continue
            pkg="bubblewrap"
            ;;
        *)     pkg="$tool" ;;
    esac
    if ! command -v "$tool" &>/dev/null; then
        PKGS+=("$pkg")
    fi
done

if ! "${PYTHON_BIN}" -c 'import ensurepip' &>/dev/null; then
    PKGS+=("python3-venv" "python3-pip")
fi

if [ ${#PKGS[@]} -gt 0 ]; then
    echo "Installing missing system utilities: ${PKGS[*]}..."
    INSTALLED=0

    # Strategy 1: If running inside WSL, use wsl.exe -u root (passwordless root access in WSL)
    if (grep -qi "microsoft" /proc/version 2>/dev/null || [ -n "$WSL_DISTRO_NAME" ]); then
        WSL_BIN=""
        if command -v wsl.exe &>/dev/null; then
            WSL_BIN="wsl.exe"
        elif [ -x /mnt/c/Windows/System32/wsl.exe ]; then
            WSL_BIN="/mnt/c/Windows/System32/wsl.exe"
        fi
        if [ -n "$WSL_BIN" ]; then
            echo "Requesting WSL root bridge to install ${PKGS[*]}..."
            if "$WSL_BIN" -u root -e sh -c "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ${PKGS[*]}" 2>/dev/null; then
                INSTALLED=1
            fi
        fi
    fi

    # Strategy 2: If running as root directly
    if [ "$INSTALLED" -eq 0 ] && [ "$(id -u)" -eq 0 ] && command -v apt-get &>/dev/null; then
        apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${PKGS[@]}" && INSTALLED=1
    fi

    # Strategy 3: Try passwordless sudo or interactive sudo via /dev/tty
    if [ "$INSTALLED" -eq 0 ] && command -v apt-get &>/dev/null && command -v sudo &>/dev/null; then
        if sudo -n true 2>/dev/null; then
            sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${PKGS[@]}" && INSTALLED=1
        elif [ -t 0 ] || [ -e /dev/tty ]; then
            echo "Administrator (sudo) privileges required to install: ${PKGS[*]}"
            sudo apt-get update && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${PKGS[@]}" < /dev/tty && INSTALLED=1
        fi
    fi

    # Verify what got installed
    STILL_MISSING=()
    for tool in ssh sshpass nmap jq curl ping dig rsync; do
        if ! command -v "$tool" &>/dev/null; then
            case "$tool" in
                ping) pkg="iputils-ping" ;;
                dig)  pkg="dnsutils" ;;
                *)    pkg="$tool" ;;
            esac
            STILL_MISSING+=("$pkg")
        fi
    done

    if [ ${#STILL_MISSING[@]} -gt 0 ]; then
        echo "Note: The following packages could not be installed automatically: ${STILL_MISSING[*]}" >&2
        echo "To install them manually, run: sudo apt update && sudo apt install -y ${STILL_MISSING[*]}" >&2
    else
        echo "✓ All required system utilities are installed."
    fi
fi

# 4. Setup Python runtime (isolated venv preferred)
TARGET_PYTHON="${PYTHON_BIN}"
USE_VENV=0

if "${PYTHON_BIN}" -m venv "${INSTALL_DIR}/venv" 2>/dev/null; then
    if [ -f "${INSTALL_DIR}/venv/bin/pip" ]; then
        echo "Created isolated venv in ${INSTALL_DIR}/venv"
        "${INSTALL_DIR}/venv/bin/pip" install --quiet requests rich prompt_toolkit
        TARGET_PYTHON="${INSTALL_DIR}/venv/bin/python"
        USE_VENV=1
    fi
fi

if [ "${USE_VENV}" -eq 0 ]; then
    if "${PYTHON_BIN}" -c "import requests, rich, prompt_toolkit" 2>/dev/null; then
        echo "Using existing Python environment (requests, rich, and prompt_toolkit already present)."
        TARGET_PYTHON="${PYTHON_BIN}"
    else
        echo "Attempting to install 'requests', 'rich', and 'prompt_toolkit'..."
        if "${PYTHON_BIN}" -m pip install --user requests rich prompt_toolkit 2>/dev/null || "${PYTHON_BIN}" -m pip install --user --break-system-packages requests rich prompt_toolkit 2>/dev/null; then
            TARGET_PYTHON="${PYTHON_BIN}"
        else
            echo "pip not available — bootstrapping pip with Python..."
            GET_PIP_URL="https://bootstrap.pypa.io/get-pip.py"
            if [ "${PYTHON_VERSION}" = "3.8" ]; then
                GET_PIP_URL="https://bootstrap.pypa.io/pip/3.8/get-pip.py"
            fi
            TMP_PIP=$(mktemp)
            if "${PYTHON_BIN}" -c "import urllib.request, sys; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "${GET_PIP_URL}" "${TMP_PIP}" 2>/dev/null \
                && "${PYTHON_BIN}" "${TMP_PIP}" --user --quiet 2>/dev/null \
                && ("${PYTHON_BIN}" -m pip install --user --quiet requests rich prompt_toolkit 2>/dev/null || "${PYTHON_BIN}" -m pip install --user --break-system-packages --quiet requests rich prompt_toolkit 2>/dev/null); then
                TARGET_PYTHON="${PYTHON_BIN}"
                echo "✓ Installed Python dependencies via bootstrapped pip."
            else
                echo "Warning: could not auto-install requests and rich."
                echo "Hint: Install python3-venv with 'sudo apt update && sudo apt install -y python3-venv python3-pip' and re-run."
            fi
            rm -f "${TMP_PIP}"
        fi
    fi
fi

# 5. Create launcher script
echo "Writing launcher to ${BIN_DIR}/safi-cli..."
cat << EOF > "${BIN_DIR}/safi-cli"
#!/usr/bin/env bash
if [ -d "${REPO_DIR}/safi_cli" ]; then
    export PYTHONPATH="${REPO_DIR}:\${PYTHONPATH}"
elif [ -d "/var/www/safi/safi_cli" ]; then
    export PYTHONPATH="/var/www/safi:\${PYTHONPATH}"
else
    export PYTHONPATH="${INSTALL_DIR}:\${PYTHONPATH}"
fi
exec "${TARGET_PYTHON}" -m safi_cli.main "\$@"
EOF
chmod +x "${BIN_DIR}/safi-cli"
ln -sf "${BIN_DIR}/safi-cli" "${BIN_DIR}/saficli"

# Link 'safi' on workstations (skip on the SAFi Appliance where /usr/local/sbin/safi is the admin tool)
if [ ! -x "/usr/local/sbin/safi" ]; then
    ln -sf "${BIN_DIR}/safi-cli" "${BIN_DIR}/safi"
elif [ -f "${BIN_DIR}/safi" ] && grep -q "safi_cli.main" "${BIN_DIR}/safi" 2>/dev/null; then
    rm -f "${BIN_DIR}/safi"
fi

# 6. Create sys-exec infrastructure runner
echo "Writing sys-exec runner to ${BIN_DIR}/sys-exec..."
cat << 'EOF' > "${BIN_DIR}/sys-exec"
#!/usr/bin/env bash
set -eo pipefail

CONFIG_DIR="${HOME}/.config/safi"
INVENTORY_FILE="${CONFIG_DIR}/inventory.json"

# In WSL, fallback to Windows host user profile and auto-link config directory
WIN_INV=""
for win_path in /mnt/c/Users/*/.config/safi/inventory.json; do
    if [ -f "$win_path" ] && [[ "$win_path" != *"Public"* ]] && [[ "$win_path" != *"Default"* ]]; then
        WIN_INV="$win_path"
        break
    fi
done

if [ -n "$WIN_INV" ]; then
    WIN_DIR="$(dirname "$WIN_INV")"
    LOCAL_SIZE=0
    [ -f "$INVENTORY_FILE" ] && LOCAL_SIZE=$(wc -c < "$INVENTORY_FILE" 2>/dev/null || echo 0)
    # Auto-heal: if local ~/.config/safi is not a symlink, and is empty or stub, point to Windows
    if [ ! -L "$CONFIG_DIR" ]; then
        if [ ! -f "$INVENTORY_FILE" ] || [ "$LOCAL_SIZE" -le 10 ]; then
            mkdir -p "$(dirname "$CONFIG_DIR")" 2>/dev/null || true
            rm -rf "$CONFIG_DIR" 2>/dev/null || true
            ln -sf "$WIN_DIR" "$CONFIG_DIR" 2>/dev/null || true
            INVENTORY_FILE="${CONFIG_DIR}/inventory.json"
        fi
    fi
    if [ ! -f "$INVENTORY_FILE" ] || [ "$LOCAL_SIZE" -le 10 ]; then
        INVENTORY_FILE="$WIN_INV"
    fi
fi

usage() {
    cat << 'HELP'
Usage:
  sys-exec --list                      List all managed inventory hosts
  sys-exec <target-alias> <command>    Execute command on the target host (SSH key authentication)

Examples:
  sys-exec --list
  sys-exec web-server "uptime; free -h"
  sys-exec db-cluster "systemctl status mariadb"
HELP
    exit 1
}

if [ $# -eq 0 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
    usage
fi

if [ ! -f "$INVENTORY_FILE" ]; then
    mkdir -p "$(dirname "$INVENTORY_FILE")" 2>/dev/null || true
    echo "{}" > "$INVENTORY_FILE" 2>/dev/null || true
fi

if [ "$1" = "--list" ] || [ "$1" = "-l" ]; then
    echo "Managed Infrastructure Inventory ($INVENTORY_FILE):"
    python3 - "$INVENTORY_FILE" << 'PYEOF' 2>/dev/null || true
import json, sys, re

def parse_lenient(text):
    text = text.lstrip("\ufeff").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|//.*?$|/\*.*?\*/|^\s*#.*?$', lambda m: m.group(1) if m.group(1) else '', text, flags=re.MULTILINE | re.DOTALL)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|(,\s*([\}\]]))', lambda m: m.group(1) if m.group(1) else m.group(3), cleaned)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")', lambda m: re.sub(r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})', r'\\\\', m.group(0)), cleaned)
    return json.loads(cleaned)

try:
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        data = parse_lenient(f.read())
    for k, v in data.items():
        user = v.get("user") or "(ssh-config)"
        host = v.get("host") or ""
        auth = v.get("auth") or "key"
        desc = v.get("description") or ""
        print(f"  - {k}: {user}@{host} (auth: {auth}) - {desc}")
except Exception:
    pass
PYEOF
    exit 0
fi

if [ $# -lt 2 ]; then
    echo "Error: Missing command to execute." >&2
    usage
fi

TARGET="$1"
shift
CMD="$*"

eval "$(python3 - "$INVENTORY_FILE" "$TARGET" << 'PYEOF' 2>/dev/null || echo "FOUND=0"
import json, sys, re, shlex

def parse_lenient(text):
    text = text.lstrip("\ufeff").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|//.*?$|/\*.*?\*/|^\s*#.*?$', lambda m: m.group(1) if m.group(1) else '', text, flags=re.MULTILINE | re.DOTALL)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|(,\s*([\}\]]))', lambda m: m.group(1) if m.group(1) else m.group(3), cleaned)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")', lambda m: re.sub(r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})', r'\\\\', m.group(0)), cleaned)
    return json.loads(cleaned)

inv_file, target = sys.argv[1], sys.argv[2]
data = {}
try:
    with open(inv_file, encoding="utf-8-sig") as f:
        data = parse_lenient(f.read())
except Exception:
    pass

cfg = data.get(target)
if not cfg:
    for k, v in data.items():
        if k.lower() == target.lower():
            cfg = v
            break

if cfg:
    host = str(cfg.get("host") or "")
    if host.startswith("ssh "):
        host = host[4:]
    user = str(cfg.get("user") or "").strip()
    port = str(cfg.get("port") or "").strip()
    auth = str(cfg.get("auth") or "key").strip()
    desc = str(cfg.get("description") or "").strip()
    os_type = str(cfg.get("os") or "").strip()
    key_file = str(cfg.get("key") or cfg.get("key_file") or cfg.get("identity_file") or "").strip()
    print(f"FOUND=1; HOST={shlex.quote(host)}; USER={shlex.quote(user)}; PORT={shlex.quote(port)}; AUTH={shlex.quote(auth)}; DESC={shlex.quote(desc)}; OS_TYPE={shlex.quote(os_type)}; KEY_FILE={shlex.quote(key_file)}")
else:
    print("FOUND=0")
PYEOF
)"

if [ "$FOUND" = "1" ]; then
    : # Target resolved from inventory
elif [[ "$TARGET" == *"@"* ]] || [[ "$TARGET" =~ ^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$ ]] || [[ "$TARGET" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    if [[ "$TARGET" == *"@"* ]]; then
        USER="${TARGET%%@*}"
        HOST="${TARGET#*@}"
    else
        USER="root"
        HOST="$TARGET"
    fi
    PORT=22
    AUTH="key"
    DESC=""
    OS_TYPE="linux"
else
    echo "Error: Unknown host alias '$TARGET'. Available hosts:" >&2
    python3 - "$INVENTORY_FILE" << 'PYEOF' 2>/dev/null || true >&2
import json, sys, re
def parse_lenient(text):
    text = text.lstrip("\ufeff").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|//.*?$|/\*.*?\*/|^\s*#.*?$', lambda m: m.group(1) if m.group(1) else '', text, flags=re.MULTILINE | re.DOTALL)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")|(,\s*([\}\]]))', lambda m: m.group(1) if m.group(1) else m.group(3), cleaned)
    cleaned = re.sub(r'("(?:\\.|[^"\\])*")', lambda m: re.sub(r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})', r'\\\\', m.group(0)), cleaned)
    return json.loads(cleaned)

try:
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        for k in parse_lenient(f.read()).keys():
            print(f"  - {k}")
except Exception:
    pass
PYEOF
    exit 1
fi

# Automatically wrap PowerShell commands on Windows targets into UTF-16LE Base64 (-EncodedCommand)
# with -NoProfile -NonInteractive -InputFormat None. Fast commands use $ProgressPreference='SilentlyContinue',
# while long-running Install-*/Uninstall-* commands stream live progress via CLIXML parsed below.
if [[ "${OS_TYPE,,}" == *"win"* ]] || [[ "${DESC,,}" == *"windows"* ]] || [[ "${TARGET,,}" == *"win"* ]] || [[ "$CMD" =~ ^[[:space:]]*(powershell|pwsh)(\.exe)?[[:space:]] ]]; then
    if command -v python3 &>/dev/null; then
        CMD=$(python3 - "$TARGET" "$CMD" << 'PYEOF'
import base64, re, sys

target = sys.argv[1].strip()
raw = sys.argv[2].strip()
m = re.match(
    r'^(?:powershell|pwsh)(?:\.exe)?(?:\s+-(?:NoProfile|NonInteractive|NoLogo|InputFormat\s+\S+|ExecutionPolicy\s+\S+))*\s+(?:-(?:Command|c))\s+(.*)\Z',
    raw,
    re.IGNORECASE | re.DOTALL,
)
inner = m.group(1).strip() if m else raw
if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in ('"', "'"):
    quote_char = inner[0]
    inner = inner[1:-1]
    if quote_char == '"':
        inner = re.sub(r'\\+"', '"', inner).replace(r'\\', '\\')

is_long_op = bool(
    re.search(
        r'\b(?:Install|Uninstall|Update|Restore|Backup)-(?:WindowsFeature|ADDS\w+|Package|Module)\b',
        inner,
        re.IGNORECASE,
    )
    and not re.search(r'\bStart-Job\b', inner, re.IGNORECASE)
)

if is_long_op:
    script = f"""$ProgressPreference = 'SilentlyContinue'
$__safi_t0 = [DateTime]::UtcNow
$__safi_job = Start-Job -ScriptBlock {{
{inner}
}}
$__safi_last = ""
$__safi_last_ts = [DateTime]::UtcNow
while ($__safi_job.State -eq 'Running') {{
    $__now = [DateTime]::UtcNow
    $__elapsed = [int]($__now - $__safi_t0).TotalSeconds
    $__p = $__safi_job.ChildJobs[0].Progress | Where-Object {{ $_.Activity -and ($_.Activity -notmatch 'Preparing modules') }} | Select-Object -Last 1
    $__procs = @(Get-Process TiWorker,dsamain,ServerManager -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
    $__proc_note = if ($__procs.Count -gt 0) {{ " [" + ($__procs -join ",") + " active]" }} else {{ "" }}
    if ($__p) {{
        $__pct = if ($__p.PercentComplete -ge 0) {{ "$($__p.PercentComplete)% " }} else {{ "" }}
        $__sd = if ($__p.StatusDescription -and ($__p.StatusDescription.Trim() -ne "$($__p.PercentComplete)%")) {{ ": $($__p.StatusDescription)" }} else {{ "" }}
        $__base = "[{target}] ${{__pct}}$($__p.Activity)${{__sd}}${{__proc_note}}"
        if ($__base -ne $__safi_last -or ($__now - $__safi_last_ts).TotalSeconds -ge 10) {{
            [Console]::Out.WriteLine("[SAFI_PROGRESS] $__base (${{__elapsed}}s)")
            [Console]::Out.Flush()
            $__safi_last = $__base
            $__safi_last_ts = $__now
        }}
    }} elseif (($__now - $__safi_last_ts).TotalSeconds -ge 10) {{
        [Console]::Out.WriteLine("[SAFI_PROGRESS] [{target}] Running operation${{__proc_note}} (${{__elapsed}}s)")
        [Console]::Out.Flush()
        $__safi_last_ts = $__now
    }}
    Start-Sleep -Seconds 2
}}
$__safi_job.ChildJobs[0].Progress.Clear()
Receive-Job -Job $__safi_job -Wait | Out-String -Width 240
if ($__safi_job.ChildJobs[0].Error.Count -gt 0) {{
    foreach ($__err in $__safi_job.ChildJobs[0].Error) {{
        [Console]::Error.WriteLine($__err.ToString())
    }}
}}
"""
else:
    script = "$ProgressPreference = 'SilentlyContinue'; " + inner
encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
print(f"powershell.exe -NoProfile -NonInteractive -InputFormat None -EncodedCommand {encoded}")
PYEOF
)
    fi
fi

# Bypass system-wide /etc/ssh/ssh_config.d configs which can fail if owned by nobody or on read-only mounts
SSH_CONFIG_OPT=()
if [ -n "$SSH_CONFIG" ] && [ -f "$SSH_CONFIG" ]; then
    SSH_CONFIG_OPT=(-F "$SSH_CONFIG")
elif [ -f "${HOME}/.ssh/config" ] && [ "$(stat -c '%a' "${HOME}/.ssh/config" 2>/dev/null)" != "777" ]; then
    SSH_CONFIG_OPT=(-F "${HOME}/.ssh/config")
else
    SSH_CONFIG_OPT=(-F /dev/null)
fi

SSH_OPTS=("${SSH_CONFIG_OPT[@]}" -n -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=3)
if [ -n "$PORT" ] && [ "$PORT" != "null" ]; then
    SSH_OPTS+=(-p "$PORT")
fi
if [ -n "$KEY_FILE" ] && [ "$KEY_FILE" != "null" ]; then
    # Expand tilde
    KEY_FILE="${KEY_FILE/#\~/$HOME}"
    # Convert Windows path (e.g. C:\Users\... or C:/Users/...) to WSL /mnt/c/Users/...
    if [[ "$KEY_FILE" =~ ^[a-zA-Z]:[/\\] ]]; then
        DRIVE="${KEY_FILE:0:1}"
        DRIVE="${DRIVE,,}"
        REST="${KEY_FILE:2}"
        REST="${REST//\\//}"
        REST="${REST#/}"
        KEY_FILE="/mnt/${DRIVE}/${REST}"
    fi
    # If the key file is on /mnt/ or has open permissions, stage a chmod 600 copy
    if [ -f "$KEY_FILE" ]; then
        PERMS=$(stat -c '%a' "$KEY_FILE" 2>/dev/null || echo "777")
        if [ "$PERMS" != "600" ] && [ "$PERMS" != "400" ]; then
            SAFE_KEY_DIR="${HOME}/.ssh/staged_keys"
            mkdir -p "$SAFE_KEY_DIR" && chmod 700 "$SAFE_KEY_DIR"
            KEY_NAME=$(basename "$KEY_FILE")
            SAFE_KEY="${SAFE_KEY_DIR}/${KEY_NAME}"
            cp -f "$KEY_FILE" "$SAFE_KEY" 2>/dev/null || true
            chmod 600 "$SAFE_KEY" 2>/dev/null || true
            [ -f "$SAFE_KEY" ] && KEY_FILE="$SAFE_KEY"
        fi
    fi
    SSH_OPTS+=(-i "$KEY_FILE")
fi

if [ -n "$USER" ] && [ "$USER" != "null" ]; then
    DEST="${USER}@${HOST}"
else
    DEST="${HOST}"
fi

if [ "$AUTH" = "key" ] || [ "$AUTH" = "ssh" ] || [ "$AUTH" = "ssh_config" ]; then
    if command -v python3 &>/dev/null; then
        python3 - "$TARGET" "$DEST" "$CMD" "${SSH_OPTS[@]}" << 'PYEOF'
import html, re, subprocess, sys, threading, time

target = sys.argv[1]
dest = sys.argv[2]
cmd = sys.argv[3]
ssh_opts = sys.argv[4:]

ssh_cmd = ["ssh", "-o", "BatchMode=yes", *ssh_opts, dest, cmd]
proc = subprocess.Popen(
    ssh_cmd,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    bufsize=1,
)

start_ts = time.time()
last_activity_ts = start_ts
lock = threading.Lock()

def _read_out():
    global last_activity_ts
    if not proc.stdout:
        return
    for line in iter(proc.stdout.readline, ""):
        with lock:
            last_activity_ts = time.time()
            sys.stdout.write(line)
            sys.stdout.flush()

def _read_err():
    global last_activity_ts
    if not proc.stderr:
        return
    import os
    fd = proc.stderr.fileno()
    last_prog = ""
    clixml_mode = False
    buf = ""
    while True:
        try:
            chunk_bytes = os.read(fd, 4096)
        except Exception:
            break
        if not chunk_bytes:
            break
        text = chunk_bytes.decode("utf-8", errors="replace")
        if "#< CLIXML" in text or "<Objs " in text or clixml_mode:
            clixml_mode = True
            buf += text
            while True:
                m_err = re.search(r'<S S="Error">(.*?)</S>', buf, re.DOTALL)
                if not m_err:
                    break
                err_raw = m_err.group(1)
                buf = buf[m_err.end():]
                err_txt = html.unescape(err_raw).replace("_x000D__x000A_", "\n").replace("_x000A_", "\n")
                if err_txt.strip():
                    with lock:
                        last_activity_ts = time.time()
                        sys.stderr.write(err_txt)
                        if not err_txt.endswith("\n"):
                            sys.stderr.write("\n")
                        sys.stderr.flush()
            if len(buf) > 65536:
                buf = buf[-16384:]
        else:
            with lock:
                last_activity_ts = time.time()
                sys.stderr.write(text)
                sys.stderr.flush()

t_out = threading.Thread(target=_read_out, daemon=True)
t_err = threading.Thread(target=_read_err, daemon=True)
t_out.start()
t_err.start()

while proc.poll() is None:
    time.sleep(1.0)
    now = time.time()
    with lock:
        idle = now - last_activity_ts
        if idle >= 15.0:
            elapsed = int(now - start_ts)
            sys.stdout.write(f"[SAFI_PROGRESS] [{target}] running ({elapsed}s)\n")
            sys.stdout.flush()
            last_activity_ts = now

t_out.join(timeout=1.0)
t_err.join(timeout=1.0)
sys.exit(proc.returncode or 0)
PYEOF
        exit $?
    else
        ssh -o BatchMode=yes "${SSH_OPTS[@]}" "$DEST" "$CMD"
        exit $?
    fi
elif [ "$AUTH" = "password" ]; then
    echo "Error: Plain-text password storage has been disabled for security. Please configure SSH key-based authentication for '$TARGET' (e.g. ssh-copy-id)." >&2
    exit 1
else
    echo "Error: Unsupported auth method '$AUTH' for '$TARGET'. Please use SSH key-based authentication." >&2
    exit 1
fi
EOF
chmod +x "${BIN_DIR}/sys-exec"

# 6b. Install safi-setup-key runner
echo "Writing safi-setup-key runner to ${BIN_DIR}/safi-setup-key..."
if [ -f "${INSTALL_DIR}/setup_ssh_key.sh" ]; then
    cp "${INSTALL_DIR}/setup_ssh_key.sh" "${BIN_DIR}/safi-setup-key"
    chmod +x "${BIN_DIR}/safi-setup-key"
elif [ -f "${REPO_DIR}/scripts/setup_ssh_key.sh" ]; then
    cp "${REPO_DIR}/scripts/setup_ssh_key.sh" "${INSTALL_DIR}/setup_ssh_key.sh"
    cp "${REPO_DIR}/scripts/setup_ssh_key.sh" "${BIN_DIR}/safi-setup-key"
    chmod +x "${INSTALL_DIR}/setup_ssh_key.sh" "${BIN_DIR}/safi-setup-key"
else
    cat << EOF > "${BIN_DIR}/safi-setup-key"
#!/usr/bin/env bash
if [ -d "${REPO_DIR}/safi_cli" ]; then
    export PYTHONPATH="${REPO_DIR}:\${PYTHONPATH}"
elif [ -d "/var/www/safi/safi_cli" ]; then
    export PYTHONPATH="/var/www/safi:\${PYTHONPATH}"
else
    export PYTHONPATH="${INSTALL_DIR}:\${PYTHONPATH}"
fi
exec "${TARGET_PYTHON}" -m safi_cli.ssh_keys "\$@"
EOF
    chmod +x "${BIN_DIR}/safi-setup-key"
fi

# 7. Make safi, safi-cli, saficli, sys-exec, and safi-setup-key universally available in system PATH
if [ -w "/usr/local/bin" ]; then
    ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi-cli 2>/dev/null || true
    ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/saficli 2>/dev/null || true
    ln -sf "${BIN_DIR}/sys-exec" /usr/local/bin/sys-exec 2>/dev/null || true
    ln -sf "${BIN_DIR}/safi-setup-key" /usr/local/bin/safi-setup-key 2>/dev/null || true
    if [ ! -x "/usr/local/sbin/safi" ]; then
        ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi 2>/dev/null || true
    fi
elif command -v sudo &>/dev/null && sudo -n true 2>/dev/null; then
    sudo -n ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi-cli 2>/dev/null || true
    sudo -n ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/saficli 2>/dev/null || true
    sudo -n ln -sf "${BIN_DIR}/sys-exec" /usr/local/bin/sys-exec 2>/dev/null || true
    sudo -n ln -sf "${BIN_DIR}/safi-setup-key" /usr/local/bin/safi-setup-key 2>/dev/null || true
    if [ ! -x "/usr/local/sbin/safi" ]; then
        sudo -n ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi 2>/dev/null || true
    fi
elif (grep -qi "microsoft" /proc/version 2>/dev/null || [ -n "$WSL_DISTRO_NAME" ]); then
    WSL_ROOT_BIN=""
    if command -v wsl.exe &>/dev/null; then
        WSL_ROOT_BIN="wsl.exe"
    elif [ -x /mnt/c/Windows/System32/wsl.exe ]; then
        WSL_ROOT_BIN="/mnt/c/Windows/System32/wsl.exe"
    fi
    if [ -n "$WSL_ROOT_BIN" ]; then
        "$WSL_ROOT_BIN" -u root -e ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi-cli 2>/dev/null || true
        "$WSL_ROOT_BIN" -u root -e ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/saficli 2>/dev/null || true
        "$WSL_ROOT_BIN" -u root -e ln -sf "${BIN_DIR}/sys-exec" /usr/local/bin/sys-exec 2>/dev/null || true
        "$WSL_ROOT_BIN" -u root -e ln -sf "${BIN_DIR}/safi-setup-key" /usr/local/bin/safi-setup-key 2>/dev/null || true
        if [ ! -x "/usr/local/sbin/safi" ]; then
            "$WSL_ROOT_BIN" -u root -e ln -sf "${BIN_DIR}/safi-cli" /usr/local/bin/safi 2>/dev/null || true
        fi
    fi
fi

# Fallback: persist ~/.local/bin in user shell profiles
if [[ ":$PATH:" != *":${BIN_DIR}:"* ]]; then
    if [ -f "${HOME}/.bashrc" ] && ! grep -q '\.local/bin' "${HOME}/.bashrc" 2>/dev/null; then
        echo 'export PATH="$HOME/.local/bin:$PATH"' >> "${HOME}/.bashrc"
    fi
    if [ -f "${HOME}/.profile" ] && ! grep -q '\.local/bin' "${HOME}/.profile" 2>/dev/null; then
        echo 'export PATH="$HOME/.local/bin:$PATH"' >> "${HOME}/.profile"
    fi
fi

# 8. WSL Windows Host Integration
# If running inside WSL, bridge safi-cli to Windows
if grep -qi "microsoft" /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
    echo "Detected WSL environment - configuring Windows PowerShell & CMD integration..."
    WIN_APPS_RAW=$(cmd.exe /c "echo %LOCALAPPDATA%\Microsoft\WindowsApps" 2>/dev/null | tr -d '\r')
    if [ -n "$WIN_APPS_RAW" ] && command -v wslpath &>/dev/null; then
        WIN_APPS_DIR=$(wslpath "$WIN_APPS_RAW" 2>/dev/null || true)
        if [ -n "$WIN_APPS_DIR" ] && [ -d "$WIN_APPS_DIR" ]; then
            cat << 'EOF' > "${WIN_APPS_DIR}/safi.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_APPS_DIR}/safi-cli.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi-cli \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_APPS_DIR}/saficli.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec saficli \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_APPS_DIR}/sys-exec.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec sys-exec \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_APPS_DIR}/safi-setup-key.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi-setup-key \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            chmod +x "${WIN_APPS_DIR}/safi.cmd" "${WIN_APPS_DIR}/safi-cli.cmd" "${WIN_APPS_DIR}/saficli.cmd" "${WIN_APPS_DIR}/sys-exec.cmd" "${WIN_APPS_DIR}/safi-setup-key.cmd" 2>/dev/null || true
            echo "✓ Created Windows bridge in ${WIN_APPS_RAW} (safi.cmd, safi-cli.cmd, saficli.cmd, sys-exec.cmd, safi-setup-key.cmd)"
        fi
    fi

    WIN_PROFILE_RAW=$(cmd.exe /c "echo %USERPROFILE%" 2>/dev/null | tr -d '\r')
    if [ -n "$WIN_PROFILE_RAW" ] && command -v wslpath &>/dev/null; then
        WIN_PROFILE_DIR=$(wslpath "$WIN_PROFILE_RAW" 2>/dev/null || true)
    fi
    if [ -z "$WIN_PROFILE_DIR" ] && [ -d "/mnt/c/Users" ]; then
        for u in /mnt/c/Users/*; do
            if [ -d "$u" ] && [ ! -L "$u" ] && [[ "$u" != *"Public"* ]] && [[ "$u" != *"Default"* ]] && [[ "$u" != *"All Users"* ]]; then
                WIN_PROFILE_DIR="$u"
                break
            fi
        done
    fi
    if [ -n "$WIN_PROFILE_DIR" ] && [ -d "$WIN_PROFILE_DIR" ]; then
            mkdir -p "${WIN_PROFILE_DIR}/.local/bin"
            cat << 'EOF' > "${WIN_PROFILE_DIR}/.local/bin/safi.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_PROFILE_DIR}/.local/bin/safi-cli.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi-cli \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_PROFILE_DIR}/.local/bin/saficli.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec saficli \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_PROFILE_DIR}/.local/bin/sys-exec.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec sys-exec \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            cat << 'EOF' > "${WIN_PROFILE_DIR}/.local/bin/safi-setup-key.cmd"
@echo off
chcp 65001 >nul 2>&1
wsl.exe -e bash -lic "LANG=C.UTF-8 LC_ALL=C.UTF-8 exec safi-setup-key \"$@\"" bash %*
exit /b %ERRORLEVEL%
EOF
            if command -v powershell.exe &>/dev/null; then
                powershell.exe -NoProfile -NonInteractive -Command "
                \$binDir = Join-Path \$env:USERPROFILE '.local\bin';
                \$userPath = [Environment]::GetEnvironmentVariable('Path', 'User');
                if (\$userPath -and \$userPath -notlike \"*\$binDir*\") {
                    [Environment]::SetEnvironmentVariable('Path', (\$userPath + ';' + \$binDir).Trim(';'), 'User')
                }
                " 2>/dev/null || true
            fi
        fi
    fi

# 9. Scaffold inventory template and synchronize with Windows profile if in WSL
if [ -n "$WIN_PROFILE_DIR" ] && [ -d "$WIN_PROFILE_DIR" ]; then
    WIN_CONFIG_DIR="${WIN_PROFILE_DIR}/.config/safi"
    mkdir -p "${WIN_CONFIG_DIR}"
    if [ ! -f "${WIN_CONFIG_DIR}/inventory.json" ]; then
        cat << 'EOF' > "${WIN_CONFIG_DIR}/inventory.json"
{
  "example-linux-server": {
    "host": "192.168.1.100",
    "user": "admin",
    "port": 22,
    "auth": "key",
    "key_path": "~/.ssh/id_ed25519",
    "os": "linux",
    "description": "Example Linux target server (replace with your host details)"
  },
  "example-windows-server": {
    "host": "192.168.1.101",
    "user": "administrator",
    "port": 22,
    "auth": "key",
    "key_path": "~/.ssh/id_ed25519",
    "os": "windows",
    "description": "Example Windows target server over OpenSSH"
  }
}
EOF
        echo "Created inventory at ${WIN_CONFIG_DIR}/inventory.json"
    fi

    mkdir -p "${HOME}/.config"
    if [ ! -L "${HOME}/.config/safi" ]; then
        if [ -d "${HOME}/.config/safi" ]; then
            cp -rn "${HOME}/.config/safi/"* "${WIN_CONFIG_DIR}/" 2>/dev/null || true
            rm -rf "${HOME}/.config/safi"
        fi
        ln -sf "${WIN_CONFIG_DIR}" "${HOME}/.config/safi"
        echo "✓ Linked WSL ~/.config/safi directly to Windows user profile: ${WIN_CONFIG_DIR}"
    fi
    CONFIG_DIR="${HOME}/.config/safi"
else
    CONFIG_DIR="${HOME}/.config/safi"
    mkdir -p "${CONFIG_DIR}"
    if [ ! -f "${CONFIG_DIR}/inventory.json" ]; then
        cat << 'EOF' > "${CONFIG_DIR}/inventory.json"
{
  "example-linux-server": {
    "host": "192.168.1.100",
    "user": "admin",
    "port": 22,
    "auth": "key",
    "key_path": "~/.ssh/id_ed25519",
    "os": "linux",
    "description": "Example Linux target server (replace with your host details)"
  },
  "example-windows-server": {
    "host": "192.168.1.101",
    "user": "administrator",
    "port": 22,
    "auth": "key",
    "key_path": "~/.ssh/id_ed25519",
    "os": "windows",
    "description": "Example Windows target server over OpenSSH"
  }
}
EOF
        echo "Created sample inventory at ${CONFIG_DIR}/inventory.json"
    fi
fi

# Auto-configure default appliance URL if running on a SAFi appliance
if [ -f "/etc/systemd/system/safi.service" ] || [ -d "/var/lib/safi-firstboot" ]; then
    if [ ! -f "${CONFIG_DIR}/config.json" ] || ! grep -q '"api_url"' "${CONFIG_DIR}/config.json" 2>/dev/null; then
        echo '{"api_url": "https://localhost"}' > "${CONFIG_DIR}/config.json"
        chmod 0600 "${CONFIG_DIR}/config.json"
        echo "Detected local appliance environment — configured default URL: https://localhost"
    fi
fi

echo ""
echo "=========================================================="
echo "✓ SAFi CLI installed successfully!"
echo "=========================================================="
echo ""
echo "To get started, simply run:"
echo "   safi"
echo "   (or: safi --setup)"
echo ""
