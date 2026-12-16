from struct import pack
from zlib import compress, crc32

from django.core.files.uploadedfile import SimpleUploadedFile

from fleet.models import Client
from onboarding import brand_form
from onboarding.models import Onboarding
from tests.rbac.conftest import clock, sign_in

__all__ = ["clock", "sign_in"]

ONBOARDER = {"clients.onboard": "all"}
URL = "/api/onboarding/"


def make_client(slug="example-co", name="Example Co", *, kind=Client.Kind.CUSTOMER, **fields):
    return Client.objects.create(slug=slug, name=name, kind=kind, **fields)


def good_values():
    return {
        **brand_form.defaults(),
        "name_primary": "Example Co",
        "name_accent": "Studio",
        "legal_name": "Example Co LLC",
        "legal_name_en": "Example Co LLC",
        "phone": "+20 100 000 0001",
        "whatsapp": "+20 100 000 0002",
        "email": "hello@example.test",
        "address": "1 Sample Street, Cairo",
        "address_en": "1 Sample Street, Cairo",
        "support_url": "https://example.test/help",
        "facebook": "https://example.test/feed",
        "instagram": "https://example.test/photos",
        "youtube": "https://example.test/videos",
        "tiktok": "https://example.test/clips",
        "meta_title": "Example Co home",
        "meta_description": "Find out more about Example Co.",
        "admin_title": "Example Co staff",
        "jurisdiction": "Egypt",
        "jurisdiction_en": "Egypt",
        "effective_date": "2026-12",
        "team_name": "Example team",
        "rights_year": "2026",
    }


def png_bytes():
    def chunk(kind, data):
        return pack(">I", len(data)) + kind + data + pack(">I", crc32(kind + data))

    header = pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixel = compress(b"\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixel) + chunk(b"IEND", b"")


def ico_bytes():
    return b"\x00\x00\x01\x00"


def svg_bytes():
    return b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'


def start(actor, client=None):
    if client is None:
        client = make_client()
    response = actor.send("post", URL, {"client": str(client.pk)})
    assert response.status_code == 201, response.content
    return response.json()


def detail_url(draft):
    return f"{URL}{draft['id']}/"


def save_brand(actor, draft, values):
    return actor.send("put", f"{detail_url(draft)}brand/", {"version": draft["version"], "values": values})


def finish_brand(actor, draft):
    return actor.send("post", f"{detail_url(draft)}brand/finish/", {"version": draft["version"]})


def asset_url(draft, role):
    return f"{detail_url(draft)}assets/{role}/"


def current_version(draft):
    return Onboarding.objects.values_list("version", flat=True).get(pk=draft["id"])  # guard: unscoped-ok: test


def upload_asset(actor, draft, role, name, data, *, version=None):
    """Uploads on the draft's current version (read from the database) unless a version is named."""
    version = current_version(draft) if version is None else version
    return actor.client.post(f"{asset_url(draft, role)}?version={version}", {"file": SimpleUploadedFile(name, data)})


def remove_asset(actor, draft, role, *, version=None):
    version = current_version(draft) if version is None else version
    return actor.send("delete", f"{asset_url(draft, role)}?version={version}")


def upload_required_assets(actor, draft):
    for role, name, data in (("logo", "sample.png", png_bytes()), ("favicon", "sample.ico", ico_bytes())):
        response = upload_asset(actor, draft, role, name, data)
        assert response.status_code == 201, response.content
    return response.json()
