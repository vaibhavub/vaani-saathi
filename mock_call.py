import json
import os
from dotenv import load_dotenv
import requests

load_dotenv()
BASE_URL = "http://127.0.0.1:8000"
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

SAMPLE_ORDERS = [
    {
        "customer_name": "Basavaraj Patil",
        "item": "DAP Fertilizer (50kg bag)",
        "quantity": 3,
        "village": "Hubballi",
        "delivery_date": "Tomorrow morning",
        "language": "kn",
    },
    {
        "customer_name": "Rameshwar Yadav",
        "item": "Hybrid Wheat Seeds (10kg)",
        "quantity": "2 bags",
        "village": "Barabanki",
        "delivery_date": "Monday",
        "language": "hi",
    },
    {
        "customer_name": "Lakshmamma",
        "item": "BP Medicine (Amlodipine 5mg strip)",
        "quantity": "2 strips",
        "village": "Mandya",
        "delivery_date": "Today evening",
        "language": "kn",
    },
]


def main() -> None:
    headers = {"X-Webhook-Secret": WEBHOOK_SECRET} if WEBHOOK_SECRET else {}
    print("Sending 3 mock voice orders to", BASE_URL)
    for idx, order in enumerate(SAMPLE_ORDERS, start=1):
        resp = requests.post(f"{BASE_URL}/order", json=order, headers=headers, timeout=10)
        resp.raise_for_status()
        print(f"Order {idx} response:", resp.json())

    print("\nFetching all orders from GET /orders (newest first):")
    orders_resp = requests.get(f"{BASE_URL}/orders", timeout=10)
    orders_resp.raise_for_status()
    print(json.dumps(orders_resp.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
