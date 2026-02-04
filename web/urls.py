from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("signup/", views.signup, name="signup"),
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="web/login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("destinations/", views.destinations, name="destinations"),
    path("destinations/<slug:slug>/", views.destination_detail, name="destination_detail"),
    path("accommodations/", views.accommodations, name="accommodations"),
    path("budget/", views.budget, name="budget"),
    path("route/", views.route, name="route"),
    path("weather/", views.weather, name="weather"),
    path("history/", views.history, name="history"),
    path("contact/", views.contact, name="contact"),
]
