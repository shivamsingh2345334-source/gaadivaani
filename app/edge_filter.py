"""Layer 1: Edge Filter Gate — Noise Guard, Confidence Check & Short-Utterance Junk Filter."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from app.telemetry import emit_log

NOISE_GUARD_TTS_HINDI = (
    "Shor zyada hai, mic paas karke sirf rakam aur kaam dobara boliye."
)
JUNK_DROP_TTS_HINDI = (
    "Aawaz adhoori aayi. Kripya poori baat ya rakam boliye."
)

CONFIDENCE_THRESHOLD = 0.75

# Devanagari to ASCII digit translation table
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Valid confirmation / edit commands allowed even when < 3 words
CONFIRM_OR_EDIT_COMMANDS: set[str] = {
    "haan",
    "ha",
    "han",
    "hanji",
    "haanji",
    "yes",
    "yep",
    "save",
    "confirm",
    "ok",
    "badlo",
    "edit",
    "change",
    "cancel",
    "no",
    "nahi",
    "na",
    "galat",
    "dobara",
    "हाँ",
    "हां",
    "हा",
    "हंजी",
    "सेव",
    "बदलो",
    "नहीं",
    "कैंसिल",
    "गलत",
    "दोबारा",
}

CONFIRM_TWO_WORD_PHRASES: set[str] = {
    "haan ji",
    "han ji",
    "ji haan",
    "save karo",
    "kar do",
    "theek hai",
    "sahi hai",
    "जी हाँ",
    "जी हां",
    "सेव करो",
    "सही है",
    "ठीक है",
}

# Spoken Hindi / Hinglish number tokens that qualify a short (<3 word) phrase as numeric
SPOKEN_NUMBER_TOKENS: set[str] = {
    "sau",
    "hazaar",
    "hazar",
    "lakh",
    "dedh",
    "dhai",
    "adhai",
    "saade",
    "sadhe",
    "sava",
    "sawa",
    "paune",
    "ek",
    "do",
    "teen",
    "chaar",
    "char",
    "paanch",
    "panch",
    "che",
    "chhe",
    "saat",
    "aath",
    "nau",
    "das",
    "bees",
    "pachas",
    "सौ",
    "हज़ार",
    "हजार",
    "लाख",
    "डेढ़",
    "ढाई",
    "साढ़े",
    "सवा",
    "पौने",
    "पांच",
    "पाँच",
    "छह",
    "चार",
    "दस",
    "पचास",
}

# Trucking asset/category keywords (English, Hinglish & Devanagari phonetic STT variants)
TRUCKING_ASSET_KEYWORDS: set[str] = {
    # Fuel
    "petrol",
    "diesel",
    "deezal",
    "tel",
    "fuel",
    "cng",
    "पेट्रोल",
    "डीजल",
    "डीज़ल",
    "तेल",
    "फ्यूल",
    "सीएनजी",
    # Toll (including Chrome hi-IN phonetic 'टूल' / 'tool')
    "toll",
    "tool",
    "fastag",
    "naka",
    "टोल",
    "टूल",
    "फास्टैग",
    "फास्टटैग",
    "नाका",
    # Repair & Puncture
    "repair",
    "mistri",
    "mechanic",
    "service",
    "marammat",
    "kharabi",
    "puncture",
    "panchar",
    "tyre",
    "tire",
    "रिपेयर",
    "मिस्त्री",
    "मैकेनिक",
    "मैकनिक",
    "सर्विस",
    "मरम्मत",
    "खराबी",
    "पंक्चर",
    "पंचर",
    "टायर",
    # Palledari, Challan, Dhaba
    "palledari",
    "hammali",
    "loading",
    "unloading",
    "labour",
    "majdoori",
    "challan",
    "rto",
    "parchi",
    "kaanta",
    "dhaba",
    "khana",
    "food",
    "पल्लेदारी",
    "हम्माली",
    "लोडिंग",
    "अनलोडिंग",
    "लेबर",
    "मजदूरी",
    "चालान",
    "पर्ची",
    "कांटा",
    "ढाबा",
    "खाना",
    # Detention / Halt / Delivery
    "detention",
    "halt",
    "halted",
    "wait",
    "waited",
    "waiting",
    "ruka",
    "khada",
    "delivery",
    "delivered",
    "unload",
    "डिटेंशन",
    "हॉल्ट",
    "हाल्ट",
    "हॉट",
    "वेट",
    "वेटेड",
    "वेटिंग",
    "रुका",
    "खड़ा",
    "खडा",
    "डिलीवरी",
    "डिलीवर",
    "अनलोड",
}

# Time / Duration tokens (including Chrome hi-IN phonetic 'हॉर्स', 'आवर्स', 'अवर्स', 'ऑर्स')
DURATION_UNIT_TOKENS: set[str] = {
    "ghante",
    "ghanta",
    "ghanto",
    "hour",
    "hours",
    "hr",
    "hrs",
    "minute",
    "minutes",
    "min",
    "mins",
    "घंटे",
    "घंटा",
    "घण्टे",
    "हॉर्स",
    "आवर्स",
    "अवर्स",
    "ऑर्स",
    "आवर",
    "अवर",
    "मिनट",
}

_DIGIT_RE = re.compile(r"\d+")
_WORD_SPLIT_RE = re.compile(r"[^\w\u0900-\u097F₹]+", re.UNICODE)
_GARBLED_REPEAT_RE = re.compile(r"(.)\1{5,}")


@dataclass
class EdgeGateResult:
    accepted: bool
    normalized_text: str
    reason: str
    latency_ms: int
    tts_hindi: str | None = None
    is_noise_reject: bool = False
    meta: dict[str, Any] | None = None


def _contains_valid_number(text: str, words_lower: list[str]) -> bool:
    """Check whether text has ASCII/Devanagari digits or spoken Hindi rupee numbers."""
    ascii_digits_text = text.translate(_DEVANAGARI_DIGITS)
    if _DIGIT_RE.search(ascii_digits_text):
        return True
    return any(w in SPOKEN_NUMBER_TOKENS for w in words_lower)


def _is_confirmation_command(cleaned_lower: str, words_lower: list[str]) -> bool:
    """Check whether short utterance is a confirmation or edit/cancel command."""
    if cleaned_lower in CONFIRM_OR_EDIT_COMMANDS or cleaned_lower in CONFIRM_TWO_WORD_PHRASES:
        return True
    if len(words_lower) <= 2 and any(w in CONFIRM_OR_EDIT_COMMANDS for w in words_lower):
        return True
    return False


def evaluate_edge_gate(
    transcript: str,
    confidence: float | None = None,
    rms_db: float | None = None,
    garbled: bool = False,
    has_incomplete_draft: bool = False,
) -> EdgeGateResult:
    """
    Layer 1 Edge Gate:
      1. Noise Guard: Reject if garbled or confidence < 0.75 (never guess!).
      2. Junk Gate: Reject < 3 words UNLESS valid rupee number/digit, confirmation command,
         trucking asset/category keyword, time/duration phrase, or active INCOMPLETE draft.
      3. Log exact millisecond latency to stdout + SSE.
    """
    t0 = time.perf_counter()

    raw = (transcript or "").strip()
    normalized = re.sub(r"\s+", " ", raw)

    # 1. Empty signal check
    if not normalized:
        latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="EDGE_GATE",
            message="DROPPED empty/silent audio frame before queue ingestion.",
            level="WARN",
            latency_ms=latency_ms,
            meta={"accepted": False, "reason": "EMPTY_SIGNAL"},
        )
        return EdgeGateResult(
            accepted=False,
            normalized_text="",
            reason="EMPTY_SIGNAL",
            latency_ms=latency_ms,
            tts_hindi=None,
        )

    # 2. Noise Guard check (low confidence < 0.75 or garbled signal)
    effective_conf = confidence if confidence is not None else 0.95
    is_garbled_text = bool(_GARBLED_REPEAT_RE.search(normalized)) or garbled

    if is_garbled_text or (effective_conf > 0.0 and effective_conf < CONFIDENCE_THRESHOLD):
        latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        meta = {
            "accepted": False,
            "reason": "NOISE_GUARD",
            "confidence": round(effective_conf, 3),
            "rms_db": rms_db,
            "transcript": normalized,
        }
        emit_log(
            stage="EDGE_GATE",
            message=(
                f"NOISE GUARD BLOCKED: conf={effective_conf:.2f} (<{CONFIDENCE_THRESHOLD}) "
                f"for '{normalized}' — requesting clean repeat."
            ),
            level="WARN",
            latency_ms=latency_ms,
            meta=meta,
        )
        emit_log(
            stage="TTS_OUT",
            message=f"Speaking Hindi Noise Prompt: '{NOISE_GUARD_TTS_HINDI}'",
            level="INFO",
            latency_ms=1,
            meta={"tts": NOISE_GUARD_TTS_HINDI},
        )
        return EdgeGateResult(
            accepted=False,
            normalized_text=normalized,
            reason="NOISE_GUARD",
            latency_ms=latency_ms,
            tts_hindi=NOISE_GUARD_TTS_HINDI,
            is_noise_reject=True,
            meta=meta,
        )

    # Tokenize keeping Latin, Devanagari, and digits
    words = [w for w in _WORD_SPLIT_RE.split(normalized) if w and w != "₹"]
    words_lower = [w.lower() for w in words]
    cleaned_lower = " ".join(words_lower)
    word_count = len(words_lower)

    has_number = _contains_valid_number(normalized, words_lower)
    is_cmd = _is_confirmation_command(cleaned_lower, words_lower)
    has_asset_kw = any(w in TRUCKING_ASSET_KEYWORDS for w in words_lower) or (
        "कांटा पर्ची" in normalized or "kaanta parchi" in cleaned_lower
    )
    has_duration = any(w in DURATION_UNIT_TOKENS for w in words_lower)

    # 3. Short-utterance junk check (< 3 words without number, cmd, asset, duration, or active draft)
    if (
        word_count < 3
        and not has_number
        and not is_cmd
        and not has_asset_kw
        and not has_duration
        and not has_incomplete_draft
    ):
        latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        meta = {
            "accepted": False,
            "reason": "SHORT_JUNK_DROP",
            "word_count": word_count,
            "transcript": normalized,
        }
        emit_log(
            stage="EDGE_GATE",
            message=(
                f"DROPPED short non-actionable utterance ({word_count} words, "
                f"no ₹/cmd/asset): '{normalized}'"
            ),
            level="WARN",
            latency_ms=latency_ms,
            meta=meta,
        )
        return EdgeGateResult(
            accepted=False,
            normalized_text=normalized,
            reason="SHORT_JUNK_DROP",
            latency_ms=latency_ms,
            tts_hindi=JUNK_DROP_TTS_HINDI,
            meta=meta,
        )

    # 4. Accepted -> Forward to Q1/Q2 Concurrent Ingestion Queues
    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    if word_count < 3:
        if is_cmd:
            pass_reason = "CONFIRM_CMD"
        elif has_asset_kw:
            pass_reason = "ASSET_KEYWORD"
        elif has_duration:
            pass_reason = "DURATION_PHRASE"
        elif has_number:
            pass_reason = "NUMERIC_FRAGMENT"
        else:
            pass_reason = "ACTIVE_DRAFT_FOLLOWUP"
    else:
        pass_reason = "VALID_UTTERANCE"

    meta = {
        "accepted": True,
        "reason": pass_reason,
        "word_count": word_count,
        "confidence": round(effective_conf, 3),
        "has_number": has_number,
        "is_command": is_cmd,
        "has_asset_kw": has_asset_kw,
        "has_duration": has_duration,
    }
    emit_log(
        stage="EDGE_GATE",
        message=(
            f"ACCEPTED [{pass_reason}] ({word_count}w, conf={effective_conf:.2f}): "
            f"'{normalized}'"
        ),
        level="INFO",
        latency_ms=latency_ms,
        meta=meta,
    )
    return EdgeGateResult(
        accepted=True,
        normalized_text=normalized,
        reason=pass_reason,
        latency_ms=latency_ms,
        meta=meta,
    )
