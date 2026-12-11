# NorSam Car Rental System – Working Prototype (Mobile)

Mini-Capstone · SIA101 · BSIT-3A · University of Eastern Philippines

Full-stack, mobile-first web app: customer booking, GCash/bank/cash payment with receipt upload, admin approval, driver trips, GPS live map, SMS notifications, income reports.

## Run it (2 minutes)
```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python -m backend.app                                 # open http://localhost:5000  (use phone view or a real phone)
```
That's all – with no extra setup the app uses an in-memory cache and a local queue.

### Full stack with Redis + RabbitMQ (needed for Module 7 demo)
```bash
docker compose up -d                  # Redis :6379, RabbitMQ :5672 (UI http://localhost:15672 guest/guest)
cp .env.example .env                  # then export the variables (or set them in your shell)
export REDIS_URL=redis://localhost:6379/0 RABBITMQ_URL=amqp://guest:guest@localhost:5672/%2F
python -m backend.worker              # terminal 1: RabbitMQ consumer (sends SMS, handles retries + DLQ)
python -m backend.app                 # terminal 2: web app + API
```
Open `http://localhost:5000/api/health` – it should show `"cache":"redis","broker":"rabbitmq"`.

### Real SMS / GPS (optional)
Set `SEMAPHORE_API_KEY` for real SMS (otherwise SMS are simulated and shown in *Profile → SMS inbox*). Set `TRACCAR_URL`, `TRACCAR_USER`, `TRACCAR_PASS` for a real Traccar server (otherwise a GPS simulator is used).

## Demo accounts
| Role | Email | Password |
|---|---|---|
| Customer | demo@norsam.ph | Demo@123 |
| Admin | admin@norsam.ph | Admin@123 |
| Driver | driver@norsam.ph | Driver@123 |

Change the demo passwords and `JWT_SECRET` before any real deployment.

## Demo script for the defense
1. Customer: log in → pick dates → Cars → Toyota Innova → Book (upload any photo) → status screen.
2. Admin: Dashboard → open the booking → assign driver → **Approve** (SMS is queued) → watch *Profile → SMS inbox* as the customer.
3. Customer: pay deposit (GCash + receipt) → Admin: view receipt → **Confirm paid** → **Hand over car** → Live map → **Mark returned**.
4. Show Redis: call `GET /api/cars` twice and look at the `X-Cache: MISS/HIT` header.
5. Show DLQ: register with phone `09170000000`, make a booking → Admin Dashboard → *Dead Letter Queue* → Retry. (Also visible as queue `sms.dlq` in the RabbitMQ UI.)
6. Show masking: `type logs\app.log` – phones/emails/tokens are masked.
7. Run tests: `python -m unittest discover -s tests -v`.

## Folder map
```
backend/   app.py (REST API) · db.py (schema+seed) · security.py (JWT, bcrypt, RBAC, masking)
           cache.py (Redis) · mq.py + worker.py (RabbitMQ, DLQ) · mapping.py · sms.py · tracking.py · tasks.py
frontend/  index.html · styles.css · app.js  (mobile-only single-page app)
tests/     test_api.py (11-test matrix with mocking)
docs/      PHASE2_DOCUMENTATION.md · ERD.png · erd.mmd
scripts/   analyze_uat.py (UAT results analysis)
```
Database: SQLite file `data/norsam.db` (created and seeded on first run; delete it to reset).
