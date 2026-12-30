"""expenses' permissions, discovered by rbac at startup. Owners hold them through the system role; no other role gets
them at install.

- ``finance.expenses.view``: read the vendor register, the categories, the expenses with their amounts, lines and
  receipts (download included), and the reports.
- ``finance.expenses.manage`` (**dangerous**: the 24 h grant wait, Owner notices, a fresh step-up for every write):
  record and reverse expenses, add and withdraw receipts, add and change vendors and categories; it reads them back.
- ``finance.partners.view``: read the partners, their default shares, what each put in or lent, and the balances.
- ``finance.partners.manage`` (**dangerous**, as above): add and change partners, record shares, contributions, loans
  and repayments, and reverse them; it reads them back.
"""

PERMISSIONS = [
    {"key": "finance.expenses.view", "label": "See the company's expenses and vendors"},
    {
        "key": "finance.expenses.manage",
        "label": "Record the company's expenses and reversals, and manage vendors and expense categories",
        "dangerous": True,
    },
    {"key": "finance.partners.view", "label": "See the partners, their shares, contributions and loans"},
    {
        "key": "finance.partners.manage",
        "label": "Manage partners and their shares, and record their contributions, loans and repayments",
        "dangerous": True,
    },
]
