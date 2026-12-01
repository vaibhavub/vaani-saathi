# Vaani Saathi

A voice-first ordering assistant that helps farmers and elderly customers place orders in **Kannada** and **Hindi** just by speaking.

## Project Structure

- `backend/main.py` — FastAPI server + SQLite database (`vaani_saathi.db`) + Sarvam AI TTS & STT
- `backend/mock_call.py` — Sends 3 sample orders (Kannada, Hindi, medicine) for testing without a phone call
- `backend/static/index.html` — Live auto-refreshing order dashboard (`GET /`)
- `backend/static/voice.html` — Backup browser microphone demo (`GET /voice`)
- `.env` — Stores your `SARVAM_API_KEY` (never commit this file)

## 1. Install Dependencies

```bash
pip install -r requirements.txt
```

Make sure `.env` exists in the project root with:

```env
SARVAM_API_KEY=your_sarvam_api_key_here
WEBHOOK_SECRET=your_random_webhook_secret_here
```

## 2. Run the Server

Start FastAPI on port `8000`:

```bash
uvicorn backend.main:app --reload
```

Then open in your browser:
- **Live Dashboard:** http://127.0.0.1:8000/
- **Backup Voice Demo:** http://127.0.0.1:8000/voice
- **Health Check:** http://127.0.0.1:8000/health

## 3. Test With Mock Orders

In a second terminal (while the server is running):

```bash
python backend/mock_call.py
```

## 4. Bolna Webhook URL Format

Expose your local port `8000` publicly (for example using `ngrok http 8000`), then configure Bolna's custom function / webhook to send a `POST` request to:

```text
https://<your-public-ngrok-domain>/order
```

Add the webhook secret header in Bolna's custom function headers (matching `WEBHOOK_SECRET` in `.env`):

```text
X-Webhook-Secret: <your WEBHOOK_SECRET from .env>
```
(Alternatively, `Authorization: Bearer <your WEBHOOK_SECRET>` is also accepted.)

Expected JSON payload from Bolna:

```json
{
  "customer_name": "Basavaraj Patil",
  "item": "DAP Fertilizer (50kg bag)",
  "quantity": "3",
  "village": "Hubballi",
  "delivery_date": "Tomorrow morning",
  "language": "kn"
}
```

## API Endpoints

- `GET /` — Live order dashboard (auto-refreshes every 3 seconds)
- `GET /voice` — Backup browser voice ordering page
- `GET /health` — Returns `{"status": "ok"}`
- `POST /order` — Saves an incoming order from Bolna, logs the request body, and builds a Kannada/Hindi confirmation message
- `GET /orders` — Returns all orders, newest first
- `GET /order/{id}/audio` — Generates and streams the Kannada/Hindi confirmation as WAV audio using Sarvam TTS (`bulbul:v3`)
- `POST /voice-chat` — Transcribes uploaded speech with Sarvam STT (`saaras:v4`), extracts order fields, saves to SQLite, and returns spoken WAV confirmation
