"""The contact throttles (docs/design/crm.md §2.6, §9.2), per user. Three budgets, because they guard different things:

- ``RevealThrottle``: a reveal and the lookup, which hand out contacts or say who has one. The guard against copying.
- ``DuplicateCheckThrottle``: the duplicate check of a create or an edit that sets a contact, which says only that one
  exists. One save spends one, however many contacts it sets; the budget is wide enough for a day of typing leads in.

- ``ImportThrottle``: a file of leads, checked or imported. It says which of a thousand contacts the panel knows, so its
  budget is small.

Used by hand in the views (``_throttle``), so a refused request is recorded as refused before the 429."""

from rest_framework.throttling import SimpleRateThrottle


class _PerUser(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        if not getattr(request.user, "is_authenticated", False):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class RevealThrottle(_PerUser):
    scope = "crm_contact_reveal"


class DuplicateCheckThrottle(_PerUser):
    scope = "crm_contact_dupcheck"


class ImportThrottle(_PerUser):
    scope = "crm_import"
