import uuid
from types import SimpleNamespace

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal
from app.models import Product, ProductColor
from app.services.payment_gateway import sign
from app.services.pricing import reward_for
from tests.conftest import fake_razorpay, login

ADDRESS = {"full_name": "Ravi Kumar", "phone": "9876543210", "line1": "12 Anna Salai", "city": "Chennai",
           "state": "Tamil Nadu", "postal_code": "600002"}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def stock(product_id):
    async with SessionLocal() as s:
        return await s.scalar(select(Product.stock).where(Product.id == product_id))


async def pay(client, token, init):
    payment_id = fake_razorpay.capture(init["provider_order_id"])
    r = await client.post("/api/v1/payments/verify", headers=auth(token), json={
        "order_number": init["order_number"], "provider_order_id": init["provider_order_id"],
        "provider_payment_id": payment_id, "signature": sign(init["provider_order_id"], payment_id)})
    return r


async def test_quote_is_server_priced(client, catalog):
    r = await client.post("/api/v1/cart/quote", json={"items": [{"product_id": catalog["wallet"], "quantity": 2}]})
    assert r.status_code == 200
    q = r.json()
    assert q["subtotal_paise"] == 799800
    assert q["gst_paise"] == 39990
    assert q["shipping_paise"] == 0  # above free shipping threshold
    r = await client.post("/api/v1/cart/quote", json={"items": [{"product_id": catalog["belt"], "quantity": 5}]})
    assert r.json()["has_issues"] is True
    r = await client.post("/api/v1/cart/quote", json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1, "unit_price_paise": 1,
                   "total_paise": 1, "price": 0}],
    })
    assert r.status_code == 422


async def test_personalization_is_priced_and_snapshotted(client, catalog):
    line = {
        "product_id": catalog["wallet"],
        "quantity": 1,
        "personalization_text": "Ravi",
    }
    quote_response = await client.post("/api/v1/cart/quote", json={"items": [line]})
    assert quote_response.status_code == 200
    quote = quote_response.json()
    assert quote["lines"][0]["personalization_fee_paise"] == 19900
    assert quote["lines"][0]["line_total_paise"] == 419800
    assert quote["lines"][0]["gst_rate_percent"] == 5
    assert quote["lines"][0]["gst_paise"] == 20990
    assert quote["subtotal_paise"] == 419800
    assert quote["gst_paise"] == 20990

    token = await login(client, "personalization@example.com")
    tampered_checkout = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{**line, "unit_price_paise": 1}],
        "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex,
    })
    assert tampered_checkout.status_code == 422

    checkout = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [line],
        "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex,
    })
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["amount_paise"] == 440790
    assert fake_razorpay.orders[checkout.json()["provider_order_id"]]["amount"] == 440790

    order = await client.get(f"/api/v1/orders/{checkout.json()['order_number']}", headers=auth(token))
    assert order.status_code == 200, order.text
    item = order.json()["items"][0]
    assert item["personalization_text"] == "Ravi"
    assert item["personalization_fee_paise"] == 19900
    assert item["gst_paise"] == 20990


