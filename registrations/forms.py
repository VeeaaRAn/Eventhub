"""
Builds a Django Form class at runtime from an event's FormField rows.

Each FormField becomes a real Django form field, so the public form gets:
- server-side validation (required, email/phone format, min/max length, number range), and
- matching HTML attributes (required, type="email", pattern, min/max) for client-side validation.
"""
import os
from decimal import Decimal

from django import forms
from django.core.validators import RegexValidator

from accounts.forms import PHONE_RE
from events.models import FormField

from .models import Registration

INPUT = "input"
# Same rule as PHONE_RE, escaped so it is valid in the browser's pattern attribute.
HTML_PHONE_PATTERN = r"\+?[0-9 \-\(\)]{7,20}"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_UPLOADS = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx"}


def validate_upload(f):
    if f.size > MAX_UPLOAD_BYTES:
        raise forms.ValidationError("File must be under 5 MB.")
    if os.path.splitext(f.name)[1].lower() not in ALLOWED_UPLOADS:
        raise forms.ValidationError("Allowed file types: PDF, JPG, PNG, DOC, DOCX.")


def make_field(fd: FormField):
    """Turn one FormField definition into a Django form field."""
    common = {"label": fd.label, "required": fd.required, "help_text": fd.help_text}
    attrs = {"class": INPUT, "placeholder": fd.placeholder} if fd.placeholder else {"class": INPUT}
    t = FormField.FieldType

    if fd.field_type in (t.SHORT_TEXT, t.LONG_TEXT):
        widget = forms.Textarea(attrs={**attrs, "rows": 4}) if fd.field_type == t.LONG_TEXT else forms.TextInput(attrs=attrs)
        default_max = 5000 if fd.field_type == t.LONG_TEXT else 255
        return forms.CharField(widget=widget, min_length=fd.min_length, max_length=fd.max_length or default_max, **common)
    if fd.field_type == t.EMAIL:
        return forms.EmailField(widget=forms.EmailInput(attrs=attrs), max_length=254, **common)
    if fd.field_type == t.PHONE:
        return forms.CharField(
            widget=forms.TextInput(attrs={**attrs, "type": "tel", "pattern": HTML_PHONE_PATTERN}),
            validators=[RegexValidator(PHONE_RE, "Enter a valid phone number.")], max_length=20, **common,
        )
    if fd.field_type == t.NUMBER:
        return forms.DecimalField(
            widget=forms.NumberInput(attrs={**attrs, "step": "any"}),
            min_value=fd.min_value, max_value=fd.max_value, **common,
        )
    choices = [(o, o) for o in fd.options]
    if fd.field_type == t.DROPDOWN:
        return forms.ChoiceField(choices=[("", "Select…")] + choices, widget=forms.Select(attrs={"class": INPUT}), **common)
    if fd.field_type == t.RADIO:
        return forms.ChoiceField(choices=choices, widget=forms.RadioSelect, **common)
    if fd.field_type == t.CHECKBOX:
        return forms.MultipleChoiceField(choices=choices, widget=forms.CheckboxSelectMultiple, **common)
    if fd.field_type == t.DATE:
        return forms.DateField(widget=forms.DateInput(attrs={**attrs, "type": "date"}), **common)
    if fd.field_type == t.FILE:
        return forms.FileField(
            widget=forms.ClearableFileInput(attrs={"class": "block w-full text-sm"}), validators=[validate_upload], **common,
        )
    return forms.CharField(widget=forms.TextInput(attrs=attrs), **common)


class BaseRegistrationForm(forms.Form):
    event = None
    field_defs = []

    def clean_ticket_category(self):
        ticket = self.cleaned_data["ticket_category"]
        if not ticket.is_available:
            raise forms.ValidationError(f"Sorry, {ticket.name} is sold out.")
        return ticket

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("f_email")
        if email and Registration.objects.filter(event=self.event, email__iexact=email).exists():
            self.add_error("f_email", "This email is already registered for this event.")
        return cleaned

    def dynamic_fields(self):
        """Bound fields for the custom questions (everything except the ticket choice)."""
        return [self[f"f_{fd.key}"] for fd in self.field_defs]

    def answers(self):
        """JSON-safe answers keyed by FormField.key, plus uploaded files kept separately."""
        answers, files = {}, {}
        for fd in self.field_defs:
            value = self.cleaned_data.get(f"f_{fd.key}")
            if fd.field_type == FormField.FieldType.FILE:
                if value:
                    files[fd.key] = value
                    answers[fd.key] = value.name
                continue
            if value is None:
                value = ""
            elif isinstance(value, Decimal):
                value = format(value.normalize(), "f")
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            answers[fd.key] = value
        return answers, files


def build_registration_form(event):
    """Return a Form *class* for this event's current registration form."""
    field_defs = list(event.form_fields.all())
    attrs = {
        "event": event,
        "field_defs": field_defs,
        "ticket_category": forms.ModelChoiceField(
            queryset=event.ticket_categories.all(), widget=forms.RadioSelect, empty_label=None, label="Ticket",
            error_messages={"required": "Please choose a ticket."},
        ),
    }
    for fd in field_defs:
        attrs[f"f_{fd.key}"] = make_field(fd)
    return type("RegistrationForm", (BaseRegistrationForm,), attrs)
