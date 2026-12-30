"""Instant alert when a Hot lead comes in, so a senior rep calls within the hour.

Every alert is appended to data/alerts.jsonl. If ALERT_WEBHOOK_URL is set (for example a Slack
incoming webhook), the alert is also posted there as {"text": ...}. Alerts never break a call.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

import httpx

from . import config
from .brief import brief_text

log = logging.getLogger("alerts")


def notify_hot_lead(brief: dict) -> bool:
    text = "🔥 New HOT lead\n" + brief_text(brief)
    try:
        with open(config.ALERTS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(), "lead_id": brief.get("lead_id"),
                                "text": text}, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning("could not write alert: %s", e)
    if not config.ALERT_WEBHOOK_URL:
        return False
    try:
        r = httpx.post(config.ALERT_WEBHOOK_URL, json={"text": text}, timeout=10)
        r.raise_for_status()
        return True
    except Exception as e:
        log.warning("alert webhook failed: %s", e)
        return False
