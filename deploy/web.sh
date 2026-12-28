#!/usr/bin/env bash
# Web app + job worker, as two systemd user units (no sudo): ai-platform-dataops-web and ai-platform-dataops-worker.
#   deploy/web.sh start [web|worker] | stop [web|worker] | restart [web|worker] | restart-web | status | logs
# Binds DATAOPS_BIND_HOST:DATAOPS_PORT (env file; default 127.0.0.1:8096). The worker runs browser jobs (analysis,
# pilot, publication) one at a time. Both come back by themselves after a crash, a kill or a reboot; 5 starts within
# 10 minutes end in "failed" (start / restart clears it). `stop` lasts until the next start or reboot.
# Templates: deploy/user/*.service. Logs: ~/.cache/ai-platform-dataops/{web,worker,exits}.log.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${DATAOPS_PYTHON:-$HOME/.venvs/ai-platform-dataops/bin/python}"
STATE="$HOME/.cache/ai-platform-dataops"
UNITS="$HOME/.config/systemd/user"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
mkdir -p "$STATE"

unit() { echo "ai-platform-dataops-$1.service"; }
sc() { systemctl --user "$@"; }
running() { sc is-active --quiet "$(unit "$1")"; }
pid() { sc show -p MainPID --value "$(unit "$1")"; }
names() { case "${1:-}" in "") echo web worker ;; web|worker) echo "$1" ;; *) echo "unknown part: $1" >&2; exit 2 ;; esac; }
install_unit() {
  local u rendered; u="$(unit "$1")"
  rendered="$(sed -e "s#@REPO@#$REPO#g" -e "s#@PY@#$PY#g" -e "s#@STATE@#$STATE#g" "$REPO/deploy/user/$u")"
  if [[ "$rendered" != "$(cat "$UNITS/$u" 2>/dev/null)" ]]; then
    mkdir -p "$UNITS"; printf '%s\n' "$rendered" > "$UNITS/$u"; echo "unit installed: $UNITS/$u"
  fi
  sc daemon-reload
  sc enable --quiet "$u"
}
by_hand() {   # a copy started outside the unit would hold the port / the worker lock
  local sub=serve p; [[ $1 == worker ]] && sub=worker
  for p in $(pgrep -u "$(id -u)" -f -- "-m dataops $sub( |\$)" || true); do
    [[ "$(readlink "/proc/$p/cwd")" == "$REPO" ]] && echo "$p"
  done
  return 0
}
start_one() {
  local n=$1 other
  if running "$n"; then echo "$n already running (pid $(pid "$n"))"; return 0; fi
  sc stop "$(unit "$n")" 2>/dev/null || true      # also ends a pending automatic restart; not installed yet = fine
  other="$(by_hand "$n" | xargs)"
  if [[ -n "$other" ]]; then echo "$n: already started outside the unit (pid $other); stop that one first" >&2; return 1; fi
  install_unit "$n"
  sc reset-failed "$(unit "$n")" 2>/dev/null || true
  sc start "$(unit "$n")"
  sleep 2
  if running "$n"; then echo "$n started pid $(pid "$n"); log $STATE/$n.log"
  else echo "$n did NOT start" >&2; tail -20 "$STATE/$n.log"; return 1; fi
}
stop_one() {
  if running "$1"; then sc stop "$(unit "$1")"; echo "$1 stopped"
  else sc stop "$(unit "$1")" 2>/dev/null || true; echo "$1 not running"; fi
}

case "${1:-}" in
  start) ns="$(names "${2:-}")"; for n in $ns; do start_one "$n"; done ;;
  stop) ns="$(names "${2:-}")"; for n in $ns; do stop_one "$n"; done ;;
  restart) ns="$(names "${2:-}")"; for n in $ns; do stop_one "$n"; done; for n in $ns; do start_one "$n"; done ;;
  restart-web) stop_one web; start_one web ;;   # page changes; a running job keeps going
  status) rc=0; for n in web worker; do
      if running $n; then echo "$n running pid $(pid $n) (automatic restarts: $(sc show -p NRestarts --value "$(unit $n)"))"
      else echo "$n not running ($(sc is-active "$(unit $n)" || true))"; rc=1; fi; done; exit $rc ;;
  logs) for n in web worker exits; do echo "== $n"; tail -30 "$STATE/$n.log" 2>/dev/null || true; done ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac
