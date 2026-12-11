import json
from datetime import date, time, timedelta

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import Organization, User
from events.models import Event, FormField, TicketCategory
from events.services import create_event_defaults
from registrations.models import Registration

PW = "Str0ng!Pass123"


def make_org(email, name):
    user = User.objects.create_user(email=email, password=PW)
    return Organization.objects.create(owner=user, name=name, phone="9876543210")


def make_event(org, **kw):
    data = dict(name="Fest", date=date.today() + timedelta(days=10), start_time=time(10), end_time=time(12),
                status=Event.Status.PUBLISHED, venue="Hall")
    data.update(kw)
    e = Event.objects.create(organization=org, **data)
    create_event_defaults(e)
    return e


class PublicRegistrationTests(TestCase):
    def setUp(self):
        self.org = make_org("o@test.com", "Org")
        self.event = make_event(self.org)
        self.ticket = self.event.ticket_categories.get()
        FormField.objects.create(event=self.event, label="Age", key="age", field_type="number", required=True,
                                 min_value=16, max_value=99, order=5)
        FormField.objects.create(event=self.event, label="Track", key="track", field_type="checkbox",
                                 options=["Web", "AI"], order=6)

    def post(self, **overrides):
        data = {"ticket_category": self.ticket.pk, "f_full_name": "Asha", "f_email": "asha@test.com",
                "f_phone": "+91 98765 43210", "f_age": "21", "f_track": ["AI"]}
        data.update(overrides)
        return self.client.post(self.event.get_public_url(), data)

    def test_successful_registration_saves_answers_and_emails(self):
        resp = self.post()
        reg = Registration.objects.get()
        self.assertRedirects(resp, reverse("registrations:confirmation", args=[self.event.slug, reg.registration_id]))
        self.assertEqual(reg.answers["age"], "21")
        self.assertEqual(reg.answers["track"], ["AI"])
        self.assertEqual(reg.ticket_category, self.ticket)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(reg.registration_id, mail.outbox[0].body)

    def test_validation_errors(self):
        resp = self.post(f_email="not-an-email", f_age="5")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Registration.objects.exists())
        form = resp.context["form"]
        self.assertIn("f_email", form.errors)
        self.assertIn("f_age", form.errors)

    def test_duplicate_email_rejected(self):
        self.post()
        resp = self.post(f_email="ASHA@test.com")
        self.assertEqual(Registration.objects.count(), 1)
        self.assertIn("f_email", resp.context["form"].errors)

    def test_sold_out_ticket_blocks_registration(self):
        self.ticket.quantity = 1
        self.ticket.save()
        TicketCategory.objects.create(event=self.event, name="VIP", quantity=5)  # keeps the event open
        self.post()
        resp = self.post(f_email="b@test.com")  # tries the sold-out ticket again
        self.assertEqual(Registration.objects.count(), 1)
        self.assertContains(resp, "sold out")

    def test_event_closes_when_all_tickets_gone(self):
        self.ticket.quantity = 1
        self.ticket.save()
        self.post()
        resp = self.client.get(self.event.get_public_url())
        self.assertContains(resp, "All tickets are sold out")

    def test_closed_event_rejects_post(self):
        self.event.registrations_closed = True
        self.event.save()
        self.post()
        self.assertFalse(Registration.objects.exists())

    def test_confirmation_and_qr(self):
        self.post()
        reg = Registration.objects.get()
        self.assertContains(self.client.get(reverse("registrations:confirmation", args=[self.event.slug, reg.registration_id])), reg.registration_id)
        resp = self.client.get(reverse("registrations:ticket_qr", args=[reg.registration_id]))
        self.assertEqual(resp["Content-Type"], "image/png")


class OrganizerToolsTests(TestCase):
    def setUp(self):
        self.org = make_org("a@test.com", "A")
        self.other = make_org("b@test.com", "B")
        self.event = make_event(self.org)
        self.other_event = make_event(self.other, name="Other")
        self.client.login(email="a@test.com", password=PW)

    def test_cannot_open_other_orgs_pages(self):
        for name in ["events:detail", "events:edit", "events:landing", "events:form_builder", "events:tickets", "events:preview"]:
            self.assertEqual(self.client.get(reverse(name, args=[self.other_event.pk])).status_code, 404, name)
        self.assertEqual(self.client.get(reverse("registrations:participants", args=[self.other_event.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("registrations:export_csv", args=[self.other_event.pk])).status_code, 404)
        resp = self.client.post(reverse("events:action", args=[self.other_event.pk, "delete"]))
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(Event.objects.filter(pk=self.other_event.pk).exists())

    def test_create_event_via_wizard(self):
        resp = self.client.post(reverse("events:create"), {
            "name": "Hack Night", "category": "meetup", "date": (date.today() + timedelta(days=5)).isoformat(),
            "start_time": "18:00", "end_time": "22:00", "mode": "online",
        })
        e = Event.objects.get(name="Hack Night")
        self.assertRedirects(resp, reverse("events:detail", args=[e.pk]))
        self.assertEqual(e.organization, self.org)
        self.assertEqual(e.slug, "hack-night")

    def test_form_builder_add_reorder_remove(self):
        fields = json.loads(json.dumps([
            {"id": f.pk, "label": f.label, "field_type": f.field_type, "required": f.required, "options": []}
            for f in self.event.form_fields.all() if f.is_core
        ]))
        fields.insert(0, {"id": None, "label": "Gender", "field_type": "radio", "required": True, "options": ["F", "M", "F"]})
        resp = self.client.post(reverse("events:form_builder", args=[self.event.pk]), {"payload": json.dumps(fields)})
        self.assertEqual(resp.status_code, 302)
        keys = list(self.event.form_fields.values_list("key", flat=True))
        self.assertEqual(keys, ["gender", "full_name", "email"])  # phone removed, gender first
        self.assertEqual(self.event.form_fields.get(key="gender").options, ["F", "M"])  # duplicates dropped

    def test_form_builder_rejects_removing_core_and_empty_options(self):
        payload = [{"id": None, "label": "Pick", "field_type": "dropdown", "options": []}]
        resp = self.client.post(reverse("events:form_builder", args=[self.event.pk]), {"payload": json.dumps(payload)})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any("option" in e for e in resp.context["errors"]))
        self.assertTrue(any("can't be removed" in e for e in resp.context["errors"]))

    def test_landing_builder_sanitizes(self):
        payload = {"template": "modern", "heading": "Hi", "subheading": "", "primary_color": "#123456",
                   "background_color": "#ffffff", "text_color": "#000000", "font_family": "Poppins",
                   "sections": [{"id": "x1", "type": "speakers", "title": "Speakers", "visible": True,
                                 "content": {"items": [{"name": "Eve", "photo_url": "javascript:alert(1)", "hack": "x"}]}},
                                {"type": "evil"}]}
        self.client.post(reverse("events:landing", args=[self.event.pk]), {"payload": json.dumps(payload)})
        lp = self.event.landing_page
        lp.refresh_from_db()
        self.assertEqual(lp.template, "modern")
        self.assertEqual(len(lp.sections), 1)
        self.assertEqual(lp.sections[0]["content"]["items"][0]["photo_url"], "")
        self.assertNotIn("hack", lp.sections[0]["content"]["items"][0])

    def test_tickets_cannot_drop_below_registered(self):
        t = self.event.ticket_categories.get()
        Registration.objects.create(event=self.event, ticket_category=t, full_name="X", email="x@x.com")
        payload = [{"id": t.pk, "name": t.name, "quantity": 0}]
        resp = self.client.post(reverse("events:tickets", args=[self.event.pk]), {"payload": json.dumps(payload)})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["errors"])

    def test_participant_search_and_csv(self):
        t = self.event.ticket_categories.get()
        Registration.objects.create(event=self.event, ticket_category=t, full_name="Zed", email="zed@x.com", answers={})
        Registration.objects.create(event=self.event, ticket_category=t, full_name="=HYPERLINK()", email="y@x.com", answers={})
        resp = self.client.get(reverse("registrations:participants", args=[self.event.pk]), {"q": "zed"})
        self.assertEqual(resp.context["filtered_count"], 1)
        csv_text = self.client.get(reverse("registrations:export_csv", args=[self.event.pk])).content.decode()
        self.assertIn("Zed", csv_text)
        self.assertIn("'=HYPERLINK()", csv_text)  # formula injection neutralised

    def test_delete_event_with_registrations(self):
        t = self.event.ticket_categories.get()
        Registration.objects.create(event=self.event, ticket_category=t, full_name="X", email="x@x.com")
        self.client.post(reverse("events:action", args=[self.event.pk, "delete"]))
        self.assertFalse(Event.objects.filter(pk=self.event.pk).exists())
