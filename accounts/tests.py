from django.test import TestCase
from django.urls import reverse

from accounts.models import Organization, User


class SignupLoginTests(TestCase):
    def test_signup_creates_org_hashes_password_and_logs_in(self):
        resp = self.client.post(reverse("accounts:signup"), {
            "name": "Acme", "email": "Owner@Acme.com", "phone": "+91 98765 43210",
            "password": "Str0ng!Pass123", "confirm_password": "Str0ng!Pass123",
        })
        self.assertRedirects(resp, reverse("dashboard:home"))
        user = User.objects.get(email="owner@acme.com")
        self.assertNotEqual(user.password, "Str0ng!Pass123")  # stored hashed
        self.assertTrue(user.check_password("Str0ng!Pass123"))
        self.assertEqual(user.organization.name, "Acme")

    def test_signup_rejects_mismatched_passwords(self):
        resp = self.client.post(reverse("accounts:signup"), {
            "name": "Acme", "email": "a@acme.com", "phone": "9876543210",
            "password": "Str0ng!Pass123", "confirm_password": "nope",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.exists())

    def test_deactivated_org_cannot_log_in(self):
        user = User.objects.create_user(email="x@x.com", password="Str0ng!Pass123")
        Organization.objects.create(owner=user, name="X", phone="9876543210", is_active=False)
        resp = self.client.post(reverse("accounts:login"), {"email": "x@x.com", "password": "Str0ng!Pass123"})
        self.assertContains(resp, "deactivated")
