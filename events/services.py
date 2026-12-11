"""Business logic that shouldn't live in views."""
import uuid

from django.db import transaction

from .models import Event, FormField, LandingPage, TicketCategory

DEFAULT_FORM_FIELDS = [
    # (label, key, type, required, is_core)
    ("Full name", "full_name", FormField.FieldType.SHORT_TEXT, True, True),
    ("Email", "email", FormField.FieldType.EMAIL, True, True),
    ("Phone", "phone", FormField.FieldType.PHONE, False, False),
]

DEFAULT_SECTIONS = ["about", "schedule", "speakers", "venue", "faqs", "contact"]


def new_section(section_type, title=None):
    titles = dict(LandingPage.SECTION_TYPES)
    return {
        "id": uuid.uuid4().hex[:8],
        "type": section_type,
        "title": title or titles.get(section_type, section_type.title()),
        "visible": True,
        "content": {"body": "", "items": []},
    }


@transaction.atomic
def create_event_defaults(event: Event):
    """Give a brand-new event a landing page, starter form fields and a General ticket."""
    LandingPage.objects.get_or_create(
        event=event,
        defaults={
            "heading": event.name,
            "sections": [new_section(t) for t in DEFAULT_SECTIONS],
        },
    )
    if not event.form_fields.exists():
        FormField.objects.bulk_create(
            FormField(event=event, label=l, key=k, field_type=t, required=r, is_core=c, order=i)
            for i, (l, k, t, r, c) in enumerate(DEFAULT_FORM_FIELDS)
        )
    if not event.ticket_categories.exists():
        TicketCategory.objects.create(event=event, name="General", quantity=event.max_registrations or 100)
