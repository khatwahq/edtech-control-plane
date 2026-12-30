# A client's content, edited in the panel

**Built** (30 December 2026, switch off): step 2 of §7, the panel's `backend/content`: the draft, the pictures, the
frozen versions, the checks and the bytes of the file. Publishing, restore, the import and the preview are not built.

Today a client's words, pictures and landing page are files in the platform's repository, built into its frontend
images. A change is a pull request and a new image. This design makes them **data**: edited in the panel, previewed with
the real frontend, signed, and delivered to the client's server next to the features file. No rebuild, no release.

Everything is behind `CLIENT_CONTENT_ENABLED` (off by default). **A server with no content file shows exactly what it
shows today.**

## 1. What can be edited

| Part | Editable | Not editable |
| --- | --- | --- |
| `strings` | the platform's own words, Arabic and English, by key; only keys on the platform's list | a key that is not on the list; legal text; payment instructions and numbers |
| `contacts` | phone, WhatsApp, e-mail, address, social links; the legal pages print these same values | the legal pages' wording |
| `page` | the page's title and description, Arabic and English: what a search engine or a shared link shows | other head tags |
| `assets` | logo, icons, share picture, landing pictures, by slot | anything that is not a picture |
| `landing` | the content of template A or B: words, colours, sections, by the template's schema | a custom landing: it stays code in the repository |

The platform owns the lists: which keys, which slots, which schema. It publishes them with each release as
`content-catalog.json` (signed inside `release.json`, like the other listed files). The panel offers what the client's
**running** release offers and refuses the rest, so a word that a release does not know can never be published to it.

### 1.1 The shape of `content-catalog.json`

`edtech-content-catalog/1`, at most 1 MB. The panel's reader (`content/catalog.py`, `parse`) refuses the whole file for
an unknown key, a missing one, a key given twice or a value of another shape. An invented example, which the tests use:
`backend/tests/content/vector/content-catalog.json`.

| Key | Value |
| --- | --- |
| `format` | `edtech-content-catalog/1` |
| `since` | the first release that reads a content file |
| `strings` | `{key: {"ar", "en", "max", "since"}}`: the built-in words in both languages (their `{{placeholders}}` are the ones an edit must keep), the most characters (1 to 5000), and the first release that knows the key |
| `slots` | `{slot: {"types", "max_width", "max_height", "since"}}`: `types` from `png`, `jpeg`, `webp`; sides of 1 to 4096 pixels |
| `templates` | `{name: {"since", "fields"}}`: the landing templates; `since` rises when the template's fields change |

- A release is `vX.Y.Z`. A key, slot, template or option is Latin letters, digits, `.`, `_` and `-`, from a letter, at
  most 120 characters. A field of a template is Latin letters, digits and `_`, from a small letter, at most 40, and
  never `template`.
- A field is `{"kind", ...}`, with `"required": true` when the template cannot do without it. The kinds:

| `kind` | Beside it | A value in the content file |
| --- | --- | --- |
| `text` | `max` | `{"ar", "en"}`, both, plain text, no placeholder |
| `link` | | `https` or a path of the site |
| `color` | | `#rrggbb`, small letters |
| `flag` | | `true` or `false` |
| `choice` | `options` | one of them |
| `object` | `fields` | an object of those fields |
| `list` | `item` (a field, with no `required`), `max` (1 to 50) | a list |

- At most 6 levels. A landing picture is a slot, not a field.
- The contacts and the page's fields are fixed by the format (§2), so the catalog does not list them.
- The panel works out `min_platform` from it: the highest `since` of the file, the keys, the slots and the template used.

**No release has a catalog yet.** The panel then answers `"catalog": null`, still shows the draft, and refuses every
edit and every picture with `409 no_content_catalog`. Reading it from a release is one function, `catalog.of_client`:
today the panel fetches a release's listed files only in a worker, to send them to a server, and keeps none.

## 2. The file: `edtech-content/1`

The same envelope as the features file (`docs/design/signer.md`): `{"format", "payload", "signature"}`, Ed25519 over
`b"edtech-content/1\n" + payload`. The prefix is its own, so a features signature never verifies as content, or the
reverse. It is signed by the client's same key, in the signer container only. At most 512 KB, as sent: base64 makes the
payload a third longer, so the content itself has 390,000 bytes, and a save above that is refused.

Payload, compact JSON with the keys sorted at every depth, in UTF-8 (Arabic letters as they are, no `\u` escapes). An
empty part is left out. The reader checks the signature over the bytes it was sent and never writes the JSON again:

