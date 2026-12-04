"""The intake rules shared by the code and the analysis agent: the `dataset-intake` skill.

The skill (.claude/skills/dataset-intake) holds the naming rule, vocabulary and layout recipes as text for the
agent, and codes.json as data for the code (prefix check), so both read one copy. The master copy of the
naming rule is in Notion (04-1 Data prefix 규칙, Track P); codes.json says which version it copies.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SKILL_NAME = "dataset-intake"
SKILL_DIR = Path(__file__).resolve().parents[1] / ".claude" / "skills" / SKILL_NAME
CODES = json.loads((SKILL_DIR / "codes.json").read_text(encoding="utf-8"))
RULES_VERSION = CODES["rules_version"]
PREFIX_RULE = re.compile(CODES["prefix_pattern"])
REGIONS = set(CODES["regions"])
TIERS = {k: set(v["commercial_use"]) for k, v in CODES["tiers"].items()}

# Label source = the dataset's provider only (user 2026-12-04, U293: "What we need to upload is the original labels,
# not pseudolabels ... they should instead go through a separate pseudolabel pipeline"). Our own model output
# (predictions_* folders, pseudo-labels, ALTJ_EXT_* masks, inference output) is never converted or sent, locally or to
# Central. A label path that looks like one is left out by the spec and refused by the plan check.
OUR_LABEL_RE = re.compile(r"(?:^|[/_.\- ])(?:pred|preds|prediction|predictions|predicted|pseudo[_-]?labels?|pseudolabels?|"
                          r"pseudo|inference|model[_-]?outputs?)(?=$|[/_.\- 0-9])|ALTJ_EXT", re.I)
OUR_LABEL_REASON = "우리 모델의 예측/가성 라벨 — 제공자 라벨만 변환·전송 (U293, 별도 pseudolabel 파이프라인 대상)"


def our_label(path: str) -> bool:
    """Does this label path look like our own prediction / pseudo-label rather than the provider's label?"""
    return bool(OUR_LABEL_RE.search(path or ""))
