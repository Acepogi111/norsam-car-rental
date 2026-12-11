# NorSam Car Rental System – Phase 2: Implementation, Database & Testing

Stack: **Flask (Python) REST API · SQLite · Redis · RabbitMQ · JWT · bcrypt · mobile-only SPA (HTML/CSS/JS)**.
Every item below maps to code in this repository (file names are given so they can be shown during the defense).

## 1. Database Design

### 1.1 Entity-Relationship Diagram
![ERD](ERD.png)

*Figure 1: ERD of the NorSam database (source: `docs/erd.mmd`; tables created in `backend/db.py`).* 
The ERD shows 9 tables. `users` is linked to `bookings` twice (customer `user_id` and driver `driver_id`). One booking can have many payment attempts (a rejected payment can be resubmitted) but only one rating. `notifications` feeds `dead_letters` when the SMS cannot be delivered. `audit_logs` records who approved, edited or confirmed something.

### 1.2 Data Dictionary
**users** – accounts for all roles
| Column | Type | Key | Description |
|---|---|---|---|
| id | INTEGER | PK | User ID |
| full_name | TEXT | | Full name |
| email | TEXT | UNIQUE | Login name (lower-case) |
| phone | TEXT | | PH mobile, normalized to `09XXXXXXXXX` |
| password_hash | TEXT | | bcrypt hash (never plain text) |
| role | TEXT | CHECK | `customer`, `admin`, `driver` |
| created_at | TEXT | | Registration time |

**cars** – car catalog
| Column | Type | Key | Description |
|---|---|---|---|
| id | INTEGER | PK | Car ID |
| name, plate_no | TEXT | plate UNIQUE | Model name, plate number |
| type | TEXT | CHECK | `Van`, `MPV`, `Sedan` |
| seats | INTEGER | | Seat count |
| rate_self_drive / rate_with_driver | INTEGER | | Price per day (PHP) |
| status | TEXT | CHECK | `available` or `maintenance` ("Booked" is computed from dates) |

**bookings** – booking engine
| Column | Type | Key | Description |
|---|---|---|---|
| id | INTEGER | PK | Booking ID |
| user_id | INTEGER | FK → users | Customer |
| car_id | INTEGER | FK → cars | Booked car |
| driver_id | INTEGER | FK → users | Driver assigned by admin (nullable) |
| start_date, end_date | TEXT | CHECK end ≥ start | Rental dates (ISO) |
| rental_type | TEXT | CHECK | `self_drive` / `with_driver` |
| pickup_place | TEXT | | Pick-up location |
| id_doc_path | TEXT | | Private file name of uploaded ID/license (file not in DB) |
| total_amount, deposit_amount | INTEGER | | Days × daily rate; fixed deposit |
| status | TEXT | CHECK | `pending, approved, rejected, cancelled, active, completed` |
| late_alert_sent | INTEGER | | 1 after the late/off-area SMS was queued (prevents repeats) |
| created_at, updated_at | TEXT | | Timestamps |

**payments** – payment subsystem
| Column | Type | Key | Description |
|---|---|---|---|
| id | INTEGER | PK | Payment ID |
| booking_id | INTEGER | FK → bookings | Paid booking |
| method | TEXT | CHECK | `gcash`, `bank_transfer`, `cash` |
| amount | INTEGER | | Deposit amount |
| reference_no | TEXT | | GCash/bank reference (6–20 letters/numbers) |
| receipt_path | TEXT | | Private receipt photo file |
| status | TEXT | CHECK | `pending`, `paid`, `rejected` |
| confirmed_by | INTEGER | FK → users | Admin who checked it |
| created_at, confirmed_at | TEXT | | Timestamps |

**gps_positions** – GPS subsystem: `id` PK · `car_id` FK→cars · `latitude`, `longitude` REAL · `speed` REAL (km/h) · `recorded_at`.
**ratings** – `id` PK · `booking_id` FK→bookings **UNIQUE** · `user_id` FK→users · `stars` CHECK 1–5 · `comment`.
**notifications** – SMS jobs: `id` PK · `user_id` FK · `booking_id` FK · `event_type` · `channel` · `recipient` · `message` · `status` (`queued/sent/failed`) · `attempts` · `created_at` · `sent_at`.
**dead_letters** – DLQ copy: `id` PK · `notification_id` FK→notifications · `routing_key` · `payload` (JSON) · `error` · `retry_count` · `status` (`dead/replayed`) · `created_at`.
**audit_logs** – `id` PK · `user_id` FK · `action` · `entity` · `entity_id` · `detail` · `created_at`.

