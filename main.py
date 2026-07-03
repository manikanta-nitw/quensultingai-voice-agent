"""
QuensultingAI Dental Clinic - Voice Agent Backend
FastAPI service called by RetellAI Function Nodes.

Important: RetellAI does NOT send your parameters as flat top-level JSON.
It wraps them like this:
    {
      "call": { ...call metadata... },
      "name": "check_availability",
      "args": { "date": "...", "time": "...", "service": "..." }
    }
This file unwraps "args" before validating against each endpoint's schema.
It also still works if you POST flat JSON directly (e.g. from curl/Postman),
so local testing without Retell is easy too.

Email sending is real (Gmail SMTP). Google Sheets sync is real too, as long
as google-credentials.json exists and the sheet is shared with the service
account. See README.md for setup.
"""

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ValidationError
from typing import Optional, TypeVar, Type
from datetime import datetime
import uuid
import os
import smtplib
from email.mime.text import MIMEText
from dotenv import load_dotenv
import gspread
from google.oauth2.service_account import Credentials

load_dotenv()

SMTP_EMAIL = os.getenv("SMTP_EMAIL")
SMTP_APP_PASSWORD = os.getenv("SMTP_APP_PASSWORD")
CLINIC_NAME = "QuensultingAI Dental Clinic"

GOOGLE_CREDS_FILE = os.getenv("GOOGLE_CREDS_FILE", "google-credentials.json")
GOOGLE_SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME", "QuensultingAI Bookings")

app = FastAPI(title="QuensultingAI Voice Agent Backend")


def get_sheet():
    """
    Connects to the Google Sheet. Returns None (instead of raising) if
    credentials aren't set up yet, so the API keeps working with in-memory
    storage only until Sheets is configured.
    """
    if not os.path.exists(GOOGLE_CREDS_FILE):
        print(f"[sheets] {GOOGLE_CREDS_FILE} not found - skipping Sheets write.")
        return None
    try:
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = Credentials.from_service_account_file(GOOGLE_CREDS_FILE, scopes=scopes)
        client = gspread.authorize(creds)
        sheet = client.open(GOOGLE_SHEET_NAME).sheet1
        return sheet
    except Exception as e:
        print(f"[sheets] Could not connect: {e}")
        return None


def append_booking_to_sheet(booking: dict):
    sheet = get_sheet()
    if sheet is None:
        print("[sheets] Not configured - skipping Google Sheets write.")
        return
    try:
        sheet.append_row([
            booking["booking_id"],
            booking["name"],
            booking["phone"],
            booking["email"],
            booking["service"],
            booking["date"],
            booking["time"],
            booking["status"],
            booking["created_at"],
        ])
        print(f"[sheets] Appended booking {booking['booking_id']}")
    except Exception as e:
        print(f"[sheets] FAILED to append: {e}")


def send_email(to_email: str, subject: str, body: str) -> bool:
    if not SMTP_EMAIL or not SMTP_APP_PASSWORD:
        print("[email] SMTP_EMAIL / SMTP_APP_PASSWORD not set in .env - skipping real send.")
        print(f"[email stub] Would have sent to {to_email}: {subject}")
        return False

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = f"{CLINIC_NAME} <{SMTP_EMAIL}>"
    msg["To"] = to_email

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
            server.sendmail(SMTP_EMAIL, [to_email], msg.as_string())
        print(f"[email] Sent to {to_email}")
        return True
    except Exception as e:
        print(f"[email] FAILED to send to {to_email}: {e}")
        return False


BOOKINGS: dict[str, dict] = {}


def _slot_taken(date: str, time: str) -> bool:
    return any(
        b["date"] == date and b["time"] == time and b["status"] == "confirmed"
        for b in BOOKINGS.values()
    )


T = TypeVar("T", bound=BaseModel)


async def parse_body(request: Request, schema: Type[T]) -> T:
    raw = await request.json()
    payload = raw.get("args", raw) if isinstance(raw, dict) else raw
    try:
        return schema(**payload)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors())


class CheckAvailabilityRequest(BaseModel):
    date: str
    time: str
    service: str


