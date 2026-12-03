import { ArrowRight, Info } from "lucide-react";
import { Link } from "react-router";

import { visibleNavItems } from "@/components/layout/navigation";
import { useMe } from "@/features/auth/useMe";

function when(value: string): string {
  return new Date(value).toLocaleString();
}

/**
 * Home: who is signed in and what they may do, from `GET /api/me/` only, and links to the pages they can open. No
 * numbers or statistics: they arrive with the pages that own the data. Permissions shape the UI only.
 */
export function OverviewPage() {
  const me = useMe();
  const pages = visibleNavItems(me).filter((item) => item.to !== "/");
  const permissions = Object.entries(me.permissions ?? {})
    .filter(([, scope]) => scope === "all" || scope === "own")
    .sort(([a], [b]) => a.localeCompare(b));
  const roles = Array.isArray(me.roles) ? me.roles : [];
  const pending = Array.isArray(me.pending_permissions) ? me.pending_permissions : [];

  return (
    <div className="max-w-3xl space-y-8">
      <header className="space-y-1">
        <h1 className="text-h3 font-semibold text-ink">Welcome, {me.name || me.email}</h1>
        <p className="text-label text-ink-muted-on-soft">{me.email}</p>
      </header>

      <section aria-labelledby="status-heading" className="space-y-2">
        <h2 id="status-heading" className="text-body font-semibold text-ink">Status</h2>
        <ul className="space-y-2 text-label text-ink">
          <li>Signed in{roles.length ? ` with ${roles.length === 1 ? "the role" : "the roles"} ${roles.map((role) => role.name).join(", ")}` : ", with no role"}.</li>
          {me.dangerous_suspended_until ? (
            <li className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3">
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
              Dangerous permissions are suspended until {when(me.dangerous_suspended_until)}.
            </li>
          ) : null}
          {pending.map((grant) => (
            <li key={`${grant.key}:${grant.scope}`}>
              <span className="font-mono">{grant.key}</span> ({grant.scope}) takes effect {when(grant.effective_at)}.
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="pages-heading" className="space-y-2">
        <h2 id="pages-heading" className="text-body font-semibold text-ink">Your pages</h2>
        <ul className="grid gap-2 sm:grid-cols-2">
          {[...pages, { label: "My account and security", to: "/account" }].map(({ label, to }) => (
            <li key={to}>
              <Link to={to} className="flex items-center justify-between rounded-card border border-border bg-surface px-4 py-3 text-label font-medium text-primary hover:bg-surface-soft">
                {label}
                <ArrowRight aria-hidden="true" className="h-4 w-4" />
              </Link>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="permissions-heading" className="space-y-2">
        <h2 id="permissions-heading" className="text-body font-semibold text-ink">Your permissions</h2>
        <p className="text-caption text-ink-muted">
          As the server reports them now. &quot;own&quot; means only your own records. The server checks every request.
        </p>
        {permissions.length ? (
          <ul aria-label="Effective permissions" className="divide-y divide-border rounded-control border border-border bg-surface text-label">
            {permissions.map(([key, scope]) => (
              <li key={key} className="flex justify-between gap-4 px-3 py-2">
                <span className="font-mono">{key}</span>
                <span className="text-ink-muted">{scope}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-label text-ink">You have no permissions yet. Ask an Owner for a role.</p>
        )}
      </section>
    </div>
  );
}
