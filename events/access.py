"""
Server-side tenant isolation.

Every organizer view that touches an event MUST load it through these helpers,
so an organization can never read or change another organization's data,
even by guessing IDs in the URL.
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect

from .models import Event


def get_user_org(user):
    """Return the logged-in user's Organization, or raise 404 if they have none."""
    org = getattr(user, "organization", None)
    if org is None:
        raise Http404("No organization for this account.")
    return org


def org_events(user):
    """Queryset of events owned by the user's organization. Use instead of Event.objects."""
    return Event.objects.filter(organization=get_user_org(user))


def get_org_event_or_404(user, **lookup):
    """Fetch one event, but only if it belongs to the user's organization (404 otherwise)."""
    return get_object_or_404(org_events(user), **lookup)


def org_required(view_func):
    """Login required + the account must own an active organization."""

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        org = getattr(request.user, "organization", None)
        if org is None:
            if request.user.is_superuser:
                return redirect("admin:index")
            raise Http404
        if not org.is_active:
            logout(request)
            messages.error(request, "Your organization has been deactivated. Please contact support.")
            return redirect("accounts:login")
        request.org = org
        return view_func(request, *args, **kwargs)

    return wrapper
