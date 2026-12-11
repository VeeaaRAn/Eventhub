from datetime import date, time, timedelta

from django.http import Http404
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Organization, User
from events.access import get_org_event_or_404, org_events
from events.models import Event
from events.services import create_event_defaults
from registrations.models import Registration


def make_org(email, name):
    user = User.objects.create_user(email=email, password="Str0ng!Pass123")
    return Organization.objects.create(owner=user, name=name, phone="9876543210")


def make_event(org, name="Fest", **kw):
    defaults = dict(date=date.today() + timedelta(days=10), start_time=time(10), end_time=time(12))
    defaults.update(kw)
    event = Event.objects.create(organization=org, name=name, **defaults)
    create_event_defaults(event)
    return event


class TenantIsolationTests(TestCase):
    def setUp(self):
        self.org_a = make_org("a@test.com", "Org A")
        self.org_b = make_org("b@test.com", "Org B")
        self.event_b = make_event(self.org_b, "B's Event")

    def test_org_cannot_fetch_other_orgs_event(self):
        with self.assertRaises(Http404):
            get_org_event_or_404(self.org_a.owner, pk=self.event_b.pk)

    def test_org_events_only_returns_own(self):
        make_event(self.org_a, "A's Event")
        names = list(org_events(self.org_a.owner).values_list("name", flat=True))
        self.assertEqual(names, ["A's Event"])

    def test_dashboard_requires_login(self):
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), resp.url)


class EventDefaultsTests(TestCase):
    def test_new_event_gets_slug_landing_page_form_and_ticket(self):
        org = make_org("c@test.com", "Org C")
        e1 = make_event(org, "Tech Fest")
        e2 = make_event(org, "Tech Fest")
        self.assertEqual(e1.slug, "tech-fest")
        self.assertEqual(e2.slug, "tech-fest-2")
        self.assertTrue(hasattr(e1, "landing_page"))
        self.assertEqual(e1.form_fields.filter(is_core=True).count(), 2)
        self.assertEqual(e1.ticket_categories.count(), 1)


class RegistrationAvailabilityTests(TestCase):
    def setUp(self):
        self.org = make_org("d@test.com", "Org D")
        self.event = make_event(self.org, status=Event.Status.PUBLISHED, max_registrations=1)

    def test_open_when_published_with_seats(self):
        self.assertIsNone(self.event.registration_block_reason())

    def test_closed_when_full(self):
        Registration.objects.create(
            event=self.event, ticket_category=self.event.ticket_categories.first(),
            full_name="X", email="x@test.com",
        )
        self.assertEqual(self.event.registration_block_reason(), "This event is fully booked.")

    def test_closed_after_end_date(self):
        self.event.registration_end = timezone.now() - timedelta(minutes=1)
        self.assertEqual(self.event.registration_block_reason(), "Registrations have ended.")

    def test_draft_event_not_public(self):
        self.event.status = Event.Status.DRAFT
        self.event.save()
        resp = self.client.get(self.event.get_public_url())
        self.assertEqual(resp.status_code, 404)
