"""Advance payment that turns a held slot into a confirmed booking.

With RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET set (use Razorpay *test mode* keys), it creates a real Razorpay
order and verifies the payment signature on the server. Without keys it runs a clearly-labelled demo where
no money moves, so the flow can be shown in interviews.
"""
import hashlib
import hmac
import os
import secrets

import requests

import tools

KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")


class PayError(ValueError):
    pass


def live():
    return bool(KEY_ID and KEY_SECRET)


def _own_lead(lead_id, user):
    lead = tools.get_lead(int(lead_id))
    if not lead or lead["phone"] != user["phone"]:
        raise PayError("We couldn't find that booking on your account.")
    return lead


def start(lead_id, user):
    lead = _own_lead(lead_id, user)
    if lead.get("status") == "confirmed":
        raise PayError("This booking is already paid and confirmed.")
    if lead.get("hold_until") and lead["hold_until"] < tools.now_ist().strftime("%Y-%m-%d %H:%M"):
        raise PayError("This hold has expired. Ask the agent to hold the slot again.")
    amount = int(lead.get("advance") or tools.advance_for(lead["total"]))
    base = {"lead_id": lead["id"], "amount": amount, "total": lead["total"], "activity": lead["activity"],
            "travel_date": lead["travel_date"], "people": lead["people"]}
    if not live():
        return {"mode": "demo", **base}
    r = requests.post("https://api.razorpay.com/v1/orders", auth=(KEY_ID, KEY_SECRET), timeout=20,
                      json={"amount": amount * 100, "currency": "INR", "receipt": f"lead-{lead['id']}",
                            "notes": {"lead_id": str(lead["id"]), "activity": lead["activity"]}})
    if r.status_code != 200:
        raise PayError("The payment service didn't answer. Try again in a minute.")
    order = r.json()
    with tools._db() as con:
        con.execute("UPDATE leads SET order_id=? WHERE id=?", (order["id"], lead["id"]))
    return {"mode": "razorpay", "key_id": KEY_ID, "order_id": order["id"], "currency": "INR", **base,
            "prefill": {"name": user["name"], "contact": user["phone"], "email": user.get("email") or ""}}


def signature_ok(order_id, payment_id, signature, secret=None):
    expected = hmac.new((secret or KEY_SECRET).encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature or ""))


def confirm(lead_id, user, payment_id="", order_id="", signature=""):
    lead = _own_lead(lead_id, user)
    if lead.get("status") == "confirmed":
        return lead
    if live():
        if not (payment_id and order_id and signature) or order_id != lead.get("order_id"):
            raise PayError("Payment details are missing. If money was taken, it will be refunded automatically.")
        if not signature_ok(order_id, payment_id, signature):
            raise PayError("We couldn't verify this payment. If money was taken, it will be refunded automatically.")
        return tools.mark_paid(lead["id"], payment_id, order_id)
    return tools.mark_paid(lead["id"], "demo_" + secrets.token_hex(6))
