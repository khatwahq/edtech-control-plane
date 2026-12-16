"""The platform's brand checker, ported (scripts/check-brand.py, see schema/SOURCE.txt for the source commit).

The schema file (schema/brand.schema.json) is the only definition; ``Checker`` interprets it with the same keywords the
platform supports, so a brand.json that passes here passes the platform's CI. The SVG and raster rules are the platform's
too: an uploaded file is refused here, at upload time, for the reasons the platform would refuse it later.
Standard library only.
"""

# ruff: noqa
import json
import re
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "brand.schema.json"

KNOWN = {
    "$schema",
    "$id",
    "title",
    "description",
    "type",
    "const",
    "enum",
    "pattern",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "required",
    "properties",
    "additionalProperties",
    "propertyNames",
    "items",
    "minItems",
    "maxItems",
    "oneOf",
    "not",
    "$ref",
    "$defs",
}
TYPES = {"object": dict, "array": list, "string": str, "null": type(None), "boolean": bool}


class Checker:
    def __init__(self, schema):
        self.root = schema
        self._check_keywords(schema, "#")

    def _check_keywords(self, node, where):
        if isinstance(node, dict):
            unknown = set(node) - KNOWN
            if unknown and not where.endswith(("/properties", "/$defs")):
                raise SystemExit(f"check-brand: schema keyword(s) {sorted(unknown)} at {where} are not supported here")
            for key, value in node.items():
                self._check_keywords(value, f"{where}/{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                self._check_keywords(value, f"{where}/{i}")

    def resolve(self, ref):
        node = self.root
        for part in ref.lstrip("#/").split("/"):
            node = node[part]
        return node

    def errors(self, schema, value, where="$"):
        out = []
        if "$ref" in schema:
            out += self.errors(self.resolve(schema["$ref"]), value, where)
        if "type" in schema:
            kind = schema["type"]
            if kind in ("integer", "number"):
                ok = isinstance(value, (int, float) if kind == "number" else int) and not isinstance(value, bool)
            else:
                ok = isinstance(value, TYPES[kind])
            if not ok:
                return out + [f"{where}: must be {kind}"]
        if "const" in schema and not _same(value, schema["const"]):
            out.append(f"{where}: must be {json.dumps(schema['const'])}")
        if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
            out.append(f"{where}: must be one of {schema['enum']}")
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return out + [f"{where}: has a character that is not allowed"]
            if "pattern" in schema and ("\n" in value or "\r" in value):
                out.append(f"{where}: has a line break")  # Python's $ also matches before a final newline
            if len(value) < schema.get("minLength", 0):
                out.append(f"{where}: is empty or too short")
            if "maxLength" in schema and len(value) > schema["maxLength"]:
                out.append(f"{where}: longer than {schema['maxLength']} characters")
            if "pattern" in schema and not re.search(schema["pattern"], value):
                out.append(f"{where}: has a form or a character that is not allowed")
        if isinstance(value, int) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"] or "maximum" in schema and value > schema["maximum"]:
                out.append(f"{where}: out of range")
        if "not" in schema and not self.errors(schema["not"], value, where):
            out.append(f"{where}: has a form or a character that is not allowed")
        if isinstance(value, dict):
            props = schema.get("properties", {})
            for key in schema.get("required", []):
                if key not in value:
                    out.append(f'{where}: missing "{key}"')
            for key, item in value.items():
                if "propertyNames" in schema and self.errors(schema["propertyNames"], key, where):
                    out.append(f'{where}: "{key}" is not a known name here')
                    continue
                if key in props:
                    out += self.errors(props[key], item, f"{where}.{key}")
                elif schema.get("additionalProperties") is False:
                    out.append(f'{where}: unknown field "{key}"')
                elif isinstance(schema.get("additionalProperties"), dict):
                    out += self.errors(schema["additionalProperties"], item, f"{where}.{key}")
        if isinstance(value, list):
            if len(value) < schema.get("minItems", 0):
                out.append(f"{where}: needs at least {schema['minItems']} items")
            if "maxItems" in schema and len(value) > schema["maxItems"]:
                out.append(f"{where}: at most {schema['maxItems']} items")
            if "items" in schema:
                for i, item in enumerate(value):
                    out += self.errors(schema["items"], item, f"{where}[{i}]")
        if "oneOf" in schema:
            results = [self.errors(option, value, where) for option in schema["oneOf"]]
            passing = [r for r in results if not r]
            if len(passing) > 1:
                out.append(f"{where}: matches more than one form")
            elif not passing:
                # report the option that matched the object's own "type" field, else the closest one
                typed = [
                    r
                    for option, r in zip(schema["oneOf"], results)
                    if isinstance(value, dict) and self._const_type(option) == value.get("type")
                ]
                out += typed[0] if typed else min(results, key=len)
        return out

    def _const_type(self, option):
        option = self.resolve(option["$ref"]) if "$ref" in option else option
        return option.get("properties", {}).get("type", {}).get("const")


def _same(a, b):
    """JSON equality: True is not 1, 1 is not 1.0 for const/enum."""
    return type(a) is type(b) and a == b


SVG_NS = "{http://www.w3.org/2000/svg}"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
SVG_ELEMENTS = frozenset(
    {
        "svg",
        "g",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "textPath",
        "defs",
        "linearGradient",
        "radialGradient",
        "stop",
        "clipPath",
        "mask",
        "pattern",
        "use",
        "image",
        "symbol",
        "title",
        "desc",
        "style",
        "filter",
        "metadata",
        "switch",
        "feBlend",
        "feColorMatrix",
        "feComponentTransfer",
        "feComposite",
        "feConvolveMatrix",
        "feDiffuseLighting",
        "feDisplacementMap",
        "feDistantLight",
        "feDropShadow",
        "feFlood",
        "feFuncA",
        "feFuncB",
        "feFuncG",
        "feFuncR",
        "feGaussianBlur",
        "feImage",
        "feMerge",
        "feMergeNode",
        "feMorphology",
        "feOffset",
        "fePointLight",
        "feSpecularLighting",
        "feSpotLight",
        "feTile",
        "feTurbulence",
    }
)
SVG_DATA_IMAGE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=\s]+$")
SVG_URL = re.compile(r'url\(\s*([\'"]?)\s*([^)\'"\s]*)', re.IGNORECASE)
SVG_DOCTYPE = re.compile(r"<!DOCTYPE\b[^>\[]*>", re.IGNORECASE)  # a DOCTYPE without an internal subset


