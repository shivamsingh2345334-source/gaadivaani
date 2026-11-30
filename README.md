# 🚛 GaadiVaani — Voice-First Trip, Expense & Detention Assistant

**Built for the "India Runs on Voice" Hackathon**  
*Hands-free Hinglish/Hindi voice ledger, broken-utterance context stitcher, and fleet owner voice retrieval engine for Indian truck drivers and small fleet owners.*

---

## ✨ Why GaadiVaani?

Indian truck drivers operate in noisy highway dhabas, fuel pumps, and factory loading gates where typing into complex fleet ERP forms is impractical. Worse, drivers speak in **broken fragments across pauses** (*"Bhai aaj petrol dalwaya"* ... 8 seconds later ... *"saade che hazaar ka"*), mixed with ambient chatter (*"Aaj mood off hai yaar"*).

**GaadiVaani** implements a **4-Layer Real-Time Voice Pipeline** that:
1. **Gates Noise & Short Junk at the Edge** (Web Audio API `AnalyserNode` RMS Gate + `<0.75` Confidence Noise Guard + `<3`-word junk filter).
2. **Ingests Non-Blockingly via Dual Async Queues** (`Q1_WORKER` Primary Stream + `Q2_WORKER` Overflow/Burst Worker).
3. **Stitches Broken Hinglish Fragments Across Time** (15-second / 3-utterance rolling context window + deterministic Indian spoken number parser handling `"saade che hazaar"` → `6500`, `"dedh hazaar"` → `1500`, `"paanch sau"` → `500`, Devanagari & Roman Hinglish) while **rejecting irrelevant chatter in red without corrupting active drafts**.
4. **Persists & Retrieves via Voice** (Local SQLite `./data/ledger.db` + Fleet Owner Hindi Voice Q&A + Live Python `stdout` ↔ Browser SSE Terminal Mirror + 1-Click WhatsApp Billing Summary + Highway Offline Queue).

---

## 🛡️ Zero-Key Guarantee vs. Optional Turbo Cloud Mode

GaadiVaani boots **100% end-to-end with ZERO `.env` file and ZERO API keys**.

| Layer | Zero-Key Local Mode (Default) | Optional Cloud / Turbo Mode (`.env`) |
| :--- | :--- | :--- |
| **Speech-to-Text** | Browser Web Speech API (`hi-IN`, `en-IN`) + Web Audio RMS Gate | Groq `whisper-large-v3-turbo` (`POST /api/stt`) |
| **Ingestion Queues** | Python Dual `asyncio.Queue` (`Q1` + `Q2`) | + Upstash Redis REST Mirror |
| **Stitching & NLU** | Deterministic Hinglish & Indian-Number Parser (`<2ms`) | + Groq `llama-3.1-8b-instant` verification |
| **Storage & Sync** | Local SQLite WAL (`./data/ledger.db`) | + Supabase REST Table Sync |
| **Voice Output** | Browser Hindi TTS (`hi-IN`) + Web Audio Harmonic Chime | Browser Hindi TTS + Harmonic Chime |

---

## 🚀 Quick Start (Local Python — No Docker Needed)

```bash
cd gaadivaani

# 1. (Optional) Create & activate virtual environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# 2. Install lightweight dependencies (<10 seconds, zero heavy ML wheels)
pip install -r requirements.txt

# 3. Boot GaadiVaani on http://localhost:8000 (Zero .env required!)
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000** in Chrome or Edge.

---

## 🐳 1-Command Docker Wrap

```bash
cd gaadivaani
docker compose up --build
```
- Builds on `python:3.11-slim` in under 30 seconds.
- Persists SQLite data automatically via `./data:/workspace/data`.
- Exposes **http://localhost:8000** (`0.0.0.0:8000`).

---

## 🧪 60-Second Judge Demo Script

1. **Broken Fragment Context Stitching (Layer 3 USP):**
   - Speak or click **Chip 1**: `"Bhai petrol dalwaya"` → Amber card lights up (`INCOMPLETE`) and speaks: *"Petrol kitne rupaye ka bharwaya?"*
   - Click **Chip 3** right in the middle: `"Aaj mood off hai"` → Watch the right-hand Live System Terminal reject the chatter in **RED** (`REJECT_FILTER`) **without corrupting the active petrol draft**!
   - Within 15s, speak or click **Chip 2**: `"saade che hazaar ka"` → Draft **stitches & merges** into `{asset: "petrol", price: 6500, status: "AWAITING_CONFIRM"}` (Emerald card) and speaks: *"Samajh gaya, ₹6,500 petrol. Save kar doon? Haan ya Badlo boliye."*
   - Speak or click **Chip 5**: `"Haan"` → Plays Web Audio harmonic chime, commits to SQLite, and speaks confirmation!
2. **Single-Shot Multi-Entity Extraction:**
   - Click **Chip 4**: `"Ludhiana gate par 4 ghante ruka, 6500 diesel, maal utar gaya"` → Extracts `warehouse=Ludhiana`, `detention_hours=4`, `price=6500`, `asset=diesel`, `delivery_status=Delivered` in `<5ms`, then tap `"Haan"` to save!
3. **Concurrent Q1 + Q2 Burst Load (Layer 2):**
   - In the right-hand Live Terminal header, click **"⚡ Simulate 5-Driver Burst (Q1+Q2)"** → Watch `Q1_WORKER` and `Q2_WORKER` process 5 simultaneous truck utterances concurrently in real time!
4. **Highway Offline Mode:**
   - Toggle **Highway Offline Mode ON**, tap a voice chip → Entry queues safely in `localStorage` and speaks offline Hindi reassurance. Toggle back **ONLINE** → Auto-flushes through `Q1/Q2`!
5. **Fleet Owner Voice Retrieval & WhatsApp Billing (Tab 2):**
   - Switch to **Owner Ledger**, ask *"Aaj petrol ya diesel par kitna kharch hua?"* or *"Ludhiana mein kitne ghante detention hua?"* → Speaks back the exact Hindi answer!
   - Click **"📲 Copy WhatsApp Billing Summary"** for a ready-to-share fleet invoice.

---

## 📂 Project Structure

```text
gaadivaani/
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI routes, SSE stream, startup hooks, static mount
│   ├── telemetry.py       # Dual stdout + SSE live terminal broadcaster
│   ├── edge_filter.py     # Layer 1 junk/noise/confidence gate
│   ├── queues.py          # Layer 2 concurrent Q1 & Q2 async workers
│   ├── stitch_agent.py    # Layer 3 stateful rolling-window stitching + Hinglish parser + optional Groq hook
│   ├── stt_service.py     # Optional Groq Whisper endpoint + graceful fallback
│   └── storage.py         # Layer 4 SQLite ledger + metadata tags + retrieval engine + optional Supabase sync
├── static/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── data/                  # Auto-created at runtime for SQLite db (./data/ledger.db)
├── requirements.txt
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
└── README.md
```