async def test_color_choice_rules_and_admin_order_color(client, catalog):
    async with SessionLocal() as s:
        category_id = await s.scalar(select(Product.category_id).where(Product.id == catalog["wallet"]))
        single = Product(
            category_id=category_id, name="Single Color Test", slug="single-color-test",
            sku="TST-SINGLE-01", price_paise=100000, stock=5,
        )
        multi = Product(
            category_id=category_id, name="Multi Color Test", slug="multi-color-test",
            sku="TST-MULTI-01", price_paise=100000, stock=5,
        )
        s.add_all([single, multi])
        await s.flush()
        single_color = ProductColor(product_id=single.id, name="Natural", hex_code="#AABBCC")
        multi_colors = [
            ProductColor(product_id=multi.id, name="Black", hex_code="#112233"),
            ProductColor(product_id=multi.id, name="Brown", hex_code="#445566"),
        ]
        s.add_all([single_color, *multi_colors])
        await s.flush()
        single_id, multi_id, color_id = single.id, multi.id, multi_colors[0].id
        multi_color_ids = [color.id for color in multi_colors]
        await s.commit()

    quote = await client.post("/api/v1/cart/quote", json={
        "items": [{"product_id": single_id, "quantity": 1}],
    })
    assert quote.status_code == 200
    assert quote.json()["has_issues"] is False
    assert quote.json()["lines"][0]["color_name"] == "Natural"

    buyer = await login(client, "single-color@example.com")
    checkout = await client.post("/api/v1/checkout", headers=auth(buyer), json={
        "items": [{"product_id": single_id, "quantity": 1}],
        "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex,
    })
    assert checkout.status_code == 200, checkout.text

    admin = await login(client, "admin@spuni.in", admin=True)
    orders = await client.get("/api/v1/admin/orders", headers=auth(admin))
    assert orders.status_code == 200, orders.text
    row = next(item for item in orders.json()["items"] if item["number"] == checkout.json()["order_number"])
    assert row["items"][0]["product_id"] == single_id
    assert row["items"][0]["color_name"] == "Natural"
    assert row["items"][0]["product_url"].endswith("/product/single-color-test")

    missing_color = await client.post("/api/v1/cart/quote", json={
        "items": [{"product_id": multi_id, "quantity": 1}],
    })
    assert missing_color.status_code == 200
    assert missing_color.json()["has_issues"] is True

    selected_color = await client.post("/api/v1/cart/quote", json={
        "items": [{"product_id": multi_id, "quantity": 1, "color_id": color_id}],
    })
    assert selected_color.status_code == 200
    assert selected_color.json()["has_issues"] is False
    both_colors = await client.post("/api/v1/cart/quote", json={
        "items": [
            {"product_id": multi_id, "quantity": 1, "color_id": multi_color_ids[0]},
            {"product_id": multi_id, "quantity": 1, "color_id": multi_color_ids[1]},
        ],
    })
    assert both_colors.status_code == 200
    assert both_colors.json()["has_issues"] is False
    assert {line["color_name"] for line in both_colors.json()["lines"]} == {"Black", "Brown"}
    multi_checkout = await client.post("/api/v1/checkout", headers=auth(buyer), json={
        "items": [
            {"product_id": multi_id, "quantity": 1, "color_id": multi_color_ids[0]},
            {"product_id": multi_id, "quantity": 1, "color_id": multi_color_ids[1]},
        ],
        "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex,
    })
    assert multi_checkout.status_code == 200, multi_checkout.text
    orders = await client.get("/api/v1/admin/orders", headers=auth(admin))
    multi_row = next(
        item for item in orders.json()["items"] if item["number"] == multi_checkout.json()["order_number"]
    )
    assert len(multi_row["items"]) == 2
    assert {item["color_name"] for item in multi_row["items"]} == {"Black", "Brown"}


