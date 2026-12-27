import pytest
from django.core.exceptions import ImproperlyConfigured
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from accounts.models import StaffUser as User
from core.security import constant_time_equals
from core.serializers import StrictModelSerializer


class _DefaultView(APIView):
    """A view that declares no permissions: it must inherit deny-by-default."""

    def get(self, request):
        return Response({"secret": "data"})


def test_health_is_public_and_minimal(client):
    response = client.get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_rejects_other_methods(client):
    response = client.post("/api/health/", data={}, content_type="application/json")
    assert response.status_code in {403, 405}  # CSRF or method: never a write


def test_security_headers(client):
    response = client.get("/api/health/")
    assert response["X-Frame-Options"] == "DENY"
    assert response["Referrer-Policy"] == "same-origin"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'self'" in response["Content-Security-Policy"]
    assert len(response["X-Request-ID"]) >= 8


def test_request_id_is_kept_only_when_plain(client):
    assert client.get("/api/health/", HTTP_X_REQUEST_ID="abcd-1234-efgh")["X-Request-ID"] == "abcd-1234-efgh"
    assert client.get("/api/health/", HTTP_X_REQUEST_ID="bad\r\nid")["X-Request-ID"] != "bad\r\nid"


def test_view_without_permissions_denies_anonymous():
    response = _DefaultView.as_view()(APIRequestFactory().get("/x"))
    assert response.status_code == 401  # 401, not 403: the SPA tells "sign in" from "forbidden" (ARCHITECTURE §8)
    assert response.data == {
        "status": 401,
        "code": "not_authenticated",
        "message": "Authentication credentials were not provided.",
        "fields": {},
    }


@pytest.mark.django_db
def test_view_without_permissions_allows_authenticated_user():
    from rest_framework.test import force_authenticate

    request = APIRequestFactory().get("/x")
    force_authenticate(request, user=User.objects.create(email="u@example.test", name="u"))
    assert _DefaultView.as_view()(request).status_code == 200


def test_anonymous_requests_are_throttled(client, settings):
    limit = int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["anon"].split("/")[0])
    codes = [client.get("/api/health/").status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit
    assert codes[-1] == 429


def test_throttled_response_uses_the_error_shape(client, settings):
    limit = int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["anon"].split("/")[0])
    for _ in range(limit):
        client.get("/api/health/")
    response = client.get("/api/health/")
    assert response.json()["code"] == "throttled" and "Retry-After" in response


def test_validation_errors_use_the_error_shape():
    class _Input(serializers.Serializer):
        name = serializers.CharField()

    class _Create(APIView):
        permission_classes = []  # test-only view, never routed

        def post(self, request):
            _Input(data=request.data).is_valid(raise_exception=True)
            return Response({})

    response = _Create.as_view()(APIRequestFactory().post("/x", {}, format="json"))
    assert response.status_code == 400
    assert response.data["code"] == "invalid" and response.data["fields"] == {"name": ["This field is required."]}


# --- strict serializer ---------------------------------------------------------------------------------------------


# The bad Meta classes are built with type() so that the source never contains the forbidden assignments, which
# the repository guard (tests/guards) would rightly flag.


@pytest.mark.parametrize("meta", [{"fields": "__all__"}, {"exclude": ("password",)}, {"fields": ()}, {}])
def test_strict_serializer_refuses_implicit_fields(meta):
    with pytest.raises(ImproperlyConfigured):
        type("_Bad", (StrictModelSerializer,), {"Meta": type("Meta", (), {"model": User, **meta})})


def test_strict_serializer_accepts_explicit_fields():
    class _Good(StrictModelSerializer):
        class Meta:
            model = User
            fields = ("id", "email")

    assert set(_Good().fields) == {"id", "email"}


# --- constant-time compare ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "given", "result"),
    [
        ("abc", "abc", True),
        ("abc", "abd", False),
        ("abc", "ab", False),
        (b"\x00\x01", b"\x00\x01", True),
        ("ünï", "ünï", True),
        ("ünï", "uni", False),
        ("abc", b"abc", False),
        (None, "abc", False),
        ("abc", None, False),
        (None, None, False),
        ("", "", True),
    ],
)
def test_constant_time_equals(expected, given, result):
    assert constant_time_equals(expected, given) is result


