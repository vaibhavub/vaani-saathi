"""Vaani Saathi backend: FastAPI + SQLite + Sarvam AI voice helpers."""

import base64
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sarvamai import SarvamAI

# Store the SQLite database file in the project root folder
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "vaani_saathi.db"

# Load environment variables from .env (never print or hardcode secrets)
load_dotenv(BASE_DIR / ".env")

app = FastAPI(title="Vaani Saathi API")

# Enable CORS so the dashboard and Bolna/browsers can call this API easily
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db_connection() -> sqlite3.Connection:
    """Open a SQLite connection that returns rows as dictionaries."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the orders table and add any newer columns if upgrading."""
    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                item TEXT NOT NULL,
                quantity TEXT NOT NULL,
                village TEXT NOT NULL DEFAULT '',
                delivery_date TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT 'kn',
                status TEXT NOT NULL DEFAULT 'confirmed',
                confirmation_text TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()
        }
        if "confirmation_text" not in columns:
            conn.execute(
                "ALTER TABLE orders ADD COLUMN confirmation_text TEXT NOT NULL DEFAULT ''"
            )
        conn.commit()


# Initialize the database when the app starts
init_db()


class OrderCreate(BaseModel):
    """Schema for incoming orders from Bolna or the test script."""

    customer_name: Optional[str] = Field(default="Customer")
    item: Optional[str] = Field(default="General item")
    # Accept quantity as string, int, or float (voice agents often send strings like "2 bags")
    quantity: Optional[Any] = Field(default="1")
    village: Optional[str] = Field(default="")
    delivery_date: Optional[str] = Field(default="")
    language: Optional[str] = Field(default="kn")


def normalize_language(raw_lang: Optional[str]) -> str:
    """Normalize language codes like 'kn-IN' or 'Kannada' into 'kn' or 'hi'."""
    value = (raw_lang or "kn").strip().lower()
    if value.startswith("hi") or "hindi" in value:
        return "hi"
    return "kn"


def to_sarvam_language_code(lang: str) -> str:
    """Convert short language ('kn'/'hi') to Sarvam BCP-47 code."""
    return "hi-IN" if lang == "hi" else "kn-IN"


def build_confirmation_text(
    customer_name: str,
    item: str,
    quantity: str,
    village: str,
    delivery_date: str,
    language: str,
) -> str:
    """Generate a short, friendly order confirmation in Kannada or Hindi."""
    if language == "hi":
        where = f" गाँव {village} में" if village else ""
        when = f" डिलीवरी: {delivery_date}।" if delivery_date else ""
        return (
            f"नमस्ते {customer_name}, आपका {quantity} {item} का ऑर्डर"
            f"{where} कन्फर्म हो गया है।{when} धन्यवाद!"
        )

    where = f" {village} ಗ್ರಾಮಕ್ಕೆ" if village else ""
    when = f" ವಿತರಣೆ: {delivery_date}." if delivery_date else ""
    return (
        f"ನಮಸ್ಕಾರ {customer_name}, ನಿಮ್ಮ {quantity} {item} ಆರ್ಡರ್"
        f"{where} ದೃಢಪಟ್ಟಿದೆ.{when} ಧನ್ಯವಾದಗಳು!"
    )


_sarvam_client: Optional[SarvamAI] = None


def get_sarvam_client() -> SarvamAI:
    """Return a shared SarvamAI client using SARVAM_API_KEY from .env."""
    global _sarvam_client
    if _sarvam_client is None:
        api_key = os.getenv("SARVAM_API_KEY")
        if not api_key:
            raise HTTPException(
                status_code=500,
                detail="SARVAM_API_KEY is missing in .env.",
            )
        _sarvam_client = SarvamAI(api_subscription_key=api_key)
    return _sarvam_client


def decode_tts_audios_to_wav(audios: list[str]) -> bytes:
    """Combine base64 WAV chunks returned by Sarvam TTS into a single WAV byte buffer."""
    combined = b""
    for index, chunk in enumerate(audios):
        chunk_bytes = base64.b64decode(chunk)
        if index == 0:
            combined = chunk_bytes
        else:
            data_pos = chunk_bytes.find(b"data")
            if data_pos != -1:
                combined += chunk_bytes[data_pos + 8 :]

    if len(audios) > 1 and combined:
        total_size = len(combined) - 8
        combined = combined[:4] + total_size.to_bytes(4, "little") + combined[8:]
        data_pos = combined.find(b"data")
        if data_pos != -1:
            data_size = len(combined) - data_pos - 8
            combined = (
                combined[: data_pos + 4]
                + data_size.to_bytes(4, "little")
                + combined[data_pos + 8 :]
            )
    return combined


def synthesize_tts_wav(text: str, language: str) -> bytes:
    """Call Sarvam AI TTS (bulbul:v3, speaker shubh) and return WAV bytes."""
    client = get_sarvam_client()
    response = client.text_to_speech.convert(
        text=text,
        language_code=to_sarvam_language_code(language),
        model="bulbul:v3",
        speaker="shubh",
    )
    if not response.audios:
        raise HTTPException(status_code=502, detail="Sarvam TTS returned empty audio.")
    return decode_tts_audios_to_wav(response.audios)


