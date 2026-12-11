from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import Organization


class Event(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    class Mode(models.TextChoices):
        OFFLINE = "offline", "Offline"
        ONLINE = "online", "Online"

    class Category(models.TextChoices):
        CONFERENCE = "conference", "Conference"
        WORKSHOP = "workshop", "Workshop"
        MEETUP = "meetup", "Meetup"
        FEST = "fest", "Fest"
        WEBINAR = "webinar", "Webinar"
        OTHER = "other", "Other"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="events")

    # Basic details
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, help_text="Used in the public URL: /event/<slug>/")
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.OFFLINE)
    venue = models.CharField(max_length=255, blank=True, help_text="Address, or meeting link for online events")

    # Organizer & contact
    organizer_name = models.CharField(max_length=150, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)

    # Media
    banner = models.ImageField(upload_to="event_banners/", blank=True)
    logo = models.ImageField(upload_to="event_logos/", blank=True)
    promo_video_url = models.URLField(blank=True)

    # Registration rules
    max_registrations = models.PositiveIntegerField(
        null=True, blank=True, help_text="Overall cap across all ticket categories (blank = no extra cap)"
    )
    registration_start = models.DateTimeField(null=True, blank=True)
    registration_end = models.DateTimeField(null=True, blank=True)
    registrations_closed = models.BooleanField(default=False, help_text="Organizer closed registrations manually")

    # Lifecycle
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    is_taken_down = models.BooleanField(default=False, help_text="Set by platform admin")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-start_time"]
        indexes = [models.Index(fields=["organization", "date"])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._unique_slug()
        super().save(*args, **kwargs)

    def _unique_slug(self):
        base = slugify(self.name)[:200] or "event"
        slug, n = base, 2
        while Event.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base}-{n}"
            n += 1
        return slug

    def get_public_url(self):
        return reverse("registrations:public_event", kwargs={"slug": self.slug})

    # ---- Registration availability -------------------------------------------------
    @property
    def total_registrations(self):
        return self.registrations.count()

    @property
    def seats_remaining(self):
        """Remaining seats under the event-wide cap (None = unlimited)."""
        if self.max_registrations is None:
            return None
        return max(self.max_registrations - self.total_registrations, 0)

    @property
    def is_publicly_visible(self):
        return self.status == self.Status.PUBLISHED and not self.is_taken_down and self.organization.is_active

    def registration_block_reason(self):
        """Return a human-readable reason registration is closed, or None if open."""
        now = timezone.now()
        if not self.is_publicly_visible:
            return "This event is not available."
        if self.registrations_closed:
            return "Registrations are closed."
        if self.registration_start and now < self.registration_start:
            return "Registrations have not opened yet."
        if self.registration_end and now > self.registration_end:
            return "Registrations have ended."
        if self.seats_remaining == 0:
            return "This event is fully booked."
        if not any(t.is_available for t in self.ticket_categories.all()):
            return "All tickets are sold out."
        return None

    @property
    def is_registration_open(self):
        return self.registration_block_reason() is None

    @property
    def display_status(self):
        """(label, colour) for status badges in the organizer UI."""
        if self.is_taken_down:
            return ("Taken down", "red")
        if self.status == self.Status.CANCELLED:
            return ("Cancelled", "gray")
        if self.status == self.Status.DRAFT:
            return ("Draft", "amber")
        if self.date < timezone.localdate():
            return ("Ended", "gray")
        if self.registration_block_reason():
            return ("Registrations closed", "orange")
        return ("Live", "green")

    @property
    def banner_url(self):
        landing = getattr(self, "landing_page", None)
        if landing and landing.banner:
            return landing.banner.url
        return self.banner.url if self.banner else ""


