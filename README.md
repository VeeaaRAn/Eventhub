# EventHub

A small event platform where organizations sign up, create events, design a public page for each one without writing code, and collect free registrations.

**Live demo:** https://eventhub-q3uh.onrender.com/accounts/login/?next=/ · **Demo video:** (https://youtu.be/RNL7cu04k8o)

## What it does

There are three kinds of users:

- **Organizations** sign up, create events through a five-step form, design the event page, choose the questions on the registration form, set ticket types and seat limits, then publish. Afterwards they can see who registered, search and filter the list, and export it to CSV.
- **Visitors** don't need an account. They open an event link (like `/event/techfest-2027/`), pick a ticket, fill in the form, and get a confirmation page with a QR code plus a confirmation email.
- **The platform admin** uses `/admin/` to see every organization and event, deactivate an organization, or take down an event.

An organization can only ever see its own events and registrations. This is checked on the server, not just hidden in the UI: asking for another organization's event returns a 404.

## Tech stack, and why

- **Django 5 (Python).** Login, password hashing, forms, validation, database migrations and an admin panel all come built in. That let me spend the three days on the actual product.
- **PostgreSQL** in production, SQLite locally. The data is relational (organizations → events → tickets → registrations), so I wanted real foreign keys and constraints. The flexible parts, page sections and form answers, are stored as JSON.
- **Django templates + Tailwind CSS + Alpine.js.** Pages are rendered on the server, and Alpine handles the interactive parts like the builders, tabs and counters. That's one codebase with no separate frontend app or API to maintain.
- **Chart.js** for the charts, **qrcode** for the tickets, and **Cloudinary** (optional) for images in production.

## Run it locally

You need Python 3.11 or newer.

```bash
git clone <repo-url>
cd eventhub
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell
# source .venv/bin/activate         # macOS / Linux
pip install -r requirements.txt
copy .env.example .env              # macOS / Linux: cp .env.example .env
python manage.py migrate
python manage.py seed_demo          # test accounts + a fully set-up sample event
python manage.py runserver
```

Open http://127.0.0.1:8000. Leave `DATABASE_URL` empty in `.env` to use SQLite. Confirmation emails are printed in the terminal unless you add SMTP settings. Run the tests with `python manage.py test`.

## Test accounts

| Who | Email | Password |
|---|---|---|
| Organization | demo@eventhub.test | Demo@12345 |
| Second organization (to check isolation) | other@eventhub.test | Other@12345 |
| Platform admin (`/admin/`) | admin@eventhub.test | Admin@12345 |

The demo organization already has a published event, **TechFest 2027**, with sections, three ticket types and a few registrations. Run `python manage.py seed_demo --reset` to rebuild it.

## Database

```mermaid
erDiagram
    User ||--o| Organization : owns
    Organization ||--o{ Event : creates
    Event ||--|| LandingPage : has
    LandingPage ||--o{ LandingImage : has
    Event ||--o{ FormField : "asks"
    Event ||--o{ TicketCategory : offers
    Event ||--o{ Registration : receives
    TicketCategory ||--o{ Registration : "chosen in"
    Registration ||--o{ RegistrationFile : uploads
```

| Table | What it holds |
|---|---|
| `User` | Login (email + hashed password). One per organization, plus the admin. |
| `Organization` | Name, phone, logo, description, active flag. |
| `Event` | Details, date/time, venue, mode, media, seat cap, registration window, status, unique slug for the URL. |
| `LandingPage` | Template, heading, colours, font, and `sections` as an ordered JSON list. |
| `FormField` | One row per question: label, type, required, options, min/max rules, order. |
| `TicketCategory` | Name, description, quantity. |
| `Registration` | Registration ID, ticket, name/email/phone, and all `answers` as JSON. |

A few decisions worth explaining:

- **Answers are JSON, keyed by each field's `key`.** Every event has a different form, so this avoids changing the schema per event. Name, email and phone are also copied into real columns so search and the "one registration per email per event" rule are fast and enforced by the database.
- **Sections are an ordered JSON list.** Adding, removing and reordering sections is just list editing.
- **Overbooking protection:** the final seat check and the save happen in one transaction with row locks (`select_for_update`). Two people can't both take the last seat.

## Features

Everything in Core modules 1–9 works end to end:

- Organization sign-up, login, logout, and a dashboard (totals, upcoming and past events, a 14-day registrations chart, recent sign-ups)
- Five-step event creation with validation in the browser and on the server
- Landing page builder: two templates, eight section types, add/remove/reorder/hide sections, colours, fonts, banner and gallery uploads, preview before publishing
- Form builder: all required field types plus file upload, required/optional, options, min/max rules, quick-add common questions, live preview
- Ticket categories with quantities, an overall seat limit, and registration open/close dates. Registration closes automatically when seats run out or the end date passes.
- Publish, unpublish, close or reopen registrations, cancel, delete
- Public registration with a unique ID, confirmation page and confirmation email
- Per-event stats, a participant list with search and filters, participant details, and CSV export

Bonus items I added: the admin panel, QR code tickets, a second template, registration charts, file-upload fields, custom validation rules, and automated tests (26) covering access control, validation, capacity and CSV export.

**Skipped / known issues**

- Sections are reordered with up/down buttons, not drag-and-drop.
- Tailwind loads from its CDN to keep setup simple. A production build would compile it.
- Uploaded files aren't virus-scanned.

## Assumptions

- One login per organization (the owner).
- One registration per email per event.
- Full name and email are always on the form. Everything else, phone included, can be removed.
- If a ticket's quantity and the event's overall cap are both set, registration stops at whichever runs out first.
- A form field's internal key never changes, so old answers stay linked even if the label is edited. Removing a field keeps answers people already gave.
- Cancelled events stay at their URL with a "cancelled" notice, and registration is closed.
- Times use the server time zone (`TIME_ZONE` in `.env`).
