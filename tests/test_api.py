"""System test matrix (11 tests). Run:  python -m unittest discover -s tests -v
External services (Semaphore SMS, Traccar GPS) are MOCKED with unittest.mock."""
import datetime as dt
import logging
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from backend.app import create_app
from backend.security import mask

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
day = lambda n: (dt.date.today() + dt.timedelta(days=n)).isoformat()


class Base(unittest.TestCase):
    extra = {}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        cfg = {"DB_PATH": self.tmp + "/t.db", "UPLOAD_DIR": self.tmp + "/u", "LOG_DIR": self.tmp + "/l",
               "BROKER_MODE": "sync", "BCRYPT_ROUNDS": 4, **self.extra}
        self.app = create_app(cfg)
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self, email, pw):
        r = self.c.post("/api/login", json={"email": email, "password": pw})
        return {"Authorization": "Bearer " + r.get_json()["token"]}

    def admin(self): return self.login("admin@norsam.ph", "Admin@123")
    def user(self): return self.login("demo@norsam.ph", "Demo@123")

    def book(self, h, car=4, s=30, e=32, typ="with_driver"):
        return self.c.post("/api/bookings", headers=h, json={
            "car_id": car, "start_date": day(s), "end_date": day(e), "rental_type": typ,
            "pickup_place": "Catarman Airport", "id_data": PNG, "accept_agreement": True})


