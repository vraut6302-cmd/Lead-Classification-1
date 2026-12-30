"""Sales brief: turns a finished call into something a rep can act on in 30 seconds.

Everything here is deterministic (built from the lead fields and the score) so the brief is
consistent and never invents facts. The LLM-written CRM note is attached alongside it.
"""
from __future__ import annotations

from . import scoring
from .scoring import SIGNALS

PRETTY = {
    "apartment": "apartment", "villa": "villa", "independent_house": "independent house", "other": "home",
    "possession_received": "keys received", "possession_within_3m": "possession within 3 months",
    "under_construction_later": "under construction", "renovation": "renovation",
    "full_home": "full home", "kitchen_wardrobes": "kitchen + wardrobes", "kitchen_only": "kitchen only",
    "wardrobes_only": "wardrobes only", "specific_rooms": "specific rooms",
    "within_1m": "start within 1 month", "1_3m": "start in 1–3 months", "3_6m": "start in 3–6 months",
    "6m_plus": "start in 6+ months", "exploring": "just exploring",
    "self": "decides alone", "joint_present": "decides jointly (both engaged)",
    "needs_consult": "needs family's approval",
    "experience_centre": "experience centre", "home_visit": "home visit", "virtual": "video call",
}

PRIORITY = {
    "Hot": "Call within 1 hour",
    "Warm": "Follow up within 2 days",
    "Cold": "Add to nurture; no rep call needed",
    "Disqualified": "No call",
    "Incomplete": "Call back to finish qualification",
    "Qualifying": "Call in progress",
}
PRIORITY_RANK = {"Hot": 0, "Warm": 1, "Incomplete": 2, "Cold": 3, "Disqualified": 4, "Qualifying": 5}


def _p(v) -> str:
    return PRETTY.get(v, v) if isinstance(v, str) else str(v)


def profile_line(lead: dict) -> str:
    home = " ".join(x for x in [f"{lead['bhk']} BHK" if lead.get("bhk") else "",
                                _p(lead["property_type"]) if lead.get("property_type") else ""] if x)
    place = ", ".join(x for x in [lead.get("locality"), lead.get("city")] if x)
    parts = [f"{home} in {place}" if home and place else home or place,
             _p(lead["property_status"]) if lead.get("property_status") else "",
             _p(lead["scope"]) if lead.get("scope") else "",
             f"₹{lead['budget_lakh']:g} lakh budget" if lead.get("budget_lakh") else "",
             _p(lead["start_timeline"]) if lead.get("start_timeline") else "",
             _p(lead["decision_maker"]) if lead.get("decision_maker") else ""]
    return " · ".join(p for p in parts if p) or "Few details collected"


def talking_points(lead: dict) -> list[str]:
    """Concrete advice for the rep, driven by what the customer said. At most 4."""
    sig = set(lead.get("signals") or [])
    pts: list[str] = []
    if "just_browsing" in sig:
        pts.append("They're early-stage: share inspiration and price ranges without pushing for a meeting.")
    if "price_concern" in sig:
        pts.append("They're worried about cost: lead with package options and EMI, and anchor on value rather than discounts.")
    budget, need = lead.get("budget_lakh"), scoring.min_budget(lead.get("scope"), lead.get("bhk"))
    if budget and need and float(budget) < need:
        pts.append(f"Budget (₹{budget:g}L) looks tight for {_p(lead.get('scope'))}: suggest phasing the work or a modular package.")
    if "competitor_comparing" in sig:
        pts.append("They're comparing companies: highlight what sets you apart (warranty, delivery timelines, design team) and move quickly.")
    if "urgent_need" in sig:
        pts.append("They're in a hurry: confirm a realistic installation timeline early in the conversation.")
    questions = [q.strip().rstrip("?.! ") for q in (lead.get("customer_questions") or []) if q.strip()]
    if questions:
        quoted = " and ".join(f"“{q[0].upper() + q[1:]}?”" for q in questions[:2])
        pts.append(f"Come ready to answer {quoted}")
    dm = lead.get("decision_maker")
    if dm == "needs_consult":
        pts.append("Invite the spouse or family to the consultation so they can decide together.")
    elif dm == "joint_present" or "family_aligned" in sig:
        pts.append("Both decision-makers are engaged: address them together and share the design brief with both.")
    if lead.get("property_status") == "under_construction_later":
        pts.append("Home is still under construction: offer to finalise the design now so work starts at possession.")
    if "evasive" in sig:
        pts.append("Answers were vague: re-confirm budget and timeline before committing designer time.")
    if not pts:
        pts.append("Standard pitch: walk through the design process and share recent projects in their city.")
    return pts[:4]


def build_brief(lead: dict, score, crm_note: str = "") -> dict:
    sc = score.to_dict() if hasattr(score, "to_dict") else score
    tier = sc["tier"]
    signals = [{"key": s, "label": SIGNALS[s][2], "positive": SIGNALS[s][1]}
               for s in (lead.get("signals") or []) if s in SIGNALS]
    booking = None
    if lead.get("consultation_slot"):
        booking = f"{lead['consultation_slot']} · {_p(lead.get('consultation_mode') or 'experience_centre')}"
    return {
        "name": lead.get("name") or "Unknown",
        "tier": tier,
        "points": sc["points"],
        "headline": f"{tier} · {sc['points']}/100",
        "priority": PRIORITY.get(tier, ""),
        "priority_rank": PRIORITY_RANK.get(tier, 9),
        "profile": profile_line(lead),
        "signals": signals,
        "objections": list(lead.get("objections") or []),
        "customer_questions": list(lead.get("customer_questions") or []),
        "talking_points": talking_points(lead) if tier not in ("Disqualified",) else [],
        "booking": booking,
        "callback_time": lead.get("callback_time"),
        "next_action": sc.get("next_action", ""),
        "crm_note": crm_note,
    }


def brief_text(b: dict) -> str:
    """Plain-text version for alerts (Slack, WhatsApp, email)."""
    lines = [f"{b['headline']} — {b['name']}  ({b['priority']})", b["profile"]]
    if b["signals"]:
        lines.append("Signals: " + ", ".join(("+" if s["positive"] else "−") + s["label"] for s in b["signals"]))
    if b["objections"]:
        lines.append("Concerns: " + "; ".join(b["objections"]))
    if b["booking"]:
        lines.append("Booked: " + b["booking"])
    if b["talking_points"]:
        lines.append("Talking points:")
        lines += [f"• {t}" for t in b["talking_points"]]
    return "\n".join(lines)
