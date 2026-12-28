"""Accounts API (SECURITY_AND_PERMISSIONS.md §5).

Anonymous endpoints (each on the endpoint guard's allowlist with its reason, tests/guards/runtime_checks.py): CSRF
cookie, login (password step), TOTP verify (code or recovery code), TOTP enrolment (after the password at first
sign-in, or from an enrolment link), password-reset request and confirm, enrolment link. Everything else uses the
default ``IsAuthenticated`` (a full session), narrowed further where needed (Owner role, step-up).
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from core.querysets import SELF
from rbac import services as rbac

from . import serializers as s
from . import services
from .exceptions import InvalidCredentials, InvalidLink
from .models import StaffUser, TrustedDevice, UserSession
from .permissions import EnrolmentSession, IsOwner, MfaPendingSession, step_up
from .throttles import (
    LinkIPThrottle,
    LoginAccountThrottle,
    LoginIPThrottle,
    ResetAccountThrottle,
    SessionThrottle,
    StepUpThrottle,
)


def _valid(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


# --- anonymous (allowlisted) ------------------------------------------------------------------------------------


@method_decorator(ensure_csrf_cookie, name="get")
class CsrfView(APIView):
    """Sets the CSRF cookie so the SPA can send X-CSRFToken on its first POST (login)."""

    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]

    def get(self, request):
        return Response({})


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginIPThrottle, LoginAccountThrottle]

    def post(self, request):
        data = _valid(s.LoginSerializer, request)
        session = services.password_login(data["email"], data["password"], request._request)
        if session is None:
            raise InvalidCredentials
        return Response({"next": session.stage})


class TotpVerifyView(APIView):
    permission_classes = [MfaPendingSession]
    throttle_classes = [SessionThrottle]

    def post(self, request):
        data = _valid(s.MfaSerializer, request)
        next_stage = services.verify_mfa(
            request._request.staff_session,
            request._request,
            code=data.get("code", ""),
            recovery_code=data.get("recovery_code", ""),
            trust_this_device=data["trust_device"],
        )
        if next_stage is None:
            raise InvalidCredentials
        return Response({"next": next_stage})


class EnrolmentStartView(APIView):
    """The provisioning URI and QR of a new seed, shown this once; never returned again after confirmation."""

    permission_classes = [EnrolmentSession]
    throttle_classes = [SessionThrottle]

    def post(self, request):
        return Response(services.start_enrolment(request._request.staff_session))


class EnrolmentConfirmView(APIView):
    permission_classes = [EnrolmentSession]
    throttle_classes = [SessionThrottle]

    def post(self, request):
        data = _valid(s.CodeSerializer, request)
        codes = services.confirm_enrolment(request._request.staff_session, data["code"], request._request)
        if codes is None:
            raise InvalidCredentials
        return Response({"recovery_codes": codes})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LinkIPThrottle, ResetAccountThrottle]

    def post(self, request):
        data = _valid(s.EmailSerializer, request)
        services.request_password_reset(data["email"], request._request)
        return Response(
            {"detail": "If the account exists and has an authenticator, a link is on its way."},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LinkIPThrottle]

    def post(self, request):
        data = _valid(s.PasswordResetSerializer, request)
        try:
            services.reset_password(data["token"], data["new_password"], data["code"], request._request)
        except services.LinkError as exc:
            raise InvalidLink from exc
        except DjangoValidationError as exc:
            raise ValidationError({"new_password": list(exc.messages)}) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class EnrolmentLinkView(APIView):
    """An enrolment link: after a TOTP reset (email and password), or an invitation (email and a new password)."""

    permission_classes = [AllowAny]
    throttle_classes = [LinkIPThrottle]  # the link has its own attempt budget (LINK_MAX_ATTEMPTS)

    def post(self, request):
        data = _valid(s.EnrolmentLinkSerializer, request)
        try:
            if "new_password" in data:  # an invitation: the invited account chooses its password here
                session = services.accept_invitation(
                    data["token"], data["email"], data["new_password"], request._request
                )
            else:
                session = services.redeem_enrolment_link(
                    data["token"], data["email"], data["password"], request._request
                )
        except services.LinkError as exc:
            raise InvalidLink from exc
        except DjangoValidationError as exc:
            raise ValidationError({"new_password": list(exc.messages)}) from exc
        return Response({"next": session.stage})


# --- a full session (the default IsAuthenticated) ---------------------------------------------------------------


class MeView(APIView):
    def get(self, request):
        return Response(s.MeSerializer(request.user).data)

    def patch(self, request):
        """The user's own display preferences (language, theme, sidebar); no one else's row, whatever the body names."""
        data = _valid(s.PreferencesSerializer, request)
        services.set_preferences(request.user, data, request._request)
        return Response(s.MeSerializer(request.user).data)


class LogoutView(APIView):
    allowed_during_ip_change = True

    def post(self, request):
        services.logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionListView(APIView):
    def get(self, request):
        sessions = (
            UserSession.objects.for_user(request.user, SELF)
            .live()
            .filter(stage=UserSession.Stage.FULL)
            .order_by("-last_seen_at")
        )
        context = {"current_session": request.auth}
        return Response(s.SessionSerializer(sessions, many=True, context=context).data)


class SessionRevokeView(APIView):
    def post(self, request, pk):
        session = UserSession.objects.for_user(request.user, SELF).live().filter(pk=pk).first()
        if session is None:
            raise NotFound
        services.revoke(session, "revoked_by_user", request._request)
        device = services.device_of(session, request.user)
        if device is not None:  # a session signed in on a trusted device: signing it out forgets the device too
            _signed_out_here(request, {device.pk})
            services.revoke_device(device, "session_revoked", request._request)
        current_session = request.auth  # the UserSession of this request (StaffSessionAuthentication)
        if session.pk == current_session.pk:
            services.logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeviceListView(APIView):
    """The signed-in person's trusted devices (live ones), newest use first."""

    def get(self, request):
        devices = TrustedDevice.objects.for_user(request.user, SELF).live().order_by("-last_used_at")
        context = {"current_device": services.current_device(request.user, request._request)}
        return Response(s.TrustedDeviceSerializer(devices, many=True, context=context).data)