class TestMatrix(Base):
    def test_01_register_hashes_password_and_validates(self):
        weak = self.c.post("/api/register", json={"full_name": "A B", "email": "a@b.ph", "phone": "09171112222", "password": "abc", "consent": True})
        self.assertEqual(weak.status_code, 400)
        ok = self.c.post("/api/register", json={"full_name": "A B", "email": "a@b.ph", "phone": "+63 917 111 2222", "password": "Passw0rd!", "consent": True})
        self.assertEqual(ok.status_code, 201)
        with self.app.app_context():
            from backend import db as dbm
            row = dbm.get_db().execute("SELECT password_hash, phone FROM users WHERE email='a@b.ph'").fetchone()
        self.assertNotIn("Passw0rd", row["password_hash"])
        self.assertEqual(row["phone"], "09171112222")  # data mapping: +63 -> 09 format

    def test_02_login_jwt_and_bad_credentials(self):
        good = self.c.post("/api/login", json={"email": "demo@norsam.ph", "password": "Demo@123"})
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.get_json()["token"].count("."), 2)  # header.payload.signature
        bad = self.c.post("/api/login", json={"email": "demo@norsam.ph", "password": "nope"})
        self.assertEqual(bad.status_code, 401)

    def test_03_rbac_blocks_wrong_roles(self):
        self.assertEqual(self.c.get("/api/cars").status_code, 401)                      # no token
        u = self.user()
        self.assertEqual(self.c.patch("/api/bookings/3/approve", headers=u).status_code, 403)
        self.assertEqual(self.c.get("/api/reports/income", headers=u).status_code, 403)
        self.assertEqual(self.c.get("/api/tracking/cars", headers=u).status_code, 403)
        self.assertEqual(self.c.get("/api/reports/income", headers={"Authorization": "Bearer fake.jwt.token"}).status_code, 401)

    def test_04_redis_cache_hit_miss_and_invalidation(self):
        u = self.user()
        self.assertEqual(self.c.get("/api/cars", headers=u).headers["X-Cache"], "MISS")
        self.assertEqual(self.c.get("/api/cars", headers=u).headers["X-Cache"], "HIT")
        self.assertEqual(self.book(u).status_code, 201)                                 # write -> invalidate
        self.assertEqual(self.c.get("/api/cars", headers=u).headers["X-Cache"], "MISS")

    def test_05_booking_total_is_calculated(self):
        r = self.book(self.user(), car=2, s=40, e=42)                                   # 3 days x 3,500 with driver
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["total_amount"], 10500)

    def test_06_double_booking_rejected(self):
        self.assertEqual(self.book(self.user(), car=4, s=50, e=52).status_code, 201)
        ben = self.login("ben@norsam.ph", "Demo@123")
        r = self.book(ben, car=4, s=51, e=53)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"]["code"], "DOUBLE_BOOKING")

    def test_07_full_lifecycle_and_payment_validation(self):
        u, a = self.user(), self.admin()
        bid = self.book(u, car=5, s=60, e=61, typ="self_drive").get_json()["booking_id"]
        self.assertEqual(self.c.post(f"/api/bookings/{bid}/payment", headers=u, json={"method": "cash"}).status_code, 409)  # not approved yet
        self.assertEqual(self.c.patch(f"/api/bookings/{bid}/approve", headers=a, json={}).status_code, 200)
        bad = self.c.post(f"/api/bookings/{bid}/payment", headers=u, json={"method": "gcash", "reference_no": "12", "receipt_data": PNG})
        self.assertEqual(bad.status_code, 400)                                          # invalid GCash reference
        pid = self.c.post(f"/api/bookings/{bid}/payment", headers=u, json={"method": "gcash", "reference_no": "1234567890", "receipt_data": PNG}).get_json()["payment_id"]
        self.assertEqual(self.c.patch(f"/api/bookings/{bid}/pickup", headers=a).status_code, 409)   # unpaid
        self.c.patch(f"/api/payments/{pid}/confirm", headers=a)
        self.assertEqual(self.c.patch(f"/api/bookings/{bid}/pickup", headers=a).status_code, 200)
        self.c.patch(f"/api/bookings/{bid}/return", headers=a)
        self.assertEqual(self.c.post("/api/ratings", headers=u, json={"booking_id": bid, "stars": 5}).status_code, 201)
        self.assertEqual(self.c.post("/api/ratings", headers=u, json={"booking_id": bid, "stars": 5}).status_code, 409)

    def test_08_mocked_semaphore_receives_mapped_payload(self):
        """Booking approved -> queue -> SMS gateway. Semaphore is mocked (no real SMS sent)."""
        self.app.config["SEMAPHORE_API_KEY"] = "TESTKEY"
        from backend.tasks import make_handler  # rebuild handler with key enabled
        self.app.broker.handler = make_handler(self.app.config)
        fake = MagicMock(status_code=200)
        with patch("backend.sms.requests.post", return_value=fake) as post:
            u, a = self.user(), self.admin()
            bid = self.book(u).get_json()["booking_id"]
            post.reset_mock()
            self.c.patch(f"/api/bookings/{bid}/approve", headers=a, json={})
        post.assert_called_once()
        sent = post.call_args.kwargs["data"]
        self.assertEqual(sent["number"], "09191234567")
        self.assertIn("approved", sent["message"])
        self.assertEqual(sent["sendername"], "NORSAM")
        with self.app.app_context():
            from backend import db as dbm
            st = dbm.get_db().execute("SELECT status FROM notifications WHERE booking_id=? AND event_type='booking.approved'", (bid,)).fetchone()[0]
        self.assertEqual(st, "sent")

    def test_09_failed_sms_goes_to_dead_letter_queue_then_replay(self):
        r = self.c.post("/api/register", json={"full_name": "Fail Case", "email": "f@x.ph", "phone": "09170000000", "password": "Passw0rd!", "consent": True})
        h = {"Authorization": "Bearer " + r.get_json()["token"]}
        self.assertEqual(self.book(h, car=3, s=70, e=71).status_code, 201)             # booking still succeeds
        dlq = self.c.get("/api/admin/dlq", headers=self.admin()).get_json()
        self.assertTrue(dlq and dlq[0]["retry_count"] == 3 and dlq[0]["status"] == "dead")
        self.assertEqual(self.c.post(f"/api/admin/dlq/{dlq[0]['id']}/retry", headers=self.admin()).status_code, 200)
        again = self.c.get("/api/admin/dlq", headers=self.admin()).get_json()
        self.assertTrue(any(x["status"] == "replayed" for x in again))                  # old one marked replayed

    def test_10_data_masking_in_logs(self):
        text = mask('login a.person@gmail.com phone 09171234567 password="Secret123" token=eyJabc.def.ghi')
        self.assertNotIn("09171234567", text)
        self.assertNotIn("a.person", text)
        self.assertNotIn("Secret123", text)
        self.assertIn("0917***4567", text)
        with self.assertLogs("norsam", level="INFO") as cm:
            logging.getLogger("norsam.test").info("sms to 09181234567")
        # the filter lives on handlers, so check it directly as well
        from backend.security import MaskingFilter
        rec = logging.LogRecord("x", 20, "", 0, "call 09181234567", (), None)
        MaskingFilter().filter(rec)
        self.assertEqual(rec.msg, "call 0918***4567")

    def test_11_mocked_traccar_offarea_alert(self):
        self.app.config["TRACCAR_URL"] = "http://traccar.test"
        fake = MagicMock()
        fake.json.return_value = [{"deviceId": 1, "latitude": 13.9, "longitude": 125.9, "speed": 10, "fixTime": "2026-12-05T10:00:00Z"},
                                  {"deviceId": 2, "latitude": 12.50, "longitude": 124.64, "speed": 5, "fixTime": "2026-12-05T10:00:00Z"}]
        with patch("backend.tracking.requests.get", return_value=fake):
            data = self.c.get("/api/tracking/cars", headers=self.admin()).get_json()
        states = {c["car_id"]: c["state"] for c in data["cars"]}
        self.assertEqual(states[1], "off_area")   # far outside the 30 km geofence
        self.assertEqual(states[2], "late")       # booking ended yesterday
        self.assertAlmostEqual(data["cars"][0]["speed"], 18.5, places=1)  # knots -> km/h mapping


if __name__ == "__main__":
    unittest.main()
