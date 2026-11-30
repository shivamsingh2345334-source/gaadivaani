"""Layer 4: SQLite Metadata Storage, Optional Supabase Sync & Voice Retrieval Engine."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from app.telemetry import emit_log

DATA_DIR = Path("./data")
DB_PATH = DATA_DIR / "ledger.db"

# Devanagari -> canonical Hinglish mapping for voice retrieval queries
_RETRIEVAL_DEVANAGARI_MAP: dict[str, str] = {
    "आज": "aaj",
    "कुल": "kul",
    "टोटल": "total",
    "खर्च": "kharch",
    "खर्चा": "kharcha",
    "हिसाब": "hisaab",
    "रुपये": "rupaye",
    "रुपए": "rupaye",
    "रस": "rupaye",
    "आरएस": "rupaye",
    "कितना": "kitna",
    "कितने": "kitne",
    "पेट्रोल": "petrol",
    "डीजल": "diesel",
    "डीज़ल": "diesel",
    "तेल": "fuel",
    "टोल": "toll",
    "टूल": "toll",
    "फास्टैग": "toll",
    "रिपेयर": "repair",
    "मरम्मत": "repair",
    "पंक्चर": "puncture",
    "पंचर": "puncture",
    "पल्लेदारी": "palledari",
    "लोडिंग": "palledari",
    "डिटेंशन": "detention",
    "हॉल्ट": "detention",
    "हाल्ट": "detention",
    "हॉट": "detention",
    "वेट": "detention",
    "वेटेड": "detention",
    "वेटिंग": "detention",
    "घंटे": "ghante",
    "घंटा": "ghante",
    "हॉर्स": "ghante",
    "आवर्स": "ghante",
    "अवर्स": "ghante",
    "ऑर्स": "ghante",
    "रुका": "detention",
    "खड़ा": "detention",
    "डिलीवरी": "delivery",
    "माल": "maal",
    "उतर": "utar",
    "लुधियाना": "ludhiana",
    "भिवंडी": "bhiwandi",
    "सूरत": "surat",
    "जयपुर": "jaipur",
    "कानपुर": "kanpur",
    "दिल्ली": "delhi",
    "मुंबई": "mumbai",
    "पुणे": "pune",
    "अहमदाबाद": "ahmedabad",
    "नागपुर": "nagpur",
    "इंदौर": "indore",
    "गुरुग्राम": "gurugram",
    "गुड़गांव": "gurugram",
    "पानीपत": "panipat",
    "अंबाला": "ambala",
    "वापी": "vapi",
    "मुंद्रा": "mundra",
}

KNOWN_CITIES: list[str] = [
    "Ludhiana",
    "Bhiwandi",
    "Surat",
    "Jaipur",
    "Kanpur",
    "Delhi",
    "Mumbai",
    "Pune",
    "Ahmedabad",
    "Nagpur",
    "Indore",
    "Gurugram",
    "Panipat",
    "Ambala",
    "Vapi",
    "Mundra",
    "Kolkata",
    "Chennai",
    "Bengaluru",
    "Hyderabad",
    "Lucknow",
    "Varanasi",
    "Faridabad",
    "Ghaziabad",
    "Noida",
]


def format_inr(amount: int | float | None) -> str:
    """Format integer into Indian Rupee system (e.g. 125000 -> ₹1,25,000)."""
    if amount is None:
        return "₹0"
    n = int(round(amount))
    sign = "-" if n < 0 else ""
    s = str(abs(n))
    if len(s) <= 3:
        return f"{sign}₹{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return f"{sign}₹{','.join(groups)},{last3}"


def _get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    """Create SQLite tables and seed 2 realistic Indian trucking entries ONLY on brand-new DB."""
    t0 = time.perf_counter()
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL,
                price INTEGER,
                keyword TEXT NOT NULL,
                warehouse TEXT,
                detention_hours REAL,
                delivery_status TEXT,
                raw_transcript TEXT NOT NULL,
                engine_mode TEXT NOT NULL,
                latency_ms INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        cur = conn.execute("SELECT value FROM ledger_meta WHERE key = 'seeded_initial'")
        already_seeded = cur.fetchone() is not None
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM ledger_entries").fetchone()
        existing_count = int(count_row["cnt"]) if count_row else 0

        if not already_seeded and existing_count == 0:
            _insert_seed_rows(conn)
            conn.execute(
                "INSERT OR REPLACE INTO ledger_meta (key, value) VALUES ('seeded_initial', '1')"
            )
            conn.commit()
            latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            emit_log(
                stage="LEDGER_DB",
                message=(
                    "Initialized ./data/ledger.db and seeded 2 sample Indian fleet entries "
                    "(Bhiwandi Diesel ₹4,200 + Jaipur Toll ₹850)."
                ),
                level="SUCCESS",
                latency_ms=latency_ms,
                meta={"db_path": str(DB_PATH), "seeded": 2},
            )
        else:
            conn.commit()
            latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            emit_log(
                stage="LEDGER_DB",
                message=f"Connected to ./data/ledger.db ({existing_count} trip entries ready).",
                level="INFO",
                latency_ms=latency_ms,
                meta={"db_path": str(DB_PATH), "entries": existing_count},
            )


def _insert_seed_rows(conn: sqlite3.Connection) -> None:
    now_iso = datetime.now().isoformat(timespec="seconds")
    seeds = [
        (
            "diesel",
            4200,
            json.dumps(["diesel", "tel", "naka", "kaanta parchi"]),
            "Bhiwandi",
            1.5,
            "In Transit",
            "Bhiwandi naka par dedh ghanta laga aur 4200 ka diesel dalwaya",
            "Zero-Key Local Mode",
            3,
            now_iso,
        ),
        (
            "toll",
            850,
            json.dumps(["toll", "fastag", "maal utar gaya"]),
            "Jaipur",
            0.0,
            "Delivered",
            "Jaipur highway toll 850 kata aur godown par maal utar gaya",
            "Zero-Key Local Mode",
            2,
            now_iso,
        ),
    ]
    conn.executemany(
        """
        INSERT INTO ledger_entries (
            asset, price, keyword, warehouse, detention_hours,
            delivery_status, raw_transcript, engine_mode, latency_ms, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        seeds,
    )


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    raw_kw = d.get("keyword") or "[]"
    try:
        d["keyword"] = json.loads(raw_kw) if isinstance(raw_kw, str) else list(raw_kw)
    except Exception:
        d["keyword"] = [str(raw_kw)]
    return d


