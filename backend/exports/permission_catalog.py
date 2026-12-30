"""One export permission per data type (decision 56), discovered by rbac at startup. All are dangerous, and at install
only Owners hold them (through the system role). Neither lets its holder read anything more: an export also needs the
read permissions of the matching page."""

PERMISSIONS = [
    {
        "key": "finance.export",
        "label": "Export finance records as a file (also needs finance.view, or finance.expenses.view for expenses)",
        "dangerous": True,
    },
    {
        "key": "clients.export",
        "label": "Export clients and their contacts as a file, contacts masked (also needs clients.view or manage)",
        "dangerous": True,
    },
    {
        "key": "crm.export",
        "label": "Export the leads list and the CRM activity, contacts masked (also needs crm.view or crm.manage)",
        "dangerous": True,
    },
    {
        "key": "activity.export",
        "label": "Export clients' daily activity numbers as a file (also needs clients.business_metrics)",
        "dangerous": True,
    },
]
