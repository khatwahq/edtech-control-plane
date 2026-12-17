"""Replaces Django's session and authentication middleware (SECURITY_AND_PERMISSIONS.md §5).

Sets ``request.user`` to the StaffUser of a live **full** session (TOTP done), otherwise AnonymousUser;
``request.staff_session`` to the live session at any stage; ``request.session_state`` to ``none``/``ok``/``expired``.
Writes the session cookie when a service rotated, created or cleared it, and clears a cookie that is no longer valid.
With no live session, a valid trusted-device cookie re-creates one first (``services.resume_from_device``).
"""

from django.conf import settings
from django.contrib.auth.models import AnonymousUser

from . import services


class StaffSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.staff_session = None
        request.presented_session = None
        request.new_session_cookie = None
        request.new_device_cookie = None
        check = services.resolve_session(request)
        if check.session is None and request.path.startswith("/api/"):
            # No live session: a valid trusted-device cookie re-creates a normal one (no password, no code); anything
            # else leaves the request signed out (accounts.services.resume_from_device fails closed).
            resumed = services.resume_from_device(request)
            if resumed is not None:
                check = services.SessionCheck(resumed, "ok")
        request.session_state = check.state
        request.staff_session = check.session
        full = check.session is not None and check.session.stage == services.Stage.FULL
        request.user = check.session.user if full else AnonymousUser()

        response = self.get_response(request)
        if request.path.startswith("/api/"):
            response.setdefault("Cache-Control", "no-store")  # nothing from the API is cached (codes, URIs, me)

        if request.new_session_cookie:
            response.set_cookie(
                settings.SESSION_COOKIE_NAME,
                request.new_session_cookie,
                secure=True,
                httponly=True,
                samesite="Strict",
                path="/",
            )
        elif request.new_session_cookie == "" or check.state == "expired":
            response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/", samesite="Strict")
        if request.new_device_cookie:
            # __Host- prefix: Secure, Path=/, no Domain. Lasts as long as the device may (the server checks the expiry).
            response.set_cookie(
                settings.TRUSTED_DEVICE_COOKIE_NAME,
                request.new_device_cookie,
                max_age=settings.ACCOUNTS["TRUSTED_DEVICE_DAYS"] * 24 * 60 * 60,
                secure=True,
                httponly=True,
                samesite="Strict",
                path="/",
            )
        elif request.new_device_cookie == "":
            response.delete_cookie(settings.TRUSTED_DEVICE_COOKIE_NAME, path="/", samesite="Strict")
        return response
