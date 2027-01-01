/**
 * What each permission lets a person do, in one plain sentence, in the groups the Roles page shows (Screen 41). The keys
 * are the catalog of the server (rbac/catalog.py and the permission_catalog.py of each app): a test reads those files and fails when
 * one has no sentence here. A key this list does not know is shown with the server's own label, under "Other".
 */
export const PERMISSION_GROUPS: { title: string; texts: Record<string, string> }[] = [
  {
    title: "CRM · section",
    texts: {
      "crm.view": "View leads without contact data",
      "crm.manage": "Create, edit and move leads, and see their contacts",
      "crm.assign": "Assign and reassign leads",
      "crm.archive": "Archive leads and bring them back",
      "crm.export": "Export leads and their activity as a file, contacts hidden",
      "crm.delete": "Delete leads (they can be restored)",
      "crm.restore": "Restore deleted leads",
      "crm.view_deleted": "See the deleted leads",
      "crm.view_rotated": "See the leads that moved to someone else",
      "crm.purge": "Delete leads for good, with no way back",
      "crm.duplicates": "Find repeated leads and decide each one",
      "crm.rotation_settings": "Turn on moving late leads to someone else, and set its time",
      "crm.erase": "Erase a lead's personal data",
      "pipeline.configure": "Edit the sales stages, lost reasons and sources",
    },
  },
  {
    title: "Clients",
    texts: {
      "clients.view": "View clients and their contacts",
      "clients.manage": "Create, edit, archive and restore clients",
      "clients.onboard": "Add a new client with the guided steps",
      "video.view": "See clients' video libraries and video plans, without prices",
      "video.manage": "Link a client's video library and set its video plan",
      "video.costs": "See what the video service costs us, and what each client pays for it",
      "clients.brand.edit": "Change a client's name, colours, fonts and logo",
      "clients.domain.manage": "Set up a client's domain",
      "clients.business_metrics": "See a client's business numbers",
      "activity.export": "Export clients' daily numbers as a file",
      "clients.export": "Export clients as a file, contacts hidden",
      "clients.go_live": "Move a client to Live",
      "clients.suspend": "Suspend a client or end its suspension",
      "features.manage": "Edit the packages and choose a client's package",
      "features.sign": "Ask to sign a client's modules and send them",
    },
  },
  {
    title: "Deploy and servers",
    texts: {
      "deploy.uat": "Deploy to a client that is not live yet",
      "deploy.live": "Deploy to a live client",
      "deploy.approve": "Approve someone else's deployment to a live client",
      "releases.view": "View the releases",
      "releases.manage": "Check for new releases, withdraw and restore them",
      "servers.view": "View the servers",
      "servers.manage": "Create, edit and assign servers, and put them in maintenance",
      "servers.set_host_key": "Change a server's address or its key",
      "servers.access.manage": "See and change whose SSH keys are put on new servers",
      "servers.secrets": "Issue and revoke a server's report key",
      "servers.costs": "See and edit what each server costs",
      "servers.provider": "See what the hosting company says about the servers",
      "env_backups.view": "See which clients have a safe copy of their settings",
      "env_backups.upload": "Upload a safe copy of a client's settings",
      "env_backups.download": "Download a safe copy of a client's settings",
      "env_backups.drill": "Record the result of a restore test",
    },
  },
  {
    title: "Monitoring and audit",
    texts: {
      "alerts.view": "Read alerts, and get them by email",
      "alerts.ack": "Read alerts and mark them as seen",
      "monitoring.limits": "Edit when an alert is raised",
      "audit.view": "Read the audit log",
    },
  },
  {
    title: "Finance",
    texts: {
      "finance.view": "See contracts, invoices, payments and the finance settings",
      "finance.manage": "Record contracts, issue invoices and change the finance settings",
      "finance.record_payment": "Record a client's payment or refund",
      "finance.revenue": "See the revenue page",
      "finance.expenses.view": "See the company's expenses and vendors",
      "finance.expenses.manage": "Record the company's expenses and manage vendors",
      "finance.partners.view": "See the partners, their shares and loans",
      "finance.partners.manage": "Manage the partners, their shares and loans",
      "finance.export": "Export finance records as a file",
      "sales.view": "See a client's sales records",
    },
  },
  {
    title: "Khatwa AI",
    texts: {
      "aireviewer.view": "See clients' plans, usage and requests for more minutes",
      "aireviewer.manage": "Set up a client, change its minutes, and answer its requests",
      "aireviewer.keys": "Issue and revoke a client's keys",
      "aireviewer.costs": "See what a client's usage costs us",
    },
  },
  {
    title: "Team",
    texts: {
      "users.view": "See the team and their roles",
      "users.manage": "Invite people, give them roles and stop accounts",
      "roles.manage": "Create, edit and delete roles",
      "sessions.revoke_any": "Sign someone else out",
    },
  },
];
