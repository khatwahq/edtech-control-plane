"""How the body of an export is read."""

from __future__ import annotations

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser

# What a body that is not JSON becomes: a field the service knows nothing of, so it refuses it as any other bad request.
# A mapping, because the CSRF check looks for its token in the body of a form.
_NOT_JSON = {"not_json": True}


class ExportBodyParser(JSONParser):
    """Takes any body, and gives ``_NOT_JSON`` for one that is not JSON. The session's CSRF check reads the body before
    the view runs, so a parser that raised there would refuse the attempt before it could be counted and audited. The
    service refuses it (400 ``invalid_request``), and audits it."""

    media_type = "*/*"

    def parse(self, stream, media_type=None, parser_context=None):
        if (media_type or "").split(";")[0].strip().lower() != JSONParser.media_type:
            return dict(_NOT_JSON)
        try:
            return super().parse(stream, media_type, parser_context)
        except (ParseError, RecursionError):
            return dict(_NOT_JSON)
