import base64
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from sarvamai import SarvamAI

# Load environment variables from .env (keeps API keys out of code)
load_dotenv()

# Store the SQLite database inside the project folder
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "vaani_saathi.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Vaani Saathi API")

# Allow browser pages and external tools (like Bolna) to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database with dict-like rows."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the orders table if it does not already exist, and migrate new columns."""
    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                item TEXT NOT NULL,
                quantity TEXT NOT NULL,
                village TEXT,
                delivery_date TEXT,
                language TEXT NOT NULL DEFAULT 'kn',
                status TEXT NOT NULL DEFAULT 'confirmed',
                confirmation_text TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        # Safely add confirmation_text if the DB was created in an earlier phase
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
        if "confirmation_text" not in columns:
            conn.execute("ALTER TABLE orders ADD COLUMN confirmation_text TEXT")
        conn.commit()


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def normalize_language(value: Any) -> str:
    """Convert common language values into 'kn' (Kannada) or 'hi' (Hindi)."""
    if not value:
        return "kn"
    text = str(value).strip().lower()
    if text in {"hi", "hi-in", "hindi"}:
        return "hi"
    if text in {"kn", "kn-in", "kannada"}:
        return "kn"
    return text[:2] if len(text) >= 2 else "kn"


def to_sarvam_language_code(language: str) -> str:
    """Map short language code ('kn'/'hi') to Sarvam AI's BCP-47 tag."""
    return "hi-IN" if normalize_language(language) == "hi" else "kn-IN"


def build_confirmation_text(
    customer_name: str,
    item: str,
    quantity: str,
    village: str,
    delivery_date: str,
    language: str,
) -> str:
    """Generate a short, friendly confirmation message in Kannada or Hindi."""
    lang = normalize_language(language)
    if lang == "hi":
        return (
            f"नमस्ते {customer_name} जी, आपका {quantity} {item} का ऑर्डर कन्फर्म हो गया है। "
            f"डिलीवरी {village} में {delivery_date} को होगी।"
        )
    return (
        f"ನಮಸ್ಕಾರ {customer_name} ಅವರೇ, ನಿಮ್ಮ {quantity} {item} ಆರ್ಡರ್ ದೃಢಪಟ್ಟಿದೆ. "
        f"{village} ಗೆ {delivery_date} ತಲುಪಿಸಲಾಗುತ್ತದೆ."
    )


def get_sarvam_client() -> SarvamAI:
    """Create a SarvamAI client from SARVAM_API_KEY without ever logging the key."""
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="SARVAM_API_KEY is missing from .env.",
        )
    return SarvamAI(api_subscription_key=api_key)


def synthesize_speech_wav(text: str, language: str) -> bytes:
    """Convert text to WAV audio bytes using Sarvam Bulbul v3."""
    client = get_sarvam_client()
    tts_response = client.text_to_speech.convert(
        text=text,
        model="bulbul:v3",
        speaker="shubh",
        language_code=to_sarvam_language_code(language),
    )

    chunks = tts_response.audios or []
    if not chunks:
        raise HTTPException(status_code=502, detail="Sarvam TTS returned empty audio.")

    combined = b""
    for idx, chunk_b64 in enumerate(chunks):
        chunk_bytes = base64.b64decode(chunk_b64)
        if idx == 0:
            combined = chunk_bytes
        else:
            data_pos = chunk_bytes.find(b"data")
            combined += chunk_bytes[data_pos + 8 :] if data_pos != -1 else chunk_bytes

    if len(chunks) > 1 and len(combined) > 8:
        total_size = len(combined) - 8
        combined = combined[:4] + total_size.to_bytes(4, "little") + combined[8:]
        data_pos = combined.find(b"data")
        if data_pos != -1:
            data_size = len(combined) - data_pos - 8
            combined = combined[: data_pos + 4] + data_size.to_bytes(4, "little") + combined[data_pos + 8 :]

    return combined


