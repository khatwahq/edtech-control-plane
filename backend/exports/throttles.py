"""Exports are bulk reads: each user has a small budget of attempts."""

from rest_framework.throttling import UserRateThrottle


class ExportThrottle(UserRateThrottle):
    scope = "export_user"
