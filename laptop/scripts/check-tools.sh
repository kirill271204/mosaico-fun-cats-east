#!/usr/bin/env bash
# Does every tool endpoint the agent will call actually answer?
#
# This checks THIS half: the server, the token and the tunnel. It cannot see the
# ElevenLabs dashboard, so it cannot tell you whether a tool is attached there --
# for that, ask the agent "list every tool you have".
#
# Between them the two answers isolate any failure:
#   endpoint answers + agent has the tool  -> wired
#   endpoint answers + agent lacks it      -> not attached in the dashboard
#   endpoint fails                         -> this side: server, token or tunnel
#
#   scripts/check-tools.sh                 # through the public URL, as ElevenLabs does
#   scripts/check-tools.sh local           # straight at localhost, skipping the tunnel
set -uo pipefail
cd "$(dirname "$0")/.."

token=$(grep -E '^VOICE_TOKEN=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"'"'"' ')
port=$(grep -E '^VOICE_PORT=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d ' ')
domain=$(grep -E '^NGROK_DOMAIN=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d ' ')
if [[ "${1:-}" == "local" || -z "$domain" ]]; then
    base="http://localhost:${port:-8787}"; where="localhost"
else
    base="https://$domain"; where="the public URL"
fi
echo "Checking $where"
echo

# Read-only, or harmless when the arm is IDLE: `next` and `stop` both just report
# that nothing is running. Four are left out on purpose, because probing them acts:
# run_skill and run_sequence move the arm, retry re-runs whatever was last in the
# journal -- which also moves the arm -- and mark would write a grade into the
# evaluation record.
safe=(list_skills status last_run self_assessment store_report data_report next stop)
fail=0
for tool in "${safe[@]}"; do
    body=$(curl -s -m 20 -H "Authorization: Bearer $token" \
        -H "ngrok-skip-browser-warning: 1" "$base/tool/$tool" 2>/dev/null)
    code=$(curl -s -o /dev/null -w '%{http_code}' -m 20 -H "Authorization: Bearer $token" \
        -H "ngrok-skip-browser-warning: 1" "$base/tool/$tool" 2>/dev/null)
    spoken=$(printf '%s' "$body" | python3 -c 'import json,sys
try: print((json.load(sys.stdin).get("spoken") or "")[:72])
except Exception: print("<no json>")' 2>/dev/null)
    if [[ "$code" == "200" && -n "$spoken" && "$spoken" != "<no json>" ]]; then
        printf '  ok    %-16s %s\n' "$tool" "$spoken"
    else
        printf '  FAIL  %-16s HTTP %s %s\n' "$tool" "$code" "$(printf '%s' "$body" | head -c 90)"
        fail=$((fail + 1))
    fi
done

echo
echo "  not probed, because probing them would act:"
echo "    run_skill, run_sequence, retry  -- these move the arm"
echo "    mark                            -- this writes a grade"
echo "  test those four by using them, and watch the server log."
echo
if (( fail )); then
    echo "$fail endpoint(s) failed: this side. Check the server is up, the token matches"
    echo "and, if you used the public URL, that ngrok is running."
    exit 1
fi
echo "Every endpoint answers. Anything still broken is dashboard-side -- ask the agent:"
echo '    "list every tool you have"'