async def test_checkout_requires_login(client, catalog):
    r = await client.post("/api/v1/checkout", json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 401


async def test_full_purchase_with_wallet_and_cancel(client, catalog):
    token = await login(client, "buyer@example.com")
    before = await stock(catalog["wallet"])
    key = uuid.uuid4().hex
    body = {"items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS, "idempotency_key": key}
    r = await client.post("/api/v1/checkout", headers=auth(token), json=body)
    assert r.status_code == 200, r.text
    init = r.json()
    assert init["amount_paise"] == 399900 + 19995  # GST at 5%; free shipping above 3000
    assert await stock(catalog["wallet"]) == before - 1

    # idempotent replay returns same order, no extra stock taken
    r = await client.post("/api/v1/checkout", headers=auth(token), json=body)
    assert r.json()["order_number"] == init["order_number"]
    assert await stock(catalog["wallet"]) == before - 1
    r = await client.post(f"/api/v1/orders/{init['order_number']}/pay", headers=auth(token))
    assert r.status_code == 200 and r.json()["provider_order_id"] == init["provider_order_id"]

    # forged signature is rejected
    r = await client.post("/api/v1/payments/verify", headers=auth(token), json={
        "order_number": init["order_number"], "provider_order_id": init["provider_order_id"],
        "provider_payment_id": "pay_forged123", "signature": "a" * 64})
    assert r.status_code == 400

    r = await pay(client, token, init)
    assert r.status_code == 200, r.text
    order = r.json()
    assert order["status"] == "confirmed" and order["payment_status"] == "paid"
    assert order["wallet_earned_paise"] == 11900  # 3% of 3999 rounded down to whole rupees

    w = (await client.get("/api/v1/account/wallet", headers=auth(token))).json()
    assert w["balance_paise"] == 19900

    # second order uses wallet (max 20% of subtotal)
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["belt"], "quantity": 1}], "address": ADDRESS, "use_wallet": True,
        "idempotency_key": uuid.uuid4().hex})
    init2 = r.json()
    assert init2["amount_paise"] == 249900 + 12495 + 15000 - 11900
    r = await pay(client, token, init2)
    assert r.json()["wallet_redeemed_paise"] == 11900
    w = (await client.get("/api/v1/account/wallet", headers=auth(token))).json()
    reward2 = (249900 - 11900) * 3 // 100
    reward2 -= reward2 % 100
    assert w["balance_paise"] == reward2

    # cancel returns stock, redeemed points, and reverses reward
    belt_before = await stock(catalog["belt"])
    r = await client.post(f"/api/v1/orders/{init2['order_number']}/cancel", headers=auth(token), json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert await stock(catalog["belt"]) == belt_before + 1
    w = (await client.get("/api/v1/account/wallet", headers=auth(token))).json()
    assert w["balance_paise"] == 11900

    async with SessionLocal() as s:
        emails = (await s.execute(text("SELECT template FROM email_outbox WHERE to_email='buyer@example.com'"))).scalars().all()
    assert "order_confirmed" in emails and "order_status" in emails


async def test_payment_failure_reason_is_verified_and_visible_to_admin(client, catalog):
    token = await login(client, "failure@example.com")
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    init = r.json()
    payment_id = fake_razorpay.fail_payment(init["provider_order_id"])
    r = await client.post("/api/v1/payments/failed", headers=auth(token), json={
        "order_number": init["order_number"], "provider_order_id": init["provider_order_id"],
        "provider_payment_id": payment_id, "error_code": "UNTRUSTED", "reason": "untrusted browser reason",
    })
    assert r.status_code == 200, r.text

    admin = await login(client, "admin@spuni.in", admin=True)
    r = await client.get(f"/api/v1/admin/orders/{init['order_number']}", headers=auth(admin))
    assert r.status_code == 200, r.text
    payment = r.json()["payments"][0]
    assert payment["status"] == "failed"
    assert payment["failure_source"] == "razorpay_api"
    assert payment["error_code"] == "PAYMENT_FAILED"
    assert payment["error_description"] == "Bank declined the payment"


async def test_duplicate_capture_is_recorded_and_refunded(client, catalog):
    token = await login(client, "duplicate@example.com")
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex})
    init = r.json()
    first = await pay(client, token, init)
    assert first.status_code == 200, first.text

    duplicate_id = fake_razorpay.capture(init["provider_order_id"])
    r = await client.post("/api/v1/payments/verify", headers=auth(token), json={
        "order_number": init["order_number"], "provider_order_id": init["provider_order_id"],
        "provider_payment_id": duplicate_id, "signature": sign(init["provider_order_id"], duplicate_id)})
    assert r.status_code == 200, r.text

    admin = await login(client, "admin@spuni.in", admin=True)
    r = await client.get(f"/api/v1/admin/orders/{init['order_number']}", headers=auth(admin))
    assert r.status_code == 200, r.text
    payments = r.json()["payments"]
    assert len(payments) == 2
    assert [payment["status"] for payment in payments] == ["captured", "refunded"]
    assert payments[1]["refund_status"] == "processed"


async def test_refresh_reconciles_captured_payment_before_reopening_checkout(client, catalog):
    token = await login(client, "refresh@example.com")
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    init = r.json()
    fake_razorpay.capture(init["provider_order_id"])

    r = await client.post(f"/api/v1/orders/{init['order_number']}/pay", headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["requires_payment"] is False
    order = await client.get(f"/api/v1/orders/{init['order_number']}", headers=auth(token))
    assert order.json()["payment_status"] == "paid"


async def test_cannot_oversell(client, catalog):
    token = await login(client, "greedy@example.com")
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["belt"], "quantity": 9}], "address": ADDRESS,
        "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "cart_changed"


