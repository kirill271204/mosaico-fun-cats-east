#!/usr/bin/env bash
# Bring up the whole voice stack: the tool server, and an ngrok tunnel to it.
#
# Why a script and not two terminals: the two halves have to agree on a port, the
# tunnel URL has to be checked from OUTSIDE the laptop before you trust it, and a
# leftover ngrok from an earlier session silently serves a stale URL. This does all
# three and tears the tunnel down when you stop the server.
#
#   scripts/run-voice.sh              # the real thing: the arm will move
#   scripts/run-voice.sh --rehearse   # no arm, every skill a timed no-op
#
# Ctrl-C once stops both. Settings come from .env: VOICE_PORT, VOICE_TOKEN,
# NGROK_DOMAIN (leave empty for a random URL, which you must then re-paste into the
# ElevenLabs dashboard).
set -euo pipefail

cd "$(dirname "$0")/.."
LOG_DIR="outputs/logs"
mkdir -p "$LOG_DIR"
NGROK_LOG="$LOG_DIR/ngrok.log"

if [[ "${1:-}" == "--rehearse" ]]; then
    export REHEARSAL=1
    shift
fi

# ---------------------------------------------------------------- settings
# .env is read here, not sourced, so a value containing spaces or '#' cannot run as
# a shell command.
env_get() {
    local key="$1" default="${2:-}" line
    line=$(grep -E "^${key}=" .env 2>/dev/null | tail -1 || true)
    line="${line#*=}"
    line="${line%\"}"; line="${line#\"}"
    line="${line%\'}"; line="${line#\'}"
    printf '%s' "${line:-$default}"
}

PORT=$(env_get VOICE_PORT 8787)
TOKEN=$(env_get VOICE_TOKEN)
DOMAIN=$(env_get NGROK_DOMAIN)

