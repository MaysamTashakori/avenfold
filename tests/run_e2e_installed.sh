#!/usr/bin/env bash
# Orchestrated E2E against the *installed* Avenfold.exe with an isolated data dir.
# Never touches the user's own running instance (which owns the lowest Avenfold port).
set -u
EXE="$LOCALAPPDATA/Programs/Avenfold/Avenfold.exe"
TD="C:/Users/Maysam Tashakori/AppData/Local/Temp/avtest-$$"
mkdir -p "$TD"

# Kill only leftover TEST instances: any Avenfold listener on 8767-8799 is ours,
# never the user's instance on the first free port.
for port in $(seq 8767 8799); do
  pid=$(netstat -ano | grep ":$port " | grep LISTENING | awk '{print $NF}' | head -1)
  if [ -n "$pid" ]; then
    srv=$(curl -s -D - -o /dev/null "http://127.0.0.1:$port/api/auth/status" --max-time 1 | grep -ci "^Server: Avenfold")
    [ "$srv" = "1" ] && taskkill //F //PID "$pid" >/dev/null 2>&1
  fi
done
sleep 1

(SMART_ORGANIZER_NO_BROWSER=1 AVENFOLD_ALLOW_MULTI=1 AVENFOLD_DATA_DIR="$TD" "$EXE" &)

PORT=""
for attempt in $(seq 1 30); do
  for port in $(seq 8767 8799); do
    body=$(curl -s "http://127.0.0.1:$port/api/auth/status" --max-time 1)
    case "$body" in
      *'"configured": false'*) PORT=$port; break;;
    esac
  done
  [ -n "$PORT" ] && break
  sleep 1
done

if [ -z "$PORT" ]; then
  echo "FATAL: fresh test instance never came up"; exit 1
fi
echo "test instance on port $PORT"
python tests/e2e_installed.py --port "$PORT"
result=$?

pid=$(netstat -ano | grep ":$PORT " | grep LISTENING | awk '{print $NF}' | head -1)
[ -n "$pid" ] && taskkill //F //PID "$pid" >/dev/null 2>&1
rm -rf "$TD"
exit $result
