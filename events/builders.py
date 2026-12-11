"""
Validation + saving for the three no-code builders.

Each builder page keeps its state in the browser (Alpine.js) and submits it as one
JSON string. Nothing from that JSON is trusted: every function here whitelists keys,
checks types and lengths, and returns a list of human-readable errors. Data is only
written when there are no errors, inside a transaction.
"""
import re
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils.text import slugify

from .models import FormField, LandingPage, TicketCategory

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
FONTS = ["Inter", "Poppins", "Roboto", "Montserrat", "Lora", "Playfair Display"]

# Schema for each landing-page section type: optional body text + a list of items.
# item_fields: (key, label, kind) where kind is "text", "textarea" or "url".
SECTION_SCHEMAS = {
    "about": {"label": "About the Event", "body": True, "item_label": None, "item_fields": []},
    "highlights": {"label": "Highlights", "body": True, "item_label": "Highlight",
                   "item_fields": [("text", "Highlight", "text")]},
    "schedule": {"label": "Event Schedule", "body": False, "item_label": "Session",
                 "item_fields": [("time", "Time", "text"), ("title", "Title", "text"), ("description", "Details", "textarea")]},
    "speakers": {"label": "Speakers / Guests", "body": False, "item_label": "Speaker",
                 "item_fields": [("name", "Name", "text"), ("role", "Role / organization", "text"),
                                 ("bio", "Short bio", "textarea"), ("photo_url", "Photo URL", "url")]},
    "sponsors": {"label": "Sponsors", "body": False, "item_label": "Sponsor",
                 "item_fields": [("name", "Name", "text"), ("tier", "Tier (e.g. Gold)", "text"),
                                 ("website", "Website", "url"), ("logo_url", "Logo URL", "url")]},
    "venue": {"label": "Venue Details", "body": True, "item_label": "Detail",
              "item_fields": [("label", "Label (e.g. Parking)", "text"), ("value", "Detail", "text")]},
    "faqs": {"label": "FAQs", "body": False, "item_label": "Question",
             "item_fields": [("question", "Question", "text"), ("answer", "Answer", "textarea")]},
    "contact": {"label": "Contact Information", "body": True, "item_label": "Contact",
                "item_fields": [("label", "Label (e.g. Email)", "text"), ("value", "Value", "text")]},
}


def _s(value, max_len):
    """Coerce to a trimmed string with a maximum length."""
    if value is None:
        return ""
    return str(value).strip()[:max_len]


def _safe_url(value):
    """Allow only http(s) links and our own media files (blocks javascript: URLs)."""
    url = _s(value, 500)
    if url.startswith(("http://", "https://", "/media/")):
        return url
    return ""


# ---------------------------------------------------------------- landing page

def clean_landing_payload(data):
    """Validate the landing builder JSON. Returns (cleaned_dict, errors)."""
    if not isinstance(data, dict):
        return None, ["Invalid data received. Please try again."]
    errors = []
    out = {
        "template": data.get("template"),
        "heading": _s(data.get("heading"), 200),
        "subheading": _s(data.get("subheading"), 300),
        "font_family": data.get("font_family"),
    }
    if out["template"] not in LandingPage.Template.values:
        errors.append("Choose a valid template.")
    if out["font_family"] not in FONTS:
        errors.append("Choose a valid font.")
    for key in ("primary_color", "background_color", "text_color"):
        val = _s(data.get(key), 7)
        if not HEX_RE.match(val):
            errors.append(f"{key.replace('_', ' ').capitalize()} must be a hex colour like #4f46e5.")
        out[key] = val

    raw_sections = data.get("sections")
    if not isinstance(raw_sections, list):
        return None, errors + ["Sections are missing."]
    sections = []
    for raw in raw_sections[:25]:
        if not isinstance(raw, dict) or raw.get("type") not in SECTION_SCHEMAS:
            continue
        schema = SECTION_SCHEMAS[raw["type"]]
        content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
        items = []
        for item in (content.get("items") or [])[:50]:
            if not isinstance(item, dict):
                continue
            clean_item = {}
            for key, _label, kind in schema["item_fields"]:
                clean_item[key] = _safe_url(item.get(key)) if kind == "url" else _s(item.get(key), 2000)
            if any(clean_item.values()):  # drop completely empty rows
                items.append(clean_item)
        sections.append({
            "id": re.sub(r"[^a-zA-Z0-9]", "", _s(raw.get("id"), 20)) or uuid.uuid4().hex[:8],
            "type": raw["type"],
            "title": _s(raw.get("title"), 120) or schema["label"],
            "visible": bool(raw.get("visible", True)),
            "content": {"body": _s(content.get("body"), 10000) if schema["body"] else "", "items": items},
        })
    out["sections"] = sections
    return out, errors


def landing_state(landing):
    """Current landing page as a dict for the builder."""
    return {
        "template": landing.template,
        "heading": landing.heading,
        "subheading": landing.subheading,
        "primary_color": landing.primary_color,
        "background_color": landing.background_color,
        "text_color": landing.text_color,
        "font_family": landing.font_family,
        "sections": landing.sections,
    }


# ---------------------------------------------------------------- form fields

def _opt_int(value, name, errors, label):
    if value in (None, ""):
        return None
    try:
        n = int(value)
        if n < 0:
            raise ValueError
        return n
    except (TypeError, ValueError):
        errors.append(f"{label}: {name} must be a whole number.")
        return None


def _opt_dec(value, name, errors, label):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        errors.append(f"{label}: {name} must be a number.")
        return None


