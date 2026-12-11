import secrets

from django.db import models

from events.models import Event, TicketCategory


def generate_registration_id():
    """Short, human-friendly, hard-to-guess ID, e.g. 'REG-7K3QZ9PA'."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I to avoid confusion
    return "REG-" + "".join(secrets.choice(alphabet) for _ in range(8))


class Registration(models.Model):
    """
    One participant's registration.

    `answers` stores every submitted form field keyed by FormField.key, so the
    form can change per event without schema changes. Name/email/phone are also
    copied into real columns so search, filtering and indexing are fast.
    """

    registration_id = models.CharField(max_length=20, unique=True, default=generate_registration_id, editable=False)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="registrations")
    # RESTRICT: a ticket category with registrations can't be deleted on its own,
    # but deleting the whole event (which cascades to both) still works.
    ticket_category = models.ForeignKey(TicketCategory, on_delete=models.RESTRICT, related_name="registrations")

    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)

    answers = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmation_sent = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["event", "created_at"]),
            models.Index(fields=["event", "email"]),
        ]
        constraints = [
            # One registration per email per event
            models.UniqueConstraint(fields=["event", "email"], name="unique_email_per_event"),
        ]

    def __str__(self):
        return f"{self.registration_id} – {self.full_name}"


class RegistrationFile(models.Model):
    """Files uploaded through 'file upload' form fields (bonus)."""

    registration = models.ForeignKey(Registration, on_delete=models.CASCADE, related_name="files")
    field_key = models.SlugField(max_length=60)
    file = models.FileField(upload_to="registration_files/")
