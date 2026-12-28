#!/usr/bin/env bash
# ExecStopPost of the two user units: one line per exit in <state>/exits.log and in the user journal (systemd sets
# SERVICE_RESULT / EXIT_CODE / EXIT_STATUS), so the cause of a stop can be found. Must never fail or hang.
line="$(date -Iseconds) $1 EXIT result=${SERVICE_RESULT:-?} code=${EXIT_CODE:-?} status=${EXIT_STATUS:-?}"
line="$line mem_available_gb=$(awk '/^MemAvailable/{printf "%.1f", $2/1048576}' /proc/meminfo)"
echo "$line" >> "$2/exits.log" 2>/dev/null
logger -t "ai-platform-dataops-$1" "$line" 2>/dev/null
exit 0
