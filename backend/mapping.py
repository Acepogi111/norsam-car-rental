"""Data mapping / transformation between subsystems (System A -> System B)."""
import math
import re

MSG = {
    "booking.created": "NorSam: Booking #{id} for {car} ({start} to {end}) received. Please wait for approval.",
    "booking.created.admin": "NorSam: New booking #{id} from {customer} for {car}. Please review.",
    "booking.approved": "NorSam: Your booking #{id} is approved. Please pay the deposit of PHP {deposit}.",
    "booking.rejected": "NorSam: Sorry, your booking #{id} was not approved.",
    "booking.cancelled": "NorSam: Booking #{id} was cancelled.",
    "payment.confirmed": "NorSam: Payment for booking #{id} received. See you at pickup!",
    "payment.rejected": "NorSam: We could not verify your payment for booking #{id}. Please resubmit.",
    "rental.completed": "NorSam: Thank you! Booking #{id} is complete. Please rate your rental.",
    "gps.late": "NorSam ALERT: {car} (booking #{id}) is late for return.",
    "gps.offarea": "NorSam ALERT: {car} (booking #{id}) is outside the allowed area.",
}


def normalize_phone(raw: str) -> str:
    """+63 917 123 4567 / 639171234567 / 09171234567  ->  09171234567"""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("63") and len(digits) == 12:
        digits = "0" + digits[2:]
    if not re.fullmatch(r"09\d{9}", digits):
        return ""
    return digits


def booking_request_to_row(payload: dict, car, user_id: int, days: int, id_path: str, deposit: int) -> dict:
    """API JSON (booking engine input) -> bookings table row."""
    rate = car["rate_with_driver"] if payload["rental_type"] == "with_driver" else car["rate_self_drive"]
    return {"user_id": user_id, "car_id": car["id"], "start_date": payload["start_date"], "end_date": payload["end_date"],
            "rental_type": payload["rental_type"], "pickup_place": payload["pickup_place"].strip(),
            "id_doc_path": id_path, "total_amount": rate * days, "deposit_amount": deposit}


def row_to_booking_dto(r) -> dict:
    """bookings (+joins) row -> API JSON; internal file paths are never exposed."""
    r = dict(r)
    days = (_d(r["end_date"]) - _d(r["start_date"])).days + 1
    return {"id": r["id"], "car_id": r["car_id"], "car_name": r["car_name"], "car_type": r["car_type"],
            "customer_name": r["customer_name"], "customer_phone": r["customer_phone"],
            "driver_id": r["driver_id"], "driver_name": r["driver_name"],
            "start_date": r["start_date"], "end_date": r["end_date"], "days": days,
            "rental_type": r["rental_type"], "pickup_place": r["pickup_place"],
            "rate_per_day": r["total_amount"] // days, "total_amount": r["total_amount"],
            "deposit_amount": r["deposit_amount"], "status": r["status"],
            "payment_id": r["payment_id"], "payment_status": r["payment_status"], "payment_method": r["payment_method"],
            "has_id_doc": bool(r["id_doc_path"]), "has_receipt": bool(r["receipt_path"]), "rated": bool(r["rated"]),
            "created_at": r["created_at"]}


def booking_event(event_type: str, booking: dict, recipient: dict, extra=None) -> dict:
    """Booking engine event (System A) -> notification message (System B input)."""
    key = event_type + (".admin" if recipient["role"] == "admin" and event_type == "booking.created" else "")
    text = MSG[key].format(id=booking["id"], car=booking["car_name"], start=booking["start_date"], end=booking["end_date"],
                           customer=booking["customer_name"], deposit=f"{booking['deposit_amount']:,}")
    return {"event": event_type, "booking_id": booking["id"], "to": recipient["phone"], "message": text}


def sms_to_semaphore(sms: dict, api_key: str) -> dict:
    """Internal SMS job -> Semaphore gateway form fields."""
    return {"apikey": api_key, "number": sms["to"], "message": sms["message"], "sendername": "NORSAM"}


def traccar_to_position(p: dict, device_to_car: dict) -> dict | None:
    """Traccar /api/positions item -> internal position DTO (knots -> km/h)."""
    car_id = device_to_car.get(p.get("deviceId"))
    if car_id is None:
        return None
    return {"car_id": car_id, "latitude": p["latitude"], "longitude": p["longitude"],
            "speed": round(p.get("speed", 0) * 1.852, 1), "recorded_at": p.get("fixTime")}


def haversine_km(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _d(s):
    import datetime as dt
    return dt.date.fromisoformat(s)
