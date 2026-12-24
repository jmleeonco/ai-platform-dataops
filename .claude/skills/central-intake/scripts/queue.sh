#!/bin/bash
# one dataset at a time: freeze, then STOP until the agent has looked (look.py RUN, look.py RUN --ok ..., publish_set.py NAME --resume RUN); after it verify against Central / DB / original labels.
# Stopped before Central: its copies are cleared (discard.py) and the next dataset goes on; two such stops in a row end the queue
# (local SCP off, disk ...). A problem during or after the Central send ends the queue at once.
PY=~/.venvs/ai-platform-dataops/bin/python; bad=0
for item in "$@"; do n=${item%%:*}; p=$(echo $item: | cut -d: -f2)
  if ! $PY publish_set.py "$n" $(echo $p | tr , " ") --go > "$n.log" 2>&1; then
    grep -q "WAITING for the agent to look" "$n.log" && { echo "$(date +%H:%M) $n frozen, waiting for the look"; exit 0; }
    echo "$(date +%H:%M) $n FAILED: $(tail -2 "$n.log" | tr '\n' ' ' | cut -c1-500)"; r=$(grep -o " run [0-9T]*-[0-9a-f]*" "$n.log" | head -1 | cut -d' ' -f3)
    grep -q "sending to central" "$n.log" && { echo "STOPPED: failed at the Central send"; exit 1; }
    [ -z "$r" ] || $PY discard.py "$r" || { echo "STOPPED: copies not cleared"; exit 1; }
    bad=$((bad+1)); [ $bad -ge 2 ] && { echo "STOPPED: two failures in a row"; exit 1; }; continue
  fi
  bad=0; r=$(grep -o " run [0-9T]*-[0-9a-f]*" "$n.log" | head -1 | cut -d' ' -f3)
  $PY verify_set.py "$r" 25 > "$n.verify" 2>&1 || { echo "$n VERIFY: $(tail -3 "$n.verify" | cut -c1-900)"; exit 1; }
  echo "$(date +%H:%M) $n $r $(grep -o "central: {[^}]*}" "$n.log" | tail -1) | $(tr '\n' ' ' < "$n.verify")"
done
