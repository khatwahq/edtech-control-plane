"""rbac API (SECURITY_AND_PERMISSIONS.md §6). Every view uses the default authentication and ``IsAuthenticated``,
narrowed by catalog permissions per method; every queryset comes from ``for_user(user, permission)``.

| Route | GET | POST | PATCH | PUT | DELETE |
| --- | --- | --- | --- | --- | --- |
| ``/api/permissions/`` | roles.manage, users.view or users.manage | | | | |
| ``/api/roles/`` | roles.manage, users.view or users.manage | roles.manage | | | |
| ``/api/roles/<id>/`` | roles.manage, users.view or users.manage | | roles.manage | | roles.manage |
| ``/api/users/`` | users.view or users.manage | | | | |
| ``/api/users/<id>/`` | users.view or users.manage | | | | |
| ``/api/users/<id>/role/`` | | | | users.manage | users.manage |

Dangerous grants also need a fresh step-up (``rbac.dangerous_grant``), checked by the service once the request is
otherwise valid, so a proof is spent only on a change that would happen.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffUser

from . import catalog, services
from . import serializers as s
from .models import ROLE_READERS, Role
from .permissions import require, require_any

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
        role = services.update_role(
            request.user,
            role,
            name=data.get("name"),
            description=data.get("description"),
            permissions=data.get("permissions"),
            immediate=data.get("immediate", False),
            reason=data.get("reason", ""),
            request=request._request,
        )
        return Response(s.RoleSerializer(role).data)

    def delete(self, request, pk):
        services.delete_role(request.user, self._role(request, pk, "roles.manage"), request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class StaffUserListView(_MethodPermissions):
    read_permissions = USER_READERS

    def get(self, request):
        users = StaffUser.objects.for_user(request.user, _reader_key(request.user, USER_READERS)).order_by("email")
        return Response(s.StaffUserSerializer(users, many=True).data)


class StaffUserDetailView(_MethodPermissions):
    read_permissions = USER_READERS

    def get(self, request, pk):
        user = StaffUser.objects.for_user(request.user, _reader_key(request.user, USER_READERS)).filter(pk=pk).first()
        if user is None:
            raise NotFound
        return Response(s.StaffUserSerializer(user).data)


class StaffUserRoleView(_MethodPermissions):
    """PUT gives the user a role (replacing theirs); DELETE leaves them with none. The Owner role is host-only."""

    read_permissions = ("users.manage",)
    write_permissions = {"PUT": "users.manage", "DELETE": "users.manage"}

    def _target(self, request, pk) -> StaffUser:
        target = StaffUser.objects.for_user(request.user, "users.manage").filter(pk=pk).first()
        if target is None:
            raise NotFound
        return target

    def put(self, request, pk):
        target = self._target(request, pk)
        data = _valid(s.RoleAssignSerializer, request)
        role = None
        if data["role"] is not None:
            role = Role.objects.for_user(request.user, "users.manage").filter(pk=data["role"]).first()
            if role is None:
                raise NotFound("No such role.")
        services.assign_role(
            request.user,
            target,
            role,
            immediate=data.get("immediate", False),
            reason=data.get("reason", ""),
            request=request._request,
        )
        target.refresh_from_db()
        return Response(s.StaffUserSerializer(target).data)

    def delete(self, request, pk):
        services.assign_role(request.user, self._target(request, pk), None, request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)