def map_mime_to_audio_meta(content_type: str) -> tuple[str, str]:
    """Return (filename, input_audio_codec) for Sarvam speech_to_text.transcribe."""
    mime = (content_type or "audio/webm").split(";")[0].strip().lower()
    mapping = {
        "audio/wav": ("speech.wav", "wav"),
        "audio/x-wav": ("speech.wav", "x-wav"),
        "audio/wave": ("speech.wav", "wave"),
        "audio/webm": ("speech.webm", "webm"),
        "audio/ogg": ("speech.ogg", "ogg"),
        "audio/opus": ("speech.opus", "opus"),
        "audio/mp4": ("speech.mp4", "mp4"),
        "audio/x-m4a": ("speech.m4a", "x-m4a"),
        "audio/mpeg": ("speech.mp3", "mp3"),
        "audio/mp3": ("speech.mp3", "mp3"),
    }
    return mapping.get(mime, ("speech.webm", "webm"))


def detect_language_from_text(text: str, fallback: str = "kn") -> str:
    """Detect Kannada vs Hindi script characters if STT did not return a language code."""
    if any("\u0900" <= ch <= "\u097F" for ch in text):
        return "hi"
    if any("\u0C80" <= ch <= "\u0CFF" for ch in text):
        return "kn"
    return fallback


