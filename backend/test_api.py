"""API tests for NorSam. Uses Flask's test client, a throwaway SQLite database, and a mocked
message broker so no real SMS, Redis or RabbitMQ is touched.

Run from the project root:
    pip install pytest
    python -m pytest backend/test_api.py -v

If every request returns 401, your token header is not "Authorization: Bearer <token>".
Change it once in the `auth()` helper below.
"""
import base64
import datetime as dt

import pytest

from backend.app import create_app

PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
).decode()

ACCOUNTS = {"admin": ("admin@norsam.ph", "Admin@123"),
            "driver": ("driver@norsam.ph", "Driver@123"),
            "demo": ("demo@norsam.ph", "Demo@123"),
            "ben": ("ben@norsam.ph", "Demo@123")}


def day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "DB_PATH": str(tmp_path / "test.db"),
        "LOG_DIR": str(tmp_path / "logs"),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
        "SEED": True,
        "BROKER_MODE": "sync",   # no background threads
        "RABBITMQ_URL": "",      # no RabbitMQ
        "REDIS_URL": "",         # no Redis -> in-memory cache
        "SEMAPHORE_API_KEY": "", # SMS is simulated
        "TRACCAR_URL": "",       # GPS is simulated
    })
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(client):
    cache = {}

    def _login(who):
        if who not in cache:
            email, pw = ACCOUNTS[who]
            r = client.post("/api/login", json={"email": email, "password": pw})
            assert r.status_code == 200, r.get_json()
            cache[who] = r.get_json()["token"]
        return auth(cache[who])
    return _login


def booking_payload(car_id=4, start=30, end=32, **kw):
    d = {"car_id": car_id, "start_date": day(start), "end_date": day(end), "rental_type": "self_drive",
         "pickup_place": "Catarman Airport", "accept_agreement": True, "id_data": PNG}
    d.update(kw)
    return d


def error_code(resp):
    return resp.get_json()["error"]["code"]


