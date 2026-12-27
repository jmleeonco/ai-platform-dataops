#!/bin/bash
# Run a long job in its own systemd scope: `bash job.sh step.sh NAME RUN NEXT`. systemd-oomd kills whole scopes when memory is tight; on 2026-12-24
# and 2026-12-26 it took the agent's terminal with the job. In a scope of its own the job can be killed, the terminal stays. A script name is relative to this folder.
# A watcher freezes ONLY this job while the user slice stalls on memory (full avg10 over 25; oomd kills at 50 for 20 s) and lets it go on under 8, or after 60 s:
# on 2026-12-27 fragmented memory made the 1 MB NAS reads stall and oomd killed the job twice with 33 GB available. Never exempt the job from oomd: it would kill someone else's.
cd "$(dirname "$0")"; case "$1" in *.py) set -- "$HOME/.venvs/ai-platform-dataops/bin/python" -W ignore "$@";; *.sh) set -- bash "$@";; esac
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"; U="dataops-job-$(date +%s)-$$"
B=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service
watch() {
  local C="$B/app.slice/$U.scope" p t n=0 s=0; for _ in $(seq 50); do [ -d "$C" ] && break; sleep 0.2; done
  while [ -d "$C" ]; do
    p=$(awk '/^full/{split($2,a,"="); print int(a[2])}' "$B/memory.pressure")
    if [ "${p:-0}" -ge 25 ] && echo 1 2>/dev/null > "$C/cgroup.freeze"; then
      n=$((n+1)); for t in $(seq 60); do sleep 1; s=$((s+1)); p=$(awk '/^full/{split($2,a,"="); print int(a[2])}' "$B/memory.pressure"); [ "$p" -lt 8 ] && break; done
      echo 0 2>/dev/null > "$C/cgroup.freeze"; echo "$(date +%H:%M:%S) paused $n times, $s s in all" > "$PWD/job_pauses.txt"
    fi
    sleep 1
  done
}
watch < /dev/null > /dev/null 2>&1 &
exec systemd-run --user --scope --collect --quiet --unit="$U" -- "$@"
