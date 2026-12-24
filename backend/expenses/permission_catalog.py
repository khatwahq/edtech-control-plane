"""expenses' permissions, discovered by rbac at startup. Owners hold them through the system role; no other role gets
them at install.

- ``finance.expenses.view``: read the vendor register and the expense categories, with what each record holds.
- ``finance.expenses.manage`` (**dangerous**: the 24 h grant wait, Owner notices, a fresh step-up for every write): add
  and change vendors and categories; it reads them back.
"""

PERMISSIONS = [
    {"key": "finance.expenses.view", "label": "See the company's expenses and vendors"},
    {
        "key": "finance.expenses.manage",
        "label": "Record the company's expenses and reversals, and manage vendors and expense categories",
        "dangerous": True,
    },
]
