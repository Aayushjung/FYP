from __future__ import annotations

from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from ..forms import (
    SignupForm,
)


from .access import _is_admin_user, _redirect_admin_user, _safe_next_url


def signup(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, "Account created. Welcome!")
            return redirect("dashboard")
    else:
        form = SignupForm()

    return render(request, "web/signup.html", {"form": form})


def admin_login(request: HttpRequest) -> HttpResponse:
    next_url = _safe_next_url(request, reverse("admin_dashboard"))
    return redirect(f"{reverse('login')}?next={quote(next_url)}")


class UserLoginView(auth_views.LoginView):
    template_name = "web/login.html"
    redirect_authenticated_user = False

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        admin_redirect = _redirect_admin_user(request)
        if admin_redirect is not None:
            return admin_redirect
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self) -> str:
        if _is_admin_user(self.request.user):
            return reverse("admin_dashboard")
        return super().get_success_url()
