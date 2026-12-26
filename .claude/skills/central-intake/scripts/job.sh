#!/bin/bash
# Run a long job in its own systemd scope: `bash job.sh step.sh NAME RUN NEXT`. systemd-oomd kills whole scopes when memory is tight; on 2026-12-24
# and 2026-12-26 it took the agent's terminal with the job. In a scope of its own the job can be killed, the terminal stays. A script name is relative to this folder.
cd "$(dirname "$0")"; case "$1" in *.py) set -- "$HOME/.venvs/ai-platform-dataops/bin/python" -W ignore "$@";; *.sh) set -- bash "$@";; esac
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"; exec systemd-run --user --scope --collect --quiet --unit="dataops-job-$(date +%s)" -- "$@"
