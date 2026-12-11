"""
Create demo data: an admin, two organizations and a fully set-up published event.

    python manage.py seed_demo           # safe to run more than once
    python manage.py seed_demo --reset   # rebuild the demo event from scratch
"""
import random
from datetime import time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Organization, User
from events.models import Event, FormField, TicketCategory
from events.services import create_event_defaults, new_section
from registrations.models import Registration

ADMIN = ("admin@eventhub.test", "Admin@12345")
ORGS = [
    ("demo@eventhub.test", "Demo@12345", "Demo Tech Club"),
    ("other@eventhub.test", "Other@12345", "Other Org (for access-control testing)"),
]


def section(kind, body="", items=None, title=None):
    s = new_section(kind, title)
    s["content"] = {"body": body, "items": items or []}
    return s


class Command(BaseCommand):
    help = "Seed demo admin, organizations and an event"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete and recreate the demo event")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["reset"]:
            Event.objects.filter(slug="techfest-2027").delete()
        if not User.objects.filter(email=ADMIN[0]).exists():
            User.objects.create_superuser(email=ADMIN[0], password=ADMIN[1])

        for email, pw, name in ORGS:
            user = User.objects.filter(email=email).first() or User.objects.create_user(email=email, password=pw)
            Organization.objects.get_or_create(
                owner=user, defaults={"name": name, "phone": "+91 98765 43210", "description": "A student-run tech community."}
            )

        org = Organization.objects.get(owner__email=ORGS[0][0])
        event, created = Event.objects.get_or_create(
            slug="techfest-2027",
            defaults=dict(
                organization=org,
                name="TechFest 2027",
                description="A day of talks, workshops and demos for students and developers.",
                category=Event.Category.FEST,
                date=timezone.localdate() + timedelta(days=30),
                start_time=time(10, 0),
                end_time=time(17, 0),
                venue="Main Auditorium, City Engineering College",
                max_registrations=200,
                registration_end=timezone.now() + timedelta(days=28),
                status=Event.Status.PUBLISHED,
                organizer_name=org.name,
                contact_email=ORGS[0][0],
                contact_phone="+91 98765 43210",
            ),
        )
        create_event_defaults(event)

        if created:
            landing = event.landing_page
            landing.subheading = "Talks, hands-on workshops and a 6-hour build challenge. Free for everyone."
            landing.primary_color = "#7c3aed"
            landing.font_family = "Poppins"
            landing.sections = [
                section("about", "TechFest brings together students, developers and industry speakers for a day of learning and building.\n\nWhether you're writing your first line of code or shipping production apps, there's something for you."),
                section("highlights", items=[{"text": t} for t in ["12 talks from industry speakers", "4 hands-on workshops", "6-hour build challenge", "Free lunch and swag"]]),
                section("schedule", items=[
                    {"time": "10:00 AM", "title": "Opening keynote", "description": "Where software is heading next."},
                    {"time": "11:30 AM", "title": "Workshops", "description": "Pick from web, AI, cloud or design tracks."},
                    {"time": "1:00 PM", "title": "Lunch & networking", "description": ""},
                    {"time": "2:00 PM", "title": "Build challenge", "description": "Teams of up to four."},
                    {"time": "4:30 PM", "title": "Demos & prizes", "description": ""},
                ]),
                section("speakers", items=[
                    {"name": "Priya Sharma", "role": "Engineering Manager, CloudCo", "bio": "Builds platforms used by millions.", "photo_url": ""},
                    {"name": "Arjun Mehta", "role": "Founder, DevStart", "bio": "Two-time startup founder.", "photo_url": ""},
                    {"name": "Sara Khan", "role": "ML Researcher", "bio": "Works on practical AI tools.", "photo_url": ""},
                ]),
                section("sponsors", items=[
                    {"name": "CloudCo", "tier": "Gold", "website": "https://example.com", "logo_url": ""},
                    {"name": "DevStart", "tier": "Silver", "website": "https://example.com", "logo_url": ""},
                    {"name": "CodeBooks", "tier": "Community", "website": "", "logo_url": ""},
                ]),
                section("venue", "The auditorium is on the ground floor of Block A, next to the main gate.", items=[
                    {"label": "Parking", "value": "Free parking at Gate 2"}, {"label": "Nearest metro", "value": "College Road (5 min walk)"},
                ]),
                section("faqs", items=[
                    {"question": "Is the event free?", "answer": "Yes, all tickets are free."},
                    {"question": "Do I need to bring a laptop?", "answer": "Only for workshops and the build challenge."},
                    {"question": "Can I join the build challenge alone?", "answer": "Yes, we'll help you find a team on the day."},
                ]),
                section("contact", "Questions? Reach out any time."),
            ]
            landing.save()

            TicketCategory.objects.filter(event=event).delete()
            tickets = [
                TicketCategory.objects.create(event=event, name="General", description="Talks and expo", quantity=120, order=0),
                TicketCategory.objects.create(event=event, name="Student Pass", description="Valid college ID needed", quantity=70, order=1),
                TicketCategory.objects.create(event=event, name="VIP", description="Front-row seats + speaker meet-up", quantity=10, order=2),
            ]
            FormField.objects.create(event=event, label="College / University", key="college", field_type="short_text", required=True, order=3)
            FormField.objects.create(event=event, label="Year of study", key="year_of_study", field_type="dropdown",
                                     options=["1st year", "2nd year", "3rd year", "4th year", "Postgraduate"], order=4)
            FormField.objects.create(event=event, label="Which track interests you?", key="track", field_type="checkbox",
                                     options=["Web", "AI", "Cloud", "Design"], order=5)

            names = ["Aarav Patel", "Diya Nair", "Kabir Singh", "Meera Iyer", "Rohan Das", "Ananya Rao", "Vikram Joshi", "Isha Gupta"]
            for i, name in enumerate(names):
                reg = Registration.objects.create(
                    event=event, ticket_category=random.choice(tickets), full_name=name,
                    email=f"{name.split()[0].lower()}@example.com", phone=f"+91 90000 0000{i}",
                    answers={"full_name": name, "email": f"{name.split()[0].lower()}@example.com", "phone": f"+91 90000 0000{i}",
                             "college": "City Engineering College", "year_of_study": random.choice(["2nd year", "3rd year"]),
                             "track": random.sample(["Web", "AI", "Cloud", "Design"], 2)},
                )
                Registration.objects.filter(pk=reg.pk).update(created_at=timezone.now() - timedelta(days=random.randint(0, 6)))

        self.stdout.write(self.style.SUCCESS("Demo data ready:"))
        self.stdout.write(f"  Admin:        {ADMIN[0]} / {ADMIN[1]}  (/admin/)")
        for email, pw, name in ORGS:
            self.stdout.write(f"  Organization: {email} / {pw}  ({name})")
        self.stdout.write(f"  Public page:  /event/{event.slug}/")