## 2. Integration & Data Mapping (REST APIs)
All endpoints are in `backend/app.py`. Roles: **C**ustomer, **A**dmin, **D**river.
| Method & path | Role | Purpose |
|---|---|---|
| POST /api/register · /api/login · GET /api/me | public / any | Account + JWT |
| GET /api/cars?start&end&type | any | Cars with availability (**Redis-cached**) |
| GET /api/cars/{id}, /api/cars/{id}/availability | any | Details, taken dates |
| POST /api/cars · PATCH /api/cars/{id} | A | Manage cars/rates/maintenance |
| POST /api/bookings | C | Create booking (date-overlap check inside a DB transaction) |
| GET /api/bookings · /api/bookings/{id} | C/A/D | Own / all / assigned only |
| PATCH /api/bookings/{id}/cancel | C | Cancel before pick-up |
| PATCH /api/bookings/{id}/approve · reject · pickup · return | A | Booking life-cycle |
| POST /api/bookings/{id}/payment | C | Submit GCash / bank / cash payment |
| PATCH /api/payments/{id}/confirm · reject | A | Verify receipt |
| GET /api/bookings/{id}/file/{id\|receipt} | C(owner)/A | Private ID and receipt images |
| GET /api/tracking/cars | A | Live positions + late / off-area alerts |
| POST /api/ratings | C | Rate a completed rental |
| GET /api/reports/income | A | Income, popular cars (**Redis-cached**) |
| GET /api/notifications | any | The user's SMS inbox |
| GET /api/admin/dlq · POST /api/admin/dlq/{id}/retry · GET /api/admin/drivers | A | Dead-letter handling |
| GET /api/health | public | Cache / broker / SMS / GPS mode |

### How data transforms from System A to System B (`backend/mapping.py`)
| From (System A) | To (System B) | Transformation |
|---|---|---|
| Browser JSON booking request | `bookings` row | Dates parsed; `days = end − start + 1`; `total = days × rate (by rental_type)`; deposit added; ID photo saved to private folder and only the **path** stored (`booking_request_to_row`) |
| `bookings` + joins row | API JSON | Internal file paths hidden; flags `has_id_doc`, `has_receipt`; `rate_per_day` derived (`row_to_booking_dto`) |
| Booking event (e.g. `booking.approved`) | Notification message | Event name picks an SMS template; customer/admin receive different texts (`booking_event`) |
| Internal SMS job | Semaphore API form | `{to,message}` → `{apikey, number, message, sendername}` (`sms_to_semaphore`) |
| Phone typed by user (`+63 917 123 4567`) | Stored phone | Normalized to `09171234567` (`normalize_phone`) |
| Traccar position | Internal position DTO | `deviceId→car_id`, speed **knots → km/h** (×1.852) (`traccar_to_position`) |
| Position + booking | Alert state | Distance (haversine) from Catarman > 30 km ⇒ `off_area`; today > `end_date` ⇒ `late` |

## 3. Scalability (Module 7)
**Redis caching** (`backend/cache.py`). `GET /api/cars` and `GET /api/reports/income` are the read-heavy endpoints. The first call is a `MISS` (database query), later calls within 60 s are a `HIT`; the response header `X-Cache` shows which. Any booking, payment or car change **invalidates** the `cars:*` and `reports:*` keys so users never see stale availability.

**RabbitMQ** (`backend/mq.py`, `backend/worker.py`). Booking and payment events are published to the topic exchange `norsam.events` (keys `booking.*`, `payment.*`, `rental.*`, `gps.*`) and consumed from queue `sms.jobs` by a separate worker. The HTTP request returns immediately; the slow SMS call happens in the background.

**Fallback.** If `REDIS_URL` / `RABBITMQ_URL` are empty or unreachable, the app logs a warning and uses an in-memory cache and an in-process queue with the same retry/DLQ rules, so the prototype always runs. The dashboard's *System status* panel shows which mode is active.

## 4. Security and Governance (`backend/security.py`)
| Control | Implementation |
|---|---|
| Passwords | **bcrypt** with per-user salt (cost 12). Password rules: ≥ 8 chars, letters + numbers |
| Authentication | **JWT** (HS256, 8 h expiry) sent as `Authorization: Bearer …`; expired/invalid ⇒ 401 |
| RBAC | `@require_auth('admin')` decorators. Customers see only their own bookings (other IDs return 404); drivers only assigned trips; wrong role ⇒ 403 and an audit warning |
| Data masking in logs | `MaskingFilter` rewrites every log line: phone `0917***4567`, email `a***@gmail.com`, JWTs `[JWT]`, and password/token/photo fields `"***"` |
| Private files | ID and receipt photos are stored outside the public folder and served only to the owner or admin |
| Data Privacy Act | Consent checkbox at sign-up; only needed data collected; GPS only for active rentals; audit log of staff actions |
| Input validation | Dates, phone, email, reference number, image type/size (≤ 3 MB) all checked server-side |