@app.get("/")
def dashboard() -> FileResponse:
    """Serve the live order dashboard."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/voice")
def voice_page() -> FileResponse:
    """Serve the backup web voice demo page."""
    return FileResponse(STATIC_DIR / "voice.html")


@app.get("/health")
def health() -> dict[str, str]:
    """Simple health check endpoint."""
    return {"status": "ok"}


def save_order_to_db(
    customer_name: str,
    item: str,
    quantity: str,
    village: str,
    delivery_date: str,
    language: str,
    status: str = "confirmed",
) -> dict[str, Any]:
    """Generate confirmation text, log it, and insert the order into SQLite."""
    lang = normalize_language(language)
    confirmation_text = build_confirmation_text(
        customer_name=customer_name,
        item=item,
        quantity=quantity,
        village=village,
        delivery_date=delivery_date,
        language=lang,
    )
    print("Confirmation message:", confirmation_text)

    created_at = datetime.now(timezone.utc).isoformat()

    with get_db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO orders (
                customer_name, item, quantity, village, delivery_date, language, status, confirmation_text, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_name,
                item,
                quantity,
                village,
                delivery_date,
                lang,
                status,
                confirmation_text,
                created_at,
            ),
        )
        conn.commit()
        order_id = cursor.lastrowid

    return {
        "id": order_id,
        "customer_name": customer_name,
        "item": item,
        "quantity": quantity,
        "village": village,
        "delivery_date": delivery_date,
        "language": lang,
        "status": status,
        "confirmation_text": confirmation_text,
        "created_at": created_at,
    }


def extract_order_from_transcript(transcript: str, language: str) -> dict[str, str]:
    """Extract structured order fields from spoken text using Sarvam Chat, with a simple fallback."""
    fallback = {
        "customer_name": "Voice Customer",
        "item": transcript.strip()[:120] or "General Order",
        "quantity": "1",
        "village": "Not provided",
        "delivery_date": "As soon as possible",
        "language": normalize_language(language),
    }

    if not transcript.strip():
        return fallback

    try:
        client = get_sarvam_client()
        prompt = (
            "Extract order details from this customer voice transcript (Kannada, Hindi, or English). "
            "Return ONLY a JSON object with keys: customer_name, item, quantity, village, delivery_date, language "
            "(where language is 'kn' or 'hi'). If any field is missing, use a short sensible default like "
            "'Voice Customer', '1', 'Not provided', or 'As soon as possible'.\n\n"
            f"Transcript: {transcript}"
        )
        chat_resp = client.chat.completions(
            model="sarvam-105b",
            messages=[
                {"role": "system", "content": "You extract shop orders into strict JSON."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=250,
            response_format={"type": "json_object"},
        )
        content = chat_resp.choices[0].message.content or "{}"
        parsed = json.loads(content)
        return {
            "customer_name": str(parsed.get("customer_name") or fallback["customer_name"]).strip(),
            "item": str(parsed.get("item") or fallback["item"]).strip(),
            "quantity": str(parsed.get("quantity") or fallback["quantity"]).strip(),
            "village": str(parsed.get("village") or fallback["village"]).strip(),
            "delivery_date": str(parsed.get("delivery_date") or fallback["delivery_date"]).strip(),
            "language": normalize_language(parsed.get("language") or language),
        }
    except Exception as exc:
        print("Order extraction fallback used:", exc)
        return fallback


def infer_audio_codec(filename: str, content_type: str) -> str:
    """Guess Sarvam input_audio_codec from uploaded filename or MIME type."""
    lower_name = (filename or "").lower()
    lower_type = (content_type or "").lower()
    if lower_name.endswith(".wav") or "wav" in lower_type:
        return "wav"
    if lower_name.endswith(".mp3") or "mpeg" in lower_type:
        return "mp3"
    if lower_name.endswith(".ogg") or "ogg" in lower_type:
        return "ogg"
    if lower_name.endswith(".m4a") or "mp4" in lower_type:
        return "mp4"
    return "webm"


def verify_webhook_secret(
    request: Request,
    x_webhook_secret: str = Header(default="")
) -> None:
    expected_secret = os.getenv("WEBHOOK_SECRET", "").strip()

    if not expected_secret:
        raise HTTPException(
            status_code=500,
            detail="Webhook secret is not configured on the server."
        )

    provided_secret = x_webhook_secret.strip()

    if not provided_secret:
        auth_header = request.headers.get("authorization", "").strip()

        if auth_header.lower().startswith("bearer "):
            provided_secret = auth_header[7:].strip()

    if not provided_secret or not hmac.compare_digest(
        provided_secret, expected_secret
    ):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: invalid or missing webhook secret."
        )


@app.post("/order", dependencies=[Depends(verify_webhook_secret)])
async def create_order(request: Request) -> dict[str, Any]:
    """Receive an order from Bolna or a test script and save it to SQLite."""

    # Read the body manually so an empty request gives a clear error
    body_bytes = await request.body()
    print("Incoming /order bytes:", len(body_bytes), body_bytes[:500])

    if not body_bytes:
        raise HTTPException(status_code=400, detail="Empty body received from caller")

    try:
        raw_body = json.loads(body_bytes)
    except Exception:
        raise HTTPException(status_code=400, detail="Body is not valid JSON")

    if not isinstance(raw_body, dict):
        raise HTTPException(status_code=400, detail="JSON body must be an object")
    
    # Extract fields forgivingly (convert numbers to strings, handle missing optional fields)
    customer_name = str(raw_body.get("customer_name") or "").strip() or "Unknown caller"
    item = str(raw_body.get("item") or "").strip()

    if not item:
        raise HTTPException(
            status_code=422,
            detail="'item' is required.",
        )

    raw_quantity = raw_body.get("quantity")
    quantity = str(raw_quantity).strip() if raw_quantity is not None and str(raw_quantity).strip() else "1"

    raw_village = raw_body.get("village")
    village = str(raw_village).strip() if raw_village is not None and str(raw_village).strip() else "Not provided"

    raw_delivery = raw_body.get("delivery_date")
    delivery_date = str(raw_delivery).strip() if raw_delivery is not None and str(raw_delivery).strip() else "As soon as possible"

    language = normalize_language(raw_body.get("language"))
    status = str(raw_body.get("status") or "confirmed").strip() or "confirmed"

    order = save_order_to_db(
        customer_name=customer_name,
        item=item,
        quantity=quantity,
        village=village,
        delivery_date=delivery_date,
        language=language,
        status=status,
    )

    return {
        "success": True,
        "order_id": order["id"],
        "message": f"Order #{order['id']} saved for {customer_name}.",
        "confirmation_text": order["confirmation_text"],
    }


@app.post("/voice-chat")
async def voice_chat(
    audio: UploadFile = File(...),
    language: str = Form("unknown"),
) -> dict[str, Any]:
    """Backup voice demo: STT (Saaras v4) -> extract order -> save DB -> TTS reply (Bulbul v3)."""
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    filename = audio.filename or "recording.webm"
    content_type = audio.content_type or "audio/webm"
    codec = infer_audio_codec(filename, content_type)

    # Map optional language hint ('kn'/'hi') to Sarvam STT language_code
    stt_lang_hint = "unknown"
    if language and language.lower() != "unknown":
        stt_lang_hint = to_sarvam_language_code(language)

    client = get_sarvam_client()
    stt_response = client.speech_to_text.transcribe(
        file=(filename, audio_bytes, content_type),
        model="saaras:v4",
        mode="transcribe",
        language_code=stt_lang_hint,
        input_audio_codec=codec,
    )

    transcript = (stt_response.transcript or "").strip()
    detected_lang = normalize_language(
        stt_response.language_code or (language if language != "unknown" else "kn")
    )
    print(f"Voice demo transcript ({detected_lang}):", transcript)

    if not transcript:
        raise HTTPException(
            status_code=422,
            detail="Could not understand speech from the audio. Please try speaking again.",
        )

    extracted = extract_order_from_transcript(transcript, detected_lang)
    order = save_order_to_db(**extracted)
    reply_wav = synthesize_speech_wav(order["confirmation_text"], order["language"])

    return {
        "success": True,
        "transcript": transcript,
        "order": order,
        "audio_base64": base64.b64encode(reply_wav).decode("ascii"),
    }


@app.get("/orders")
def list_orders() -> list[dict[str, Any]]:
    """Return all saved orders, newest first."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return [dict(row) for row in rows]


@app.get("/order/{order_id}/audio")
def get_order_audio(order_id: int) -> Response:
    """Return spoken confirmation audio (WAV) for an order using Sarvam TTS."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Order not found")

    order = dict(row)
    confirmation_text = order.get("confirmation_text") or build_confirmation_text(
        customer_name=order["customer_name"],
        item=order["item"],
        quantity=order["quantity"],
        village=order.get("village") or "Not provided",
        delivery_date=order.get("delivery_date") or "As soon as possible",
        language=order.get("language") or "kn",
    )

    wav_bytes = synthesize_speech_wav(confirmation_text, order.get("language") or "kn")
    return Response(content=wav_bytes, media_type="audio/wav")
@app.get("/dashboard")
def dashboard():
    return FileResponse(
        Path(__file__).parent / "dashboard.html"
    )
