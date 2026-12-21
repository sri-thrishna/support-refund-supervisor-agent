"""Create one succeeded *test-mode* Stripe payment per seeded order, so refunds have something to refund.

    cd backend && python -m integrations.stripe_seed          # needs STRIPE_SECRET_KEY=sk_test_... in .env

Uses Stripe's test card token `pm_card_visa`; no real money moves. Safe to re-run: each payment is
created with an Idempotency-Key per order.
"""
import httpx

from app import db
from app.adapters.stripe import API, assert_test_key
from app.config import settings


def main() -> None:
    key = settings.stripe_secret_key
    if not key.startswith("sk_test_"):
        raise SystemExit("Set STRIPE_SECRET_KEY=sk_test_... (test mode only).")
    assert_test_key(key)
    db.init_db()
    with httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=10) as h:
        for o in db.rows("SELECT id, customer_id, amount FROM orders WHERE status='delivered'"):
            r = h.post(f"{API}/payment_intents", headers={"Idempotency-Key": f"seed-pi:{o['id']}"}, data={
                "amount": int(round(o["amount"] * 100)), "currency": "usd", "payment_method": "pm_card_visa",
                "confirm": "true", "automatic_payment_methods[enabled]": "true",
                "automatic_payment_methods[allow_redirects]": "never",
                "metadata[order_id]": o["id"], "metadata[customer_id]": o["customer_id"]})
            r.raise_for_status()
            print(f"{o['id']}: {r.json()['id']} {r.json()['status']}")
    print("Done. Stripe search indexes new payments within about a minute.")


if __name__ == "__main__":
    main()
