from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import EmailLoginForm, OrganizationSignupForm


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = OrganizationSignupForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        org = form.save()
        login(request, org.owner)
        messages.success(request, f"Welcome, {org.name}! Your account is ready.")
        return redirect("dashboard:home")
    return render(request, "accounts/signup.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = EmailLoginForm(request, request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.user)
        next_url = request.GET.get("next")
        # Only follow relative "next" URLs to avoid open redirects
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("dashboard:home")
    return render(request, "accounts/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("accounts:login")
