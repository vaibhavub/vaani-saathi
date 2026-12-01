# Vaani Saathi

A voice-first local store ordering assistant that lets farmers and elderly customers place orders in **Kannada** and **Hindi** just by speaking.

## Features
- **FastAPI + SQLite backend** (`backend/main.py`) with automatic table setup (`vaani_saathi.db`)
- **Bolna webhook endpoint** (`POST /order`) with forgiving input validation and request logging
- **Live Orders Dashboard** (`GET /`) that auto-refreshes every 3 seconds with new-order highlights and language badges
- **Multilingual Confirmation & Audio** (`GET /order/{id}/audio`) powered by Sarvam AI TTS (`bulbul:v3`, speaker `shubh`)
- **Backup Web Voice Demo** (`GET /voice` + `POST /voice-chat`) powered by Sarvam AI STT (`saaras:v4`), order extraction (`sarvam-105b` with fallback), and TTS (`bulbul:v3`)

## Setup & Installation

1. Make sure your `.env` file in the project root contains your Sarvam API key and webhook secret:
   ```env
   SARVAM_API_KEY=your_key_here
   WEBHOOK_SECRET=your_webhook_secret_here
   ```
2. Install the Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Run the Server

Start the FastAPI server on port `8000`:

```bash
uvicorn backend.main:app --reload
```

Then open in your browser:
- **Live Dashboard:** `http://127.0.0.1:8000/`
- **Web Voice Demo:** `http://127.0.0.1:8000/voice`
- **Health Check:** `http://127.0.0.1:8000/health`

## Test Without a Phone Call

With the server running in one terminal, open a second terminal and run:

```bash
python backend/mock_call.py
```

This sends 3 sample orders (Kannada farmer, Hindi farmer, elderly medicine order) to `POST /order` so you can see them appear live on the dashboard.

## Bolna Webhook URL Format

When configuring your custom function/webhook in the Bolna dashboard:

- **Method:** `POST`
- **URL:** `https://<your-public-ngrok-or-tunnel-url>/order`
- **Content-Type:** `application/json`
- **Authentication Header (required):** Either `X-Webhook-Secret: <WEBHOOK_SECRET from .env>` or `Authorization: Bearer <WEBHOOK_SECRET from .env>`
- **Expected JSON body:**
  ```json
  {
    "customer_name": "Basavaraj Patil",
    "item": "Urea Fertilizer",
    "quantity": "3 bags",
    "village": "Mandya",
    "delivery_date": "Tomorrow morning",
    "language": "kn"
  }
  ```

### Exposing Your Local Server for Bolna
Bolna's cloud servers cannot reach `127.0.0.1:8000` directly. Use a tunnel such as `ngrok`:

```bash
ngrok http 8000
```

Copy the `https://....ngrok-free.app` URL and set the Bolna webhook URL to `https://....ngrok-free.app/order`.