def form_fields_state(event):
    return [
        {
            "id": f.pk, "label": f.label, "key": f.key, "field_type": f.field_type, "required": f.required,
            "placeholder": f.placeholder, "help_text": f.help_text, "options": f.options,
            "min_length": f.min_length, "max_length": f.max_length,
            "min_value": float(f.min_value) if f.min_value is not None else None,
            "max_value": float(f.max_value) if f.max_value is not None else None,
            "is_core": f.is_core,
        }
        for f in event.form_fields.all()
    ]


def save_form_fields(event, raw_fields):
    """Validate and sync the registration form. Returns a list of errors (empty = saved)."""
    if not isinstance(raw_fields, list):
        return ["Invalid data received. Please try again."]
    existing = {f.pk: f for f in event.form_fields.all()}
    errors, cleaned = [], []

    for i, raw in enumerate(raw_fields[:60]):
        if not isinstance(raw, dict):
            continue
        obj = existing.get(raw.get("id")) if isinstance(raw.get("id"), int) else None
        label = _s(raw.get("label"), 150)
        name = f"Field {i + 1} ({label or 'untitled'})"
        if not label:
            errors.append(f"Field {i + 1}: a label is required.")
            continue

        if obj and obj.is_core:
            # Core fields (name, email) keep their key and type and are always required.
            ftype, key, required = obj.field_type, obj.key, True
        else:
            ftype = raw.get("field_type")
            if ftype not in FormField.FieldType.values:
                errors.append(f"{name}: choose a valid field type.")
                continue
            # Keys never change once created, so stored answers stay linked to their field.
            key = obj.key if obj else (slugify(raw.get("key") or label).replace("-", "_")[:50] or f"field_{i + 1}")
            required = bool(raw.get("required"))

        options = []
        if ftype in FormField.CHOICE_TYPES:
            for opt in raw.get("options") or []:
                opt = _s(opt, 100)
                if opt and opt not in options:
                    options.append(opt)
            if not options:
                errors.append(f"{name}: add at least one option.")

        min_len = _opt_int(raw.get("min_length"), "min length", errors, name)
        max_len = _opt_int(raw.get("max_length"), "max length", errors, name)
        min_val = _opt_dec(raw.get("min_value"), "min value", errors, name)
        max_val = _opt_dec(raw.get("max_value"), "max value", errors, name)
        if min_len is not None and max_len is not None and min_len > max_len:
            errors.append(f"{name}: min length can't be more than max length.")
        if min_val is not None and max_val is not None and min_val > max_val:
            errors.append(f"{name}: min value can't be more than max value.")

        cleaned.append({
            "obj": obj, "label": label, "key": key, "field_type": ftype, "required": required,
            "placeholder": _s(raw.get("placeholder"), 150), "help_text": _s(raw.get("help_text"), 255),
            "options": options, "min_length": min_len, "max_length": max_len,
            "min_value": min_val, "max_value": max_val,
        })

    kept_pks = {c["obj"].pk for c in cleaned if c["obj"]}
    if any(f.is_core and f.pk not in kept_pks for f in existing.values()):
        errors.append("Full name and email are required fields and can't be removed.")
    if errors:
        return errors

    # Make keys of new fields unique (existing keys are already unique).
    used = {c["key"] for c in cleaned if c["obj"]}
    for c in cleaned:
        if c["obj"] is None:
            base, n = c["key"], 2
            while c["key"] in used:
                c["key"] = f"{base}_{n}"
                n += 1
            used.add(c["key"])

    with transaction.atomic():
        event.form_fields.exclude(pk__in=kept_pks).delete()  # delete first so re-added keys don't clash
        for order, c in enumerate(cleaned):
            obj = c.pop("obj") or FormField(event=event, is_core=False)
            for attr, value in c.items():
                setattr(obj, attr, value)
            obj.order = order
            obj.save()
    return []


# ---------------------------------------------------------------- tickets

def tickets_state(event):
    return [
        {"id": t.pk, "name": t.name, "description": t.description, "quantity": t.quantity,
         "registered": t.registered_count}
        for t in event.ticket_categories.all()
    ]


def save_tickets(event, raw_tickets):
    """Validate and sync ticket categories. Returns a list of errors (empty = saved)."""
    if not isinstance(raw_tickets, list):
        return ["Invalid data received. Please try again."]
    existing = {t.pk: t for t in event.ticket_categories.all()}
    errors, cleaned, names = [], [], set()

    for i, raw in enumerate(raw_tickets[:20]):
        if not isinstance(raw, dict):
            continue
        obj = existing.get(raw.get("id")) if isinstance(raw.get("id"), int) else None
        name = _s(raw.get("name"), 100)
        label = f"Ticket {i + 1} ({name or 'untitled'})"
        if not name:
            errors.append(f"Ticket {i + 1}: a name is required.")
        elif name.lower() in names:
            errors.append(f"{label}: ticket names must be unique.")
        names.add(name.lower())
        try:
            qty = int(raw.get("quantity"))
            if qty < 1:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"{label}: quantity must be at least 1.")
            qty = 0
        if obj and qty and qty < obj.registered_count:
            errors.append(f"{label}: {obj.registered_count} people already registered; quantity can't be lower.")
        cleaned.append({"obj": obj, "name": name, "description": _s(raw.get("description"), 255), "quantity": qty})

    if not cleaned:
        errors.append("Add at least one ticket category.")
    kept = {c["obj"].pk for c in cleaned if c["obj"]}
    for t in existing.values():
        if t.pk not in kept and t.registered_count:
            errors.append(f"'{t.name}' has registrations and can't be removed.")
    if errors:
        return errors

    with transaction.atomic():
        event.ticket_categories.exclude(pk__in=kept).delete()
        for order, c in enumerate(cleaned):
            obj = c.pop("obj") or TicketCategory(event=event)
            for attr, value in c.items():
                setattr(obj, attr, value)
            obj.order = order
            obj.save()
    return []
