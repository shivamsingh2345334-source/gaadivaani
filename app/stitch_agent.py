"""Layer 3: Stateful Context-Stitching Agent + Deterministic Hinglish/Indian-Number Parser."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.storage import KNOWN_CITIES, format_inr, insert_ledger_entry
from app.telemetry import emit_log

ROLLING_TTL_SECONDS = 15.0
CONFIRM_TTL_SECONDS = 90.0
MAX_WINDOW_UTTERANCES = 3

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Devanagari & Bhojpuri-Hinglish normalization dictionary
_LEXICAL_NORMALIZATION: list[tuple[str, str]] = [
    ("साढ़े", " saade "),
    ("साढे", " saade "),
    ("सवा", " sava "),
    ("पौने", " paune "),
    ("डेढ़", " dedh "),
    ("डेढ", " dedh "),
    ("ढाई", " dhai "),
    ("अढ़ाई", " dhai "),
    ("आधा", " aadha "),
    ("हज़ार", " hazaar "),
    ("हजार", " hazaar "),
    ("सौ", " sau "),
    ("लाख", " lakh "),
    ("एक", " ek "),
    ("दो", " do "),
    ("तीन", " teen "),
    ("चार", " chaar "),
    ("पाँच", " paanch "),
    ("पांच", " paanch "),
    ("छह", " che "),
    ("छे", " che "),
    ("छः", " che "),
    ("सात", " saat "),
    ("आठ", " aath "),
    ("नौ", " nau "),
    ("दस", " das "),
    ("ग्यारह", " gyarah "),
    ("बारह", " barah "),
    ("पंद्रह", " pandrah "),
    ("बीस", " bees "),
    ("पच्चीस", " pachis "),
    ("तीस", " tees "),
    ("चालीस", " chalis "),
    ("पचास", " pachas "),
    ("साठ", " saath "),
    ("सत्तर", " sattar "),
    ("अस्सी", " assi "),
    ("नब्बे", " nabbe "),
    ("पेट्रोल", " petrol "),
    ("सीएनजी", " cng "),
    ("डीजल", " diesel "),
    ("डीज़ल", " diesel "),
    ("फ्यूल", " diesel "),
    ("तेल", " tel "),
    ("टोल", " toll "),
    ("टूल", " toll "),
    ("फास्टैग", " fastag "),
    ("फास्टटैग", " fastag "),
    ("नाका", " naka "),
    ("रिपेयर", " repair "),
    ("मरम्मत", " repair "),
    ("मिस्त्री", " mistri "),
    ("मैकेनिक", " mechanic "),
    ("मैकनिक", " mechanic "),
    ("सर्विस", " service "),
    ("पंक्चर", " puncture "),
    ("पंचर", " puncture "),
    ("टायर", " tyre "),
    ("पल्लेदारी", " palledari "),
    ("हम्माली", " hammali "),
    ("लोडिंग", " loading "),
    ("अनलोडिंग", " unloading "),
    ("कांटा पर्ची", " kaanta parchi "),
    ("पर्ची", " parchi "),
    ("चालान", " challan "),
    ("ढाबा", " dhaba "),
    ("डिटेंशन", " detention "),
    ("हॉल्ट", " halt "),
    ("हाल्ट", " halt "),
    ("हॉट", " halt "),
    ("वेटेड", " waited "),
    ("वेटिंग", " waiting "),
    ("वेट", " wait "),
    ("घंटे", " ghante "),
    ("घंटा", " ghanta "),
    ("घण्टे", " ghante "),
    ("हॉर्स", " hours "),
    ("आवर्स", " hours "),
    ("अवर्स", " hours "),
    ("ऑर्स", " hours "),
    ("हॉवर्स", " hours "),
    ("आवर", " hour "),
    ("अवर", " hour "),
    ("हॉवर", " hour "),
    ("मिनट", " minute "),
    ("खड़ा", " khada "),
    ("खडा", " khada "),
    ("रुका", " ruka "),
    ("इंतज़ार", " intezaar "),
    ("इंतजार", " intezaar "),
    ("माल उतर गया", " maal utar gaya "),
    ("माल अनलोड हो गया", " maal unload ho gaya "),
    ("अनलोड हो गया", " unload ho gaya "),
    ("उतर गया", " utar gaya "),
    ("डिलीवर", " delivered "),
    ("डिलीवरी", " delivery "),
    ("पहुंच गया", " pahunch gaya "),
    ("पहुँच गया", " pahunch gaya "),
    ("गेट", " gate "),
    ("फैक्ट्री", " factory "),
    ("गोदाम", " godown "),
    ("वेयरहाउस", " warehouse "),
    ("आर एस", " rs "),
    ("आरएस", " rs "),
    ("रस", " rs "),
    ("रुपये", " rupaye "),
    ("रुपए", " rupaye "),
    ("रुपया", " rupaye "),
    ("रुपीस", " rupees "),
    ("रुपीज", " rupees "),
    ("का", " ka "),
    ("के", " ke "),
    ("लुधियाना", " Ludhiana "),
    ("भिवंडी", " Bhiwandi "),
    ("सूरत", " Surat "),
    ("जयपुर", " Jaipur "),
    ("कानपुर", " Kanpur "),
    ("दिल्ली", " Delhi "),
    ("मुंबई", " Mumbai "),
    ("पुणे", " Pune "),
    ("अहमदाबाद", " Ahmedabad "),
    ("नागपुर", " Nagpur "),
    ("इंदौर", " Indore "),
    ("गुरुग्राम", " Gurugram "),
    ("गुड़गांव", " Gurugram "),
    ("पानीपत", " Panipat "),
    ("अंबाला", " Ambala "),
    ("वापी", " Vapi "),
    ("मुंद्रा", " Mundra "),
    ("कोलकाता", " Kolkata "),
    ("चेन्नई", " Chennai "),
    ("बेंगलुरु", " Bengaluru "),
    ("हैदराबाद", " Hyderabad "),
    ("लखनऊ", " Lucknow "),
    ("वाराणसी", " Varanasi "),
    ("हाँ", " haan "),
    ("हां", " haan "),
    ("सेव", " save "),
    ("सही है", " sahi hai "),
    ("बदलो", " badlo "),
    ("गलत", " galat "),
    ("नहीं", " nahi "),
    ("कैंसिल", " cancel "),
]

# Precompile Devanagari-boundary patterns (longest phrases first) so matras/subwords are never split
_LEXICAL_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(rf"(?<![\u0900-\u097F]){re.escape(src)}(?![\u0900-\u097F])"),
        dst,
    )
    for src, dst in sorted(_LEXICAL_NORMALIZATION, key=lambda kv: len(kv[0]), reverse=True)
]

_UNIT_NUMBERS: dict[str, float] = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "che": 6,
    "chhe": 6,
    "chhah": 6,
    "saat": 7,
    "sat": 7,
    "aath": 8,
    "ath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "terah": 13,
    "chaudah": 14,
    "pandrah": 15,
    "solah": 16,
    "satrah": 17,
    "atharah": 18,
    "unnis": 19,
    "bees": 20,
    "ikkis": 21,
    "bais": 22,
    "teis": 23,
    "chaubis": 24,
    "pachis": 25,
    "pachees": 25,
    "tees": 30,
    "paintees": 35,
    "paintis": 35,
    "chalis": 40,
    "chaalis": 40,
    "paintalis": 45,
    "pachas": 50,
    "pachaas": 50,
    "saath": 60,
    "sath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
}

_FRACTION_STANDALONE: dict[str, float] = {
    "aadha": 0.5,
    "adha": 0.5,
    "dedh": 1.5,
    "derh": 1.5,
    "dhai": 2.5,
    "adhai": 2.5,
}

_FRACTION_PREFIXES: set[str] = {"saade", "sadhe", "saadhe", "sava", "sawa", "paune"}

_MULTIPLIERS: dict[str, float] = {
    "sau": 100,
    "so": 100,
    "hazaar": 1000,
    "hazar": 1000,
    "hajaar": 1000,
    "lakh": 100000,
    "lac": 100000,
}

_TIME_HOURS_UNITS: set[str] = {"ghante", "ghanta", "ghanto", "hour", "hours", "hr", "hrs"}
_TIME_MIN_UNITS: set[str] = {"minute", "minutes", "min", "mins"}
_CURRENCY_MARKERS: set[str] = {"rupaye", "rupees", "rupee", "rs", "inr", "₹", "ka", "ke", "lage", "laga", "kata"}

# Trucking domain asset rules (ordered by expense specificity)
_EXPENSE_ASSET_RULES: list[tuple[str, list[str]]] = [
    ("petrol", ["petrol", "cng"]),
    ("diesel", ["diesel", "deezal", "tel"]),
    ("toll", ["toll", "tool", "fastag", "naka"]),
    ("puncture", ["puncture", "panchar", "tyre", "tire"]),
    ("repair", ["repair", "mistri", "mechanic", "service", "marammat", "kharabi"]),
    ("palledari", ["palledari", "hammali", "majdoori", "labour", "loading charge"]),
    ("challan", ["challan", "rto", "kaanta parchi"]),
    ("dhaba_food", ["dhaba", "khana"]),
]

_TRUCKING_KEYWORDS: list[str] = [
    "diesel",
    "petrol",
    "cng",
    "tel",
    "bharwaya",
    "dalwaya",
    "bharawni",
    "toll",
    "tool",
    "fastag",
    "naka",
    "kaanta parchi",
    "parchi",
    "palledari",
    "hammali",
    "puncture",
    "tyre",
    "repair",
    "mistri",
    "mechanic",
    "challan",
    "dhaba",
    "factory gate",
    "gate",
    "godown",
    "warehouse",
    "maal utar gaya",
    "maal unload ho gaya",
    "unload ho gaya",
    "utar gaya",
    "utar gail",
    "khada",
    "ruka",
    "rukal",
    "halt",
    "wait",
    "waited",
    "waiting",
    "detention",
]

_CONFIRM_WORDS: set[str] = {"haan", "ha", "han", "hanji", "haanji", "yes", "yep", "save", "confirm"}
_EDIT_WORDS: set[str] = {"badlo", "edit", "change", "cancel", "no", "nahi", "galat", "dobara"}

_MISSING_PRICE_PROMPTS: dict[str, str] = {
    "petrol": "Petrol kitne rupaye ka bharwaya?",
    "diesel": "Diesel kitne rupaye ka bharwaya?",
    "toll": "Toll kitne rupaye laga?",
    "puncture": "Puncture banwane mein kitne rupaye lage?",
    "repair": "Repair mein kitne rupaye lage?",
    "palledari": "Palledari kitne rupaye lagi?",
    "challan": "Challan ya kaanta parchi kitne rupaye ki kati?",
    "dhaba_food": "Dhabe par khane ka kitna kharcha hua?",
}


@dataclass
class DraftEntry:
    asset: str | None = None
    price: int | None = None
    detention_hours: float | int | None = None
    warehouse: str | None = None
    delivery_status: str | None = None
    keyword: list[str] = field(default_factory=list)
    status: str = "IDLE"  # INCOMPLETE | AWAITING_CONFIRM
    missing_fields: list[str] = field(default_factory=list)
    stitched: bool = False
    utterances: list[str] = field(default_factory=list)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self, now: float | None = None) -> dict[str, Any]:
        ts = now or time.time()
        ttl_total = CONFIRM_TTL_SECONDS if self.status == "AWAITING_CONFIRM" else ROLLING_TTL_SECONDS
        ttl_left = max(0.0, round(ttl_total - (ts - self.updated_at), 1))
        return {
            "asset": self.asset,
            "price": self.price,
            "detention_hours": self.detention_hours,
            "warehouse": self.warehouse,
            "delivery_status": self.delivery_status,
            "keyword": list(self.keyword),
            "status": self.status,
            "missing_fields": list(self.missing_fields),
            "stitched": self.stitched,
            "utterances": list(self.utterances[-MAX_WINDOW_UTTERANCES:]),
            "ttl_remaining_sec": ttl_left,
        }


@dataclass
class SessionContext:
    session_id: str
    draft: DraftEntry | None = None
    window: list[dict[str, Any]] = field(default_factory=list)


_sessions: dict[str, SessionContext] = {}


def get_engine_mode() -> str:
    if os.getenv("GROQ_API_KEY", "").strip():
        return "Groq Turbo Mode"
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "Gemini Turbo Mode"
    return "Zero-Key Local Mode"


def get_session_snapshot(session_id: str = "default") -> dict[str, Any]:
    """Return active rolling context buffer snapshot for live SSE dashboard viewer."""
    ctx = _sessions.get(session_id)
    now = time.time()
    if not ctx or not ctx.draft:
        return {
            "session_id": session_id,
            "status": "IDLE",
            "rolling_ttl_seconds": int(ROLLING_TTL_SECONDS),
            "active_draft": None,
            "recent_utterances": ctx.window[-MAX_WINDOW_UTTERANCES:] if ctx else [],
        }

    ttl_limit = CONFIRM_TTL_SECONDS if ctx.draft.status == "AWAITING_CONFIRM" else ROLLING_TTL_SECONDS
    if now - ctx.draft.updated_at > ttl_limit:
        ctx.draft = None
        return {
            "session_id": session_id,
            "status": "EXPIRED_IDLE",
            "rolling_ttl_seconds": int(ROLLING_TTL_SECONDS),
            "active_draft": None,
            "recent_utterances": ctx.window[-MAX_WINDOW_UTTERANCES:],
        }

    return {
        "session_id": session_id,
        "status": ctx.draft.status,
        "rolling_ttl_seconds": int(ROLLING_TTL_SECONDS),
        "active_draft": ctx.draft.to_dict(now),
        "recent_utterances": ctx.window[-MAX_WINDOW_UTTERANCES:],
    }


def reset_session_draft(session_id: str = "default") -> None:
    if session_id in _sessions:
        _sessions[session_id].draft = None


def _preprocess_text(raw: str) -> str:
    text = raw.translate(_DEVANAGARI_DIGITS)
    for pattern, dst in _LEXICAL_PATTERNS:
        text = pattern.sub(dst, text)
    # Remove commas inside formatted numbers like 6,500 or 1,25,000
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    # Separate ₹ from digits so ₹6500 tokenizes cleanly with currency marker
    text = text.replace("₹", " ₹ ")
    return re.sub(r"\s+", " ", text).strip()


def _is_numeric_token(tok: str) -> bool:
    if re.fullmatch(r"\d+(?:\.\d+)?", tok):
        return True
    return (
        tok in _UNIT_NUMBERS
        or tok in _FRACTION_STANDALONE
        or tok in _FRACTION_PREFIXES
        or tok in _MULTIPLIERS
    )


def _evaluate_number_span(span: list[str]) -> float | None:
    """Deterministic Indian spoken number evaluator (supports saade, sava, paune, dedh, dhai, sau, hazaar, lakh)."""
    if not span:
        return None

    total = 0.0
    current = 0.0
    used_any = False
    i = 0
    n = len(span)

    while i < n:
        tok = span[i]

        if tok in _FRACTION_PREFIXES:
            next_tok = span[i + 1] if (i + 1) < n else None
            # Resolve base value after saade / sava / paune
            base_val: float | None = None
            if next_tok is not None:
                if re.fullmatch(r"\d+(?:\.\d+)?", next_tok):
                    base_val = float(next_tok)
                elif next_tok in _UNIT_NUMBERS:
                    base_val = _UNIT_NUMBERS[next_tok]

            if tok in ("saade", "sadhe", "saadhe"):
                if base_val is not None:
                    current += base_val + 0.5
                    used_any = True
                    i += 2
                    continue
                i += 1
                continue

            if tok in ("sava", "sawa"):
                if base_val is not None:
                    current += base_val + 0.25
                    used_any = True
                    i += 2
                    continue
                elif next_tok in _MULTIPLIERS:
                    current += 1.25
                    used_any = True
                    i += 1
                    continue
                i += 1
                continue

            if tok == "paune":
                if base_val is not None:
                    current += max(0.25, base_val - 0.25)
                    used_any = True
                    i += 2
                    continue
                elif next_tok in _MULTIPLIERS:
                    current += 0.75
                    used_any = True
                    i += 1
                    continue
                i += 1
                continue

        elif tok in _FRACTION_STANDALONE:
            current += _FRACTION_STANDALONE[tok]
            used_any = True
            i += 1

        elif re.fullmatch(r"\d+(?:\.\d+)?", tok):
            val = float(tok)
            current = (current + val) if current == 0 else (current + val)
            used_any = True
            i += 1

        elif tok in _UNIT_NUMBERS:
            current += _UNIT_NUMBERS[tok]
            used_any = True
            i += 1

        elif tok in _MULTIPLIERS:
            mult = _MULTIPLIERS[tok]
            if current == 0.0:
                current = 1.0
            total += current * mult
            current = 0.0
            used_any = True
            i += 1
        else:
            i += 1

    if not used_any:
        return None
    return round(total + current, 2)


def parse_hinglish_utterance(text: str) -> dict[str, Any]:
    """
    Deterministic Zero-Key Hinglish & Indian-Number Parser.
    Extracts asset, price (INR), detention_hours, warehouse, delivery_status, and keywords.
    """
    norm = _preprocess_text(text)
    lower = norm.lower()
    tokens = [t for t in re.split(r"[^\w₹.]+", lower) if t]

    # 1. Extract all contiguous numeric spans and classify Time (ghante/min) vs Rupee Price
    detention_hours: float | int | None = None
    price: int | None = None

    idx = 0
    num_tokens = len(tokens)
    while idx < num_tokens:
        if _is_numeric_token(tokens[idx]):
            start = idx
            while idx < num_tokens and _is_numeric_token(tokens[idx]):
                idx += 1
            span = tokens[start:idx]
            val = _evaluate_number_span(span)
            if val is not None and val > 0:
                after_tok = tokens[idx] if idx < num_tokens else ""
                before_tok = tokens[start - 1] if start > 0 else ""

                if after_tok in _TIME_HOURS_UNITS:
                    detention_hours = int(val) if float(val).is_integer() else round(val, 2)
                elif after_tok in _TIME_MIN_UNITS:
                    detention_hours = round(val / 60.0, 2)
                else:
                    has_curr = (after_tok in _CURRENCY_MARKERS) or (before_tok in _CURRENCY_MARKERS)
                    if val >= 10 or has_curr:
                        price = int(round(val))
        else:
            idx += 1

    # 2. Extract Warehouse / City / Factory Gate
    warehouse: str | None = None
    for city in KNOWN_CITIES:
        if re.search(rf"\b{re.escape(city.lower())}\b", lower):
            warehouse = city
            break

    if warehouse is None:
        loc_match = re.search(
            r"\b([a-zA-Z]{3,18})\s+(?:factory\s+gate|warehouse|godown|mandi|depot|hub|naka)\b",
            lower,
        )
        if loc_match:
            candidate = loc_match.group(1)
            if candidate not in {"aaj", "bhai", "wahan", "yahan", "main", "par", "mein", "aur", "toll"}:
                warehouse = candidate.capitalize()

    # 3. Extract Delivery Status
    delivery_status: str | None = None
    delivered_phrases = [
        "maal utar gaya",
        "maal unload ho gaya",
        "unload ho gaya",
        "utar gaya",
        "utar gail",
        "delivered",
        "delivery ho gayi",
        "maal pahunch gaya",
    ]
    waiting_re = re.compile(
        r"\b(?:khada|khade|ruka|rukal|waiting|waited|wait|halt|halted|intezaar|detention)\b"
    )
    transit_phrases = ["nikal gaya", "in transit", "raste mein", "chal raha"]

    if any(p in lower for p in delivered_phrases):
        delivery_status = "Delivered"
    elif (
        waiting_re.search(lower)
        or "line mein" in lower
        or (detention_hours is not None and detention_hours > 0)
    ):
        delivery_status = "Waiting"
    elif any(p in lower for p in transit_phrases):
        delivery_status = "In Transit"

    # 4. Extract Primary Expense / Trip Asset
    asset: str | None = None
    for cat, triggers in _EXPENSE_ASSET_RULES:
        for trig in triggers:
            if re.search(rf"\b{re.escape(trig)}\b", lower):
                asset = cat
                break
        if asset:
            break

    # If no expense category matched, infer detention or delivery category if applicable
    if asset is None:
        if detention_hours is not None or waiting_re.search(lower):
            asset = "detention"
        elif delivery_status == "Delivered" or "delivery" in lower:
            asset = "delivery"

    # 5. Extract Matched Trucking Keywords (word-bounded)
    matched_keywords: list[str] = []
    for kw in _TRUCKING_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower) and kw not in matched_keywords:
            matched_keywords.append(kw)

    # 6. Check Confirmation / Edit Intent
    clean_phrase = " ".join(tokens)
    is_confirm = False
    is_edit = False
    if len(tokens) <= 4:
        if clean_phrase in {"haan ji", "ji haan", "save karo", "save kar do", "kar do", "sahi hai", "theek hai"}:
            is_confirm = True
        elif any(t in _CONFIRM_WORDS for t in tokens) and not asset and price is None:
            is_confirm = True
        elif any(t in _EDIT_WORDS for t in tokens) and not asset and price is None:
            is_edit = True

    return {
        "asset": asset,
        "price": price,
        "detention_hours": detention_hours,
        "warehouse": warehouse,
        "delivery_status": delivery_status,
        "keyword": matched_keywords,
        "is_confirm": is_confirm,
        "is_edit": is_edit,
    }


async def _enhance_with_turbo_llm(raw_text: str, base_parsed: dict[str, Any]) -> dict[str, Any]:
    """
    Optional Turbo AI Upgrade:
    If GROQ_API_KEY is present, enhances extraction via llama-3.1-8b-instant,
    falling back 100% automatically to deterministic parser on any timeout/error.
    """
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_key:
        return base_parsed

    t0 = time.perf_counter()
    system_prompt = (
        "You extract Indian trucking trip & expense JSON fields from Hinglish speech. "
        "Return ONLY valid JSON with keys: asset (petrol|diesel|toll|repair|puncture|palledari|detention|delivery|null), "
        "price (integer INR or null), detention_hours (number or null), warehouse (city name or null), "
        "delivery_status (Delivered|Waiting|In Transit|null). If chatter is irrelevant, return all nulls."
    )
    try:
        async with httpx.AsyncClient(timeout=2.2) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {groq_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama-3.1-8b-instant",
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": raw_text},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            llm_data = json.loads(content)

        merged = dict(base_parsed)
        for field_name in ("asset", "warehouse", "delivery_status"):
            if merged.get(field_name) is None and llm_data.get(field_name):
                merged[field_name] = llm_data[field_name]
        if merged.get("price") is None and isinstance(llm_data.get("price"), (int, float)) and llm_data["price"] >= 10:
            merged["price"] = int(round(llm_data["price"]))
        if merged.get("detention_hours") is None and isinstance(llm_data.get("detention_hours"), (int, float)):
            merged["detention_hours"] = llm_data["detention_hours"]

        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STITCH_AGENT",
            message="Groq llama-3.1-8b-instant NLU verification completed.",
            level="INFO",
            latency_ms=lat,
        )
        return merged
    except Exception as exc:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STITCH_AGENT",
            message=f"Groq NLU fallback to Local Deterministic Parser ({exc}).",
            level="WARN",
            latency_ms=lat,
        )
        return base_parsed


def _evaluate_draft_completeness(draft: DraftEntry) -> tuple[bool, list[str], str]:
    """Determine if a DraftEntry has all required fields or needs follow-up stitching."""
    expense_assets = {
        "petrol",
        "diesel",
        "toll",
        "puncture",
        "repair",
        "palledari",
        "challan",
        "dhaba_food",
    }

    # Case A: Price given first without asset (e.g., "6500 rupaye lag gaye")
    if draft.asset is None and draft.price is not None:
        return (
            False,
            ["asset"],
            f"{format_inr(draft.price)} kis kaam par kharch hue? Petrol, diesel, toll ya repair?",
        )

    # Case B: Expense asset without price (e.g., "Bhai aaj petrol dalwaya")
    if draft.asset in expense_assets and draft.price is None:
        prompt = _MISSING_PRICE_PROMPTS.get(
            draft.asset, f"{draft.asset.capitalize()} mein kitne rupaye lage?"
        )
        return False, ["price"], prompt

    # Case C: Pure detention mention without hours (e.g., "Ludhiana gate par khada hoon")
    if draft.asset == "detention" and draft.detention_hours is None:
        loc_prefix = f"{draft.warehouse} mein " if draft.warehouse else ""
        return False, ["detention_hours"], f"{loc_prefix}kitne ghante se intezaar / detention hai?"

    # Complete -> Build natural Hindi confirmation prompt
    parts: list[str] = []
    if draft.warehouse:
        parts.append(f"{draft.warehouse} mein")
    if draft.asset == "detention":
        if draft.detention_hours is not None and draft.detention_hours > 0:
            parts.append(f"{draft.detention_hours} ghante detention")
        if draft.price is not None:
            parts.append(f"{format_inr(draft.price)} kharcha")
    else:
        if draft.price is not None and draft.asset:
            parts.append(f"{format_inr(draft.price)} {draft.asset}")
        elif draft.asset == "delivery":
            parts.append("maal delivery")
        if draft.detention_hours is not None and draft.detention_hours > 0:
            parts.append(f"{draft.detention_hours} ghante detention")
    if draft.delivery_status == "Delivered" and draft.asset != "delivery":
        parts.append("maal delivered")

    summary_str = ", ".join(parts) if parts else f"{draft.asset or 'entry'}"
    confirm_tts = f"Samajh gaya, {summary_str}. Save kar doon? Haan ya Badlo boliye."
    return True, [], confirm_tts


async def process_utterance(
    transcript: str,
    session_id: str = "default",
    worker_name: str = "Q1_WORKER",
    auto_commit: bool = False,
) -> dict[str, Any]:
    """
    Core Layer 3 Stateful Context-Stitching Pipeline:
      - Non-blocking immediate parse of each utterance
      - Maintains per-session 15s / 3-utterance rolling context window
      - Stitches broken fragments (e.g. 'petrol dalwaya' + 'saade che hazaar ka')
      - Rejects irrelevant chatter ('Aaj mood off hai') in RED without corrupting active draft
      - Handles Haan / Badlo confirmation loop -> commits to Layer 4 SQLite
    """
    t0 = time.perf_counter()
    now = time.time()
    engine_mode = get_engine_mode()

    ctx = _sessions.setdefault(session_id, SessionContext(session_id=session_id))

    # Prune expired rolling draft if past TTL
    if ctx.draft is not None:
        ttl_limit = (
            CONFIRM_TTL_SECONDS
            if ctx.draft.status == "AWAITING_CONFIRM"
            else ROLLING_TTL_SECONDS
        )
        if now - ctx.draft.updated_at > ttl_limit:
            emit_log(
                stage="STITCH_AGENT",
                message=f"Session '{session_id}' rolling context window ({int(ttl_limit)}s) expired; reset to clean state.",
                level="INFO",
                latency_ms=1,
            )
            ctx.draft = None

    parsed = parse_hinglish_utterance(transcript)
    if engine_mode == "Groq Turbo Mode" and not parsed["is_confirm"] and not parsed["is_edit"]:
        parsed = await _enhance_with_turbo_llm(transcript, parsed)

    # 1. Handle Confirmation ("Haan" / "Yes" / "Save")
    if parsed["is_confirm"]:
        if ctx.draft is not None and ctx.draft.status == "AWAITING_CONFIRM":
            draft = ctx.draft
            raw_joined = " | ".join(draft.utterances)
            total_lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
            saved_entry = await insert_ledger_entry(
                asset=draft.asset or "expense",
                price=draft.price,
                keyword=draft.keyword,
                warehouse=draft.warehouse,
                detention_hours=float(draft.detention_hours) if draft.detention_hours is not None else None,
                delivery_status=draft.delivery_status,
                raw_transcript=raw_joined,
                engine_mode=engine_mode,
                pipeline_latency_ms=total_lat,
            )
            ctx.draft = None
            tts = "Entry save ho gayi aur maalik ko bhej di gayi hai."
            emit_log(
                stage="TTS_OUT",
                message=f"Speaking Confirmation Success: '{tts}'",
                level="SUCCESS",
                latency_ms=1,
                meta={"tts": tts, "entry_id": saved_entry["id"]},
            )
            return {
                "status": "CONFIRMED_SAVED",
                "tts_hindi": tts,
                "play_chime": True,
                "saved_entry": saved_entry,
                "draft": None,
                "worker": worker_name,
                "engine_mode": engine_mode,
                "latency_ms": total_lat,
                "context_snapshot": get_session_snapshot(session_id),
            }
        else:
            tts = "Abhi save karne ke liye koi poori entry nahi hai. Kripya kharcha aur rakam boliye."
            lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
            emit_log(
                stage="STITCH_AGENT",
                message=f"Received '{transcript}' with no ready draft awaiting confirmation.",
                level="WARN",
                latency_ms=lat,
            )
            return {
                "status": "NO_DRAFT_TO_CONFIRM",
                "tts_hindi": tts,
                "draft": ctx.draft.to_dict(now) if ctx.draft else None,
                "worker": worker_name,
                "engine_mode": engine_mode,
                "latency_ms": lat,
                "context_snapshot": get_session_snapshot(session_id),
            }

    # 2. Handle Edit / Reset ("Badlo" / "Edit" / "Cancel")
    if parsed["is_edit"]:
        ctx.draft = None
        tts = "Theek hai, sahi jaankari dobara boliye."
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="STITCH_AGENT",
            message=f"Draft cleared via '{transcript}' command — reopening mic for fresh input.",
            level="INFO",
            latency_ms=lat,
        )
        emit_log(
            stage="TTS_OUT",
            message=f"Speaking Reset Prompt: '{tts}'",
            level="INFO",
            latency_ms=1,
            meta={"tts": tts},
        )
        return {
            "status": "DRAFT_RESET",
            "tts_hindi": tts,
            "reopen_mic": True,
            "draft": None,
            "worker": worker_name,
            "engine_mode": engine_mode,
            "latency_ms": lat,
            "context_snapshot": get_session_snapshot(session_id),
        }

    # 3. Check if utterance carries ANY trucking signal or fills an active draft's missing field
    has_trucking_entity = any(
        [
            parsed["asset"] is not None,
            parsed["price"] is not None,
            parsed["detention_hours"] is not None,
            parsed["warehouse"] is not None,
            parsed["delivery_status"] is not None,
            len(parsed["keyword"]) > 0,
        ]
    )

    if not has_trucking_entity:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        preserved_note = (
            f" (Active draft [{ctx.draft.asset or 'draft'}] preserved intact!)"
            if ctx.draft is not None
            else ""
        )
        # Preserve active draft TTL so chatter doesn't starve driver's ongoing thought
        if ctx.draft is not None:
            ctx.draft.updated_at = now

        emit_log(
            stage="REJECT_FILTER",
            message=f"REJECTED irrelevant chatter: '{transcript}' — zero trucking/rupee entities{preserved_note}",
            level="ERROR",
            latency_ms=lat,
            meta={
                "rejected_text": transcript,
                "draft_preserved": ctx.draft is not None,
            },
        )
        return {
            "status": "REJECTED_CHATTER",
            "tts_hindi": None,
            "rejected_reason": "Irrelevant non-trucking chatter ignored; active draft untouched.",
            "draft": ctx.draft.to_dict(now) if ctx.draft else None,
            "worker": worker_name,
            "engine_mode": engine_mode,
            "latency_ms": lat,
            "context_snapshot": get_session_snapshot(session_id),
        }

    # 4. Record valid fragment into rolling 3-utterance window
    ctx.window.append({"text": transcript, "ts": round(now, 2)})
    if len(ctx.window) > MAX_WINDOW_UTTERANCES:
        ctx.window = ctx.window[-MAX_WINDOW_UTTERANCES:]

    # 5. Stateful Context Stitching & Merging
    stitched_now = False
    if ctx.draft is not None and ctx.draft.status in ("INCOMPLETE", "AWAITING_CONFIRM"):
        draft = ctx.draft
        # If new utterance introduces a brand-new complete expense while previous was already awaiting confirm, replace cleanly;
        # otherwise stitch into existing draft!
        if (
            draft.status == "AWAITING_CONFIRM"
            and parsed["asset"] is not None
            and parsed["price"] is not None
            and parsed["asset"] != draft.asset
        ):
            draft = DraftEntry(updated_at=now)
        else:
            stitched_now = True

        if parsed["asset"] is not None:
            # Prefer specific expense asset over generic 'detention'/'delivery'
            if draft.asset in (None, "detention", "delivery") or parsed["asset"] not in ("detention", "delivery"):
                draft.asset = parsed["asset"]
        if parsed["price"] is not None:
            draft.price = parsed["price"]
        if parsed["detention_hours"] is not None:
            draft.detention_hours = parsed["detention_hours"]
        if parsed["warehouse"] is not None:
            draft.warehouse = parsed["warehouse"]
        if parsed["delivery_status"] is not None:
            draft.delivery_status = parsed["delivery_status"]
        for kw in parsed["keyword"]:
            if kw not in draft.keyword:
                draft.keyword.append(kw)

        draft.stitched = stitched_now or draft.stitched
        draft.utterances.append(transcript)
        draft.utterances = draft.utterances[-MAX_WINDOW_UTTERANCES:]
        draft.updated_at = now
        ctx.draft = draft
    else:
        ctx.draft = DraftEntry(
            asset=parsed["asset"],
            price=parsed["price"],
            detention_hours=parsed["detention_hours"],
            warehouse=parsed["warehouse"],
            delivery_status=parsed["delivery_status"],
            keyword=list(parsed["keyword"]),
            stitched=False,
            utterances=[transcript],
            updated_at=now,
        )

    is_complete, missing_fields, tts_prompt = _evaluate_draft_completeness(ctx.draft)
    ctx.draft.missing_fields = missing_fields
    ctx.draft.status = "AWAITING_CONFIRM" if is_complete else "INCOMPLETE"

    lat = max(1, int(round((time.perf_counter() - t0) * 1000)))

    # Optional auto_commit for multi-driver burst fleet simulation
    if is_complete and auto_commit:
        draft = ctx.draft
        saved_entry = await insert_ledger_entry(
            asset=draft.asset or "expense",
            price=draft.price,
            keyword=draft.keyword,
            warehouse=draft.warehouse,
            detention_hours=float(draft.detention_hours) if draft.detention_hours is not None else None,
            delivery_status=draft.delivery_status,
            raw_transcript=" | ".join(draft.utterances),
            engine_mode=f"{engine_mode} ({worker_name})",
            pipeline_latency_ms=lat,
        )
        ctx.draft = None
        emit_log(
            stage="STITCH_AGENT",
            message=(
                f"[{worker_name}] Parsed & Auto-Committed Burst Entry #{saved_entry['id']}: "
                f"asset={saved_entry['asset']}, price={format_inr(saved_entry['price'])}"
            ),
            level="SUCCESS",
            latency_ms=lat,
        )
        return {
            "status": "CONFIRMED_SAVED",
            "tts_hindi": "Burst fleet entry saved.",
            "saved_entry": saved_entry,
            "draft": None,
            "worker": worker_name,
            "engine_mode": engine_mode,
            "latency_ms": lat,
            "context_snapshot": get_session_snapshot(session_id),
        }

    action_tag = "STITCH & MERGE" if ctx.draft.stitched else "PARSED"
    price_log = format_inr(ctx.draft.price) if ctx.draft.price is not None else "null"
    det_log = (
        f"{ctx.draft.detention_hours}h"
        if ctx.draft.detention_hours is not None
        else "null"
    )
    emit_log(
        stage="STITCH_AGENT",
        message=(
            f"{action_tag} [{ctx.draft.status}] -> "
            f"asset={ctx.draft.asset or 'null'}, price={price_log}, "
            f"warehouse={ctx.draft.warehouse or 'null'}, detention={det_log}, "
            f"status={ctx.draft.delivery_status or 'null'}"
        ),
        level="SUCCESS" if is_complete else "WARN",
        latency_ms=lat,
        meta={"draft": ctx.draft.to_dict(now), "stitched": ctx.draft.stitched},
    )
    emit_log(
        stage="TTS_OUT",
        message=f"Speaking Hindi Prompt: '{tts_prompt}'",
        level="INFO",
        latency_ms=1,
        meta={"tts": tts_prompt},
    )

    return {
        "status": ctx.draft.status,
        "tts_hindi": tts_prompt,
        "draft": ctx.draft.to_dict(now),
        "worker": worker_name,
        "engine_mode": engine_mode,
        "latency_ms": lat,
        "context_snapshot": get_session_snapshot(session_id),
    }
