"""Tiny JSONL 'CRM'. Swap save_lead() for a Salesforce / LeadSquared / HubSpot call in production."""
from __future__ import annotations

import csv
import io
import json
import uuid

from . import config
from .brief import PRIORITY_RANK


def save_lead(record: dict) -> str:
    record = {"lead_id": "LD-" + uuid.uuid4().hex[:6].upper(), **record}
    if record.get("brief") is not None:
        record["brief"]["lead_id"] = record["lead_id"]
    with open(config.LEADS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record["lead_id"]


def list_leads(by_priority: bool = False) -> list[dict]:
    """Newest first, or (by_priority) the order a sales team should work them: Hot first, highest score first."""
    if not config.LEADS_FILE.exists():
        return []
    rows = []
    for line in config.LEADS_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    rows.reverse()
    if by_priority:
        rows.sort(key=lambda r: (PRIORITY_RANK.get(r["score"]["tier"], 9), -r["score"]["points"]))
    return rows


CSV_COLUMNS = ["lead_id", "ended_at", "tier", "points", "priority", "name", "city", "locality",
               "property_type", "bhk", "property_status", "scope", "budget_lakh",
               "start_timeline", "decision_maker", "consultation_mode", "consultation_slot",
               "callback_time", "signals", "objections", "customer_questions", "talking_points",
               "next_action", "summary"]


def leads_csv() -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in list_leads(by_priority=True):
        lead, b = r.get("lead", {}), r.get("brief") or {}
        w.writerow({**lead, "lead_id": r.get("lead_id"), "ended_at": r.get("ended_at"),
                    "tier": r["score"]["tier"], "points": r["score"]["points"],
                    "priority": b.get("priority", ""),
                    "signals": "; ".join(s["label"] for s in b.get("signals", [])),
                    "objections": "; ".join(lead.get("objections") or []),
                    "customer_questions": "; ".join(lead.get("customer_questions") or []),
                    "talking_points": " | ".join(b.get("talking_points", [])),
                    "next_action": r["score"]["next_action"], "summary": r.get("summary", "")})
    return buf.getvalue()