def extract_order_from_transcript(transcript: str, language: str) -> OrderCreate:
    """Use Sarvam chat completion to extract order fields, with a simple regex fallback."""
    try:
        client = get_sarvam_client()
        prompt = (
            "Extract order details from this spoken customer message into JSON with keys: "
            "customer_name, item, quantity, village, delivery_date, language ('kn' or 'hi'). "
            "If a field is not mentioned, use sensible defaults: customer_name='Voice Customer', "
            "item='General item', quantity='1', village='', delivery_date='Today'. "
            f"Message ({language}): {transcript}"
        )
        chat_res = client.chat.completions(
            model="sarvam-105b",
            messages=[
                {
                    "role": "system",
                    "content": "Return only valid JSON with keys: customer_name, item, quantity, village, delivery_date, language.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            reasoning_effort="low",
            max_tokens=200,
            response_format={"type": "json_object"},
            request_options={"timeout_in_seconds": 20},
        )
        raw_json = chat_res.choices[0].message.content or "{}"
        parsed = json.loads(raw_json)
        return OrderCreate(
            customer_name=parsed.get("customer_name") or "Voice Customer",
            item=parsed.get("item") or transcript[:80],
            quantity=parsed.get("quantity") or "1",
            village=parsed.get("village") or "",
            delivery_date=parsed.get("delivery_date") or "Today",
            language=normalize_language(parsed.get("language") or language),
        )
    except Exception as exc:
        print(f"[VOICE EXTRACTION FALLBACK] Reason: {exc}")
        qty_match = re.search(r"(\d+\s*(?:bags?|kg|kilo|packets?|strips?|bottles?)?)", transcript, re.I)
        return OrderCreate(
            customer_name="Voice Customer",
            item=transcript[:80] or "General item",
            quantity=qty_match.group(1).strip() if qty_match else "1",
            village="",
            delivery_date="Today",
            language=language,
        )


def save_order_to_db(order: OrderCreate) -> dict[str, Any]:
    """Normalize fields, generate confirmation text, save to SQLite, and return result."""
    customer_name = (order.customer_name or "Customer").strip() or "Customer"
    item = (order.item or "General item").strip() or "General item"
    quantity = str(order.quantity).strip() if order.quantity is not None else "1"
    if not quantity:
        quantity = "1"
    village = (order.village or "").strip()
    delivery_date = (order.delivery_date or "").strip()
    language = normalize_language(order.language)
    status = "confirmed"
    confirmation_text = build_confirmation_text(
        customer_name=customer_name,
        item=item,
        quantity=quantity,
        village=village,
        delivery_date=delivery_date,
        language=language,
    )
    created_at = datetime.now(timezone.utc).isoformat()

    with get_db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO orders (
                customer_name, item, quantity, village,
                delivery_date, language, status, confirmation_text, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_name,
                item,
                quantity,
                village,
                delivery_date,
                language,
                status,
                confirmation_text,
                created_at,
            ),
        )
        conn.commit()
        order_id = cursor.lastrowid

    print(f"[CONFIRMATION #{order_id} ({language})]: {confirmation_text}")

    return {
        "order_id": order_id,
        "order": {
            "id": order_id,
            "customer_name": customer_name,
            "item": item,
            "quantity": quantity,
            "village": village,
            "delivery_date": delivery_date,
            "language": language,
            "status": status,
            "confirmation_text": confirmation_text,
            "created_at": created_at,
        },
        "confirmation_text": confirmation_text,
    }


@app.middleware("http")
async def log_incoming_requests(request: Request, call_next):
    """Log every incoming JSON/text request body to the console for easy debugging."""
    content_type = request.headers.get("content-type", "")
    if request.method in {"POST", "PUT", "PATCH"}:
        if "multipart/form-data" in content_type or content_type.startswith("audio/"):
            print(f"[INCOMING {request.method} {request.url.path}] Content-Type: {content_type}")
        elif request.url.path != "/voice-chat":
            body_bytes = await request.body()
            body_text = body_bytes.decode("utf-8", errors="replace").strip()
            print(f"[INCOMING {request.method} {request.url.path}] Body: {body_text or '<empty>'}")
    return await call_next(request)


@app.get("/", response_class=HTMLResponse)
def dashboard():
    """Serve the live orders dashboard HTML page."""
    dashboard_path = Path(__file__).resolve().parent / "dashboard.html"
    return HTMLResponse(content=dashboard_path.read_text(encoding="utf-8"))


@app.get("/voice", response_class=HTMLResponse)
def voice_demo_page():
    """Serve the backup web voice demo page."""
    voice_path = Path(__file__).resolve().parent / "voice.html"
    return HTMLResponse(content=voice_path.read_text(encoding="utf-8"))


@app.get("/health")
def health_check():
    """Simple health check endpoint."""
    return {"status": "ok"}


def verify_webhook_secret(
    x_webhook_secret: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Verify the shared webhook secret via X-Webhook-Secret or Authorization: Bearer."""
    expected_secret = os.getenv("WEBHOOK_SECRET")
    if not expected_secret:
        raise HTTPException(
            status_code=500,
            detail="Webhook authentication is not configured on the server.",
        )

    provided_secret = x_webhook_secret
    if not provided_secret and authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            provided_secret = token

    if not provided_secret or not secrets.compare_digest(provided_secret, expected_secret):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: invalid or missing webhook secret.",
        )


@app.post("/order", dependencies=[Depends(verify_webhook_secret)])
def create_order(order: OrderCreate):
    """Validate and save a new order into SQLite."""
    saved = save_order_to_db(order)
    return {
        "success": True,
        "order_id": saved["order_id"],
        "message": f"Order #{saved['order_id']} confirmed for {saved['order']['customer_name']}.",
        "confirmation_text": saved["confirmation_text"],
    }


@app.post("/voice-chat")
async def voice_chat(
    request: Request,
    language: str = Query(default="auto"),
):
    """Receive recorded audio, transcribe with Sarvam STT, save order, and reply with TTS audio."""
    content_type = request.headers.get("content-type", "audio/webm")
    if "application/json" in content_type.lower():
        payload = await request.json()
        audio_b64 = payload.get("audio_base64")
        if not audio_b64:
            raise HTTPException(status_code=400, detail="Missing audio_base64 in JSON.")
        audio_bytes = base64.b64decode(audio_b64)
        audio_mime = payload.get("mime_type", "audio/wav")
        language = payload.get("language", language)
    else:
        audio_bytes = await request.body()
        audio_mime = content_type

    if not audio_bytes:
        raise HTTPException(status_code=400, detail="No audio data received.")

    filename, codec = map_mime_to_audio_meta(audio_mime)
    stt_lang = "unknown" if language in {"auto", "", "unknown"} else language

    client = get_sarvam_client()
    stt_response = client.speech_to_text.transcribe(
        file=(filename, audio_bytes, audio_mime.split(";")[0].strip()),
        model="saaras:v4",
        mode="transcribe",
        language_code=stt_lang,
        input_audio_codec=codec,
    )

    transcript = (stt_response.transcript or "").strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="Could not hear any speech. Please try again.")

    detected_lang = normalize_language(
        stt_response.language_code or (language if language != "auto" else detect_language_from_text(transcript))
    )
    print(f"[VOICE TRANSCRIPT ({detected_lang})]: {transcript}")

    extracted_order = extract_order_from_transcript(transcript, detected_lang)
    saved = save_order_to_db(extracted_order)
    reply_text = saved["confirmation_text"]
    reply_wav = synthesize_tts_wav(reply_text, saved["order"]["language"])

    return {
        "success": True,
        "transcript": transcript,
        "order_id": saved["order_id"],
        "order": saved["order"],
        "reply_text": reply_text,
        "audio_base64": base64.b64encode(reply_wav).decode("ascii"),
    }


@app.get("/orders")
def list_orders():
    """Return all orders, newest first."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return [dict(row) for row in rows]


@app.get("/order/{order_id}/audio")
def get_order_confirmation_audio(order_id: int):
    """Generate and stream the order confirmation message as WAV audio using Sarvam TTS."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Order not found.")

    order = dict(row)
    confirmation_text = order.get("confirmation_text") or build_confirmation_text(
        customer_name=order["customer_name"],
        item=order["item"],
        quantity=order["quantity"],
        village=order["village"],
        delivery_date=order["delivery_date"],
        language=order["language"],
    )
    wav_bytes = synthesize_tts_wav(confirmation_text, order["language"])
    return Response(content=wav_bytes, media_type="audio/wav")
