import csv
import re

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from events.access import get_org_event_or_404, org_required
from events.models import Event

from .forms import build_registration_form
from .models import Registration
from .services import RegistrationError, qr_data_uri, qr_png_bytes, register, send_confirmation


# ---------------------------------------------------------------- public pages (no login)

def public_context(event, form):
    landing = getattr(event, "landing_page", None)
    tickets = list(event.ticket_categories.all())
    seats_left = sum(t.seats_remaining for t in tickets)
    if event.seats_remaining is not None:
        seats_left = min(seats_left, event.seats_remaining)
    return {
        "event": event,
        "landing": landing,
        "sections": [s for s in (landing.sections if landing else []) if s.get("visible", True)],
        "form": form,
        "tickets": tickets,
        "seats_left": seats_left,
        "block_reason": event.registration_block_reason(),
        "images": landing.images.all() if landing else [],
    }


def public_event(request, slug):
    event = get_object_or_404(Event.objects.select_related("organization", "landing_page"), slug=slug)
    if not event.is_publicly_visible:
        raise Http404
    FormClass = build_registration_form(event)
    form = FormClass(request.POST or None, request.FILES or None)

    if request.method == "POST":
        reason = event.registration_block_reason()
        if reason:
            messages.error(request, reason)
            return redirect(event.get_public_url())
        if form.is_valid():
            try:
                reg = register(event, form)
            except RegistrationError as e:
                form.add_error(None, str(e))
            else:
                send_confirmation(request, reg)
                return redirect("registrations:confirmation", slug=event.slug, registration_id=reg.registration_id)

    ctx = public_context(event, form)
    ctx["has_errors"] = bool(form.errors)
    return render(request, "public/event_page.html", ctx)


def confirmation(request, slug, registration_id):
    reg = get_object_or_404(
        Registration.objects.select_related("event", "ticket_category"), registration_id=registration_id, event__slug=slug
    )
    return render(request, "public/confirmation.html", {"reg": reg, "event": reg.event, "qr": qr_data_uri(reg)})


def ticket_qr(request, registration_id):
    reg = get_object_or_404(Registration.objects.select_related("event"), registration_id=registration_id)
    response = HttpResponse(qr_png_bytes(reg), content_type="image/png")
    response["Content-Disposition"] = f'attachment; filename="ticket-{reg.registration_id}.png"'
    return response


# ---------------------------------------------------------------- organizer: participants

def filter_participants(event, params):
    qs = event.registrations.select_related("ticket_category")
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(full_name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q) | Q(registration_id__icontains=q)
        )
    ticket = params.get("ticket")
    if ticket and ticket.isdigit():
        qs = qs.filter(ticket_category_id=int(ticket))
    date_from, date_to = parse_date(params.get("from") or ""), parse_date(params.get("to") or "")
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)
    return qs


@org_required
def participants(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    qs = filter_participants(event, request.GET)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "registrations/participants.html", {
        "event": event, "page": page, "tickets": event.ticket_categories.all(), "params": request.GET,
        "querystring": query.urlencode(), "filtered_count": qs.count(), "tab": "participants",
    })


def answer_rows(reg, form_fields):
    """(label, value) pairs: current form fields first, then answers to fields since removed."""
    rows, seen = [], set()
    for fd in form_fields:
        value = reg.answers.get(fd.key, "")
        rows.append((fd.label, ", ".join(value) if isinstance(value, list) else value))
        seen.add(fd.key)
    for key, value in reg.answers.items():
        if key not in seen:
            rows.append((key.replace("_", " ").capitalize() + " (removed field)", value))
    return rows


@org_required
def participant_detail(request, pk, reg_pk):
    event = get_org_event_or_404(request.user, pk=pk)
    reg = get_object_or_404(event.registrations.select_related("ticket_category"), pk=reg_pk)
    return render(request, "registrations/participant_detail.html", {
        "event": event, "reg": reg, "rows": answer_rows(reg, event.form_fields.all()),
        "files": reg.files.all(), "tab": "participants",
    })


PLAIN_NUMBER = re.compile(r"[+-][\d\s().-]*")


def _csv_safe(value):
    """
    Stop spreadsheet formula injection: Excel runs cells starting with = + - @ as formulas.
    Such cells get a leading apostrophe, except plain numbers like phone "+91 98765 43210".
    """
    value = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    if value[:1] in ("=", "@", "\t", "\r") or (value[:1] in ("+", "-") and not PLAIN_NUMBER.fullmatch(value)):
        return "'" + value
    return value


@org_required
def export_csv(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    qs = filter_participants(event, request.GET)
    extra_fields = [fd for fd in event.form_fields.all() if fd.key not in ("full_name", "email", "phone")]

    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{event.slug}-participants-{stamp}.csv"'
    response.write("﻿")  # BOM so Excel opens UTF-8 correctly
    writer = csv.writer(response)
    writer.writerow(["Registration ID", "Full name", "Email", "Phone", "Ticket", "Registered at"]
                    + [fd.label for fd in extra_fields])
    for r in qs.iterator():
        writer.writerow([_csv_safe(v) for v in [
            r.registration_id, r.full_name, r.email, r.phone, r.ticket_category.name,
            timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M"),
            *[r.answers.get(fd.key, "") for fd in extra_fields],
        ]])
    return response
