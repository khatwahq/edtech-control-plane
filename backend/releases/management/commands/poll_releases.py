"""Host command: poll GitHub for releases now (the same service as the API and the daily beat task)."""

from django.core.management.base import BaseCommand, CommandError

from releases import services
from releases.exceptions import CoolingDown, PollFailed


class Command(BaseCommand):
    help = "Read the platform's release tags from GitHub and record them (record only; no deployment)."

    def handle(self, *args, **options):
        try:
            outcome = services.poll(services.HOST)
        except CoolingDown as exc:
            raise CommandError(f"cooldown: try again in {exc.wait_seconds} s") from None
        except PollFailed as exc:
            raise CommandError(f"poll failed: {exc.code}") from None  # a fixed code, never response text
        details = outcome.as_details()
        self.stdout.write(" ".join(f"{name}={value}" for name, value in details.items()))
