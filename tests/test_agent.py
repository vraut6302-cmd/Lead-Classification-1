import json
import os

os.environ["MOCK_MODE"] = "1"

import httpx
import pytest

from app import config, scoring
from app.agent import LeadAgent, normalise, parse_model_json
from app.mock import MockBrain, MockVoice
from app.sarvam import SarvamClient


@pytest.fixture(autouse=True)
def tmp_leads(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEADS_FILE", tmp_path / "leads.jsonl")
    monkeypatch.setattr(config, "ALERTS_FILE", tmp_path / "alerts.jsonl")
    monkeypatch.setattr(config, "ALERT_WEBHOOK_URL", "")


# ------------------------------------------------------------------ scoring
def full_lead(**kw):
    base = dict(city="Pune", property_type="apartment", bhk=3, property_status="possession_received",
                scope="full_home", start_timeline="within_1m", budget_lakh=8, decision_maker="self")
    base.update(kw)
    return base


def test_hot_lead():
    s = scoring.score_lead(full_lead())
    assert s.tier == "Hot" and s.points >= 70


def test_cold_lead():
    s = scoring.score_lead(full_lead(start_timeline="exploring", budget_lakh=2, scope="wardrobes_only",
                                     property_status="under_construction_later", decision_maker="needs_consult"))
    assert s.tier == "Cold"


def test_unserviceable_city_disqualifies_without_substring_false_positive():
    assert scoring.is_serviceable("Patna") is False          # not matched by "Visakhapatnam"
    assert scoring.is_serviceable("Whitefield, Bengaluru") is True
    assert scoring.score_lead(full_lead(city="Patna")).tier == "Disqualified"


def test_not_interested():
    assert scoring.score_lead({"not_interested": True}).tier == "Disqualified"


# ------------------------------------------------------------------ parsing
def test_parse_fenced_json_and_plain_text():
    assert parse_model_json('```json\n{"reply":"hi","action":"none"}\n```')["reply"] == "hi"
    assert parse_model_json("Sure! Which city?")["reply"] == "Sure! Which city?"


def test_normalise():
    out = normalise({"bhk": "3 BHK", "budget_lakh": "800000", "scope": "Full Home",
                     "start_timeline": "next week", "consultation_mode": "experience center", "bogus": 1})
    assert out == {"bhk": 3, "budget_lakh": 8.0, "scope": "full_home", "consultation_mode": "experience_centre"}


# ------------------------------------------------------------------ full call (mock brain)
def test_mock_call_end_to_end():
    a = LeadAgent(MockBrain(), MockVoice())
    s, first = a.start({"name": "Ananya", "city": "Bengaluru"})
    assert config.BRAND in first["reply"]
    for u in ["yes", "3 BHK apartment", "got the keys", "full home", "within a month", "8 lakh",
              "myself", "first one", "thanks"]:
        a.turn(s.id, u, "en-IN")
    assert s.done and s.lead_id
    assert s.lead["consultation_slot"] == s.slots[0]["label"]
    assert scoring.score_lead(s.lead).tier == "Hot"
    saved = [json.loads(l) for l in config.LEADS_FILE.read_text().splitlines()]
    assert saved[0]["lead_id"] == s.lead_id


class ScriptedBrain:
    """Replays canned model outputs to test the agent's handling of the JSON protocol."""
    def __init__(self, outputs):
        self.outputs, self.calls = list(outputs), []

    def chat(self, messages, **kw):
        self.calls.append((messages, kw))
        return self.outputs.pop(0) if self.outputs else "Summary."


def test_booking_and_invalid_values():
    brain = ScriptedBrain([
        json.dumps({"reply": "Namaste!", "reply_language": "hi-IN", "extracted": {}, "action": "none"}),
        json.dumps({"reply": "Ho gaya", "reply_language": "hi-IN",
                    "extracted": {"scope": "whole_house", "city": "Noida", "consultation_mode": "virtual"},
                    "action": "book_slot", "slot_id": "s2"}),
    ])
    a = LeadAgent(brain, MockVoice())
    s, _ = a.start({})
    r = a.turn(s.id, "S2 video call theek hai", "hi-IN")
    assert "scope" not in r["updates"]                      # invalid enum dropped
    assert s.lead["city"] == "Noida"
    assert s.lead["consultation_slot"] == s.slots[1]["label"]
    assert r["reply_language"] == "hi-IN"
    # The turn call disables reasoning and asks for JSON
    assert brain.calls[1][1]["json_mode"] is True and brain.calls[1][1]["reasoning"] is None
    assert "[lang: hi-IN]" in brain.calls[1][0][-1]["content"]


# ------------------------------------------------------------------ HTTP client request shapes
def make_client(handler):
    c = SarvamClient(api_key="sk_test", base_url="https://api.sarvam.ai")
    c.http = httpx.Client(transport=httpx.MockTransport(handler))
    return c


def test_stt_request():
    seen = {}

    def h(req):
        seen["path"], seen["key"], seen["body"] = req.url.path, req.headers["api-subscription-key"], req.content
        return httpx.Response(200, json={"transcript": " namaste ", "language_code": "hi-IN"})

    out = make_client(h).transcribe(b"RIFF" + b"\0" * 3000)
    assert out == {"transcript": "namaste", "language_code": "hi-IN"}
    assert seen["path"] == "/speech-to-text" and seen["key"] == "sk_test"
    assert b"saaras:v4" in seen["body"] and config.BRAND.encode() in seen["body"]


def test_chat_degrades_when_optional_params_rejected():
    bodies = []

    def h(req):
        body = json.loads(req.content)
        bodies.append(body)
        if "response_format" in body:
            return httpx.Response(422, json={"error": {"message": "response_format unsupported"}})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                                                       "message": {"role": "assistant", "content": "{}"}}]})

    out = make_client(h).chat([{"role": "user", "content": "hi"}], json_mode=True, reasoning=None)
    assert out == "{}"
    assert bodies[0]["model"] == "sarvam-105b-conversations"
    assert bodies[0]["reasoning_effort"] is None and "response_format" in bodies[0]
    assert "response_format" not in bodies[1]


