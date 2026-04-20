from .admin import (
    admin_accommodations,
    admin_activity,
    admin_budget_data,
    admin_dashboard,
    admin_destinations,
    admin_transport_options,
)
from .auth import UserLoginView, admin_login, signup
from .public import (
    accommodations,
    ai_planner,
    ai_planner_chat,
    destination_detail,
    destinations,
    landing,
)
from .travel import budget, contact, dashboard, history, route, route_live_data, weather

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