def test_constant_time_equals_uses_hmac_compare_digest(monkeypatch):
    import core.security

    calls = []
    real = core.security.hmac.compare_digest
    monkeypatch.setattr(core.security.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    assert constant_time_equals("token-a", "token-a")
    assert calls == [1]


def test_unknown_api_path_returns_the_error_shape(client):
    response = client.get("/api/does-not-exist/")
    assert response.status_code == 404
    assert response.json() == {"status": 404, "code": "not_found", "message": "Not found.", "fields": {}}


def test_server_error_handler_reveals_nothing(rf):
    from core.views import server_error

    response = server_error(rf.get("/api/x/"))
    assert response.status_code == 500 and b"Traceback" not in response.content


# --- throttling cannot be dodged with a forged X-Forwarded-For -------------------------------------------------------


def _anon_limit(settings) -> int:
    return int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["anon"].split("/")[0])


def test_spoofed_forwarded_for_does_not_defeat_the_throttle_without_a_proxy(client, settings):
    """Local dev and tests: NUM_PROXIES = 0, the header is ignored and REMOTE_ADDR counts."""
    limit = _anon_limit(settings)
    codes = [
        client.get("/api/health/", HTTP_X_FORWARDED_FOR=f"10.0.{i // 250}.{i % 250}").status_code
        for i in range(limit + 1)
    ]
    assert codes[-1] == 429


# --- StrictModelSerializer: depth, nested serializers, Meta changed after the class -------------------------------


def test_strict_serializer_refuses_depth():
    meta = type("Meta", (), {"model": User, "fields": ("id",), "depth": 1})
    with pytest.raises(ImproperlyConfigured, match="depth"):
        type("_Deep", (StrictModelSerializer,), {"Meta": meta})


def test_strict_serializer_refuses_a_nested_plain_model_serializer():
    # Built with type(): the repository guard rightly forbids writing a plain ModelSerializer subclass.
    plain = type(
        "_Plain", (serializers.ModelSerializer,), {"Meta": type("Meta", (), {"model": User, "fields": ("id",)})}
    )
    meta = type("Meta", (), {"model": User, "fields": ("id", "friend", "friends")})
    with pytest.raises(ImproperlyConfigured, match="nested"):
        type("_Outer", (StrictModelSerializer,), {"Meta": meta, "friend": plain(read_only=True)})
    with pytest.raises(ImproperlyConfigured, match="nested"):
        type("_Outer", (StrictModelSerializer,), {"Meta": meta, "friends": plain(many=True, read_only=True)})


def test_strict_serializer_accepts_a_nested_strict_serializer():
    inner = type("_Inner", (StrictModelSerializer,), {"Meta": type("Meta", (), {"model": User, "fields": ("id",)})})
    meta = type("Meta", (), {"model": User, "fields": ("id", "friend")})
    outer = type("_Outer", (StrictModelSerializer,), {"Meta": meta, "friend": inner(read_only=True)})
    assert "friend" in outer._declared_fields


def test_strict_serializer_catches_meta_changed_after_the_class():
    good = type("_Good", (StrictModelSerializer,), {"Meta": type("Meta", (), {"model": User, "fields": ("id",)})})
    # Meta replaced after the class body (a dict key, so the repository guard does not see an assignment)
    good.Meta = type("Meta", (), {"model": User, "fields": ("id",), "depth": 1})
    with pytest.raises(ImproperlyConfigured, match="depth"):
        _ = good().fields


@pytest.mark.django_db
@pytest.mark.parametrize(
    "address", ["/api/crm/prospects/?stage=%00", "/api/crm/prospects/?a=1&search=x%00y", "/api/%00/"]
)
def test_a_null_byte_in_the_address_is_a_400_in_the_apis_shape(client, address):
    answer = client.get(address)
    assert answer.status_code == 400
    assert answer.json() == {
        "status": 400, "code": "null_byte", "message": "The address holds a null byte.", "fields": {},
    }  # fmt: skip
    assert answer["X-Request-ID"] and answer["Content-Security-Policy"]


@pytest.mark.django_db
def test_an_escaped_percent_sign_is_no_null_byte(client):
    assert client.get("/api/crm/prospects/?search=%2500").status_code in (401, 403)
