from django import forms
from django.utils import timezone
from django.utils.text import slugify

from accounts.forms import StyledFormMixin

from .models import Event

MAX_IMAGE_BYTES = 3 * 1024 * 1024  # 3 MB


def check_image_size(image):
    if image and hasattr(image, "size") and image.size > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Image must be under 3 MB.")
    return image


DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
TIME = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
DATETIME = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class EventForm(StyledFormMixin, forms.ModelForm):
    """Create/edit an event. Steps of the wizard are defined in STEPS."""

    STEPS = [
        ("Basics", "What is your event about?", ["name", "description", "category", "slug"]),
        ("Date & venue", "When and where does it happen?", ["date", "start_time", "end_time", "mode", "venue"]),
        ("Organizer", "Who should attendees contact?", ["organizer_name", "contact_email", "contact_phone"]),
        ("Media", "Make it look great.", ["banner", "logo", "promo_video_url"]),
        ("Registration", "Limits and dates for sign-ups.", ["max_registrations", "registration_start", "registration_end"]),
    ]

    class Meta:
        model = Event
        fields = [
            "name", "description", "category", "slug",
            "date", "start_time", "end_time", "mode", "venue",
            "organizer_name", "contact_email", "contact_phone",
            "banner", "logo", "promo_video_url",
            "max_registrations", "registration_start", "registration_end",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "date": DATE,
            "start_time": TIME,
            "end_time": TIME,
            "registration_start": DATETIME,
            "registration_end": DATETIME,
        }
        labels = {"slug": "Public URL name", "mode": "Online or offline", "venue": "Venue / location"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False
        self.fields["slug"].help_text = "e.g. techfest-2027. Leave blank to generate from the name."
        self.fields["max_registrations"].widget.attrs["min"] = 1

    def clean_slug(self):
        slug = slugify(self.cleaned_data.get("slug") or "")
        if slug and Event.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This URL is already taken. Try another.")
        return slug

    def clean_banner(self):
        return check_image_size(self.cleaned_data.get("banner"))

    def clean_logo(self):
        return check_image_size(self.cleaned_data.get("logo"))

    def clean(self):
        c = super().clean()
        start, end = c.get("start_time"), c.get("end_time")
        if start and end and end <= start:
            self.add_error("end_time", "End time must be after the start time.")
        rs, re_ = c.get("registration_start"), c.get("registration_end")
        if rs and re_ and re_ <= rs:
            self.add_error("registration_end", "Registration must close after it opens.")
        day = c.get("date")
        if day and not self.instance.pk and day < timezone.localdate():
            self.add_error("date", "The event date can't be in the past.")
        if c.get("mode") == Event.Mode.OFFLINE and not c.get("venue"):
            self.add_error("venue", "A venue is required for offline events.")
        return c

    def steps(self):
        """Bound fields grouped by wizard step, for the template."""
        return [(title, desc, [self[n] for n in names]) for title, desc, names in self.STEPS]

    def first_step_with_errors(self):
        for i, (_, _, names) in enumerate(self.STEPS):
            if any(n in self.errors for n in names):
                return i
        return 0


class RegistrationSettingsForm(StyledFormMixin, forms.ModelForm):
    """Event-wide capacity and registration window, edited on the Tickets page."""

    class Meta:
        model = Event
        fields = ["max_registrations", "registration_start", "registration_end"]
        widgets = {"registration_start": DATETIME, "registration_end": DATETIME}

    def clean(self):
        c = super().clean()
        rs, re_ = c.get("registration_start"), c.get("registration_end")
        if rs and re_ and re_ <= rs:
            self.add_error("registration_end", "Registration must close after it opens.")
        cap = c.get("max_registrations")
        if cap is not None and self.instance.pk and cap < self.instance.total_registrations:
            self.add_error("max_registrations", f"Already {self.instance.total_registrations} registrations; the limit can't be lower.")
        return c
