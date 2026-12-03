import { api, type PermissionScope } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

export type Scope = PermissionScope;

export interface Permission {
  key: string;
  label: string;
  scopes: Scope[];
  dangerous: boolean;
}

export interface Grant {
  key: string;
  scope: Scope;
  added_at: string | null;
  effective_at: string | null;
}

export interface Role {
  id: string;
  name: string;
  description: string;
  is_system: boolean;
  permissions: Grant[];
  holders: number;
  created_at: string;
  updated_at: string;
}

export interface StaffUser {
  id: string;
  email: string;
  name: string;
  is_active: boolean;
  status: "invited" | "active" | "inactive";
  invited_at: string | null;
  activated_at: string | null;
  roles: { id: string; name: string; is_system: boolean; assigned_at: string; effective_at: string | null }[];
  dangerous_suspended_until?: string | null;
}

interface RoleInput {
  name: string;
  description: string;
  permissions: Record<string, Scope>;
}
type UserRoles = { id: string; roles: string[] };

const mutationOptions = {
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) =>
    error ? [] : ["Roles", "Users", "Me"] as const,
};
const userPath = (id: string) => `users/${encodeURIComponent(id)}/`;
const rolePath = (id: string) => `roles/${encodeURIComponent(id)}/`;
const postAction = (id: string, action: string, body: object = {}) => ({
  url: `${userPath(id)}${action}/`, method: "POST", body,
});

export const rbacApi = api.injectEndpoints({
  endpoints: (build) => ({
    getPermissions: build.query<Permission[], void>({
      query: () => "permissions/",
      providesTags: ["Permissions"],
    }),
    getRoles: build.query<Role[], void>({ query: () => "roles/", providesTags: ["Roles"] }),
    getRole: build.query<Role, string>({ query: rolePath, providesTags: ["Roles"] }),
    createRole: build.mutation<Role, RoleInput>({
      query: (body) => ({ url: "roles/", method: "POST", body }),
      ...mutationOptions,
    }),
    updateRole: build.mutation<Role, { id: string } & Partial<RoleInput>>({
      query: ({ id, ...body }) => ({ url: rolePath(id), method: "PATCH", body }),
      ...mutationOptions,
    }),
    deleteRole: build.mutation<void, string>({
      query: (id) => ({ url: rolePath(id), method: "DELETE" }),
      ...mutationOptions,
    }),
    getUsers: build.query<StaffUser[], void>({ query: () => "users/", providesTags: ["Users"] }),
    getUser: build.query<StaffUser, string>({ query: userPath, providesTags: ["Users"] }),
    inviteUser: build.mutation<StaffUser, { email: string; name?: string; roles: string[] }>({
      query: (body) => ({ url: "users/", method: "POST", body }),
      ...mutationOptions,
    }),
    setUserRoles: build.mutation<StaffUser, UserRoles>({
      query: ({ id, roles }) => ({ url: `${userPath(id)}roles/`, method: "PUT", body: { roles } }),
      ...mutationOptions,
    }),
    resendInvitation: build.mutation<StaffUser, string>({
      query: (id) => postAction(id, "resend-invitation"),
      ...mutationOptions,
    }),
    cancelInvitation: build.mutation<StaffUser, string>({
      query: (id) => postAction(id, "cancel-invitation"),
      ...mutationOptions,
    }),
    deactivateUser: build.mutation<StaffUser, string>({
      query: (id) => postAction(id, "deactivate"),
      ...mutationOptions,
    }),
    reinviteUser: build.mutation<StaffUser, UserRoles>({
      query: ({ id, roles }) => postAction(id, "reinvite", { roles }),
      ...mutationOptions,
    }),
  }),
});

export const {
  useGetPermissionsQuery, useGetRolesQuery, useLazyGetRoleQuery, useCreateRoleMutation, useUpdateRoleMutation, useDeleteRoleMutation,
  useGetUsersQuery, useGetUserQuery, useLazyGetUserQuery, useInviteUserMutation, useSetUserRolesMutation, useResendInvitationMutation,
  useCancelInvitationMutation, useDeactivateUserMutation, useReinviteUserMutation,
} = rbacApi;