class BookAppointmentRequest(BaseModel):
    date: str
    time: str
    service: str
    name: str
    phone: str
    email: str


class LookupBookingRequest(BaseModel):
    phone: Optional[str] = None
    email: Optional[str] = None


class UpdateBookingRequest(BaseModel):
    booking_id: str
    new_date: str
    new_time: str


class CancelBookingRequest(BaseModel):
    booking_id: str


class SendConfirmationRequest(BaseModel):
    booking_id: str


@app.get("/")
def health():
    return {"status": "ok", "service": "quensultingai-voice-backend"}


@app.post("/check-availability")
async def check_availability(request: Request):
    req = await parse_body(request, CheckAvailabilityRequest)
    available = not _slot_taken(req.date, req.time)
    return {
        "available": available,
        "date": req.date,
        "time": req.time,
        "message": (
            f"{req.date} at {req.time} is open."
            if available
            else f"{req.date} at {req.time} is already booked. Please offer an alternative."
        ),
    }


@app.post("/book-appointment")
async def book_appointment(request: Request):
    req = await parse_body(request, BookAppointmentRequest)
    if _slot_taken(req.date, req.time):
        raise HTTPException(status_code=409, detail="Slot no longer available")

    booking_id = str(uuid.uuid4())[:8]
    BOOKINGS[booking_id] = {
        "booking_id": booking_id,
        "date": req.date,
        "time": req.time,
        "service": req.service,
        "name": req.name,
        "phone": req.phone,
        "email": req.email,
        "status": "confirmed",
        "created_at": datetime.utcnow().isoformat(),
    }

    append_booking_to_sheet(BOOKINGS[booking_id])

    return {
        "success": True,
        "booking_id": booking_id,
        "message": f"Booked {req.service} for {req.name} on {req.date} at {req.time}.",
    }


@app.post("/lookup-booking")
async def lookup_booking(request: Request):
    req = await parse_body(request, LookupBookingRequest)
    if not req.phone and not req.email:
        raise HTTPException(status_code=400, detail="phone or email required")

    matches = [
        b for b in BOOKINGS.values()
        if (req.phone and b["phone"] == req.phone)
        or (req.email and b["email"] == req.email)
    ]

    if not matches:
        return {"found": False, "message": "No booking found with those details."}

    return {"found": True, "bookings": matches}


@app.post("/update-booking")
async def update_booking(request: Request):
    req = await parse_body(request, UpdateBookingRequest)
    booking = BOOKINGS.get(req.booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if _slot_taken(req.new_date, req.new_time):
        raise HTTPException(status_code=409, detail="New slot is not available")

    booking["date"] = req.new_date
    booking["time"] = req.new_time

    return {
        "success": True,
        "message": f"Rescheduled to {req.new_date} at {req.new_time}.",
    }


@app.post("/cancel-booking")
async def cancel_booking(request: Request):
    req = await parse_body(request, CancelBookingRequest)
    booking = BOOKINGS.get(req.booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    booking["status"] = "cancelled"

    return {"success": True, "message": "Appointment cancelled."}


@app.post("/send-confirmation")
async def send_confirmation(request: Request):
    req = await parse_body(request, SendConfirmationRequest)
    booking = BOOKINGS.get(req.booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    subject = f"Appointment Confirmed - {CLINIC_NAME}"
    body = (
        f"Hi {booking['name']},\n\n"
        f"Your appointment is confirmed:\n\n"
        f"  Service: {booking['service']}\n"
        f"  Date: {booking['date']}\n"
        f"  Time: {booking['time']}\n\n"
        f"Booking reference: {booking['booking_id']}\n\n"
        f"If you need to reschedule or cancel, just call us back and reference "
        f"this booking ID.\n\n"
        f"Thank you for choosing {CLINIC_NAME}.\n"
    )

    sent = send_email(booking["email"], subject, body)

    if sent:
        return {"success": True, "message": "Confirmation email sent."}
    else:
        return {
            "success": False,
            "message": "Booking is confirmed, but the confirmation email could not be sent right now.",
        }


@app.get("/debug/bookings")
def debug_bookings():
    return BOOKINGS