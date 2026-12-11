import re

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from .models import Organization, User

PHONE_RE = re.compile(r"^\+?[0-9 ()-]{7,20}$")
MAX_LOGO_BYTES = 2 * 1024 * 1024


class StyledFormMixin:
    """Adds Tailwind classes to every widget so templates stay clean. Reuse in all forms."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect, forms.CheckboxSelectMultiple)):
                continue
            if isinstance(widget, forms.ClearableFileInput):
                widget.attrs["class"] = "block w-full text-sm text-gray-600 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:px-3 file:py-2 file:text-indigo-700"
            else:
                widget.attrs.setdefault("class", "input")


class OrganizationSignupForm(StyledFormMixin, forms.Form):
    name = forms.CharField(label="Organization name", max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20)
    password = forms.CharField(widget=forms.PasswordInput)
    confirm_password = forms.CharField(widget=forms.PasswordInput)
    logo = forms.ImageField(required=False)
    description = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if not PHONE_RE.match(phone):
            raise forms.ValidationError("Enter a valid phone number.")
        return phone

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        if logo and logo.size > MAX_LOGO_BYTES:
            raise forms.ValidationError("Logo must be under 2 MB.")
        return logo

    def clean(self):
        cleaned = super().clean()
        pw, pw2 = cleaned.get("password"), cleaned.get("confirm_password")
        if pw and pw2 and pw != pw2:
            self.add_error("confirm_password", "Passwords do not match.")
        if pw:
            try:
                validate_password(pw, user=User(email=cleaned.get("email", "")))
            except forms.ValidationError as e:
                self.add_error("password", e)
        return cleaned

    @transaction.atomic
    def save(self):
        d = self.cleaned_data
        user = User.objects.create_user(email=d["email"], password=d["password"])
        return Organization.objects.create(
            owner=user,
            name=d["name"],
            phone=d["phone"],
            logo=d.get("logo") or "",
            description=d.get("description", ""),
        )


class EmailLoginForm(StyledFormMixin, forms.Form):
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput)

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        email, password = cleaned.get("email"), cleaned.get("password")
        if email and password:
            self.user = authenticate(self.request, email=email.lower(), password=password)
            if self.user is None:
                raise forms.ValidationError("Invalid email or password.")
            org = getattr(self.user, "organization", None)
            if org is not None and not org.is_active:
                raise forms.ValidationError("This organization has been deactivated.")
        return cleaned