async def test_admin_fulfilment_flow(client, catalog):
    token = await login(client, "ship@example.com")
    r = await client.post("/api/v1/checkout", headers=auth(token), json={
        "items": [{"product_id": catalog["wallet"], "quantity": 1}], "address": ADDRESS,
        "gift": {"recipient_name": "Meena", "recipient_email": "meena@example.com", "message": "Happy birthday!"},
        "idempotency_key": uuid.uuid4().hex})
    init = r.json()
    assert init["amount_paise"] == 399900 + 19995 + 9900  # GST and gift wrap
    await pay(client, token, init)
    admin = await login(client, "admin@spuni.in", admin=True)
    number = init["order_number"]
    r = await client.post(f"/api/v1/admin/orders/{number}/status", headers=auth(admin), json={"status": "shipped"})
    assert r.status_code == 400  # tracking required
    r = await client.post(f"/api/v1/admin/orders/{number}/status", headers=auth(admin), json={
        "status": "shipped", "courier": "Blue Dart", "tracking_number": "BD12345"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "shipped"
    r = await client.post(f"/api/v1/admin/orders/{number}/status", headers=auth(admin), json={"status": "processing"})
    assert r.status_code == 409
    async with SessionLocal() as s:
        gift = await s.scalar(text("SELECT count(*) FROM email_outbox WHERE to_email='meena@example.com'"))
    assert gift == 1
    r = await client.get("/api/v1/admin/dashboard", headers=auth(admin))
    assert r.status_code == 200
    assert r.json()["orders_30d"] >= 1


async def test_gift_card_purchase_and_redeem(client, catalog):
    token = await login(client, "giver@example.com")
    r = await client.post("/api/v1/account/gift-cards", headers=auth(token), json={
        "amount_paise": 200000, "recipient_name": "Priya", "recipient_email": "priya@example.com",
        "sender_name": "Arjun", "message": "For you", "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    r = await pay(client, token, r.json())
    assert r.json()["status"] == "delivered"
    async with SessionLocal() as s:
        ctx = (await s.execute(text("SELECT context FROM email_outbox WHERE to_email='priya@example.com' "
                                    "AND template='gift_card_received'"))).scalar_one()
    code = ctx["gift_code"]
    receiver = await login(client, "priya@example.com")
    r = await client.post("/api/v1/account/wallet/redeem", headers=auth(receiver), json={"code": code.lower()})
    assert r.status_code == 200, r.text
    r = await client.post("/api/v1/account/wallet/redeem", headers=auth(receiver), json={"code": code})
    assert r.status_code == 400
    w = (await client.get("/api/v1/account/wallet", headers=auth(receiver))).json()
    assert w["balance_paise"] == 200000


async def test_launch_notify(client, catalog):
    admin = await login(client, "admin@spuni.in", admin=True)
    r = await client.post("/api/v1/admin/launches", headers=auth(admin), json={
        "title": "Heritage Satchel", "slug": "heritage-satchel", "status": "upcoming"})
    assert r.status_code == 201, r.text
    launch_id = r.json()["id"]
    r = await client.post("/api/v1/launches/heritage-satchel/notify", json={"email": "fan@example.com"})
    assert r.status_code == 200
    r = await client.post("/api/v1/launches/heritage-satchel/notify", json={"email": "FAN@example.com"})
    assert "already" in r.json()["message"]
    r = await client.post(f"/api/v1/admin/launches/{launch_id}/notify", headers=auth(admin), json={})
    assert r.json()["queued"] == 1
    r = await client.post(f"/api/v1/admin/launches/{launch_id}/notify", headers=auth(admin), json={})
    assert r.json()["queued"] == 0
    r = await client.get("/api/v1/launches")
    assert r.json()[0]["status"] == "launched"


async def test_customization_upload(client, catalog):
    import io

    from PIL import Image

    token = await login(client, "maker@example.com")
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "brown").save(buf, format="PNG")
    r = await client.post("/api/v1/customizations", headers=auth(token), data={
        "kind": "upload", "details": "Please make a tote with this pattern", "preferred_contact": "email"},
        files={"files": ("design.png", buf.getvalue(), "image/png")})
    assert r.status_code == 201, r.text
    assert r.json()["files"][0]["content_type"] == "image/webp"
    r = await client.post("/api/v1/customizations", headers=auth(token), data={
        "kind": "upload", "details": "Pretend image", "preferred_contact": "email"},
        files={"files": ("evil.png", b"<script>alert(1)</script>", "image/png")})
    assert r.status_code == 400


async def test_database_constraints_backstop(catalog):
    async with SessionLocal() as s:
        product = await s.get(Product, catalog["belt"])
        product.stock = -1
        try:
            await s.commit()
            raise AssertionError("negative stock accepted")
        except IntegrityError:
            await s.rollback()
        try:
            await s.execute(text("INSERT INTO users (email, role) VALUES ('BAD@EXAMPLE.COM', 'customer')"))
            await s.commit()
            raise AssertionError("uppercase email accepted")
        except IntegrityError:
            await s.rollback()


def test_tiered_rewards_use_configured_order_boundaries():
    settings = SimpleNamespace(
        wallet_tier_1_limit_paise=200000,
        wallet_tier_2_limit_paise=500000,
        wallet_tier_3_limit_paise=1000000,
        wallet_tier_1_percent=2,
        wallet_tier_2_percent=3,
        wallet_tier_3_percent=4,
        wallet_tier_4_percent=5,
    )
    assert reward_for(199900, 0, settings) == 3900
    assert reward_for(200000, 0, settings) == 6000
    assert reward_for(499900, 0, settings) == 14900
    assert reward_for(500000, 0, settings) == 20000
    assert reward_for(1000000, 0, settings) == 40000
    assert reward_for(1000100, 0, settings) == 50000
    assert reward_for(200000, 10000, settings) == 5700
