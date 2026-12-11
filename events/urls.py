from django.urls import path

from . import views

app_name = "events"

urlpatterns = [
    path("", views.event_list, name="list"),
    path("new/", views.event_create, name="create"),
    path("<int:pk>/", views.event_detail, name="detail"),
    path("<int:pk>/edit/", views.event_edit, name="edit"),
    path("<int:pk>/landing/", views.landing_builder, name="landing"),
    path("<int:pk>/form/", views.form_builder, name="form_builder"),
    path("<int:pk>/tickets/", views.tickets, name="tickets"),
    path("<int:pk>/preview/", views.preview, name="preview"),
    path("<int:pk>/action/<slug:action>/", views.event_action, name="action"),
]
