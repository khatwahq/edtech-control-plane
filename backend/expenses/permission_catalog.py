"""expenses' permissions, discovered by rbac at startup. Owners hold them through the system role; no other role gets
them at install.

- ``finance.expenses.view``: read the vendor register, the categories, the expenses with their amounts, lines and
  receipts (download included), and the reports.
- ``finance.expenses.manage`` (**dangerous**: the 24 h grant wait, Owner notices, a fresh step-up for every write):
  record and reverse expenses, add and withdraw receipts, add and change vendors and categories; it reads them back.
"""

PERMISSIONS = [
    {"key": "finance.expenses.view", "label": "See the company's expenses and vendors"},
    {
        "key": "finance.expenses.manage",
        "label": "Record the company's expenses and reversals, and manage vendors and expense categories",
        "dangerous": True,
    },
]
