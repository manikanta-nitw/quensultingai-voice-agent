# QuensultingAI Voice Agent Backend

FastAPI backend that RetellAI's Function nodes call during the conversation flow.

## Run locally

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Check it's up: open http://localhost:8000 — should return `{"status": "ok", ...}`.

## Expose it to RetellAI (they need a public URL)

Retell's servers need to reach your endpoint over the internet, so `localhost:8000`
alone won't work. Use ngrok:

```bash
ngrok http 8000
```

Copy the `https://xxxx.ngrok-free.app` URL it gives you — that's what you'll
paste into each Function node's URL field in Retell, e.g.
`https://xxxx.ngrok-free.app/check-availability`.

Keep the ngrok terminal open while testing calls in Retell's Test panel.

## Endpoints

| Endpoint | Method | Used by node |
|---|---|---|
| `/check-availability` | POST | Appointment flow > availability check |
| `/book-appointment` | POST | Appointment flow > book |
| `/lookup-booking` | POST | Reschedule / cancel > verify identity |
| `/update-booking` | POST | Reschedule > update |
| `/cancel-booking` | POST | Cancel > cancel |
| `/send-confirmation` | POST | After booking / reschedule |

`/debug/bookings` (GET) — not used by Retell, just lets you peek at what's
stored while testing.

## Current state

In-memory storage only — data resets every time you restart the server.
Google Sheets and real email sending are stubbed with `# TODO` markers in
`main.py`. Wire those up once the conversation flow itself is working end to
end (see the TODOs for `book_appointment` and `send_confirmation`).
