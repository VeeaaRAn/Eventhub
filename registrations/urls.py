from django.urls import path

from . import views

app_name = "registrations"

urlpatterns = [
    # Public (no login)
    path("event/<slug:slug>/", views.public_event, name="public_event"),
    path("event/<slug:slug>/registered/<str:registration_id>/", views.confirmation, name="confirmation"),
    path("ticket/<str:registration_id>.png", views.ticket_qr, name="ticket_qr"),
    # Organizer (login + ownership checked in the views)
    path("events/<int:pk>/participants/", views.participants, name="participants"),
    path("events/<int:pk>/participants/export/", views.export_csv, name="export_csv"),
    path("events/<int:pk>/participants/<int:reg_pk>/", views.participant_detail, name="participant_detail"),
]