async def sync_entry_to_supabase(entry: dict[str, Any]) -> bool:
    """Optionally mirror confirmed SQLite ledger entry to Supabase REST if configured."""
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_key = os.getenv("SUPABASE_KEY", "").strip()
    if not supabase_url or not supabase_key:
        return False

    t0 = time.perf_counter()
    endpoint = f"{supabase_url}/rest/v1/ledger_entries"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    payload = {
        "asset": entry["asset"],
        "price": entry["price"],
        "keyword": entry["keyword"],
        "warehouse": entry["warehouse"],
        "detention_hours": entry["detention_hours"],
        "delivery_status": entry["delivery_status"],
        "raw_transcript": entry["raw_transcript"],
        "engine_mode": entry["engine_mode"],
        "latency_ms": entry["latency_ms"],
        "created_at": entry["created_at"],
    }
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            resp.raise_for_status()
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="LEDGER_DB",
            message=f"Synced entry #{entry['id']} to Supabase Cloud REST.",
            level="SUCCESS",
            latency_ms=lat,
        )
        return True
    except Exception as exc:
        lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
        emit_log(
            stage="LEDGER_DB",
            message=f"Supabase sync skipped/fallback (local SQLite safe): {exc}",
            level="WARN",
            latency_ms=lat,
        )
        return False