def test_tts_request_and_language_fallback():
    seen = {}

    def h(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"request_id": "x", "audios": ["UklGRg=="]})

    audio = make_client(h).speak("Hello", "as-IN")          # Assamese not in Bulbul v3 -> en-IN
    assert audio == "UklGRg=="
    assert seen["language_code"] == "en-IN" and seen["model"] == "bulbul:v3" and seen["speaker"] == "ritu"


# ------------------------------------------------------------------ buying signals
from app import alerts, brief, store
from app.agent import merge_updates


def borderline_lead(**kw):
    # 15 city + 18 timeline + 14 budget + 11 scope + 3 status + 5 decision = 66 (Warm) before signals
    base = dict(city="Pune", property_type="apartment", bhk=2, property_status="under_construction_later",
                scope="kitchen_wardrobes", start_timeline="1_3m", budget_lakh=2.0, decision_maker="needs_consult")
    base.update(kw)
    return base


def test_signals_can_lift_or_drop_a_borderline_lead():
    assert scoring.score_lead(borderline_lead()).tier == "Warm"
    hot = scoring.score_lead(borderline_lead(signals=["urgent_need", "asked_buying_question"]))
    assert hot.tier == "Hot" and any("signal: urgent need" in r for r in hot.reasons)
    cold = scoring.score_lead(borderline_lead(signals=["just_browsing", "price_concern", "evasive"]))
    assert cold.tier == "Cold"


def test_signal_effect_is_capped_and_caps_still_apply():
    every_positive = [k for k, v in scoring.SIGNALS.items() if v[1]]           # +18 raw
    s = scoring.score_lead(borderline_lead(signals=every_positive))
    assert s.points == 66 + scoring.SIGNAL_CAP
    # a lead that is only exploring stays Cold however positive the signals
    s2 = scoring.score_lead(full_lead(start_timeline="exploring", signals=every_positive))
    assert s2.tier == "Cold"


def test_normalise_and_merge_list_fields():
    upd = normalise({"signals": ["Urgent Need", "made_up_signal", "engaged"],
                     "objections": "Too expensive", "customer_questions": ["", "Is there EMI?"]})
    assert upd == {"signals": ["urgent_need", "engaged"], "objections": ["Too expensive"],
                   "customer_questions": ["Is there EMI?"]}
    lead = {"signals": ["engaged"], "objections": ["Too expensive"], "customer_questions": []}
    merge_updates(lead, {"signals": ["evasive"], "objections": ["too expensive", "Comparing quotes"]})
    assert lead["signals"] == ["evasive"]                                     # engaged/evasive are exclusive
    assert lead["objections"] == ["Too expensive", "Comparing quotes"]       # accumulates, no duplicates


def test_brief_gives_actionable_talking_points():
    lead = borderline_lead(name="Karthik", signals=["price_concern", "competitor_comparing"],
                           objections=["Worried about cost"], customer_questions=["do you offer emi"])
    b = brief.build_brief(lead, scoring.score_lead(lead))
    assert b["priority"] and b["profile"].startswith("2 BHK apartment in Pune")
    tp = " ".join(b["talking_points"])
    assert "EMI" in tp and "comparing" in tp.lower() and "“Do you offer emi?”" in tp
    assert len(b["talking_points"]) <= 4
    assert "Price concern" in brief.brief_text(b)


def test_hot_call_produces_brief_alert_and_priority_order(monkeypatch):
    posted = []
    monkeypatch.setattr(config, "ALERT_WEBHOOK_URL", "https://hooks.example/test")
    monkeypatch.setattr(alerts.httpx, "post",
                        lambda url, json, timeout: posted.append(json) or httpx.Response(200, request=httpx.Request("POST", url)))
    a = LeadAgent(MockBrain(), MockVoice())
    s, _ = a.start({"name": "Ananya", "city": "Pune"})
    for u in ["yes", "3 BHK apartment, got the keys and we need it fast", "full home", "within a month",
              "8 lakh", "my husband and I will decide together", "do you offer EMI?", "first one", "thanks"]:
        a.turn(s.id, u, "en-IN")
    assert s.done and s.brief["tier"] == "Hot" and s.brief["lead_id"] == s.lead_id
    assert {"urgent_need", "family_aligned", "asked_buying_question"} <= set(s.lead["signals"])
    assert posted and "HOT lead" in posted[0]["text"]
    assert config.ALERTS_FILE.exists()

    # a second, cold call is listed after the hot one in the sales call list
    s2, _ = a.start({"name": "Rohit", "city": "Pune"})
    for u in ["ok", "2 BHK flat", "under construction", "just wardrobes", "just exploring", "1 lakh",
              "myself", "not now, bye"]:
        a.turn(s2.id, u, "en-IN")
    order = [r["lead"]["name"] for r in store.list_leads(by_priority=True)]
    assert order == ["Ananya", "Rohit"]
    assert "Urgent need" in store.leads_csv()
