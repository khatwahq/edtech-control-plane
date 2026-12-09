"""The contact throttle (docs/design/crm.md §2.6, §9.2): one budget per user, shared by every request that can tell
something about a phone number or an email address: a reveal, the duplicate check of a create or an edit that sets a
contact, and the lookup. Used by hand in the views (``allow``), so a refused reveal or duplicate check is recorded as
refused before the 429."""

from rest_framework.throttling import SimpleRateThrottle

SCOPE = "crm_contact"


class ContactThrottle(SimpleRateThrottle):
    scope = SCOPE

    def get_cache_key(self, request, view):
        if not getattr(request.user, "is_authenticated", False):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}
