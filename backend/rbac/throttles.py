"""Invitations are rate-limited per actor (``invitation_actor``), whatever the target, so a stolen session cannot use
the control plane to send email in bulk. Only POSTs count; the counter is keyed on the actor's id."""

from rest_framework.throttling import SimpleRateThrottle


class InvitationThrottle(SimpleRateThrottle):
    scope = "invitation_actor"

    def get_cache_key(self, request, view):
        if request.method != "POST" or not getattr(request.user, "is_authenticated", False):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}