## 5. Error Handling
* **Consistent JSON errors** `{ "error": { "code", "message" } }` with proper codes (400, 401, 403, 404, 409, 413, 500). Unexpected exceptions are logged with a stack trace and the user only sees a friendly message (no 500 pages or stack traces).
* **Retry + Dead Letter Queue.** A failed SMS is retried 3 times with back-off. After the 3rd failure the message is rejected without re-queue, so RabbitMQ routes it through the dead-letter exchange `norsam.dlx` to queue **`sms.dlq`**; a copy is stored in table `dead_letters`, the notification is marked `failed`, and the admin sees it in *Dashboard → Dead Letter Queue* with a **Retry** button. 
  *Demo:* register a customer with a phone ending in `0000` (e.g. `09170000000`) and make a booking – the booking succeeds, the SMS fails 3 times and lands in the DLQ.
* **Error logging.** `logs/app.log` (rotating, masked). Failed logins, RBAC denials, DLQ events and exceptions are all logged.
* **Double-booking guard.** Booking creation runs in a `BEGIN IMMEDIATE` transaction; the second user gets `409 DOUBLE_BOOKING`.
* **Double-click guard.** The frontend disables submit buttons while a request is in flight.

## 6. System Testing

### 6.1 Test matrix (automated – `tests/test_api.py`, run `python -m unittest discover -s tests -v`)
| # | Test case | Type | Expected result | Result |
|---|---|---|---|---|
| 1 | Register with weak / valid password | Security | Weak ⇒ 400; valid ⇒ 201, stored value is a hash, phone normalized | PASS |
| 2 | Login with right / wrong password | Auth | JWT returned / 401 | PASS |
| 3 | Customer calls admin endpoints; no token; fake token | RBAC | 403 / 401 / 401 | PASS |
| 4 | Cars endpoint called twice, then after a booking | Redis cache | MISS → HIT → MISS (invalidated) | PASS |
| 5 | Book 3 days × ₱3,500 with driver | Functional | total = ₱10,500 | PASS |
| 6 | Second user books overlapping dates | Integration | 409 `DOUBLE_BOOKING` | PASS |
| 7 | Full life-cycle: approve → invalid ref → pay → confirm → pick-up → return → rate (twice) | End-to-end | Each step allowed only in correct state; 2nd rating ⇒ 409 | PASS |
| 8 | **Mocked Semaphore API**: approval triggers SMS | Mocking / queue | Gateway called once with mapped payload; notification `sent` | PASS |
| 9 | Failing SMS (phone ends `0000`) then DLQ replay | DLQ / error handling | 3 attempts ⇒ `dead_letters` row; retry marks it `replayed` | PASS |
| 10 | Mask phone, email, password, JWT in log text | Data masking | No sensitive value left in output | PASS |
| 11 | **Mocked Traccar API**: car outside geofence and late car | Mocking / mapping | `off_area` and `late` states; knots → km/h | PASS |

All 11 tests pass (`Ran 11 tests … OK`). External APIs (Semaphore SMS, Traccar GPS) are replaced with `unittest.mock.patch`, so tests never send real SMS or need a tracker.

### 6.2 UAT survey (to be completed by the group)
The survey template is in the instructor's guide (use the "System Evaluation Survey" layout with *NorSam Car Rental System* as the name; put the blank form in **Appendix A**). Suggested extra questions: *"Was the booking-to-payment flow clear on your phone?"* and *"Did the live-map alerts make sense?"*
1. Give respondents the live URL / run the app (see README) and the demo accounts. Ask them to use **a phone**. Target **15–20 respondents** (customers, admin/staff, IT evaluators).
2. Export the Google Form to CSV and run: `python scripts/analyze_uat.py responses.csv` – it prints the respondent count, mean score per section and each question, low scores, and all open-ended answers.
3. Put the charts and means in Chapter 5, then fill in the "Fix applied" table with the **real** bugs reported (the survey results must come from real respondents; none are invented here).

| Bug / issue reported by users | Fix applied | Status |
|---|---|---|
| *(fill in from real feedback)* | | |

*Already built in from the instructor's examples:* duplicate submissions are prevented (button disabled + database overlap check), and invalid GCash reference numbers return `400` with a clear message instead of a server error.
