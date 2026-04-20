"""Compatibility exports for Django route handlers.

Feature-specific view code now lives under ``web.controllers``.
"""

from .controllers import (
    UserLoginView,
    accommodations,
    admin_accommodations,
    admin_activity,
    admin_budget_data,
    admin_dashboard,
    admin_destinations,
    admin_login,
    admin_transport_options,
    ai_planner,
    ai_planner_chat,
    budget,
    contact,
    dashboard,
    destination_detail,
    destinations,
    history,
    landing,
    route,
    route_live_data,
    signup,
    weather,
)

__all__ = [
    "UserLoginView",
    "accommodations",
    "admin_accommodations",
    "admin_activity",
    "admin_budget_data",
    "admin_dashboard",
    "admin_destinations",
    "admin_login",
    "admin_transport_options",
    "ai_planner",
    "ai_planner_chat",
    "budget",
    "contact",
    "dashboard",
    "destination_detail",
    "destinations",
    "history",
    "landing",
    "route",
    "route_live_data",
    "signup",
    "weather",
]