def _signed_out_here(request, device_ids) -> None:
    """Revoking a device ends its sessions: when this browser is that device, or this session was signed in on it, the
    browser is signed out here too (both cookies cleared)."""
    current = services.current_device(request.user, request._request)
    if current is not None and current.pk in device_ids:
        request._request.new_device_cookie = ""
    if request.auth is not None and request.auth.device_id in device_ids:
        request._request.new_session_cookie = ""


class DeviceRevokeView(APIView):
    """Revokes one of the person's trusted devices; every session signed in on it ends."""

    def post(self, request, pk):
        device = TrustedDevice.objects.for_user(request.user, SELF).live().filter(pk=pk).first()
        if device is None:
            raise NotFound
        _signed_out_here(request, {device.pk})
        services.revoke_device(device, "revoked_by_user", request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeviceRevokeAllView(APIView):
    """Revokes every trusted device of the person; every session signed in on one of them ends."""

    def post(self, request):
        ids = set(
            TrustedDevice.objects.for_user(request.user, SELF)
            .filter(revoked_at__isnull=True)
            .values_list("pk", flat=True)
        )
        _signed_out_here(request, ids)
        request._request.new_device_cookie = ""  # this browser keeps no device cookie after "revoke all"
        services.revoke_devices(request.user, "revoked_by_user", request._request, actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserDevicesRevokeView(APIView):
    """A person who manages users (``users.manage``) revokes every trusted device of another user."""

    def post(self, request, pk):
        target = StaffUser.objects.for_user(request.user, "users.manage").filter(pk=pk).first()
        if target is None:
            raise NotFound
        rbac.check_can_act_on(request.user, target)
        count = services.revoke_devices(target, "revoked_by_admin", request._request, actor=request.user)
        return Response({"revoked": count})


class StepUpView(APIView):
    allowed_during_ip_change = True
    throttle_classes = [StepUpThrottle]

    def post(self, request):
        data = _valid(s.StepUpSerializer, request)
        if not services.step_up(request.auth, data["purpose"], data["code"], request._request):
            raise InvalidCredentials("The code is not valid.")
        return Response(status=status.HTTP_204_NO_CONTENT)


class StepUpTestView(APIView):
    """Harmless: proves the step-up flow end to end. Changes nothing."""

    permission_classes = [IsAuthenticated, step_up("step_up.test")]

    def post(self, request):
        return Response({"ok": True})


class RecoveryCodesView(APIView):
    permission_classes = [IsAuthenticated, step_up("recovery_codes.regenerate")]

    def post(self, request):
        return Response({"recovery_codes": services.regenerate_recovery_codes(request.user, request._request)})


def _owner_target(request, pk, own_message: str) -> StaffUser:
    """Another active user the Owner may act on (SECURITY §6.1 rule 9)."""
    target = StaffUser.objects.for_user(request.user, "users.manage").filter(pk=pk, is_active=True).first()
    if target is None:
        raise NotFound
    if target.pk == request.user.pk:
        raise PermissionDenied(own_message)
    rbac.check_can_act_on(request.user, target)
    return target


class UserTotpResetView(APIView):
    """An Owner resets another user's TOTP (SECURITY §5.3)."""

    permission_classes = [IsAuthenticated, IsOwner, step_up("users.reset_totp")]

    def post(self, request, pk):
        data = _valid(s.ReasonSerializer, request)
        target = _owner_target(request, pk, "Another Owner must reset your own authenticator.")
        services.reset_totp(request.user, target, data["reason"], request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserCancelWaitView(APIView):
    """An Owner ends another user's dangerous-permission wait now, with a written reason (SECURITY §5.3)."""

    permission_classes = [IsAuthenticated, IsOwner, step_up("users.cancel_wait")]

    def post(self, request, pk):
        data = _valid(s.ReasonSerializer, request)
        target = _owner_target(request, pk, "Another Owner must end your own waiting period.")
        if not services.cancel_dangerous_wait(request.user, target, data["reason"], request._request):
            raise NotFound("This user has no waiting period.")
        return Response(status=status.HTTP_204_NO_CONTENT)