class TicketCategory(models.Model):
    """Free ticket types, e.g. General, Student Pass, VIP — each with its own quantity."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="ticket_categories")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    quantity = models.PositiveIntegerField(help_text="Seats available in this category")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["event", "name"], name="unique_ticket_name_per_event")]

    def __str__(self):
        return f"{self.event.name} – {self.name}"

    @property
    def registered_count(self):
        return self.registrations.count()

    @property
    def seats_remaining(self):
        return max(self.quantity - self.registered_count, 0)

    @property
    def is_available(self):
        return self.seats_remaining > 0


class LandingPage(models.Model):
    """
    No-code landing page config for one event.

    `sections` is an ordered list of dicts, e.g.
        [{"id": "a1b2", "type": "about", "title": "About the Event", "visible": true,
          "content": {"body": "..."}},
         {"type": "speakers", "title": "Speakers", "content": {"items": [{"name": "...", "role": "..."}]}}]
    Order in the list = order on the page, so reordering is just moving list items.
    """

    class Template(models.TextChoices):
        CLASSIC = "classic", "Classic"
        MODERN = "modern", "Modern"

    SECTION_TYPES = [
        ("about", "About the Event"),
        ("schedule", "Event Schedule"),
        ("speakers", "Speakers / Guests"),
        ("sponsors", "Sponsors"),
        ("venue", "Venue Details"),
        ("faqs", "FAQs"),
        ("contact", "Contact Information"),
        ("highlights", "Highlights"),
    ]

    event = models.OneToOneField(Event, on_delete=models.CASCADE, related_name="landing_page")
    template = models.CharField(max_length=20, choices=Template.choices, default=Template.CLASSIC)
    heading = models.CharField(max_length=200, blank=True)
    subheading = models.CharField(max_length=300, blank=True)
    banner = models.ImageField(upload_to="landing_banners/", blank=True)

    # Appearance
    primary_color = models.CharField(max_length=7, default="#4f46e5")
    background_color = models.CharField(max_length=7, default="#ffffff")
    text_color = models.CharField(max_length=7, default="#111827")
    font_family = models.CharField(max_length=50, default="Inter")

    sections = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Landing page: {self.event.name}"


class LandingImage(models.Model):
    """Extra images uploaded for a landing page (gallery / section images)."""

    landing_page = models.ForeignKey(LandingPage, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="landing_images/")
    caption = models.CharField(max_length=200, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)


class FormField(models.Model):
    """One field of an event's dynamic registration form."""

    class FieldType(models.TextChoices):
        SHORT_TEXT = "short_text", "Short text"
        LONG_TEXT = "long_text", "Long text"
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"
        NUMBER = "number", "Number"
        DROPDOWN = "dropdown", "Dropdown"
        RADIO = "radio", "Radio"
        CHECKBOX = "checkbox", "Checkbox"
        DATE = "date", "Date"
        FILE = "file", "File upload"

    CHOICE_TYPES = {FieldType.DROPDOWN, FieldType.RADIO, FieldType.CHECKBOX}

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="form_fields")
    label = models.CharField(max_length=150)
    key = models.SlugField(max_length=60, help_text="Stable key used to store answers, e.g. 'full_name'")
    field_type = models.CharField(max_length=20, choices=FieldType.choices, default=FieldType.SHORT_TEXT)
    required = models.BooleanField(default=False)
    placeholder = models.CharField(max_length=150, blank=True)
    help_text = models.CharField(max_length=255, blank=True)
    options = models.JSONField(default=list, blank=True, help_text="Choices for dropdown/radio/checkbox")
    # Optional custom validation (bonus): min/max length for text, min/max value for numbers
    min_length = models.PositiveIntegerField(null=True, blank=True)
    max_length = models.PositiveIntegerField(null=True, blank=True)
    min_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    max_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    is_core = models.BooleanField(default=False, help_text="Core fields (name, email) cannot be removed")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["event", "key"], name="unique_field_key_per_event")]

    def __str__(self):
        return f"{self.event.name} – {self.label}"

    @property
    def has_options(self):
        return self.field_type in self.CHOICE_TYPES
