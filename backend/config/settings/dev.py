"""Local development. Still reads every secret from the environment (.env, see .env.example).

DEBUG stays off unless DJANGO_DEBUG=1 is set. Hosts are limited to the local machine.
"""

from config.env import checked_hosts, env_list

from .base import *  # noqa: F403

ALLOWED_HOSTS = checked_hosts(env_list("DJANGO_ALLOWED_HOSTS", ("localhost", "127.0.0.1", "backend")))

# Emails (password-reset and enrolment links among them) are printed to this console, in development only.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
