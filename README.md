# 🚛 GaadiVaani — Voice-First Trip, Expense & Detention Assistant

![Track](https://img.shields.io/badge/Track-Livelihoods%20%26%20Small%20Business-FF6B00?style=for-the-badge)
![Mode](https://img.shields.io/badge/Zero--Key-Docker%20Ready-00C853?style=for-the-badge)
![Latency](https://img.shields.io/badge/Pipeline%20Latency-%3C50ms-2979FF?style=for-the-badge)
![Stack](https://img.shields.io/badge/FastAPI%20%7C%20AsyncIO%20%7C%20SQLite-1E293B?style=for-the-badge)

> **Built for the "India Runs on Voice" Hackathon — Scaler × Wispr**

GaadiVaani is a voice-first Hindi and Hinglish trip, expense, and detention management assistant designed for India's small fleet owners and highway truck drivers.

It transforms everyday voice conversations into structured financial records — without requiring drivers to type, navigate complicated forms, or depend on paid AI APIs.

**Core idea:** Speak naturally. Record automatically. Track every rupee.

---

## 🔗 Quick Links

| Resource | Link |
|---|---|
| 🌐 Live Demo | (https://gaadivaani.onrender.com/) |
| 🎬 Demo Video | [Watch 3-Minute Demo](https://youtu.be/9M2asanAFFw?si=DVYawkCSo13VpLW5) |
| 💻 GitHub Repository | [View Source Code](https://github.com/shivamsingh2345334-source/gaadivaani) |
| 🐳 Local Docker Demo | `docker compose up --build` |

> **Note:** The free hosting tier may take approximately 30 seconds to wake up on the first request. Use Chrome or Edge for microphone support.

---

## 🎯 The Problem

India's trucking ecosystem depends heavily on small fleet owners operating between 1–10 trucks.

Despite handling thousands of rupees in daily operational expenses, many still manage their records through:

- Paper bills and handwritten expense registers.
- WhatsApp voice messages.
- Manual diesel and petrol calculations.
- Unrecorded roadside repairs and toll payments.
- Factory detention hours tracked through memory.
- Constant driver-owner disputes over missing expenses.

The problem becomes worse on Indian highways.

Drivers are often exhausted, working in noisy environments, and unable to type detailed information into traditional ERP applications.

Even voice recordings are messy.

A driver might say:

**First fragment:**
"Bhai aaj petrol dalwaya..."

**After 8 seconds:**
"Saade che hazaar ka."

**Meanwhile:**
"Aaj mood off hai yaar."

A traditional voice-to-text application may struggle to understand which fragments belong together and which are irrelevant.

### The GaadiVaani Approach

GaadiVaani converts fragmented Hindi and Hinglish conversations into structured, verifiable ledger entries.

It understands context, extracts expenses, tracks detention, and asks the user for confirmation before saving records.

---

## 🏗️ System Architecture

GaadiVaani is built around a four-layer real-time voice processing pipeline.

```text
                 🎙️ DRIVER VOICE
             Noisy Highway / Petrol Pump
                         |
                         ▼
        ┌──────────────────────────────┐
        │  LAYER 1: EDGE FILTER        │
        │                              │
        │  • Browser Web Audio RMS     │
        │  • Noise & Confidence Guard  │
        │  • Short Utterance Filtering │
        └──────────────┬───────────────┘
                       |
                       ▼
        ┌──────────────────────────────┐
        │  LAYER 2: ASYNC QUEUES       │
        │                              │
        │  • Q1 Primary Worker         │
        │  • Q2 Overflow Worker        │
        │  • Non-blocking Dispatch     │
        │  • Optional Redis Mirror     │
        └──────────────┬───────────────┘
                       |
                       ▼
        ┌──────────────────────────────┐
        │  LAYER 3: CONTEXT STITCHER   │
        │                              │
        │  • 15s Rolling Memory        │
        │  • 3-Utterance Context       │
        │  • Hinglish Number Parser    │
        │  • Chatter Rejection         │
        └──────────────┬───────────────┘
                       |
                       ▼
        ┌──────────────────────────────┐
        │  LAYER 4: LEDGER & RETRIEVAL │
        │                              │
        │  • SQLite WAL Storage        │
        │  • Owner Voice Q&A           │
        │  • SSE Live Terminal         │
        │  • WhatsApp Billing Summary  │
        │  • Offline Queue             │
        └──────────────────────────────┘
```

### Layer 1 — Edge Filtering & Noise Guard

**Files:** `app/edge_filter.py`, `static/app.js`

Filters unnecessary audio and short, irrelevant speech before it enters the processing pipeline.

Features:

- Browser Web Audio `AnalyserNode` for RMS-based audio gating.
- Confidence threshold protection.
- Filters low-quality background noise.
- Drops irrelevant short utterances while allowing contextual replies such as "Haan" and "Repair".

### Layer 2 — Concurrent Dual Ingestion Queues

**File:** `app/queues.py`

Uses two asynchronous processing queues to handle incoming driver utterances.

| Component | Responsibility |
|---|---|
| Q1 Worker | Primary live ingestion |
| Q2 Worker | Overflow and burst ingestion |
| asyncio.Queue | Non-blocking local dispatch |
| Upstash Redis | Optional cloud mirroring |

This architecture supports concurrent voice ingestion without making the main request flow wait for every operation.

### Layer 3 — Stateful Context Stitching Agent

**File:** `app/stitch_agent.py`

This is the core intelligence layer of GaadiVaani.

It maintains a rolling context window of:

- 15 seconds.
- Up to 3 utterances.
- Relevant conversational fragments.

Example:

```text
Utterance 1:
"Bhai petrol dalwaya"

         ↓

System:
INCOMPLETE — Amount missing

         ↓

Utterance 2:
"Aaj mood off hai"

         ↓

System:
REJECT_FILTER — Irrelevant chatter

         ↓

Utterance 3:
"Saade che hazaar ka"

         ↓

Final Structured Record:

{
    "asset": "petrol",
    "price": 6500
}
```

Additional capabilities:

- Indian spoken-number recognition.
- Hinglish and Devanagari parsing.
- Context-aware fragment merging.
- Safe rejection of unrelated conversations.
- Confirmation before ledger commitment.

### Layer 4 — Ledger, Retrieval & Live Monitoring

**Files:** `app/storage.py`, `app/main.py`, `app/telemetry.py`

Converts processed information into useful operational records.

Features:

- SQLite database with WAL mode.
- Optional Supabase REST synchronization.
- Hindi voice-based owner ledger queries.
- Server-Sent Events (SSE) live terminal.
- One-click WhatsApp billing summaries.
- Browser localStorage-based offline queue.

---

## 🛡️ Zero-Key Architecture

One of GaadiVaani's core design principles is that the application should remain usable even when external AI services are unavailable.

The system supports two operating modes.

| Component | Zero-Key Local Mode | Optional Cloud Mode |
|---|---|---|
| Speech-to-Text | Browser Web Speech API | Groq Whisper |
| Audio Processing | Web Audio RMS Gate | Web Audio RMS Gate |
| Ingestion | Python asyncio queues | Optional Upstash Redis |
| Context Stitching | Deterministic parser | Groq Llama enhancement |
| Storage | SQLite WAL | Optional Supabase Sync |
| Voice Output | Browser Hindi TTS | Browser Hindi TTS |

### Why Zero-Key Matters

- No mandatory `.env` file.
- No paid API dependency for default operation.
- No heavyweight ML model downloads.
- Local deterministic processing remains available.
- External services can enhance the experience without becoming mandatory infrastructure.

**Design philosophy:** Graceful degradation instead of complete system failure.

---

## 🚀 Key Features

### 1. Broken-Speech Context Stitching

Understands fragmented driver conversations and combines related utterances into one transaction.

### 2. Hindi & Hinglish Expense Extraction

Extracts operational information from natural speech, including:

- Diesel and petrol expenses.
- Roadside repair costs.
- Toll payments.
- Warehouse locations.
- Detention hours.
- Delivery status.

### 3. Confirmation-Based Ledger

The system generates a draft and requests confirmation before committing the transaction.

Example:

```text
AI: Petrol ka kharcha ₹6,500 hai.
    Save kar doon?

Driver: Haan.

AI: Record successfully save ho gaya.
```

### 4. Owner Voice Retrieval

Fleet owners can ask questions about their operational records in Hindi.

Examples:

- "Diesel aur petrol milakar kitna kharch hua?"
- "Ludhiana mein kitne ghante detention hua?"
- "Total repair expenses kitne hain?"

The system retrieves information from the ledger and responds through Hindi voice output.

### 5. Live System Terminal

A real-time monitoring interface powered by Server-Sent Events.

Displays:

- Incoming voice events.
- Queue worker activity.
- Context stitching decisions.
- Rejected utterances.
- Database operations.
- Burst processing events.

### 6. Highway Offline Mode

When connectivity is unavailable:

- Transactions can be queued locally.
- The driver receives offline confirmation.
- Queued entries can be flushed when connectivity returns.

### 7. WhatsApp Billing Summary

Generates a structured billing summary that fleet owners can copy and share through WhatsApp.

---

## 🧪 60-Second Judge Demo

The following sequence demonstrates the primary capabilities of GaadiVaani.

### Demo 1 — Context Stitching & Chatter Rejection

**Step 1:** Speak or select Chip 1:

`Bhai petrol dalwaya`

Expected result: Amber INCOMPLETE card.

System asks:

"Petrol kitne rupaye ka bharwaya?"

**Step 2:** Speak or select Chip 3:

`Aaj mood off hai`

Expected result: Irrelevant utterance rejected in RED by the system terminal.

The active petrol draft remains intact.

**Step 3:** Speak or select Chip 2:

`Saade che hazaar ka`

Expected result:

```json
{
  "asset": "petrol",
  "price": 6500
}
```

System asks:

"Save kar doon? Haan ya Badlo boliye."

**Step 4:** Speak:

`Haan`

Expected result:

- Confirmation chime.
- Record saved to SQLite.
- Hindi voice confirmation.

### Demo 2 — Multi-Entity Extraction

Speak:

`Ludhiana gate par 4 ghante ruka, 6500 diesel, maal utar gaya.`

Expected extraction:

| Field | Extracted Value |
|---|---|
| Warehouse | Ludhiana |
| Detention | 4 hours |
| Expense | ₹6,500 |
| Asset | Diesel |
| Delivery Status | Delivered |

Say "Haan" to confirm the transaction.

### Demo 3 — Concurrent Burst Processing

Click:

`⚡ Simulate 5-Driver Burst (Q1 + Q2)`

Observe the live terminal as multiple simulated driver utterances enter the asynchronous queue workers.

### Demo 4 — Highway Offline Mode

1. Enable Highway Offline Mode.
2. Create an expense entry.
3. Observe the local queue confirmation.
4. Disable Offline Mode.
5. Observe automatic queue flushing.

### Demo 5 — Owner Voice Retrieval

Navigate to the Owner Ledger tab.

Click **Ask Ledger by Voice**.

Try asking:

`Diesel aur petrol milakar kitna kharch hua?`

Or:

`Ludhiana mein kitne ghante detention hua?`

Finally, click **Copy WhatsApp Billing Summary**.

---

## 🐳 Installation & Setup

### Option 1 — Docker (Recommended)

Clone the repository:

```bash
git clone https://github.com/shivamsingh2345334-source/gaadivaani.git

cd gaadivaani
```

Build and start:

```bash
docker compose up --build
```

Open the application:

```text
http://localhost:8000
```

**Docker setup characteristics:**

- Python 3.11 Slim base image.
- No mandatory API keys.
- No mandatory `.env` configuration.
- SQLite data persistence through `./data`.
- Lightweight application dependencies.

### Option 2 — Run Locally

Clone the repository:

```bash
git clone https://github.com/shivamsingh2345334-source/gaadivaani.git

cd gaadivaani
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it.

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the server:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Visit:

```text
http://localhost:8000
```

> Chrome or Microsoft Edge is recommended for browser microphone support.

---

## ⚙️ Optional Cloud Configuration

GaadiVaani works without external credentials.

For optional cloud enhancements, configure the following variables in `.env`:

```env
# Optional AI / Speech Processing
GROQ_API_KEY=

# Optional Database Synchronization
SUPABASE_URL=
SUPABASE_KEY=

# Optional Distributed Queue Mirroring
UPSTASH_REDIS_REST_URL=
UPSTASH_REDIS_REST_TOKEN=
```

Refer to `.env.example` for the supported configuration.

Never commit actual API keys or secrets to GitHub.

---

## 📂 Project Structure

```text
gaadivaani/
│
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── telemetry.py
│   ├── edge_filter.py
│   ├── queues.py
│   ├── stitch_agent.py
│   ├── stt_service.py
│   └── storage.py
│
├── static/
│   ├── index.html
│   ├── styles.css
│   └── app.js
│
├── data/
│   └── ledger.db
│
├── requirements.txt
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
└── README.md
```

### Backend Responsibilities

| File | Responsibility |
|---|---|
| `main.py` | FastAPI routes, startup hooks and SSE endpoints |
| `telemetry.py` | Python stdout and browser terminal broadcasting |
| `edge_filter.py` | Noise guard and utterance filtering |
| `queues.py` | Q1 and Q2 asynchronous workers |
| `stitch_agent.py` | Context stitching and Hinglish parsing |
| `stt_service.py` | Optional Groq Whisper integration |
| `storage.py` | SQLite ledger and voice retrieval |

### Frontend Responsibilities

| File | Responsibility |
|---|---|
| `index.html` | Driver and owner application interface |
| `styles.css` | Dark-mode visual design |
| `app.js` | Voice input, Web Audio, SSE and offline queue |

---

## 🧰 Technology Stack

| Category | Technologies |
|---|---|
| Backend | Python 3.11, FastAPI |
| Concurrency | asyncio |
| Database | SQLite WAL |
| Frontend | HTML, CSS, JavaScript |
| Voice Input | Web Speech API |
| Audio Processing | Web Audio API |
| Voice Output | Browser Hindi TTS |
| Live Monitoring | Server-Sent Events |
| Optional AI | Groq Whisper, Llama |
| Optional Cloud Storage | Supabase REST |
| Optional Queue Infrastructure | Upstash Redis |
| Deployment | Docker, Docker Compose |

---

## 🎯 Design Principles

GaadiVaani follows five important engineering principles:

1. **Voice First:** Drivers should not need to type complicated financial records.
2. **Offline First:** Essential workflows should survive temporary internet failures.
3. **Deterministic by Default:** Critical expense extraction should not depend entirely on an LLM.
4. **Human Confirmation:** Important financial records should require explicit user confirmation.
5. **Graceful Degradation:** External AI or cloud failures should not disable the local application.

---

## 👨‍💻 Builder

**Shivam Singh**

Solo Builder — Builder #0595

Built for:

**India Runs on Voice Hackathon — Scaler × Wispr 🇮🇳**

🚛 Making everyday trucking operations simpler through voice, context-aware processing, and reliable software systems.

---

<p align="center">

**GaadiVaani — Suno. Samjho. Hisaab Rakho.** 🎙️

*Built for the people who keep India moving.*

</p>
