from django.urls import path

from . import views

urlpatterns = [
    path("permissions/", views.PermissionCatalogView.as_view(), name="rbac-permissions"),
    path("roles/", views.RoleListView.as_view(), name="rbac-roles"),
    path("roles/<uuid:pk>/", views.RoleDetailView.as_view(), name="rbac-role"),
    path("users/", views.StaffUserListView.as_view(), name="rbac-users"),
    path("users/<uuid:pk>/", views.StaffUserDetailView.as_view(), name="rbac-user"),
    path("users/<uuid:pk>/roles/", views.StaffUserRolesView.as_view(), name="rbac-user-roles"),
    path(
        "users/<uuid:pk>/resend-invitation/",
        views.StaffUserResendInvitationView.as_view(),
        name="rbac-user-resend-invitation",
    ),
    path(
        "users/<uuid:pk>/cancel-invitation/",
        views.StaffUserCancelInvitationView.as_view(),
        name="rbac-user-cancel-invitation",
    ),
    path("users/<uuid:pk>/deactivate/", views.StaffUserDeactivateView.as_view(), name="rbac-user-deactivate"),
    path("users/<uuid:pk>/reinvite/", views.StaffUserReinviteView.as_view(), name="rbac-user-reinvite"),
]
