from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("ai-planner/", views.ai_planner, name="ai_planner"),
    path("ai-planner/chat/", views.ai_planner_chat, name="ai_planner_chat"),
    path("signup/", views.signup, name="signup"),
    path("admin/login/", views.admin_login, name="admin_login"),
    path("admin/logout/", auth_views.LogoutView.as_view(next_page="login"), name="admin_logout"),
    path("admin/activity/", views.admin_activity, name="admin_activity"),
    path("admin/budget-data/", views.admin_budget_data, name="admin_budget_data"),
    path("admin/budget-data/source/<int:source_pk>/", views.admin_budget_data, name="admin_budget_source_edit"),
    path("admin/budget-data/profile/<int:profile_pk>/", views.admin_budget_data, name="admin_budget_profile_edit"),
    path("admin/destinations/", views.admin_destinations, name="admin_destinations"),
    path("admin/destinations/<int:pk>/", views.admin_destinations, name="admin_destination_edit"),
    path("admin/accommodations/", views.admin_accommodations, name="admin_accommodations"),
    path("admin/accommodations/<int:pk>/", views.admin_accommodations, name="admin_accommodation_edit"),
    path("admin/transport/", views.admin_transport_options, name="admin_transport_options"),
    path("admin/transport/<int:pk>/", views.admin_transport_options, name="admin_transport_edit"),
    path("admin/", views.admin_dashboard, name="admin_dashboard"),
    path(
        "login/",
        views.UserLoginView.as_view(),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("destinations/", views.destinations, name="destinations"),
    path("destinations/<slug:slug>/", views.destination_detail, name="destination_detail"),
    path("accommodations/", views.accommodations, name="accommodations"),
    path("budget/", views.budget, name="budget"),
    path("route/live/", views.route_live_data, name="route_live_data"),
    path("route/", views.route, name="route"),
    path("weather/", views.weather, name="weather"),
    path("history/", views.history, name="history"),
    path("contact/", views.contact, name="contact"),
]
