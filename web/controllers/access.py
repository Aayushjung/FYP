from __future__ import annotations

from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def _is_admin_user(user: User) -> bool:
    return user.is_authenticated and (user.is_staff or user.is_superuser)


def _redirect_admin_user(request: HttpRequest) -> HttpResponse | None:
    if _is_admin_user(request.user):
        return redirect("admin_dashboard")
    return None


def user_portal_required(view_func):
    @wraps(view_func)
    def wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        admin_redirect = _redirect_admin_user(request)
        if admin_redirect is not None:
            return admin_redirect
        if not request.user.is_authenticated:
            login_url = f"{reverse('login')}?next={quote(request.get_full_path())}"
            return redirect(login_url)
        return view_func(request, *args, **kwargs)

    return wrapped


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not request.user.is_authenticated:
            login_url = f"{reverse('login')}?next={quote(request.get_full_path())}"
            return redirect(login_url)
        if not _is_admin_user(request.user):
            messages.error(request, "Only admin accounts can access the admin portal.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)

    return wrapped


def _safe_next_url(request: HttpRequest, fallback: str) -> str:
    next_url = request.POST.get("next") or request.GET.get("next") or fallback
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}):
        return fallback
    return next_url
