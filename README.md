# Voice Lead Qualifier — a multilingual sales agent on Sarvam AI

**Built by Raut Vinay Eknath, IIT Kharagpur**

Built for a home-interiors company. Interiors brands get thousands of "get a free quote" form leads.
Most are never called in the first golden hour, sales reps burn time on people who are just browsing,
and many customers would rather talk in Hindi, Tamil or Hinglish than English.

This agent calls the lead within minutes, talks naturally in the customer's language, qualifies
them (city, home, scope, budget, timeline, decision maker), books a free design consultation,
and hands the sales team a **prioritised call list**: every lead is segmented into Hot, Warm or Cold from both
*what* the customer said and *how* they said it, with a sales brief telling the rep exactly how to approach them.

The company name is configurable (`BRAND` in `.env`, default placeholder "Acme Interiors"), so the
same agent can be white-labelled for any interiors, real-estate or home-services business.

![Call screen with live lead card](docs/screenshot.png)

## How it works

```
 customer speaks ─► Saaras v4 (STT, auto language detect, keyterms: BHK, possession…)
                        │  "3 BHK hai, keys mil gayi"  [hi-IN]
                        ▼
                Sarvam-105B-conversations  ── returns JSON every turn:
                  { reply, reply_language, extracted:{bhk:3, property_status:…}, action }
                        │
          ┌─────────────┼───────────────────────────┐
          ▼             ▼                           ▼
   Bulbul v3 (TTS)   lead state + deterministic   actions: book_slot (validated
   speaks the reply  score (Hot/Warm/Cold/DQ)     against calendar) / end_call
                                                    │
                                     end of call ─► sales brief + CRM note ─► Hot-lead alert, call list, CSV
```

## Lead segmentation for the sales team

The agent doesn't just collect answers; it tells the sales team which leads to call first and how.

**1. The score combines facts and buying signals.** Facts (timeline, budget vs. scope, possession, scope size,
decision maker, city, booking) set the base score. On top of that, the model listens for *buying signals* in how
the customer talks and tags them from a fixed list; Python adds or subtracts points for each one:

| Signal | Example | Points |
| --- | --- | --- |
| Urgent need | "Possession is next week, we need it fast" | +5 |
| Asked buying questions | "Do you offer EMI? How long does installation take?" | +5 |
| Engaged, detailed answers | Answers readily and in detail | +3 |
| Family already on board | "My husband and I both want to start" | +3 |
| Comparing with competitors | "We're also talking to another company" | +2 (and flagged for the rep) |
| Price concern | "It all seems expensive" | −5 |
| Vague or evasive answers | One-word, dodging replies | −5 |
| Just browsing | "Only looking for ideas right now" | −8, and capped at Cold |

Signals can move the score by at most ±15, so they decide borderline cases without overriding the facts. Two leads
with identical facts can land in different tiers: in `simulate.py`, *browsing_shopper* has the same home, budget and
timeline as a Hot lead, but says she's only comparing quotes, so she is correctly scored Cold.

**2. Hot ≥ 70, Warm ≥ 45, Cold below**, with business guardrails: a customer who is only exploring or just browsing is
never above Cold, a project starting 3+ months out is never above Warm, and an unserviceable city is Disqualified.

**3. Every finished call produces a sales brief** (`app/brief.py`): the customer profile in one line, their buying
signals, concerns and the questions they asked, the booked slot, a priority (*Call within 1 hour* for Hot) and up to
four talking points tailored to what they said, e.g. *"They're worried about cost: lead with package options and EMI"*.

**4. Hot leads trigger an instant alert** (`app/alerts.py`) so a senior rep calls within the hour. Alerts are logged to
`data/alerts.jsonl`, and posted to Slack (or any webhook) if `ALERT_WEBHOOK_URL` is set.

**5. The Leads tab is a sales call list**, sorted Hot first and highest score first, with signals and talking points
on each row and a CSV export for the CRM.

![Sales call list sorted by priority](docs/call-list.png)

## Design choices worth calling out


* **The LLM extracts, Python scores.** The model only tags facts and signals from fixed vocabularies; the score is a
  transparent rule set in `app/scoring.py`, so every lead shows *why* it is Hot, the result is consistent, and the
  rules can be tuned from real conversion data without touching prompts.
* **Two Sarvam-105B variants.** `sarvam-105b-conversations` with thinking switched off for low-latency turns;
  flagship `sarvam-105b` (reasoning on) for the end-of-call summary.
