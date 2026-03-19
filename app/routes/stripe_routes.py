import stripe
from fastapi import APIRouter, Request, HTTPException, Depends
from sqlalchemy.orm import Session
from app.config import STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, DOMAIN
from app.database import get_db
from app.auth import get_current_user
from app import models

stripe.api_key = STRIPE_SECRET_KEY
router = APIRouter(tags=["Stripe"])


@router.post("/create-checkout-session")
def create_checkout_session(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # If user already has a Stripe customer ID, reuse it
    # Otherwise Stripe creates a new customer from their email
    kwargs = {}
    if current_user.stripe_customer_id:
        kwargs["customer"] = current_user.stripe_customer_id
    else:
        kwargs["customer_email"] = current_user.email

    session = stripe.checkout.Session.create(
        **kwargs,
        payment_method_types=["card"],
        line_items=[{
            "price_data": {
                "currency": "gbp",
                "product_data": {"name": "Premium Trading Sessions"},
                "unit_amount": 700,  # £7.00
            },
            "quantity": 1,
        }],
        mode="subscription",
        success_url=f"{DOMAIN}/success",
        cancel_url=f"{DOMAIN}/cancel",
    )
    return {"sessionId": session.id}


@router.post("/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    event_type = event["type"]
    data = event["data"]["object"]

    # --- Helper: look up user by Stripe customer ID ---
    def get_user_by_customer(customer_id: str):
        return db.query(models.User).filter(
            models.User.stripe_customer_id == customer_id
        ).first()

    # --- Subscription activated ---
    if event_type == "checkout.session.completed":
        email = data.get("customer_email")
        customer_id = data.get("customer")

        user = db.query(models.User).filter(models.User.email == email).first()
        if user:
            user.stripe_customer_id = customer_id      # ← store for future events
            user.stripe_subscription_active = True
            db.commit()

    # --- Subscription cancelled ---
    elif event_type == "customer.subscription.deleted":
        customer_id = data.get("customer")
        user = get_user_by_customer(customer_id)
        if user:
            user.stripe_subscription_active = False
            db.commit()

    # --- Payment failed ---
    elif event_type == "invoice.payment_failed":
        customer_id = data.get("customer")
        user = get_user_by_customer(customer_id)
        if user:
            user.stripe_subscription_active = False
            db.commit()

    # --- Subscription updated (e.g. plan change, renewal) ---
    elif event_type == "customer.subscription.updated":
        customer_id = data.get("customer")
        status = data.get("status")
        user = get_user_by_customer(customer_id)
        if user:
            user.stripe_subscription_active = (status == "active")
            db.commit()

    return {"status": "success"}