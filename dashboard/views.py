from datetime import datetime, timedelta

from django.db.models import Count, OuterRef, Subquery, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import render
from django.utils import timezone

from events.access import org_events, org_required
from events.models import Event, TicketCategory
from registrations.models import Registration


def _greeting(now):
    if now.hour < 12:
        return "Good morning"
    if now.hour < 17:
        return "Good afternoon"
    return "Good evening"


@org_required
def home(request):
    events = org_events(request.user)
    now = timezone.localtime()
    today = now.date()
    registrations = Registration.objects.filter(event__in=events)

    # Registrations per day for the last 14 days (missing days filled with 0)
    start = today - timedelta(days=13)
    per_day = dict(
        registrations.filter(created_at__date__gte=start)
        .annotate(day=TruncDate("created_at")).values("day").annotate(n=Count("id")).values_list("day", "n")
    )
    days = [start + timedelta(days=i) for i in range(14)]
    chart = {"labels": [d.strftime("%d %b") for d in days], "values": [per_day.get(d, 0) for d in days]}

    this_week = sum(chart["values"][7:])
    last_week = sum(chart["values"][:7])
    trend = round(100 * (this_week - last_week) / last_week) if last_week else (100 if this_week else 0)

    # Seats filled per upcoming event (capacity = sum of ticket quantities)
    capacity = Subquery(
        TicketCategory.objects.filter(event=OuterRef("pk")).values("event").annotate(s=Sum("quantity")).values("s")
    )
    upcoming = events.filter(date__gte=today).annotate(reg_count=Count("registrations"), capacity=capacity).order_by("date", "start_time")
    top_events = sorted(upcoming, key=lambda e: e.reg_count, reverse=True)[:4]
    for e in top_events:
        e.percent = min(round(100 * e.reg_count / e.capacity), 100) if e.capacity else 0

    next_event = upcoming.filter(status=Event.Status.PUBLISHED, is_taken_down=False).first()
    next_event_start = (
        timezone.make_aware(datetime.combine(next_event.date, next_event.start_time)).isoformat() if next_event else None
    )

    context = {
        "greeting": _greeting(now),
        "total_events": events.count(),
        "active_events": events.filter(status="published", is_taken_down=False, date__gte=today).count(),
        "draft_events": events.filter(status="draft").count(),
        "total_registrations": registrations.count(),
        "this_week": this_week,
        "trend": trend,
        "trend_abs": abs(trend),
        "chart": chart,
        "top_events": top_events,
        "next_event": next_event,
        "next_event_start": next_event_start,
        "upcoming_events": upcoming[:6],
        "past_events": events.filter(date__lt=today).annotate(reg_count=Count("registrations")).order_by("-date")[:6],
        "drafts": events.filter(status="draft").annotate(reg_count=Count("registrations")).order_by("date")[:6],
        "recent_registrations": registrations.select_related("event", "ticket_category")[:10],
    }
    return render(request, "dashboard/home.html", context)
