import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # throttle counters must not leak between tests
    yield
    cache.clear()


# The audit tables, finance's contract, monthly report, payment, invoice, dismissal and sales event tables, crm's
# activities, a server's cost history, the sealed env backups and the go-live record refuse TRUNCATE (audit
# migration 0002, finance migrations 0002, 0004, 0007, 0009, 0013, 0014 (exchange rates), 0017 (sales events),
# 0018 (sales totals), 0022 (service charges), 0024 and 0025 (payment tags), 0027 (billed orders) and 0029 (payment
# allocations), aireviewer migrations 0003 (usage history) and 0005 (plans, settings, budgets), crm migration 0004,
# fleet migration 0008, envbackup migration 0002, deployments migration 0014, expenses migrations 0004, 0006, 0008 and
# 0010, video migration 0002).
# A transactional test ends with Django's flush, which truncates every table: in the TEST database only, flush
# disables those triggers around its TRUNCATE and puts the genesis chain head back. Production code never flushes, and
# nothing outside tests changes the triggers.
_AUDIT_TABLES = ("audit_auditevent", "audit_auditchainhead")
_PROTECTED_TABLES = (
    *_AUDIT_TABLES,
    "finance_contract",
    "finance_contractversion",
    "finance_commissionterms",
    "finance_monthlyreport",
    "finance_monthlyreportrefusal",
    "finance_monthlyreportcandidate",
    "finance_payment",
    "finance_paymentservicetag",
    "finance_paymentpurposetag",
    "finance_paymentallocation",
    "finance_paymentreceipt",
    "finance_paymentreceiptwithdrawal",
    "finance_invoice",
    "finance_invoiceline",
    "finance_creditnote",
    "finance_adjustment",
    "finance_documentcounter",
    "finance_proposaldismissal",
    "finance_invoicesend",
    "finance_fxrate",
    "finance_salesevent",
    "finance_saleseventcandidate",
    "finance_salestotalsreport",
    "finance_servicecharge",
    "finance_servicechargereversal",
    "finance_billedorder",
    "finance_invoicecorrection",
    "finance_correctionclosing",
    "expenses_expense",
    "expenses_expensecounter",
    "expenses_expenseallocation",
    "expenses_expensereceipt",
    "expenses_expensereceiptwithdrawal",
    "expenses_partnershare",
    "expenses_partnerentry",
    "aireviewer_aiusagemonth",
    "aireviewer_aiplan",
    "aireviewer_aisettings",
    "aireviewer_aiproviderbudget",
    "aireviewer_aiwalletentry",
    "crm_prospectactivity",
    "fleet_servercostchange",
    "envbackup_sealedcopy",
    "envbackup_restoredrill",
    "deployments_golive",
    "learning_learningdocument",
    "video_videolibrary",
    "video_videorate",
    "video_videoprice",
    "video_videoplan",
    "video_videousagereading",
    "video_videoextrausage",
)


def _flush_with_audit(original):
    def sql_flush(self, style, tables, *, reset_sequences=False, allow_cascade=False):
        statements = original(self, style, tables, reset_sequences=reset_sequences, allow_cascade=allow_cascade)
        protected = [table for table in _PROTECTED_TABLES if table in set(tables)]
        if not protected:
            return statements
        off = [f"ALTER TABLE {table} DISABLE TRIGGER USER;" for table in protected]
        on = [f"ALTER TABLE {table} ENABLE TRIGGER USER;" for table in protected]
        head = []
        if "audit_auditchainhead" in protected:
            head = ["INSERT INTO audit_auditchainhead (id, seq, hash) VALUES (1, 0, '" + "0" * 64 + "');"]
        return [*off, *statements, *head, *on]

    return sql_flush


def pytest_configure(config):
    from django.db.backends.postgresql.operations import DatabaseOperations

    DatabaseOperations.sql_flush = _flush_with_audit(DatabaseOperations.sql_flush)