| Field | Meaning |
| --- | --- |
| `client`, `server` | who it is for; both are checked. Each is small letters, digits and `-`, at most 63 characters: `client` is the slug |
| `revision` | rises with every publish to this server, also when an old version is restored |
| `issued_at` | the signing time |
| `min_platform` | the lowest release that knows every key used |
| `strings` | `{"ar": {key: text}, "en": {key: text}}`: only what differs from the built-in words |
| `contacts` | each a string or absent: `phone`, `whatsapp`, `email`, `address`, `facebook`, `instagram`, `youtube`, `tiktok`, `x`, `telegram`, `linkedin` |
| `page` | `{"ar": {"title", "description"}, "en": {...}}`, each part optional; at most 120 and 320 characters |
| `landing` | `{"template": "...", ...}` by the platform's schema, or absent (the built-in page) |
| `assets` | `[{"slot", "sha256", "bytes", "type", "width", "height"}]`, by slot; `type` is `png`, `jpeg` or `webp`. A picture in two slots stands twice, and its bytes are sent twice |

**It never expires.** A features file must; a public website must not go back to old words because nobody renewed it.

**Rules checked by the panel, by the installer and by the app's loader:** plain text only, no HTML and no Markdown; the
same `{{placeholders}}` as the built-in text; no control or direction-override characters; links are `https` or a page
of the site; pictures are PNG, JPEG or WebP, read from their first bytes, not from their name. **SVG is refused**: it
can carry script. Today's caps stay: 1.5 MB a picture (1,500,000 bytes); 25 MB for all (25,000,000, a picture in two
slots counted twice, as it is sent). The panel takes an upload of 990 KB at most for now, below the proxies' 1 MB.

The rules exactly, as the panel has them (`content/checks.py`):

- **Text** is not empty, and has no `<` or `>` at all, no HTML entity (`&name;`, `&#1;`), and none of Markdown's marks: a
  backtick, `**`, `__`, `~~`, `](`, `][`, or `#`, `-`, `*`, `+` and a space at the start.
- **Characters**: none of Unicode's groups Cc (so no line break and no tab), Cs, Co, Zl, Zp; of Cf only the two joiners
  (U+200C, U+200D) and the direction marks (U+200E, U+200F, U+061C).
- **Placeholders**: the same set as the built-in text of that language, spaces inside the braces aside. `{{- name}}`,
  which would switch escaping off, is another one. `$t(` is refused.
- **Links**: `https://`, a domain name in small Latin letters, and a path; no user, port or bare address. Or a path of
  the site: one `/` first, no `.` or `..` step. Everything but plain Latin characters is `%`-encoded. At most 500.
- **Contacts**: `phone` and `whatsapp` are `+` and 8 to 15 digits; `email` is plain Latin; `address` is text of at most
  300; each social link is `https` on that network's own host.
- A refusal says the key and a fixed code, never the text.

### 2.1 The shared test vector

`backend/tests/content/vector/`: `content.json` (the file), `content-one-byte-changed.json` (must be refused),
`logo.png` (the one picture it names), `public_key.txt` and `content-catalog.json`. The client is invented. No private
key is committed: the seed is `sha256(b"edtech-content test vector v1")`, as for the features vector (signer.md §8).
The platform copies these bytes into its own tests.

## 3. Delivery

A new `edtech-ops` verb, `content install`, with no arguments, as `features install`. On standard input: the envelope,
a line with a single `}` ending it, then **each picture's bytes in the order of `assets`, with no names and no
archive**. The lengths come from the signed payload, so the installer never parses an archive or a path as root.

The installer:

1. Reads the envelope only, and checks the signature, the client, the server, `min_platform`, that `revision` is above
   its own floor, and the total size from the signed lengths. A refusal here reads no picture. Every read has a time
   limit.
2. Reads each picture: exactly its length, its hash, its type. Nothing may follow the last one.
3. Writes a new folder `/etc/edtech/content/<revision>/` (root, read-only to the app), then moves the `current` link in
   one step, then raises the floor. Old folders stay. **A failure before that step leaves `current` as it was.**
4. Calls the platform's own hook, which writes the title, description and share picture into `index.html`, HTML-escaped
   and in the client's default language (the page has one head). A failed hook is reported; the content stays installed.
5. Prints one JSON result line, with an exit code of its own for each refusal.

`content status` prints the installed revision and hash, so the panel can say what the site really shows.

**The app does not check the signature again; it checks the shape and the hashes.** The installer is the gate and the
folder is root's. If the app checked it, a rotation of the client's key would silently bring back the built-in words.
It also checks that `client` is its own. Anything wrong: the built-in content, and an alert through the monitoring
report.

**What follows from this:** after a stolen key, a rotation does not undo content already installed. The cure is a new
publish, so the key-compromise steps must include one.

