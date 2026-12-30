"""Discovered by rbac at startup. The pages of the Reports section have no permission of their own."""

PERMISSIONS = [
    {
        "key": "reports.export",
        "label": "Download a report as an Excel file (also needs what the report's own page needs)",
        "dangerous": True,
    },
]