# ====================== health & errors ======================
def test_health_reports_modes(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    assert body["sms"] == "simulated"


def test_unknown_route_returns_json_404(client):
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert error_code(r) == "NOT_FOUND"


def test_wrong_method_returns_json_405(client):
    r = client.delete("/api/login")
    assert r.status_code == 405
    assert error_code(r) == "METHOD_NOT_ALLOWED"


def test_bad_json_is_rejected(client):
    r = client.post("/api/login", data="not json", content_type="application/json")
    assert r.status_code == 400
    assert error_code(r) == "BAD_JSON"


def test_security_headers_present(client):
    r = client.get("/api/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"


# ====================== authentication ======================
@pytest.mark.parametrize("who,role", [("admin", "admin"), ("driver", "driver"), ("demo", "customer")])
def test_login_for_each_role(client, who, role):
    email, pw = ACCOUNTS[who]
    r = client.post("/api/login", json={"email": email, "password": pw})
    assert r.status_code == 200
    assert r.get_json()["user"]["role"] == role
    assert "password_hash" not in r.get_json()["user"]


def test_login_wrong_password(client):
    r = client.post("/api/login", json={"email": "admin@norsam.ph", "password": "wrong"})
    assert r.status_code == 401
    assert error_code(r) == "BAD_CREDENTIALS"


def test_login_unknown_email_gives_same_error(client):
    r = client.post("/api/login", json={"email": "nobody@x.ph", "password": "whatever1"})
    assert r.status_code == 401
    assert error_code(r) == "BAD_CREDENTIALS"


def test_login_missing_fields(client):
    r = client.post("/api/login", json={"email": "admin@norsam.ph"})
    assert r.status_code == 400
    assert error_code(r) == "VALIDATION"


def test_login_email_is_case_insensitive(client):
    r = client.post("/api/login", json={"email": "ADMIN@NORSAM.PH", "password": "Admin@123"})
    assert r.status_code == 200


def test_me_requires_token(client):
    assert client.get("/api/me").status_code == 401


def test_me_rejects_garbage_token(client):
    assert client.get("/api/me", headers=auth("not.a.real.token")).status_code == 401


def test_me_returns_current_user(client, login):
    r = client.get("/api/me", headers=login("demo"))
    assert r.status_code == 200
    assert r.get_json()["email"] == "demo@norsam.ph"


# ====================== registration ======================
def reg(**kw):
    d = {"full_name": "New Person", "email": "new@example.com", "phone": "09171230000", "password": "Strong123", "consent": True}
    d.update(kw)
    return d


def test_register_success_then_login(client):
    r = client.post("/api/register", json=reg())
    assert r.status_code == 201
    assert r.get_json()["user"]["role"] == "customer"
    assert client.post("/api/login", json={"email": "new@example.com", "password": "Strong123"}).status_code == 200


def test_register_duplicate_email(client):
    r = client.post("/api/register", json=reg(email="demo@norsam.ph"))
    assert r.status_code == 409
    assert error_code(r) == "EMAIL_TAKEN"


@pytest.mark.parametrize("bad", [
    {"password": "short1"},        # too short
    {"password": "onlyletters"},   # no digit
    {"password": "12345678"},      # no letter
    {"email": "not-an-email"},
    {"phone": "12345"},
    {"consent": False},            # Data Privacy notice not accepted
])
def test_register_validation(client, bad):
    r = client.post("/api/register", json=reg(**bad))
    assert r.status_code == 400
    assert error_code(r) == "VALIDATION"


def test_register_cannot_choose_admin_role(client):
    r = client.post("/api/register", json=reg(role="admin"))
    assert r.status_code == 201
    assert r.get_json()["user"]["role"] == "customer"


# ====================== cars & caching ======================
def test_cars_require_login(client):
    assert client.get("/api/cars").status_code == 401


def test_cars_list_has_availability(client, login):
    r = client.get("/api/cars", headers=login("demo"))
    assert r.status_code == 200
    cars = r.get_json()
    assert len(cars) == 5
    assert all("available" in c for c in cars)


def test_cars_filter_by_type(client, login):
    cars = client.get("/api/cars?type=Sedan", headers=login("demo")).get_json()
    assert cars and all(c["type"] == "Sedan" for c in cars)


def test_cars_bad_date_rejected(client, login):
    r = client.get("/api/cars?start=31-12-2030", headers=login("demo"))
    assert r.status_code == 400


def test_cars_second_call_is_served_from_cache(client, login):
    h = login("demo")
    first = client.get(f"/api/cars?start={day(50)}&end={day(51)}", headers=h)
    second = client.get(f"/api/cars?start={day(50)}&end={day(51)}", headers=h)
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"


def test_car_detail_and_missing_car(client, login):
    h = login("demo")
    assert client.get("/api/cars/1", headers=h).status_code == 200
    assert client.get("/api/cars/999", headers=h).status_code == 404


def test_customer_cannot_add_car(client, login):
    r = client.post("/api/cars", headers=login("demo"), json={})
    assert r.status_code in (401, 403)


def test_admin_adds_car_and_cache_is_cleared(client, login):
    h = login("admin")
    client.get("/api/cars", headers=h)  # warm the cache
    r = client.post("/api/cars", headers=h, json={"name": "Mitsubishi Mirage", "plate_no": "NXY 1111", "type": "Sedan",
                                                  "seats": 5, "rate_self_drive": 1700, "rate_with_driver": 2400})
    assert r.status_code == 201
    assert len(client.get("/api/cars", headers=h).get_json()) == 6


def test_admin_duplicate_plate_rejected(client, login):
    r = client.post("/api/cars", headers=login("admin"), json={"name": "Dup", "plate_no": "NAB 1234", "type": "Van",
                                                               "seats": 9, "rate_self_drive": 1, "rate_with_driver": 1})
    assert r.status_code == 400


def test_admin_puts_car_in_maintenance(client, login):
    h = login("admin")
    assert client.patch("/api/cars/5", headers=h, json={"status": "maintenance"}).status_code == 200
    r = client.post("/api/bookings", headers=login("demo"), json=booking_payload(car_id=5))
    assert r.status_code == 409
    assert error_code(r) == "CAR_UNAVAILABLE"


# ====================== bookings ======================
def test_customer_creates_booking(client, login):
    r = client.post("/api/bookings", headers=login("demo"), json=booking_payload())
    assert r.status_code == 201
    body = r.get_json()
    assert body["status"] == "pending"
    assert body["total_amount"] == 3 * 3200  # Innova, 3 days, self drive


def test_admin_cannot_create_booking(client, login):
    r = client.post("/api/bookings", headers=login("admin"), json=booking_payload())
    assert r.status_code in (401, 403)


def test_booking_requires_login(client):
    assert client.post("/api/bookings", json=booking_payload()).status_code == 401


def test_double_booking_is_blocked(client, login):
    assert client.post("/api/bookings", headers=login("demo"), json=booking_payload(start=30, end=32)).status_code == 201
    r = client.post("/api/bookings", headers=login("ben"), json=booking_payload(start=31, end=33))
    assert r.status_code == 409
    assert error_code(r) == "DOUBLE_BOOKING"


def test_back_to_back_dates_are_blocked_but_next_day_is_free(client, login):
    assert client.post("/api/bookings", headers=login("demo"), json=booking_payload(start=30, end=32)).status_code == 201
    assert client.post("/api/bookings", headers=login("ben"), json=booking_payload(start=32, end=34)).status_code == 409
    assert client.post("/api/bookings", headers=login("ben"), json=booking_payload(start=33, end=34)).status_code == 201


@pytest.mark.parametrize("changes,why", [
    ({"start_date": day(-2), "end_date": day(1)}, "start in the past"),
    ({"start_date": day(5), "end_date": day(3)}, "end before start"),
    ({"start_date": "tomorrow"}, "bad date format"),
    ({"accept_agreement": False}, "agreement not accepted"),
    ({"rental_type": "helicopter"}, "bad rental type"),
    ({"id_data": "data:text/plain;base64,aGk="}, "ID photo is not an image"),
    ({"car_id": 999}, "unknown car"),
])
def test_booking_validation(client, login, changes, why):
    r = client.post("/api/bookings", headers=login("demo"), json=booking_payload(**changes))
    assert r.status_code in (400, 404), why


def test_booking_list_is_private_to_the_customer(client, login):
    client.post("/api/bookings", headers=login("demo"), json=booking_payload())
    mine = client.get("/api/bookings", headers=login("demo")).get_json()
    bens = client.get("/api/bookings", headers=login("ben")).get_json()
    assert len(mine) == 3   # demo has 2 seeded bookings + the new one
    assert all(b["id"] not in [x["id"] for x in bens] for b in mine)


def test_customer_cannot_open_someone_elses_booking(client, login):
    bid = client.post("/api/bookings", headers=login("demo"), json=booking_payload()).get_json()["booking_id"]
    r = client.get(f"/api/bookings/{bid}", headers=login("ben"))
    assert r.status_code == 404  # 404, not 403, so ids are not revealed


def test_admin_sees_all_bookings(client, login):
    assert len(client.get("/api/bookings", headers=login("admin")).get_json()) >= 4


def test_booking_triggers_sms_event(client, login, app, monkeypatch):
    """Mocked broker: no SMS is sent, we only check what the API tried to publish."""
    published = []
    monkeypatch.setattr(app.broker, "publish", lambda rk, body: published.append(rk))
    client.post("/api/bookings", headers=login("demo"), json=booking_payload())
    assert "booking.created" in published


def test_booking_creates_notification_in_inbox(client, login):
    client.post("/api/bookings", headers=login("demo"), json=booking_payload())
    inbox = client.get("/api/notifications", headers=login("demo")).get_json()
    assert any(n["event_type"] == "booking.created" for n in inbox)


# ====================== full rental lifecycle ======================
def test_full_rental_lifecycle(client, login):
    admin, demo = login("admin"), login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]

    # admin approves and assigns the driver
    drivers = client.get("/api/admin/drivers", headers=admin).get_json()
    r = client.patch(f"/api/bookings/{bid}/approve", headers=admin, json={"driver_id": drivers[0]["id"]})
    assert r.status_code == 200

    # pick-up is blocked until the deposit is paid
    r = client.patch(f"/api/bookings/{bid}/pickup", headers=admin)
    assert r.status_code == 409 and error_code(r) == "PAYMENT_REQUIRED"

    # customer pays by GCash, admin confirms
    r = client.post(f"/api/bookings/{bid}/payment", headers=demo,
                    json={"method": "gcash", "reference_no": "GC1234567", "receipt_data": PNG})
    assert r.status_code == 201
    pid = r.get_json()["payment_id"]
    assert client.patch(f"/api/payments/{pid}/confirm", headers=admin).status_code == 200

    # pick-up, return
    assert client.patch(f"/api/bookings/{bid}/pickup", headers=admin).status_code == 200
    assert client.patch(f"/api/bookings/{bid}/return", headers=admin).status_code == 200
    assert client.get(f"/api/bookings/{bid}", headers=demo).get_json()["status"] == "completed"

    # customer rates once, but not twice
    assert client.post("/api/ratings", headers=demo, json={"booking_id": bid, "stars": 5, "comment": "Great"}).status_code == 201
    r = client.post("/api/ratings", headers=demo, json={"booking_id": bid, "stars": 4})
    assert r.status_code == 409 and error_code(r) == "ALREADY_RATED"


def test_payment_before_approval_is_rejected(client, login):
    demo = login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    r = client.post(f"/api/bookings/{bid}/payment", headers=demo, json={"method": "cash"})
    assert r.status_code == 409 and error_code(r) == "BAD_STATE"


def test_cannot_pay_twice(client, login):
    admin, demo = login("admin"), login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    client.patch(f"/api/bookings/{bid}/approve", headers=admin, json={})
    assert client.post(f"/api/bookings/{bid}/payment", headers=demo, json={"method": "cash"}).status_code == 201
    r = client.post(f"/api/bookings/{bid}/payment", headers=demo, json={"method": "cash"})
    assert r.status_code == 409 and error_code(r) == "ALREADY_PAID"


def test_invalid_payment_method_and_reference(client, login):
    admin, demo = login("admin"), login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    client.patch(f"/api/bookings/{bid}/approve", headers=admin, json={})
    assert client.post(f"/api/bookings/{bid}/payment", headers=demo, json={"method": "bitcoin"}).status_code == 400
    r = client.post(f"/api/bookings/{bid}/payment", headers=demo,
                    json={"method": "gcash", "reference_no": "!!", "receipt_data": PNG})
    assert r.status_code == 400


def test_customer_can_cancel_pending_but_not_twice(client, login):
    demo = login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    assert client.patch(f"/api/bookings/{bid}/cancel", headers=demo).status_code == 200
    r = client.patch(f"/api/bookings/{bid}/cancel", headers=demo)
    assert r.status_code == 409 and error_code(r) == "BAD_STATE"


def test_cancelled_dates_become_free_again(client, login):
    demo, ben = login("demo"), login("ben")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    client.patch(f"/api/bookings/{bid}/cancel", headers=demo)
    assert client.post("/api/bookings", headers=ben, json=booking_payload()).status_code == 201


def test_admin_rejects_booking(client, login):
    admin, demo = login("admin"), login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    assert client.patch(f"/api/bookings/{bid}/reject", headers=admin).status_code == 200
    r = client.patch(f"/api/bookings/{bid}/approve", headers=admin, json={})
    assert r.status_code == 409


def test_customer_cannot_approve_own_booking(client, login):
    demo = login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    assert client.patch(f"/api/bookings/{bid}/approve", headers=demo, json={}).status_code in (401, 403)


def test_cannot_rate_unfinished_rental(client, login):
    demo = login("demo")
    bid = client.post("/api/bookings", headers=demo, json=booking_payload()).get_json()["booking_id"]
    r = client.post("/api/ratings", headers=demo, json={"booking_id": bid, "stars": 5})
    assert r.status_code == 409


@pytest.mark.parametrize("stars", [0, 6, "5", None])
def test_rating_stars_validation(client, login, stars):
    r = client.post("/api/ratings", headers=login("demo"), json={"booking_id": 4, "stars": stars})
    assert r.status_code == 400


# ====================== private files ======================
def test_id_photo_only_for_owner_or_admin(client, login):
    bid = client.post("/api/bookings", headers=login("demo"), json=booking_payload()).get_json()["booking_id"]
    assert client.get(f"/api/bookings/{bid}/file/id", headers=login("demo")).status_code == 200
    assert client.get(f"/api/bookings/{bid}/file/id", headers=login("admin")).status_code == 200
    assert client.get(f"/api/bookings/{bid}/file/id", headers=login("ben")).status_code == 404
    assert client.get(f"/api/bookings/{bid}/file/id").status_code == 401


# ====================== admin tools: reports, GPS, dead letters ======================
def test_income_report_for_admin_only(client, login):
    assert client.get("/api/reports/income", headers=login("demo")).status_code in (401, 403)
    r = client.get("/api/reports/income", headers=login("admin"))
    assert r.status_code == 200
    assert "total_income" in r.get_json()


def test_income_report_is_cached(client, login):
    h = login("admin")
    assert client.get("/api/reports/income", headers=h).headers["X-Cache"] == "MISS"
    assert client.get("/api/reports/income", headers=h).headers["X-Cache"] == "HIT"


def test_gps_tracking_lists_active_rentals(client, login):
    r = client.get("/api/tracking/cars", headers=login("admin"))
    assert r.status_code == 200
    body = r.get_json()
    assert "home" in body and len(body["cars"]) == 2  # two seeded active rentals


def test_gps_tracking_forbidden_for_customer(client, login):
    assert client.get("/api/tracking/cars", headers=login("demo")).status_code in (401, 403)


def test_dead_letter_queue_empty_and_admin_only(client, login):
    assert client.get("/api/admin/dlq", headers=login("admin")).get_json() == []
    assert client.get("/api/admin/dlq", headers=login("demo")).status_code in (401, 403)


def test_dead_letter_retry_unknown_id(client, login):
    r = client.post("/api/admin/dlq/999/retry", headers=login("admin"))
    assert r.status_code == 404