async def insert_ledger_entry(
    asset: str,
    price: int | None,
    keyword: list[str],
    warehouse: str | None,
    detention_hours: float | None,
    delivery_status: str | None,
    raw_transcript: str,
    engine_mode: str,
    pipeline_latency_ms: int = 1,
) -> dict[str, Any]:
    """Persist confirmed trip/expense entry to SQLite and optionally mirror to Supabase."""
    t0 = time.perf_counter()
    created_at = datetime.now().isoformat(timespec="seconds")
    kw_json = json.dumps(keyword or [], ensure_ascii=False)

    with _get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO ledger_entries (
                asset, price, keyword, warehouse, detention_hours,
                delivery_status, raw_transcript, engine_mode, latency_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset or "expense",
                price,
                kw_json,
                warehouse,
                detention_hours,
                delivery_status,
                raw_transcript,
                engine_mode,
                pipeline_latency_ms,
                created_at,
            ),
        )
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM ledger_entries WHERE id = ?", (new_id,)).fetchone()
        conn.commit()

    entry = _row_to_dict(row)
    db_latency = max(1, int(round((time.perf_counter() - t0) * 1000)))

    emit_log(
        stage="LEDGER_DB",
        message=(
            f"COMMITTED Entry #{entry['id']}: asset={entry['asset']}, "
            f"price={format_inr(entry['price']) if entry['price'] is not None else '—'}, "
            f"warehouse={entry['warehouse'] or '—'}, "
            f"detention={entry['detention_hours'] or 0}h, "
            f"status={entry['delivery_status'] or '—'}"
        ),
        level="SUCCESS",
        latency_ms=db_latency,
        meta={"entry_id": entry["id"], "asset": entry["asset"], "price": entry["price"]},
    )

    await sync_entry_to_supabase(entry)
    return entry


def get_ledger_data(limit: int = 100) -> dict[str, Any]:
    """Fetch recent ledger entries and aggregate KPI metrics for Driver & Owner views."""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ledger_entries ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

        agg = conn.execute(
            """
            SELECT
                COALESCE(SUM(price), 0) AS total_expense,
                COALESCE(SUM(detention_hours), 0) AS total_detention,
                SUM(CASE WHEN LOWER(COALESCE(delivery_status, '')) = 'delivered' THEN 1 ELSE 0 END) AS delivered_count,
                COUNT(*) AS total_entries
            FROM ledger_entries
            """
        ).fetchone()

        cat_rows = conn.execute(
            """
            SELECT asset, COALESCE(SUM(price), 0) AS total_inr, COUNT(*) AS cnt
            FROM ledger_entries
            GROUP BY asset
            ORDER BY total_inr DESC
            """
        ).fetchall()

    entries = [_row_to_dict(r) for r in rows]
    total_det = round(float(agg["total_detention"] or 0.0), 2)
    if total_det.is_integer():
        total_det = int(total_det)

    by_asset = {
        r["asset"]: {"total_inr": int(r["total_inr"] or 0), "count": int(r["cnt"] or 0)}
        for r in cat_rows
    }

    return {
        "entries": entries,
        "kpis": {
            "total_expense_inr": int(agg["total_expense"] or 0),
            "total_expense_formatted": format_inr(int(agg["total_expense"] or 0)),
            "total_detention_hours": total_det,
            "deliveries_completed": int(agg["delivered_count"] or 0),
            "total_entries": int(agg["total_entries"] or 0),
            "by_asset": by_asset,
        },
    }


def clear_or_reset_ledger(reseed: bool = False) -> dict[str, Any]:
    """Clear all entries (or reset to initial 2 demo seed entries)."""
    t0 = time.perf_counter()
    with _get_conn() as conn:
        conn.execute("DELETE FROM ledger_entries")
        if reseed:
            _insert_seed_rows(conn)
        conn.commit()
    lat = max(1, int(round((time.perf_counter() - t0) * 1000)))
    action_msg = "Reset ledger to 2 demo seed entries." if reseed else "Cleared all ledger entries."
    emit_log("LEDGER_DB", action_msg, level="WARN", latency_ms=lat, meta={"reseed": reseed})
    return get_ledger_data()


def _normalize_query(query: str) -> str:
    q = (query or "").lower().strip()
    for dev, rom in sorted(_RETRIEVAL_DEVANAGARI_MAP.items(), key=lambda kv: len(kv[0]), reverse=True):
        q = re.sub(rf"(?<![\u0900-\u097F]){re.escape(dev)}(?![\u0900-\u097F])", f" {rom} ", q)
    return " ".join(q.split())


