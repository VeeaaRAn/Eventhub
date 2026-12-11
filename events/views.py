import json
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from registrations.forms import build_registration_form

from . import builders
from .access import get_org_event_or_404, org_events, org_required
from .forms import EventForm, RegistrationSettingsForm, check_image_size
from .models import Event, FormField, LandingImage, LandingPage
from .services import create_event_defaults


def _load_json(request, name="payload"):
    try:
        return json.loads(request.POST.get(name, ""))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- list / create / edit

@org_required
def event_list(request):
    events = org_events(request.user).annotate(reg_count=Count("registrations")).select_related("landing_page")
    status = request.GET.get("status")
    if status in Event.Status.values:
        events = events.filter(status=status)
    return render(request, "events/list.html", {"events": events, "status": status, "statuses": Event.Status.choices})


@org_required
def event_create(request):
    form = EventForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        event = form.save(commit=False)
        event.organization = request.org  # never taken from the form
        event.organizer_name = event.organizer_name or request.org.name
        event.contact_email = event.contact_email or request.user.email
        event.save()
        create_event_defaults(event)
        messages.success(request, "Event created! Next, design your landing page.")
        return redirect("events:detail", pk=event.pk)
    if request.method == "POST":
        messages.error(request, "Please fix the highlighted fields.")
    return render(request, "events/form.html", {"form": form, "is_create": True, "start_step": form.first_step_with_errors()})


