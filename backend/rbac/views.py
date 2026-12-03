"""rbac API (SECURITY_AND_PERMISSIONS.md §6). Every view uses the default authentication and ``IsAuthenticated``,
narrowed by catalog permissions per method; every queryset comes from ``for_user(user, permission)``.

| Route | GET | POST | PATCH | PUT | DELETE |
| --- | --- | --- | --- | --- | --- |
| ``/api/permissions/`` | roles.manage, users.view or users.manage | | | | |
| ``/api/roles/`` | roles.manage, users.view or users.manage | roles.manage | | | |
| ``/api/roles/<id>/`` | roles.manage, users.view or users.manage | | roles.manage | | roles.manage |
| ``/api/users/`` | users.view or users.manage | users.manage (invite) | | | |
| ``/api/users/<id>/`` | users.view or users.manage | | | | |
| ``/api/users/<id>/roles/`` | | | | users.manage | |
| ``/api/users/<id>/resend-invitation/`` | | users.manage | | | |
| ``/api/users/<id>/cancel-invitation/`` | | users.manage | | | |
| ``/api/users/<id>/deactivate/`` | | users.manage | | | |
| ``/api/users/<id>/reinvite/`` | | users.manage | | | |

A role edit (PATCH) and a role assignment (PUT roles) replace a whole list, so each names the version it was made on in
the body (``version``: the role's ``version``, the user's ``roles_version``). A missing one answers 428
``version_required``, a stale one 409 ``stale_version`` with the current ``version`` and state (``current``); both only
after the authorization checks, and nothing is changed.

Dangerous grants also need a fresh step-up (``rbac.dangerous_grant``; for an invitation ``users.invite``, for a
re-invitation ``users.reinvite``), checked by the service once the request is otherwise valid, so a proof is spent only
on a change that would happen. Deactivation always needs ``users.deactivate``. Invitations, resends and re-invitations
are rate-limited per actor (``InvitationThrottle``). No response carries an invitation link.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from accounts.models import StaffUser

from . import catalog, services, staff
from . import serializers as s
from .exceptions import StaleVersion
from .models import ROLE_READERS, Role
from .permissions import require, require_any
from .throttles import InvitationThrottle

USER_READERS = ("users.view", "users.manage")


def _valid(serializer_class, request, *, partial: bool = False) -> dict:
    serializer = serializer_class(data=request.data, partial=partial)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _reader_key(user, keys) -> str:
    """The permission to list with: the first of ``keys`` the user holds (they all have scope ``all`` today)."""
    held = services.effective_permissions(user)
    return next((key for key in keys if key in held), keys[0])


class _MethodPermissions(APIView):
    read_permissions: tuple[str, ...] = ()
    write_permissions: dict[str, str] = {}

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), require_any(*self.read_permissions)()]
        key = self.write_permissions.get(self.request.method)
        if key is None:  # a method the view does not serve: still authenticated and narrowed, then 405
            return [IsAuthenticated(), require_any(*self.read_permissions)()]
        return [IsAuthenticated(), require(key)()]


class PermissionCatalogView(_MethodPermissions):
    read_permissions = tuple(sorted(ROLE_READERS))

    def get(self, request):
        return Response(s.PermissionSerializer(catalog.permissions(), many=True).data)


class RoleListView(_MethodPermissions):
    read_permissions = tuple(sorted(ROLE_READERS))
    write_permissions = {"POST": "roles.manage"}

    def get(self, request):
        roles = Role.objects.for_user(request.user, _reader_key(request.user, self.read_permissions)).order_by(
            "-is_system", "name"
        )
        return Response(s.RoleSerializer(roles, many=True).data)

    def post(self, request):
        data = _valid(s.RoleCreateSerializer, request)
        role = services.create_role(
            request.user,
            name=data["name"],
            description=data.get("description", ""),
            permissions=data["permissions"],
            request=request._request,
        )
        return Response(s.RoleSerializer(role).data, status=status.HTTP_201_CREATED)


class RoleDetailView(_MethodPermissions):
    read_permissions = tuple(sorted(ROLE_READERS))
    write_permissions = {"PATCH": "roles.manage", "DELETE": "roles.manage"}

    def _role(self, request, pk, key: str) -> Role:
        role = Role.objects.for_user(request.user, key).filter(pk=pk).first()
        if role is None:
            raise NotFound
        return role

    def get(self, request, pk):
        return Response(
            s.RoleSerializer(self._role(request, pk, _reader_key(request.user, self.read_permissions))).data
        )

    def patch(self, request, pk):
        role = self._role(request, pk, "roles.manage")
        data = _valid(s.RoleUpdateSerializer, request, partial=True)
        try:
            role = services.update_role(
                request.user,
                role,
                name=data.get("name"),
                description=data.get("description"),
                permissions=data.get("permissions"),
                immediate=data.get("immediate", False),
                reason=data.get("reason", ""),
                version=data.get("version"),
                request=request._request,
            )
        except StaleVersion as exc:  # the actor passed every check: show them the role as it is now
            current = s.RoleSerializer(self._role(request, pk, "roles.manage")).data
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(s.RoleSerializer(role).data)

    def delete(self, request, pk):
        services.delete_role(request.user, self._role(request, pk, "roles.manage"), request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _roles(request, ids) -> list[Role]:
    roles = list(Role.objects.for_user(request.user, "users.manage").filter(pk__in=ids))
    if len(roles) != len(ids):
        raise NotFound("No such role.")
    return roles


def _user_out(request, user, *, status_code=status.HTTP_200_OK) -> Response:
    user.refresh_from_db()
    return Response(s.StaffUserSerializer(user, context={"viewer": request.user}).data, status=status_code)


class StaffUserListView(_MethodPermissions):
    """GET lists staff users (with their status); POST invites one. The answer never carries the link."""

    read_permissions = USER_READERS
    write_permissions = {"POST": "users.manage"}
    throttle_classes = [AnonRateThrottle, UserRateThrottle, InvitationThrottle]

    def get(self, request):
        users = StaffUser.objects.for_user(request.user, _reader_key(request.user, USER_READERS)).order_by("email")
        return Response(s.StaffUserSerializer(users, many=True, context={"viewer": request.user}).data)

    def post(self, request):
        data = _valid(s.InviteSerializer, request)
        user = staff.invite(
            request.user,
            email=data["email"],
            name=data.get("name", ""),
            roles=_roles(request, data["roles"]),
            request=request._request,
        )
        return _user_out(request, user, status_code=status.HTTP_201_CREATED)


class StaffUserDetailView(_MethodPermissions):
    read_permissions = USER_READERS

    def get(self, request, pk):
        user = StaffUser.objects.for_user(request.user, _reader_key(request.user, USER_READERS)).filter(pk=pk).first()
        if user is None:
            raise NotFound
        return Response(s.StaffUserSerializer(user, context={"viewer": request.user}).data)


class StaffUserRolesView(_MethodPermissions):
    """PUT replaces the full list of roles. The Owner role is host-only."""

    read_permissions = ("users.manage",)
    write_permissions = {"PUT": "users.manage"}

    def _target(self, request, pk) -> StaffUser:
        target = StaffUser.objects.for_user(request.user, "users.manage").filter(pk=pk).first()
        if target is None:
            raise NotFound
        return target

    def put(self, request, pk):
        target = self._target(request, pk)
        data = _valid(s.RolesSetSerializer, request)
        roles = list(Role.objects.for_user(request.user, "users.manage").filter(pk__in=data["roles"]))
        if len(roles) != len(data["roles"]):
            raise NotFound("No such role.")
        try:
            services.set_roles(
                request.user,
                target,
                roles,
                immediate=data.get("immediate", False),
                reason=data.get("reason", ""),
                version=data.get("version"),
                request=request._request,
            )
        except StaleVersion as exc:  # the actor passed every check: show them the user's roles as they are now
            current = s.StaffUserSerializer(self._target(request, pk), context={"viewer": request.user}).data
            exc.extra = {"version": current["roles_version"], "current": current}
            raise
        target.refresh_from_db()
        return Response(s.StaffUserSerializer(target, context={"viewer": request.user}).data)


class _StaffUserAction(_MethodPermissions):
    """POST on one staff user, with ``users.manage``. The target is found through ``for_user``; every rule is checked
    again by the service under the target's row lock."""

    read_permissions = ("users.manage",)
    write_permissions = {"POST": "users.manage"}
    input_serializer = s.EmptySerializer

    def _target(self, request, pk) -> StaffUser:
        target = StaffUser.objects.for_user(request.user, "users.manage").filter(pk=pk).first()
        if target is None:
            raise NotFound
        return target

    def post(self, request, pk):
        target = self._target(request, pk)
        data = _valid(self.input_serializer, request)
        self.act(request, target, data)
        return _user_out(request, target)

    def act(self, request, target, data) -> None:  # pragma: no cover - every subclass defines it
        raise NotImplementedError


class StaffUserResendInvitationView(_StaffUserAction):
    throttle_classes = [AnonRateThrottle, UserRateThrottle, InvitationThrottle]

    def act(self, request, target, data):
        staff.resend(request.user, target, request=request._request)


class StaffUserCancelInvitationView(_StaffUserAction):
    def act(self, request, target, data):
        staff.cancel(request.user, target, request=request._request)


class StaffUserDeactivateView(_StaffUserAction):
    def act(self, request, target, data):
        staff.deactivate(request.user, target, request=request._request)


class StaffUserReinviteView(_StaffUserAction):
    input_serializer = s.ReinviteSerializer
    throttle_classes = [AnonRateThrottle, UserRateThrottle, InvitationThrottle]

    def act(self, request, target, data):
        staff.reinvite(request.user, target, roles=_roles(request, data["roles"]), request=request._request)
