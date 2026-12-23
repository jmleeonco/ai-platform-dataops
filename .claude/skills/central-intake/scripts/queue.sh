#!/bin/bash
# One dataset at a time: publish_set.py, then verify_set.py against Central / DB / the original labels. The first
# problem stops the queue. Usage: queue.sh NAME[:pilot1,pilot2] ...   (a file runtime/central/HOLD_ALL stops it before the next one)
S=$(cd "$(dirname "$0")" && pwd); W=$S/../../../../runtime/central; mkdir -p "$W"; PY=~/.venvs/ai-platform-dataops/bin/python
for item in "$@"; do n=${item%%:*}; p=$(echo "$item:" | cut -d: -f2)
  $PY "$S/publish_set.py" "$n" $(echo $p | tr , " ") --go > "$W/$n.log" 2>&1 || { echo "$n FAILED: $(tail -2 "$W/$n.log" | cut -c1-500)"; exit 1; }
  r=$(grep -o "run [0-9T]*-[0-9a-f]*" "$W/$n.log" | head -1 | cut -d' ' -f2)
  $PY "$S/verify_set.py" "$r" 25 > "$W/$n.verify" 2>&1 || { echo "$n VERIFY: $(tail -3 "$W/$n.verify" | cut -c1-900)"; exit 1; }
  echo "$(date +%H:%M) $n $r $(grep -o "central: {[^}]*}" "$W/$n.log" | tail -1) | $(tr '\n' ' ' < "$W/$n.verify")"
done
