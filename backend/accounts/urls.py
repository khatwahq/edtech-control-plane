from django.urls import path

from . import today, views

urlpatterns = [
    # anonymous, each on the endpoint guard's allowlist with its reason
    path("auth/csrf/", views.CsrfView.as_view(), name="auth-csrf"),
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/totp/verify/", views.TotpVerifyView.as_view(), name="auth-totp-verify"),
    path("auth/totp/enrol/", views.EnrolmentStartView.as_view(), name="auth-totp-enrol"),
    path("auth/totp/enrol/confirm/", views.EnrolmentConfirmView.as_view(), name="auth-totp-enrol-confirm"),
    path("auth/password-reset/", views.PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("auth/password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("auth/enrolment-link/", views.EnrolmentLinkView.as_view(), name="auth-enrolment-link"),
    # a full session
    path("me/", views.MeView.as_view(), name="me"),
    path("today/", today.TodayView.as_view(), name="today"),
    path("auth/logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/sessions/", views.SessionListView.as_view(), name="auth-sessions"),
    path("auth/sessions/<uuid:pk>/revoke/", views.SessionRevokeView.as_view(), name="auth-session-revoke"),
    path("auth/devices/", views.DeviceListView.as_view(), name="auth-devices"),
    path("auth/devices/revoke-all/", views.DeviceRevokeAllView.as_view(), name="auth-devices-revoke-all"),
    path("auth/devices/<uuid:pk>/revoke/", views.DeviceRevokeView.as_view(), name="auth-device-revoke"),
    path("users/<uuid:pk>/revoke-devices/", views.UserDevicesRevokeView.as_view(), name="user-revoke-devices"),
    path("auth/step-up/", views.StepUpView.as_view(), name="auth-step-up"),
    path("auth/step-up/test/", views.StepUpTestView.as_view(), name="auth-step-up-test"),
    path("auth/recovery-codes/", views.RecoveryCodesView.as_view(), name="auth-recovery-codes"),
    path("users/<uuid:pk>/reset-totp/", views.UserTotpResetView.as_view(), name="user-reset-totp"),
    path("users/<uuid:pk>/cancel-wait/", views.UserCancelWaitView.as_view(), name="user-cancel-wait"),
]
