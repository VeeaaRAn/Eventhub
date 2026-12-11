import base64
import io
import logging

import qrcode
from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string

from events.models import Event, TicketCategory

from .models import Registration, RegistrationFile

log = logging.getLogger(__name__)


class RegistrationError(Exception):
    """Raised when a registration can't be completed (sold out, closed, duplicate)."""


@transaction.atomic
def register(event, form):
    """
    Save a registration after re-checking availability inside a transaction.

    select_for_update() locks the event and ticket rows (on PostgreSQL), so two people
    submitting at the same moment can't both take the last seat.
    """
    event = Event.objects.select_for_update().get(pk=event.pk)
    reason = event.registration_block_reason()
    if reason:
        raise RegistrationError(reason)
    ticket = TicketCategory.objects.select_for_update().get(pk=form.cleaned_data["ticket_category"].pk, event=event)
    if not ticket.is_available:
        raise RegistrationError(f"Sorry, {ticket.name} just sold out. Please pick another ticket.")

    answers, files = form.answers()
    try:
        with transaction.atomic():
            reg = Registration.objects.create(
                event=event,
                ticket_category=ticket,
                full_name=str(answers.get("full_name", ""))[:150],
                email=str(answers.get("email", "")).lower(),
                phone=str(answers.get("phone", ""))[:20],
                answers=answers,
            )
    except IntegrityError:
        raise RegistrationError("This email is already registered for this event.")
    for key, f in files.items():
        RegistrationFile.objects.create(registration=reg, field_key=key, file=f)
    return reg


def qr_png_bytes(registration):
    payload = f"EVENTHUB|{registration.registration_id}|{registration.event.slug}"
    img = qrcode.make(payload, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def qr_data_uri(registration):
    return "data:image/png;base64," + base64.b64encode(qr_png_bytes(registration)).decode()


def send_confirmation(request, registration):
    """Email the participant. Failures are logged, never shown as a failed registration."""
    ctx = {
        "reg": registration,
        "event": registration.event,
        "confirmation_url": request.build_absolute_uri(
            f"/event/{registration.event.slug}/registered/{registration.registration_id}/"
        ),
    }
    try:
        send_mail(
            subject=f"You're registered: {registration.event.name}",
            message=render_to_string("emails/registration_confirmation.txt", ctx),
            html_message=render_to_string("emails/registration_confirmation.html", ctx),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[registration.email],
        )
        registration.confirmation_sent = True
        registration.save(update_fields=["confirmation_sent"])
    except Exception:  # noqa: BLE001 - email problems must not break registration
        log.exception("Could not send confirmation email for %s", registration.registration_id)