say() { printf '\033[1m[run]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[run]\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- preflight
[[ -f .env ]] || die ".env is missing. Run: just setup, then fill it in."
command -v ngrok >/dev/null || die "ngrok is not installed. brew install ngrok"
command -v uv    >/dev/null || die "uv is not installed. See ../PREREQUISITES.md"

if [[ -z "$TOKEN" ]]; then
    say "WARNING: VOICE_TOKEN is empty. Anyone who finds the tunnel URL can move the arm."
fi

# A server left over from an earlier session keeps the .env it started with, so it
# will not have picked up anything you changed since. Always worth knowing about.
for p in "$PORT" 4040; do
    if pid=$(lsof -t -iTCP:"$p" -sTCP:LISTEN 2>/dev/null); then
        what=$([[ "$p" == "4040" ]] && echo "an ngrok" || echo "a voice-server")
        die "port $p is already in use by $what (pid $pid).
     stop it:  kill $pid
     or:       kill \$(lsof -t -iTCP:$PORT -sTCP:LISTEN) \$(lsof -t -iTCP:4040 -sTCP:LISTEN)"
    fi
done

trained=$(uv run --quiet python -c '
from orchestrator.config import load_registry
r = load_registry()
print(" ".join(s.key for s in r.skills if s.trained))' 2>/dev/null || true)
if [[ -z "$trained" ]]; then
    if [[ -n "${REHEARSAL:-}" ]]; then
        say "no trained policies, but REHEARSAL is on, so every skill is a no-op."
    else
        die "no trained policies on disk. Bring one back with:
     just pull-policy pick_bear_mix12_act
     ...or rehearse the conversation without the arm:  scripts/run-voice.sh --rehearse"
    fi
else
    say "trained skills: $trained"
fi

# ---------------------------------------------------------------- teardown
NGROK_PID=""
SERVER_PID=""

# `uv run` execs a child python, so killing only the pid we launched can leave the
# server holding the port -- and then the next `just up` refuses to start. Kill each
# child first, then the parent.
kill_tree() {
    local pid="$1"
    [[ -n "$pid" ]] || return 0
    kill -0 "$pid" 2>/dev/null || return 0
    local kid
    for kid in $(pgrep -P "$pid" 2>/dev/null || true); do
        kill -TERM "$kid" 2>/dev/null || true
    done
    kill -TERM "$pid" 2>/dev/null || true
}

cleanup() {
    trap - EXIT INT TERM          # a second Ctrl-C must not re-enter this
    kill_tree "$SERVER_PID"
    kill_tree "$NGROK_PID"
    # Give them a moment to release the port and the motor bus, then insist.
    local i
    for i in 1 2 3 4 5 6; do
        kill -0 "$SERVER_PID" 2>/dev/null || kill -0 "$NGROK_PID" 2>/dev/null || break
        sleep 0.5
    done
    kill -KILL "$SERVER_PID" "$NGROK_PID" 2>/dev/null || true
    wait 2>/dev/null || true
    printf '\n\033[1m[run]\033[0m stopped the server and the tunnel.\n'
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- tunnel

say "starting ngrok -> http://localhost:$PORT  (log: $NGROK_LOG)"
if [[ -n "$DOMAIN" ]]; then
    ngrok http "$PORT" --url="$DOMAIN" --log=stdout >"$NGROK_LOG" 2>&1 &
else
    ngrok http "$PORT" --log=stdout >"$NGROK_LOG" 2>&1 &
fi
NGROK_PID=$!

# Ask ngrok's own local API what URL it got, rather than assuming the one in .env
# actually came up -- a taken domain or an expired session fails here, not later in
# front of a judge.
URL=""
for _ in $(seq 1 40); do
    if ! kill -0 "$NGROK_PID" 2>/dev/null; then
        say "ngrok exited. Last lines of $NGROK_LOG:"; tail -5 "$NGROK_LOG" >&2
        die "tunnel failed to start."
    fi
    URL=$(curl -s --max-time 2 http://127.0.0.1:4040/api/tunnels 2>/dev/null \
        | python3 -c 'import json,sys
try: print(next(t["public_url"] for t in json.load(sys.stdin)["tunnels"] if t["public_url"].startswith("https")))
except Exception: pass' 2>/dev/null || true)
    [[ -n "$URL" ]] && break
    sleep 0.5
done
[[ -n "$URL" ]] || { tail -5 "$NGROK_LOG" >&2; die "ngrok never reported a public URL."; }

say "tunnel up: $URL"

# ---------------------------------------------------------------- server
say "starting the tool server"
uv run python -m orchestrator.server &
SERVER_PID=$!

# Check the tunnel end to end, the way ElevenLabs will: through the public URL, with
# the bearer token and the header that suppresses ngrok's HTML interstitial. A local
# curl proves nothing about what the agent will get.
ok=""
for _ in $(seq 1 30); do
    kill -0 "$SERVER_PID" 2>/dev/null || die "the tool server exited. See the output above."
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 \
        -H "ngrok-skip-browser-warning: 1" \
        ${TOKEN:+-H "Authorization: Bearer $TOKEN"} \
        "$URL/health" 2>/dev/null || true)
    [[ "$code" == "200" ]] && { ok=1; break; }
    sleep 0.5
done

echo
if [[ -n "$ok" ]]; then
    printf '\033[1;32m[run] ready.\033[0m end-to-end check through the tunnel returned 200.\n'
else
    printf '\033[1;31m[run] the tunnel answered, but /health did not return 200.\033[0m\n'
    printf '      Check the token in .env against the dashboard, and %s\n' "$NGROK_LOG"
fi
cat <<INFO

  Tool URL for the ElevenLabs dashboard (one per tool, GET):
      $URL/tool/list_skills
      $URL/tool/run_skill?skill={skill}&object={object}
      $URL/tool/status
      ... and the same shape for: stop, retry, mark, go_home,
          grasp_check, verify_stack, self_assessment, data_report

  Headers on every tool:
      Authorization              <the VOICE_TOKEN from .env>
      ngrok-skip-browser-warning 1

  Watch what the agent actually calls:  http://localhost:4040
  Ctrl-C stops the server and the tunnel together.

INFO

wait "$SERVER_PID"