* **Language mirroring.** Saaras' detected language is passed to the model each turn; it replies in the same
  language/code-mix and Bulbul speaks it in that language.
* **Guardrails.** Discloses it's a virtual assistant, asks if it's a good time, handles callbacks and "not interested",
  never quotes prices, only books slots that exist.
* **Simulation before launch.** `simulate.py` plays 6 customer personas (Hinglish hot lead, family-dependent warm lead,
  explorer, browsing shopper, unserviceable city, annoyed customer) against the agent and checks the tier it assigns.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # paste your key from dashboard.sarvam.ai -> API Keys
python check_key.py          # Bulbul -> Saaras -> Sarvam-105B round trip, proves the key works
uvicorn app.server:app --reload
```

Open **http://localhost:8000**, allow the microphone, press **Start call** and play the customer.
Speak in any supported Indian language; the mic stops when you pause (hands-free mode keeps the call flowing).
You can also type. The **Leads** tab is the sales call list, sorted by priority, with an **Export CSV** button.
To get Hot-lead alerts in Slack, add `ALERT_WEBHOOK_URL=<your incoming-webhook URL>` to `.env`.

No key yet? Leave `SARVAM_API_KEY` empty: the app runs in **mock mode** (rule-based brain, browser voice) so you can
see the whole flow.

```bash
python simulate.py            # persona stress test (uses real Sarvam models when a key is set)
pytest -q                     # unit tests, no key needed
```

### What it costs on the free ₹100 credits

Rough estimates at list prices (Sarvam-105B ₹15 / ₹60 per 1M input / output tokens, speech-to-text ₹30 per hour,
Bulbul ₹30 per 10K characters):

| Run | Approx. cost |
| --- | --- |
| `check_key.py` | well under ₹1 |
| One full voice call (~8 turns) | ₹3–5 — text-to-speech is most of it |
| One typed call in the web UI (still spoken by Bulbul) | ₹3–4 |
| `simulate.py`, all 6 personas (text only, no audio) | ₹4–7 |

So ₹100 covers roughly 20 voice test calls plus a few simulator runs. Build and debug in mock mode,
and spend credits on real calls and the demo recording.

## Files

| Path | What it does |
| --- | --- |
| `app/sarvam.py` | REST client for Saaras (`/speech-to-text`), Sarvam-105B (`/v1/chat/completions`), Bulbul (`/text-to-speech`) with retries and graceful fallbacks |
| `app/agent.py` | System prompt, per-turn JSON protocol, field normalisation, slot booking, end-of-call summary |
| `app/scoring.py` | Explainable lead score from facts + buying signals, tiers, guardrail caps, next best action |
| `app/brief.py` | End-of-call sales brief: profile, signals, concerns, questions, talking points, priority |
| `app/alerts.py` | Hot-lead alert: logged to `data/alerts.jsonl`, optionally posted to Slack or any webhook |
| `app/server.py` | FastAPI: `/api/session`, `/api/turn` (audio or text), `/api/leads` (priority-sorted), `/api/leads.csv` |
| `static/index.html` | Call UI: mic → 16 kHz WAV, auto-stop on silence, barge-in, live lead card with signals, sales brief, call list |
| `app/mock.py` | Offline brain/voice for demos and tests |
| `simulate.py` | Customer-persona simulator with pass/fail report |

## Taking it to production

* **Telephony:** put the same pipeline behind Exotel/Twilio via Sarvam's LiveKit or Pipecat integrations, and switch to
  streaming STT/TTS for sub-second turns.
* **CRM:** replace `store.save_lead()` with LeadSquared / Salesforce, and `make_slots()` with the designer calendar.
* **WhatsApp follow-up:** send the booking confirmation and design catalogue right after the call.
* **Learn the weights from outcomes:** reps record whether each consultation happened and converted; after a few
  hundred calls, train a model (e.g. XGBoost) on the call answers and signals to replace the hand-set weights, and
  judge it by the Hot bucket's conversion rate and the share of all conversions captured in Hot + Warm.
* **Combine with pre-call scoring:** blend this call score with a model trained on website behaviour (sessions, page
  views, channel, city), so the agent calls the most promising leads first and reps get the best of both.
* Keep the serviceable-city list and budget minimums in `config.py` / `scoring.py` in sync with the business.