## 4. In the panel

| Table | What it holds |
| --- | --- |
| `ContentAsset` | a client's picture once, by hash: bytes, type, size, who uploaded it. Re-encoded on upload, which drops metadata such as location. Never changed, never deleted: a version names it by hash |
| `ContentDraft` | one per client, versioned: every save names the version it was made on |
| `ContentVersion` | a published document and its `min_platform`: never changed, never deleted. Only `services.freeze` makes one, for the publishing step to call |
| `ContentDelivery` | a version sent to a server: the revision, who asked, the signed file, the server's answer |

A client's content is one; its servers each have their own `revision`. **Restore** publishes an old version under a new
revision.

**Publish** needs a permission of its own (`content.publish`, dangerous, in no role at install) and a fresh step-up.
Editing the draft needs `content.edit`. The confirm step lists what changes and shows **contacts apart**, because a
changed phone number sends students to somebody else. Audit events name keys, slots and hashes, never the words. Owners
are told of every publish.

**The first content of an existing client** is imported once from the public repository's files by the panel, as a
draft, so nobody types a whole site again.

## 5. The preview

The real frontend with the unpublished content, without running a client's image on the panel (that needs the Docker
socket, which is root on the panel's host).

- Each platform release ships one static build with a preview mode: built-in demo data, no API. The panel fetches it as
  it fetches the release's other files and checks it against the signed list.
- It is served from a **separate host name** and shown in a frame with `sandbox="allow-scripts"` (no same-origin): its
  scripts cannot reach the panel's session.
- The panel page sends it the draft and the pictures with `postMessage`; the preview takes them only from the panel's
  origin. **The preview host stores nothing and needs no sign-in**, and its address alone shows the demo site.
- Sizes: phone and desktop; Arabic and English; light and dark.

It proves the look, not the delivery: after a publish the panel compares `content status` with what it sent.

## 6. API (all under `/api/content/`, 404 while the switch is off)

| Route | Method | Needs |
| --- | --- | --- |
| `clients/<id>/` (draft, what is published where, the catalog of its release) | GET | `content.view` |
| `clients/<id>/draft/` | PATCH with `version` | `content.edit` |
| `clients/<id>/assets/` | POST a picture | `content.edit` |
| `clients/<id>/assets/<sha256>/` | GET it, as a download | `content.view` |
| `clients/<id>/import/` | POST: the draft from the repository | `content.edit` |
| `clients/<id>/versions/`, `.../<n>/` | GET | `content.view` |
| `clients/<id>/changes/` (draft against the published version) | GET | `content.view` |
| `clients/<id>/publish/` | POST with the draft's `version` | `content.publish`, step-up |
| `clients/<id>/versions/<n>/restore/` | POST | `content.publish`, step-up |

Built: every route but `import/`, `publish/` and `restore/`, which do not exist yet. "What is published where" comes with
`ContentDelivery`; until then the client's answer has the newest version, and `changes/` compares with it.

- **A PATCH** sends only what changes: `{"version", "strings": {"ar": {key: text}}, "contacts": {field: text}, "page",
  "assets": {slot: sha256}, "landing"}`. A null takes a value away, so the built-in one shows again. `landing` is
  replaced whole; `null` is the built-in page. The whole draft is then checked. A text equal to the built-in one is not
  kept.
- **Refusals**: `400 content_refused` with `problems: [{"key", "code"}]`; `409 no_content_catalog`;
  `428 version_required`; `409 stale_version`; `409 too_many_pictures` (100 new ones a client a day).

## 7. Order of the work

1. Platform: template A reads a content file, with the page unchanged to the pixel. Then the loader for `strings`,
   `contacts` and `assets`, and `content-catalog.json` in the release.
2. Panel: tables, draft, pictures, versions, the shared test vector of the signed file (switch off). **Built.**
   A bigger upload than 990 KB needs the proxies changed too (`deploy/edge`, `deploy/nginx`, and the installed site
   file of a shared host).
3. Platform: `content install` and `content status`. Panel: signing and delivery.
4. Platform: the preview build. Panel: the preview host and frame.
5. Panel: the screens.
6. The existing brand edit (a pull request to the platform) goes only when 1 to 5 are live for a client.

Steps 1 and 2 need nothing from each other but this document.

## 8. Agreed with the platform (30 December 2026)

1. The platform owns the key list, the slots and the template schema, and generates `content-catalog.json` in its
   release.
2. Strings and contacts come with `/api/client-config/`, so the page does not flash the old words.
3. The web container mounts the content folder's parent read-only, so that it follows the `current` link.
4. A picture's address contains its hash, so no cache serves an old one.
