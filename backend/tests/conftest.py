import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # throttle counters must not leak between tests
    yield
    cache.clear()


# The audit tables refuse TRUNCATE (audit migration 0002). A transactional test ends with Django's flush, which
# truncates every table: in the TEST database only, flush disables those triggers around its TRUNCATE and puts the
# genesis chain head back. Production code never flushes, and nothing outside tests changes the triggers.
_AUDIT_TABLES = ("audit_auditevent", "audit_auditchainhead")


def _flush_with_audit(original):
    def sql_flush(self, style, tables, *, reset_sequences=False, allow_cascade=False):
        statements = original(self, style, tables, reset_sequences=reset_sequences, allow_cascade=allow_cascade)
        if not set(_AUDIT_TABLES) & set(tables):
            return statements
        off = [f"ALTER TABLE {table} DISABLE TRIGGER USER;" for table in _AUDIT_TABLES]
        on = [f"ALTER TABLE {table} ENABLE TRIGGER USER;" for table in _AUDIT_TABLES]
        head = "INSERT INTO audit_auditchainhead (id, seq, hash) VALUES (1, 0, '" + "0" * 64 + "');"
        return [*off, *statements, head, *on]

    return sql_flush


def pytest_configure(config):
    from django.db.backends.postgresql.operations import DatabaseOperations

    DatabaseOperations.sql_flush = _flush_with_audit(DatabaseOperations.sql_flush)