@org_required
def event_edit(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    form = EventForm(request.POST or None, request.FILES or None, instance=event)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Event details saved.")
        return redirect("events:detail", pk=event.pk)
    if request.method == "POST":
        messages.error(request, "Please fix the highlighted fields.")
    return render(request, "events/form.html", {
        "form": form, "event": event, "is_create": False, "start_step": form.first_step_with_errors(), "tab": "edit",
    })


# ---------------------------------------------------------------- overview & actions

@org_required
def event_detail(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    tickets = event.ticket_categories.annotate(reg_count=Count("registrations"))
    for t in tickets:
        t.remaining = max(t.quantity - t.reg_count, 0)
        t.percent = round(100 * t.reg_count / t.quantity) if t.quantity else 0
    total = event.total_registrations
    seats_left = sum(t.remaining for t in tickets)
    if event.seats_remaining is not None:
        seats_left = min(seats_left, event.seats_remaining)

    daily = (
        event.registrations.annotate(day=TruncDate("created_at")).values("day").annotate(n=Count("id")).order_by("day")
    )
    chart = {"labels": [d["day"].strftime("%d %b") for d in daily], "values": [d["n"] for d in daily]}

    landing = getattr(event, "landing_page", None)
    checklist = [
        ("Add event details", True, "events:edit"),
        ("Design the landing page", bool(landing and landing.updated_at > event.created_at + timedelta(seconds=5)), "events:landing"),
        ("Set up the registration form", event.form_fields.count() > 2, "events:form_builder"),
        ("Configure ticket categories", tickets.count() > 0, "events:tickets"),
        ("Publish your event", event.status == Event.Status.PUBLISHED, None),
    ]
    return render(request, "events/detail.html", {
        "event": event, "tickets": tickets, "total": total, "seats_left": seats_left, "chart": chart,
        "recent": event.registrations.select_related("ticket_category")[:5], "checklist": checklist,
        "public_url": request.build_absolute_uri(event.get_public_url()), "tab": "overview",
        "days_to_go": (event.date - timezone.localdate()).days,
        "days_abs": abs((event.date - timezone.localdate()).days),
    })


ACTIONS = {
    "publish": "Event published! It's now live at its public link.",
    "unpublish": "Event unpublished. It's no longer visible to the public.",
    "close": "Registrations closed.",
    "reopen": "Registrations reopened.",
    "cancel": "Event cancelled.",
    "delete": "Event deleted.",
}


@org_required
@require_POST
def event_action(request, pk, action):
    event = get_org_event_or_404(request.user, pk=pk)
    if action not in ACTIONS:
        messages.error(request, "Unknown action.")
        return redirect("events:detail", pk=pk)
    if action == "publish":
        if not event.ticket_categories.exists():
            messages.error(request, "Add at least one ticket category before publishing.")
            return redirect("events:tickets", pk=pk)
        event.status = Event.Status.PUBLISHED
    elif action == "unpublish":
        event.status = Event.Status.DRAFT
    elif action == "close":
        event.registrations_closed = True
    elif action == "reopen":
        event.registrations_closed = False
    elif action == "cancel":
        event.status = Event.Status.CANCELLED
        event.registrations_closed = True
    elif action == "delete":
        event.delete()
        messages.success(request, ACTIONS[action])
        return redirect("events:list")
    event.save()
    messages.success(request, ACTIONS[action])
    return redirect("events:detail", pk=pk)


# ---------------------------------------------------------------- builders

@org_required
def landing_builder(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    landing, _ = LandingPage.objects.get_or_create(event=event, defaults={"heading": event.name})
    errors, state = [], None

    if request.method == "POST":
        cleaned, errors = builders.clean_landing_payload(_load_json(request))
        banner = request.FILES.get("banner")
        new_images = request.FILES.getlist("images")
        for f in [banner, *new_images]:
            if f is None:
                continue
            try:
                forms.ImageField().clean(f)
                check_image_size(f)
            except forms.ValidationError as e:
                errors.append(f"{f.name}: {' '.join(e.messages)}")
        if not errors:
            for attr, value in cleaned.items():
                setattr(landing, attr, value)
            if request.POST.get("remove_banner"):
                landing.banner = ""
            if banner:
                landing.banner = banner
            landing.save()
            delete_ids = [int(i) for i in request.POST.getlist("delete_images") if i.isdigit()]
            landing.images.filter(pk__in=delete_ids).delete()  # scoped to this landing page
            for f in new_images[:10]:
                LandingImage.objects.create(landing_page=landing, image=f)
            messages.success(request, "Landing page saved.")
            if request.POST.get("then") == "preview":
                return redirect("events:preview", pk=pk)
            return redirect("events:landing", pk=pk)
        state = cleaned  # re-show what the user submitted

    schemas = {
        k: {"label": v["label"], "body": v["body"], "item_label": v["item_label"], "item_fields": v["item_fields"]}
        for k, v in builders.SECTION_SCHEMAS.items()
    }
    return render(request, "events/landing_builder.html", {
        "event": event, "landing": landing, "errors": errors, "tab": "landing",
        "state": state or builders.landing_state(landing), "schemas": schemas, "fonts": builders.FONTS,
        "templates": LandingPage.Template.choices, "images": landing.images.all(),
    })


PRESET_FIELDS = [
    {"label": "Phone", "key": "phone", "field_type": "phone"},
    {"label": "College / University", "key": "college", "field_type": "short_text"},
    {"label": "Course / Branch", "key": "course", "field_type": "short_text"},
    {"label": "Year of study", "key": "year_of_study", "field_type": "dropdown",
     "options": ["1st year", "2nd year", "3rd year", "4th year", "Postgraduate"]},
    {"label": "Company", "key": "company", "field_type": "short_text"},
    {"label": "Designation", "key": "designation", "field_type": "short_text"},
    {"label": "Age", "key": "age", "field_type": "number", "min_value": 1, "max_value": 120},
    {"label": "Gender", "key": "gender", "field_type": "radio",
     "options": ["Female", "Male", "Non-binary", "Prefer not to say"]},
    {"label": "Address", "key": "address", "field_type": "long_text"},
]


@org_required
def form_builder(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    errors, state = [], None
    if request.method == "POST":
        data = _load_json(request)
        errors = builders.save_form_fields(event, data)
        if not errors:
            messages.success(request, "Registration form saved.")
            return redirect("events:form_builder", pk=pk)
        state = data if isinstance(data, list) else None
    return render(request, "events/form_builder.html", {
        "event": event, "errors": errors, "tab": "form",
        "state": state if state is not None else builders.form_fields_state(event),
        "field_types": FormField.FieldType.choices, "presets": PRESET_FIELDS,
    })


@org_required
def tickets(request, pk):
    event = get_org_event_or_404(request.user, pk=pk)
    settings_form = RegistrationSettingsForm(request.POST or None, instance=event)
    errors, state = [], None
    if request.method == "POST":
        data = _load_json(request)
        settings_ok = settings_form.is_valid()
        errors = builders.save_tickets(event, data) if settings_ok else []
        if settings_ok and not errors:
            settings_form.save()
            messages.success(request, "Tickets and registration settings saved.")
            return redirect("events:tickets", pk=pk)
        state = data if isinstance(data, list) else None
    return render(request, "events/tickets.html", {
        "event": event, "errors": errors, "settings_form": settings_form, "tab": "tickets",
        "state": state if state is not None else builders.tickets_state(event),
    })


@org_required
def preview(request, pk):
    """Organizer-only preview of the public page, even while the event is a draft."""
    event = get_org_event_or_404(request.user, pk=pk)
    from registrations.views import public_context  # local import avoids a circular import

    ctx = public_context(event, build_registration_form(event)())
    ctx["is_preview"] = True
    return render(request, "public/event_page.html", ctx)