def retrieve_from_ledger(query: str) -> dict[str, Any]:
    """
    Voice Retrieval Engine ("Retrieve if needed") for Fleet Owners:
    Parses Hinglish/Hindi owner questions against SQLite metadata & tags,
    returning structured totals AND a crisp Hindi TTS response.
    """
    t0 = time.perf_counter()
    norm_q = _normalize_query(query)

    with _get_conn() as conn:
        all_rows = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM ledger_entries ORDER BY id DESC"
        ).fetchall()]

    # Filter for today if 'aaj'/'today' mentioned AND today has rows
    today_prefix = datetime.now().strftime("%Y-%m-%d")
    wants_today = any(tok in norm_q.split() for tok in ("aaj", "today"))
    today_rows = [r for r in all_rows if str(r.get("created_at", "")).startswith(today_prefix)]
    working_rows = today_rows if (wants_today and today_rows) else all_rows
    time_label_hi = "Aaj " if (wants_today and today_rows) else "Abhi tak "

    # Detect warehouses mentioned in query (from KNOWN_CITIES or DB warehouses)
    db_warehouses = {
        str(r["warehouse"]).strip()
        for r in all_rows
        if r.get("warehouse") and str(r["warehouse"]).strip()
    }
    candidate_cities = set(KNOWN_CITIES) | db_warehouses
    matched_city: str | None = None
    for city in candidate_cities:
        if city.lower() in norm_q:
            matched_city = city
            break

    # Detect requested asset categories
    asset_aliases: dict[str, list[str]] = {
        "petrol": ["petrol", "cng"],
        "diesel": ["diesel", "tel"],
        "toll": ["toll", "tool", "fastag", "naka"],
        "repair": ["repair", "mistri", "mechanic", "service", "marammat"],
        "puncture": ["puncture", "tyre"],
        "palledari": ["palledari", "loading", "unloading", "labour", "hammali"],
        "dhaba_food": ["dhaba", "khana", "food", "chai"],
    }
    matched_assets: list[str] = []
    if "fuel" in norm_q.split():
        matched_assets.extend(["petrol", "diesel"])
    for canonical, aliases in asset_aliases.items():
        if any(a in norm_q.split() or a in norm_q for a in aliases):
            if canonical not in matched_assets:
                matched_assets.append(canonical)

    asks_detention = any(
        w in norm_q for w in ("detention", "ghante", "ghanta", "hours", "ruka", "waiting", "khada")
    )
    asks_delivery = any(
        w in norm_q for w in ("delivery", "deliveries", "delivered", "utar", "unload", "maal")
    )

    intent = "TOTAL_EXPENSE"
    matched_entries: list[dict[str, Any]] = working_rows
    answer_hindi = ""
    metrics: dict[str, Any] = {}

    # Case 1: City / Warehouse specific query (e.g., "Ludhiana mein kitne ghante detention hua?")
    if matched_city:
        city_rows = [
            r for r in all_rows
            if r.get("warehouse") and matched_city.lower() in str(r["warehouse"]).lower()
        ]
        matched_entries = city_rows
        city_det = round(sum(float(r.get("detention_hours") or 0) for r in city_rows), 2)
        if isinstance(city_det, float) and city_det.is_integer():
            city_det = int(city_det)
        city_spend = sum(int(r.get("price") or 0) for r in city_rows)

        if asks_detention:
            intent = "WAREHOUSE_DETENTION"
            if not city_rows or city_det == 0:
                answer_hindi = f"{matched_city} mein abhi koi detention darj nahi hua hai."
            else:
                answer_hindi = (
                    f"{matched_city} mein kul {city_det} ghante detention hua hai "
                    f"({len(city_rows)} entry, kharcha {format_inr(city_spend)})."
                )
        else:
            intent = "WAREHOUSE_SUMMARY"
            if not city_rows:
                answer_hindi = f"{matched_city} ke liye ledger mein abhi koi entry nahi hai."
            else:
                answer_hindi = (
                    f"{matched_city} mein kul kharcha {format_inr(city_spend)} aur "
                    f"detention {city_det} ghante raha ({len(city_rows)} entries)."
                )
        metrics = {
            "warehouse": matched_city,
            "detention_hours": city_det,
            "amount_inr": city_spend,
            "entry_count": len(city_rows),
        }

    # Case 2: Specific Asset / Fuel Expense query (e.g., "Aaj petrol ya diesel par kitna kharch hua?")
    elif matched_assets:
        intent = "ASSET_EXPENSE"
        asset_rows = [r for r in working_rows if str(r.get("asset", "")).lower() in matched_assets]
        matched_entries = asset_rows
        total_amt = sum(int(r.get("price") or 0) for r in asset_rows)
        breakdown = {
            a: sum(int(r.get("price") or 0) for r in asset_rows if str(r.get("asset", "")).lower() == a)
            for a in matched_assets
        }
        asset_label = " aur ".join(a.capitalize() for a in matched_assets)
        if not asset_rows or total_amt == 0:
            answer_hindi = f"{time_label_hi}{asset_label} par koi kharcha darj nahi hai."
        else:
            parts = [f"{k.capitalize()} {format_inr(v)}" for k, v in breakdown.items() if v > 0]
            detail_str = f" ({', '.join(parts)})" if len(parts) > 1 else ""
            answer_hindi = (
                f"{time_label_hi}{asset_label} par kul {format_inr(total_amt)} kharch hue hain"
                f"{detail_str}, kul {len(asset_rows)} entries mein."
            )
        metrics = {
            "assets": matched_assets,
            "amount_inr": total_amt,
            "entry_count": len(asset_rows),
            "breakdown": breakdown,
        }

    # Case 3: Overall Detention query
    elif asks_detention:
        intent = "TOTAL_DETENTION"
        det_rows = [r for r in working_rows if float(r.get("detention_hours") or 0) > 0]
        matched_entries = det_rows
        total_det = round(sum(float(r.get("detention_hours") or 0) for r in det_rows), 2)
        if isinstance(total_det, float) and total_det.is_integer():
            total_det = int(total_det)
        locs = sorted({str(r["warehouse"]) for r in det_rows if r.get("warehouse")})
        loc_str = f" ({', '.join(locs)})" if locs else ""
        answer_hindi = (
            f"{time_label_hi}kul {total_det} ghante detention hua hai{loc_str}."
            if total_det > 0
            else f"{time_label_hi}koi detention darj nahi hai."
        )
        metrics = {
            "detention_hours": total_det,
            "warehouses": locs,
            "entry_count": len(det_rows),
        }

    # Case 4: Delivery status query
    elif asks_delivery:
        intent = "DELIVERY_SUMMARY"
        deliv_rows = [
            r for r in working_rows
            if str(r.get("delivery_status") or "").lower() == "delivered"
        ]
        matched_entries = deliv_rows
        locs = sorted({str(r["warehouse"]) for r in deliv_rows if r.get("warehouse")})
        loc_str = f" ({', '.join(locs)})" if locs else ""
        answer_hindi = (
            f"{time_label_hi}kul {len(deliv_rows)} deliveries safaltapoorvak poori hui hain{loc_str}."
        )
        metrics = {
            "deliveries_completed": len(deliv_rows),
            "warehouses": locs,
            "entry_count": len(deliv_rows),
        }

    # Case 5: Total Expense / Complete Fleet Summary ("Total kharcha batao")
    else:
        intent = "TOTAL_EXPENSE"
        total_amt = sum(int(r.get("price") or 0) for r in working_rows)
        total_det = round(sum(float(r.get("detention_hours") or 0) for r in working_rows), 2)
        if isinstance(total_det, float) and total_det.is_integer():
            total_det = int(total_det)
        deliv_cnt = sum(
            1 for r in working_rows if str(r.get("delivery_status") or "").lower() == "delivered"
        )
        answer_hindi = (
            f"{time_label_hi}kul kharcha {format_inr(total_amt)} hua hai, "
            f"kul detention {total_det} ghante hai, aur {deliv_cnt} deliveries poori hui hain."
        )
        metrics = {
            "amount_inr": total_amt,
            "detention_hours": total_det,
            "deliveries_completed": deliv_cnt,
            "entry_count": len(working_rows),
        }

    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    emit_log(
        stage="RETRIEVAL",
        message=f"Owner Query [{intent}] '{query}' -> {answer_hindi}",
        level="SUCCESS",
        latency_ms=latency_ms,
        meta={"intent": intent, "metrics": metrics},
    )
    emit_log(
        stage="TTS_OUT",
        message=f"Speaking Retrieval Answer: '{answer_hindi}'",
        level="INFO",
        latency_ms=1,
        meta={"tts": answer_hindi},
    )

    return {
        "query": query,
        "intent": intent,
        "answer_hindi": answer_hindi,
        "metrics": metrics,
        "matched_entries": matched_entries[:10],
        "latency_ms": latency_ms,
    }