def svg_problem(data: bytes):
    """Why an uploaded SVG could run something or reach outside itself on the app's origin, or None. Parsed, then
    checked against an allowlist (pattern matching missed namespace-prefixed <s:script>): every element in the SVG
    namespace and on SVG_ELEMENTS; no on* attribute; href only #id, or a base64 png/jpeg/webp on <image>; url() only
    #id; no @import; no entity and no DOCTYPE internal subset (refused before parsing)."""
    import xml.etree.ElementTree as ET

    text = data.decode("utf-8", errors="strict") if data else ""
    if re.search(r"<!ENTITY|<\?xml-stylesheet", text, re.IGNORECASE):
        return "an SVG with an entity or a stylesheet instruction"
    declared = re.match(r'\ufeff?\s*<\?xml[^>]*encoding\s*=\s*[\'"]([^\'"]+)', text)
    if declared and declared.group(1).lower().replace("_", "-") not in ("utf-8", "utf8"):
        return "an SVG that declares an encoding other than UTF-8"  # a browser would decode it differently
    if "<!DOCTYPE" in text.upper() and not SVG_DOCTYPE.search(text):
        return "an SVG whose DOCTYPE has an internal subset"
    try:
        root = ET.fromstring(SVG_DOCTYPE.sub("", text))
    except ET.ParseError:
        return "not a well-formed SVG"
    if root.tag != SVG_NS + "svg":
        return "not an SVG"
    for element in root.iter():
        if not isinstance(element.tag, str) or not element.tag.startswith(SVG_NS):
            return f"an SVG with a non-SVG element ({element.tag})"
        name = element.tag[len(SVG_NS) :]
        if name not in SVG_ELEMENTS:
            return f"an SVG with a <{name}> element"
        for attr, value in element.attrib.items():
            local = attr.rsplit("}", 1)[-1]
            if local.lower().startswith("on"):
                return f"an SVG with an event handler ({local})"
            if local == "href" or attr == XLINK_HREF:
                value = value.strip()
                if not (value.startswith("#") or (name == "image" and SVG_DATA_IMAGE.match(value))):
                    return "an SVG that links outside itself"
            if "\\" in value:  # presentation attributes are CSS too: u\\72l( is url( there
                return "an SVG attribute with a backslash escape"
            if local == "style" and "://" in value:
                return "an SVG style that names an outside address"
            for _, target in SVG_URL.findall(value):
                if not target.startswith("#"):
                    return "an SVG with a url() outside itself"
        if name == "style":
            css = "".join(element.itertext())
            if (
                "\\" in css
                or "://" in css
                or "@import" in css.lower()
                or any(not t.startswith("#") for _, t in SVG_URL.findall(css))
            ):
                return "an SVG stylesheet that reaches outside itself"
    return None


MAX_SVG_BYTES = 100_000  # a logo or icon; a bigger SVG is an embedded photo: upload the photo itself
MAX_IMAGE_BYTES = 1_500_000  # a hero photo at 880x1100 webp is ~100 KB, png ~300 KB
MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".ico": (b"\x00\x00\x01\x00",)}


MAX_IMAGE_BYTES = 1_500_000  # the platform's raster cap
MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".ico": (b"\x00\x00\x01\x00",)}
# What a logo or icon may be: the schema's asset pattern (svg|png|webp|jpg|ico). avif is a valid raster for the platform
# but its schema does not allow it in brand.json's assets, so it is refused here.
ALLOWED_SUFFIXES = (".svg", ".png", ".webp", ".jpg", ".ico")


def asset_problem(data: bytes, suffix: str):
    """Why these bytes must not be served from the app's own origin under this extension, or None (the platform's
    ``asset_problem``, on bytes instead of a path)."""
    suffix = suffix.lower()
    limit = MAX_SVG_BYTES if suffix == ".svg" else MAX_IMAGE_BYTES
    if len(data) > limit:
        return f"larger than {limit // 1000} KB"
    if suffix == ".svg":
        try:
            return svg_problem(data)
        except UnicodeDecodeError:
            return "not a UTF-8 SVG"
    if suffix == ".webp":
        ok = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    else:
        ok = any(data.startswith(m) for m in MAGIC.get(suffix, ()))
    return None if ok else f"not a {suffix[1:]} file"


def _luminance(hex_colour):
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
