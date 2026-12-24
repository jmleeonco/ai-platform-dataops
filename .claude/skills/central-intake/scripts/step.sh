#!/bin/bash
# step.sh NAME RUN NEXT : send a set the agent has LOOKED at (look.py RUN --ok), verify it, refresh the report, then freeze NEXT and draw its sheets.
# Stops at the first problem. NAME may be "-" (only freeze NEXT); NEXT may be "-" (only send NAME). NEXT may carry pilots: NAME:id1,id2
PY="$HOME/.venvs/ai-platform-dataops/bin/python -W ignore"; cd "$(dirname "$0")"; set -a; . ~/.config/ai-platform-dataops/env; set +a; P=~/aireport-work/ai-platform-dataops/04
page() { $PY progress.py $P > /dev/null 2>&1 && aireport check $P | tail -1 | grep -q "0 error" && aireport push $P 2>&1 | tail -1; }
if [ "$1" != "-" ]; then
  $PY publish_set.py "$1" --resume "$2" >> "$1.log" 2>&1 || { tail -3 "$1.log" | cut -c1-600; echo "STOPPED at the send of $1"; exit 1; }
  $PY verify_set.py "$2" 25 > "$1.verify" 2>&1 || { tail -3 "$1.verify" | cut -c1-900; echo "STOPPED at the verification of $1"; exit 1; }
  echo "$(date +%H:%M) $1 $(grep -o "central: {[^}]*}\|DONE.*" "$1.log" | tail -1 | cut -c1-200) | $(tr '\n' ' ' < "$1.verify")"; page
fi
[ "$3" = "-" ] && exit 0
n=${3%%:*}; bash queue.sh "$3"; grep -q "WAITING for the agent" "$n.log" || { tail -3 "$n.log" | cut -c1-900; exit 1; }
r=$(grep -o " run [0-9T]*-[0-9a-f]*" "$n.log" | head -1 | cut -d' ' -f3); grep " run \| full series" "$n.log" | cut -c1-900; $PY look.py "$r" 12; page
