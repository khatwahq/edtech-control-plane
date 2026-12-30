# CRM for prospective teachers (phase 4): design note (status: accepted with the owner's answers, 2026-12-09)

**The owner's answers (2026-12-09, decision 43) are in §11; where they differ from an earlier section, §11 wins.**

This note designs the panel's sales CRM: prospective teachers move through a pipeline of stages, staff log calls,
WhatsApp messages, meetings and demos, set follow-ups and get reminded of them, keep notes, and convert a won
prospect into a fleet client. It adds no code. Every choice that is the owner's to make is written as options with a
recommendation and collected in §10 (also in the Supervisor's `QUESTIONS.md` under "For Moataz (morning, 9 Dec):
CRM"). The parts that do not depend on an answer are marked **neutral** in §8 and can be built meanwhile.

The scope, from the Supervisor (2026-12-08):

- a prospective-teachers pipeline with stages, activities and follow-ups, notes, an owner (assignee), and the
  conversion to a client, reusing the CRM UI kit already in the panel;
- the reference is Moataz's own **Deal CRM**, the CRM the panel's design system comes from (decision 24). It already
  has the lead pipeline, stages, activities and follow-up reminders. This note takes its model and screens and adapts
  them to prospective teachers; §1 says what is taken, what changes and what is left out.

What this note keeps from earlier decisions:

- **One path per client, from sale to support, one timeline** (decision 13). The sales part of that path is the
  prospect; the client's record links back to it from the conversion on (§3). **Stages are data** (decision 13): §2.2.
- **No export** (decision 22): no CSV or Excel, no download, no "copy all", no print used as an export (§7).
- **No new outbound destination** (decision 18). Reminders use the existing channels only (in-app and the configured
  SMTP server). The panel sends nothing to a prospect (§5.4).
- **Personal data stays out of the audit log, URLs, browser storage and logs** (decision 20, written for client
  contacts; applied here to prospects). The audit log keeps ids, keys and field names only.
- **Business teams never reach technical functions** (decision 21): the CRM permissions grant nothing on servers,
  releases or deployments, and conversion creates a client record only.
- **Queryset scoping** (decision 9, `core/querysets.py`): every prospect, activity and follow-up query goes through
  `for_user`, with an owner field for the `own` scope (§4.1).

## 1. What is taken from the Deal CRM

The Deal CRM is a real-estate sales CRM: a `Lead` is a buyer, a `Deal` is a unit sale with money fields. Its sales
pipeline lives on the lead (the stage of the lead's latest action), not on the deal. For prospective teachers the
lead side is the right model; the deal side is mostly money and is left out.

Paths are in the Deal CRM's repository (`backend/…`, `frontend/src/…`).

| Deal CRM (model, field or screen) | The panel takes | The panel changes | Left out, and why |
| --- | --- | --- | --- |
| `leads.Lead` (`client_name`, `whatsapp_number`, `LeadPhoneNumber`, `channel`, `assigned_to`, `created_by`, `notes`, `date_added`, `last_action_date`, `is_archived`) | one record per person being sold to, with an assignee, a creator, a source, notes and the date of the last activity | renamed `Prospect`; `client_name` → `name`, plus `brand_name` (how the teacher is known; it becomes the client's name), `subject`; phone, WhatsApp and email are **encrypted** (§2.6); one `assignee` instead of `assigned_to` + `authority` | `budget`, `priority`, `type` (cold/fresh), `job`, `address`, **national id number and images**, `interested_units`/`projects`, `campaign`, `excel_filename`, `is_duplicated`/`error`, `LeadProperties` rotation. Real-estate fields, or personal data the panel has no reason to hold |
| `leads.LeadStage` (`slug`, `name`, `display_order`, badge colours, `is_active`, `is_cancellation`, `is_system_managed`, `type`) | stages as data: key, name, order, colour, active flag; protected system stages | the stage is a field of the prospect (moved by a person), not the stage of the latest action; system stages are exactly `converted` (won) and `lost` (§2.2) | per-stage form rules (`feedback_input_status`, `voice_note_…`, `location_…`, `unit_…`, `project_…`), `answer_status`, `is_auto_complete`, translations: the activity form is the same for every stage |
| `leads.CancelReason` (`slug`, `name`, `display_order`, `requires_description`, `is_active`) | lost reasons as data, one of which may require a written description | renamed `LostReason` | — |
| `leads.LeadChannel` (`name`, `is_active`) | sources as data | renamed `Source` | Facebook lead forms and the Zapier webhook (`integrations`, `api/leads/webhook/zapier/`): inbound integrations and new destinations (decision 18) |
| `leads.LeadActivity` + `Action` (`stage`, `feedback`, `reminder_date`, `cancel_reason`) + `Call` (`status`, `duration`) + `Transaction` (system field changes) | one timeline per prospect mixing what people did and what the system recorded; a new activity can close the previous follow-up | one `ProspectActivity` with a `kind` (`call`, `whatsapp`, `meeting`, `demo`, `note`, and system kinds), a fixed `outcome` per kind, `occurred_at` and `duration_minutes` (§2.3) | voice notes and location (`Action.voice_note`, `location_lat`/`lng`): file uploads and location data; `UserLeadProperties` per-user activity visibility: under `own` a person sees the whole timeline of a prospect they may see, or nothing |
| `reminders.Reminder` (`lead`, `users`, `reminder_date`, `is_completed`, `read_by`) and the `send_reminder` task | a dated follow-up with an assignee, done or not | `FollowUp` with `due_on` and an optional `due_time`, a `kind`, `done_at`, `cancelled_at` (§2.4); reminders by in-app and email only | `FCMToken` and push notifications (Firebase: a new destination, decision 18); the polled pop-up with a looping alarm sound (`components/reminders/RemiderAlert.tsx`): the panel uses its one toast library (decision 11) |
| `ReminderStatusSerializer` (`pending` / `upcoming` / `delayed`, with `LeadsSettings.reminder_delay_time`, default 30 min) | the three-colour follow-up status | `upcoming`, `due`, `overdue`, with a fixed 30-minute grace (§5.1) | the setting: a constant until someone needs to change it |
| `Lead.objects.for_user` (`CAN_ACCESS_ALL_LEADS`, `CAN_ACCESS_OWN_LEADS`, `CAN_ACCESS_TEAM_LEADS`) | the `all` / `own` split | the panel's `for_user` with an owner field (§4.1) | the team scope (team leaders): no teams in the panel yet; a later addition |
| Assignment (`AssignTo`, `UnassignLeads`, `BulkAssignLeads`, round-robin `utils/assignment.py`, rotation `utils/rotations.py`) | assign and reassign by a person; open follow-ups move with the prospect (the CRM's signal "transfers reminders") | assignment is a grant (SECURITY_AND_PERMISSIONS.md §6.1 rule 10) | round-robin, automatic rotation of untouched leads: not needed at the panel's volume |
| `deals.Deal` (`total_value`, `discount_percentage`, commissions, `reservation_amount`, `contract_amount`, `payment_type`, installments) | — | — | **all money fields.** The price is the contract's, recorded by finance (design/finance.md, on its own branch until merged) with its own permissions and step-up. An expected value on a prospect would be a guess that ends up treated as revenue, and business numbers stay behind their own permission (decision 21). §10 CQ12 asks whether a non-money "expected plan" is wanted |
| `deals.DealStage`, `DealActivity` / `DealAction`, `ReservationFee` | — | — | a second pipeline after the sale: the panel's delivery path after conversion is the client's (DATA_MODEL.md §2.1, onboarding in phase 5) |
| Lead import (`api/leads/upload-excel`, `pages/leads/AddExcel.tsx`), duplicates (`LeadDuplicate`, `pages/leads/DuplicateLeads.tsx`) | duplicate detection by normalised phone and email | exact match on keyed digests at creation (§2.6), no duplicate-case workflow | import: an owner question (§9.4, CQ9) |
| Export (`api/leads/export/excel/`, `components/leads/ExportSpecificLeads.tsx`), bulk delete (`api/leads/delete/`) | — | — | decision 22 (no export); prospects are never deleted, only marked lost or erased (§2.7) |
| Screens: `pages/leads/AllLeads.tsx`, `MyLeads.tsx` (list), `components/deals/kanban/*` (board), `pages/leads/LeadProfile.tsx` + `components/leads/ActivityTab.tsx` + `activity/ActivityCard.tsx` (sheet), `components/leads/AddAction.tsx` (log activity), `pages/todos/Todos.tsx` + `components/todos/*` (follow-ups), `pages/stages/Stages.tsx` (stage settings) | their structure and classes, mapped one to one in §6 | the view mode (table or board) is kept in the URL, not in `localStorage` as the CRM does (`pages/deals/Deals.tsx`) | the WhatsApp chat button (`components/leads/WhatsAppChatButton.tsx`): it puts the number in a `wa.me` URL; §5.4 and CQ8 |

## 2. Data model

A new app, `crm` (ARCHITECTURE.md §2 plans an app of that name; `Client` and its contacts already live in `fleet`,
so `crm` holds the sales side only). `crm` imports `fleet`'s services for the conversion (§3); `fleet` never imports
`crm` (an import-linter contract), so the client keeps no field pointing at a prospect. Every table has `id`
(UUIDv7), `created_at`, `updated_at` (DATA_MODEL.md). Times are stored in UTC and shown in Africa/Cairo.

### 2.1 Prospect

| Field | Notes |
| --- | --- |
| `name` | the person, 200 characters, required. Personal data, plain (searchable, shown on the board) |
| `brand_name` | how the teacher is known to students, 200 characters, optional. Becomes `Client.name` on conversion |
| `phone`, `whatsapp`, `email` | each optional, **encrypted** under `DATA_KEK` (§2.6), with a keyed digest each for exact search and duplicates. Phone numbers normalised to E.164 before encrypting (Egypt `+20` assumed when no country code is typed) |
| `subject` | the subject or field taught, 100 characters, optional, free text (for example "Physics, secondary stage") |
| → `source` | → `Source`, optional |
| `notes` | a short standing summary, 1000 characters (like `Client.notes`); the dated notes are activities of kind `note` (§2.3) |
| → `stage` | → `Stage`, required; moved only by the services of §2.2 |
| → `assignee` | → StaffUser, nullable (unassigned). The `own` owner field (§4.1). Defaults to the creator |
| → `lost_reason`, `lost_description` | set when the stage is `lost` (database check: both empty otherwise); `lost_description` 500 characters, required when the reason says so |
| `lost_at` | set with `lost`; starts the retention clock (§2.7) |
| → `created_by` | → StaffUser, kept for the record; not an owner field (§4.1) |
| `last_activity_at` | denormalised for the list's sort and filter, written with each activity |
| → `converted_client` | → `fleet.Client`, `PROTECT`, nullable, **unique** (one prospect per client). With `converted_at`, `converted_by` |
| `erased_at` | set when the personal data was erased (§2.7) |
| `version` | the optimistic-lock counter every write names (428 `version_required`, 409 `stale_version`), as elsewhere |

Database checks: `converted_client` is set exactly when the stage is the `won` stage; `lost_reason` and `lost_at` are
set exactly when the stage is the `lost` stage. Prospects are never deleted (`PROTECT` everywhere), only lost,
converted or erased.

### 2.2 The pipeline and its stages (CQ1, CQ2)

`Stage`: `key` (slug, unique, fixed once created), `name`, `order`, `color` (one of the panel's status colour tokens,
not a free hex: BRAND.md), `kind` (`open` / `won` / `lost`), `is_active`, `is_system`.

- **Recommended (CQ1 option 1): stages are data**, as decision 13 and PHASES.md phase 4 already say. Holders of
  `pipeline.configure` add open stages, rename them, reorder them, recolour them and deactivate them. Exactly one
  `won` stage (`converted`) and one `lost` stage (`lost`) exist, are `is_system`, can be renamed but not deactivated
  or removed, and keep their keys; the code relies on them. A stage is never deleted: a deactivated stage keeps its
  prospects (shown under it on the board until they are moved) and is no longer offered as a target.
- **Transitions are code** (the PHASES.md rule "stages as data, transitions in code"):
  - any open stage → any other open stage, freely (the board's drag and drop);
  - open → `lost`: with a lost reason (and its description when required);
  - `lost` → reopen: to the first active open stage, clearing the lost fields;
  - open → `converted`: **only by the conversion** (§3); never by a drag or an edit;
  - `converted` is final (CQ5 asks whether an undo is wanted).
- **Seeded stages** (CQ2): `new` (New), `contacted` (Contacted), `qualified` (Qualified: teaches, has students, wants
  a platform), `demo_scheduled` (Demo booked), `demo_done` (Demo done), `offer_sent` (Offer sent), `negotiating`
  (Negotiating), then the system stages `converted` (Converted) and `lost` (Lost).
- `LostReason`: `key`, `name`, `order`, `requires_description`, `is_active`, edited with `pipeline.configure`. Seeded:
  `not_interested`, `price`, `chose_other_provider`, `no_response`, `not_a_fit`, `timing`, `other` (requires a
  description).
- `Source`: `key`, `name`, `order`, `is_active`, edited with `pipeline.configure`. Seeded: `referral`, `facebook`,
  `instagram`, `whatsapp`, `website`, `event`, `outreach`, `other`.

### 2.3 Activity

`ProspectActivity`: → prospect, `kind`, `outcome`, `occurred_at`, `duration_minutes` (optional, for calls, meetings
and demos), `body` (2000 characters, optional except for `note`), → `author` (StaffUser; null for system rows),
`created_at`, and for system rows the flat facts (`from_stage`, `to_stage`, `assignee` ids).

| Kind | Outcomes (fixed) |
| --- | --- |
| `call` | `answered`, `no_answer`, `busy`, `wrong_number` |
| `whatsapp` | `replied`, `no_reply`, `sent` (logged by hand: the message itself is sent outside the panel) |
| `meeting`, `demo` | `held`, `no_show`, `rescheduled`, `cancelled` |
| `note` | none |
| system: `created`, `stage_changed`, `assigned`, `lost`, `reopened`, `converted`, `erased` | none; written by the services in the same transaction as the change and its audit event |

- `occurred_at` defaults to now; it may be set back up to 30 days (logged later), never in the future (a planned
  meeting is a follow-up, §2.4).
- **Append-only** for people: an activity is not edited or deleted; a correction is a new `note`. The one exception
  is erasure (§2.7), which empties `body`. This keeps the timeline trustworthy without an edit history.
- Logging an activity can, in the same request, (a) move the stage, (b) complete one open follow-up of the
  prospect, and (c) set the next follow-up: the Deal CRM's "action with a reminder date" in one form.
- This timeline is the sales part of decision 13's per-client timeline (DATA_MODEL.md `Activity`). It is separate
  from the audit log for the same reasons: it is shown to everyone who may see the prospect, in plain words, and it
  must be erasable.

### 2.4 Follow-up

`FollowUp`: → prospect, → `assignee` (StaffUser), `kind` (`call`, `whatsapp`, `meeting`, `demo`, `other`), `title`
(200 characters), `due_on` (a date), `due_time` (optional, Cairo time), → `created_by`, `done_at` + → `done_by` +
→ `done_activity` (the activity that completed it, optional), `cancelled_at` + → `cancelled_by`, `reminded_at` (the
instant reminder, §5.2), `version`.

- **Status is derived, never stored**: `done`, `cancelled`, or for an open one `upcoming` (due later), `due` (due
  today, or within the next 30 minutes when it has a time), `overdue` (a timed one 30 minutes after its time; a
  dated one after the end of its Cairo day). The 30 minutes are the Deal CRM's default delay.
- **The assignee must be able to see the prospect**: the prospect's assignee, or a holder of `crm.view` at scope
  `all`. Otherwise 400 `assignee_cannot_see`. When a prospect is reassigned, its open follow-ups assigned to the old
  assignee move to the new one (the Deal CRM does the same), in the same transaction.
- A follow-up on a `lost` prospect is cancelled automatically when the prospect is marked lost. On a converted
  prospect, open follow-ups stay open: the work ("send the contract") is still to be done.
- An open prospect with no open follow-up is shown as **"No next step"** in the list and on the board card.

### 2.5 The link to `fleet.Client`

`Prospect.converted_client` (unique) is the only link. The client page shows "Sales history" (the prospect's sheet)
to a holder of `crm.view` who may see that prospect; `crm` answers `GET /api/crm/prospects/by-client/<client id>/`
through `for_user`, so `fleet` does not change. When `fleet.Client` gets its account-manager field (PHASES.md, "own
scope for the fleet permissions"), the conversion sets it to the prospect's assignee.

### 2.6 Personal data: what is encrypted, what is searchable (CQ3)

A prospect is a private person who has not signed anything. The fields and their treatment:

| Data | Stored | Searchable | Shown |
| --- | --- | --- | --- |
| `name`, `brand_name`, `subject` | plain | substring (case-insensitive) | lists, board, sheet |
| `phone`, `whatsapp`, `email` | **AES-256-GCM under `DATA_KEK`** (`vault.services.encrypt`, AAD `crm_prospect|<row id>|<field>|<key version>`), so a database dump or backup alone does not hold them | **exact match only**, through a keyed digest (`vault.services.keyed_digest`, two purposes: `crm.phone` for both phone and WhatsApp, so a duplicate matches across the two fields, and `crm.email`) of the normalised value; no partial search | only on the sheet, masked (`+20 10• ••• ••34`) until "Show" is pressed; each reveal is audited (`crm.contact_revealed`, ids only) and throttled per user (CQ3 (b)) |
| activity `body`, `notes`, follow-up `title` | plain (free text cannot be searched once encrypted) | not searched in v1 | sheet only |

- Recommended (CQ3 option 1). The cost: no "numbers starting with 010" search. The gain: the most sensitive fields
  are not in a dump, the list API carries at most a masked phone, and a person who wants to copy contact details must
  open each prospect and press "Show", which is logged and throttled. Export is banned (decision 22), so this is the
  remaining bulk path, and it is the one this closes.
- **Search by phone or email is a `POST`** (`/api/crm/prospects/lookup/`, the value in the body), never a query
  string: URLs reach access logs and browser history (decision 20). The answer is the prospects the caller may see.
- Nothing personal goes into the audit log (`audit/catalog.py` already refuses detail names with `email`, `phone`),
  a notification text, a log line, a URL or browser storage; the query cache is cleared on sign-out as today.
- On conversion, contact data is copied into `fleet.ClientContact`, which is **plain** today (phase 2 PR 2a). That is
  the fleet's existing rule for signed clients, so the conversion does not change it; encrypting `ClientContact` the
  same way is recorded as a follow-up (PHASES.md, "Phase 4 and later").

### 2.7 Retention and erasure (CQ4)

- **Erasure** overwrites `name` with "Erased prospect", empties `brand_name`, `subject`, `notes`, each activity's
  `body` and each follow-up's `title`, overwrites the encrypted contact fields with nothing (as `vault` destroys a
  secret) and clears their digests, and sets `erased_at`. The row, its stage history, source, lost reason and dates
  stay, so counts and conversion rates still add up. Audited as `crm.prospect_erased` (`prospect_id`, `automatic`).
  The audit log held no personal data, so it needs no change.
- **On request** (a person asks to be forgotten): `crm.erase` (§4), with a step-up, on a prospect that is not
  converted (a converted one is the client's record; fleet's own rules apply).
- **Lost prospects** are erased automatically by a daily job after a retention period: CQ4 (recommended 12 months
  after `lost_at`; a reopened prospect stops the clock). OPEN_QUESTIONS.md Q9 (personal-data retention, "ask a
  lawyer before phase 4") still applies; this period is a placeholder until it is answered.
- **Converted prospects** are kept for the client's life: they are the start of the client's timeline.

### 2.8 Estimate and package of interest (as built)

- **Estimate**: `Prospect.estimate_minor` (integer minor units, 0 to 999,999,999,999) and `estimate_currency` (three
  capital letters), both or neither (the service and a check constraint). Optional, set at creation or by an edit;
  an edit may change the amount alone and keep the currency. A new currency must be on the currencies list in Settings,
  Catalogs and not hidden (400 `currency_not_listed`); one the lead already has always stays. It is a seller's guess: no contract, invoice or report
  reads it.
- **Pipeline totals** (`pipeline_totals` in `GET /api/crm/prospects/counts/`): one row per currency
  (`{currency, amount_minor, leads}`), never added together. They cover the **open** leads, the same rows as `open`:
  every stage of kind `open`. A converted lead is won and a lost one is gone, so neither is pipeline; a reopened lead
  counts again. They run on the list's scoped queryset with its search and drawer filters.
- **Package of interest**: `Prospect.package`, a features `Package` or none. Display only: it gives no client
  anything. crm imports no features code (the relation is by name, as finance's contract). An archived package stays
  on the leads that have it (`package: {id, name, archived}`) and cannot be newly chosen (400, the same answer as for
  an unknown one). `GET /api/crm/options/` lists the active ones (`packages: [{id, name}]`) to `crm.manage` holders;
  the list is empty for anyone else.
- **What moves a lead** (stage, assignment, lost, reopen, conversion) leaves both on it. The conversion makes no
  contract, charge or chosen package from them.
- **Due today**: `GET /api/crm/prospects/?next=today` lists the leads with an open follow-up due on the Cairo day,
  overdue or not (`next=due` is a time status and leaves out a lead that is already overdue); `due_today` in the
  counts is its size.
- **Demos** (`demos` in `GET /api/crm/follow-ups/counts/`): `this_week`, the demos due in the Cairo week `from`..`to`
  (Sunday to Saturday), done ones included and cancelled ones not; `next`, the date, time and status of the earliest
  open demo that is not overdue, or null. A converted lead's open demo still counts (a lost lead's
  are cancelled with it, §2.4). No name and no title. With the page's `?assignee=` and scope.
- **Audit**: `crm.prospect_created` and `crm.prospect_updated` name the fields (`estimate_minor`,
  `estimate_currency`, `package`), never an amount, a currency or a package.

## 3. Conversion to client

`POST /api/crm/prospects/<id>/convert/` with the prospect's `version`, the new client's `slug` (typed, validated by
fleet's slug rules) and `name` (prefilled from `brand_name`, else `name`), and `copy_contact` (default true).

**In one transaction**, in the lock order of DEVELOPMENT.md: the actor's account row, then the prospect, then fleet's
`Client` (step 2b). PR C1 adds the `crm` step to DEVELOPMENT.md's lock order (after the account row, before fleet's
rows), so no other path takes them the other way round:

1. lock the actor (`rbac.lock_actor`), check the session, `crm.manage` at a scope covering the prospect and
   `clients.manage`;
2. lock the prospect `FOR UPDATE`; refuse if its version is stale (409 `stale_version`), if it is already converted
   (409 `already_converted`, with the client's id when the caller may see clients), lost (409 `prospect_lost`) or
   erased (409 `prospect_erased`);
3. create the client through `fleet.services.create_client` (the same rules, audit event `clients.created` and
   registry sync as a client created by hand): `kind = customer`, `stage = uat` (the model's default and the only
   value a new client can have), `status = active`, `support_policy = stop` (fleet's default, decision 17);
   a taken slug is fleet's 409 `slug_taken` and nothing is written;
4. if `copy_contact`, add one `ClientContact` (`name`, `email`, `phone`; `whatsapp` when there is no `phone`,
   `role_label` "Teacher") through `fleet.services.add_contact`, passing the new client's `version` from step 3 and
   running inside this outer transaction (its own `atomic` becomes a savepoint);
5. set the prospect's stage to `converted`, `converted_client`, `converted_at`, `converted_by`, cancel nothing, write
   the `converted` activity, and record `crm.prospect_converted` (`prospect_id`, `client_id`, `contact_copied`).

Once: the row lock serialises two requests, the version refuses the second, and the unique `converted_client` with
the stage check refuses anything that slips past both (§9.3).

**What carries over:** the name (as the client's name), the contact (name, phone or WhatsApp, email) if chosen.
**What does not:** the stage history, activities, follow-ups, notes, source, subject and lost history stay on the
prospect and are read from the client page through "Sales history" (§2.5). Nothing about money: there is no money on
a prospect.

**Undo (CQ5).** Recommended (option 1): **no undo**. A mistaken conversion is corrected by archiving the client in
fleet (a client is never deleted) and writing a note on the prospect; the prospect stays `converted`. An undo that
re-opens the prospect would leave a client record (with its registry account) behind anyway.

**Step-up (CQ6).** Creating a client by hand needs no step-up today. Recommended (option 1): **no step-up**; the
dialog asks the person to type the new slug, which is both the confirmation and a required field.

**Finance.** The conversion creates no contract. The contract belongs to finance (design/finance.md, `Contract` and
`ContractVersion`, its PR F1), which is not merged yet: **after finance F1**, the conversion dialog's success state
links to the new client's finance page ("Record the contract"), and that page needs `finance.manage` and its own
step-up. Until F1, the success state links to the client's page. If finance's FQ10 (3) is confirmed, contracts,
subscriptions and payments leave phase 4 for the Revenue phase.

**As built (PR C6).** `crm.services.convert`, in the order above. The refusals after the version: `already_converted`,
then `prospect_erased` (the prospect's `erased_at`, a §2.1 field added here and set by C8), then `prospect_lost`
(recorded as refused, as every write on a lost prospect). The database check also requires `converted_by` with the
client and time. The dialog's success links to "Record the contract" (`/finance/contracts/<client id>`, finance F1
is merged) for `finance.view` or `finance.manage` holders, and to the client. "Sales history" is a link in the client
sheet's header to the prospect's sheet, shown when `by-client/` finds one the reader may see.

## 4. Permissions

### 4.1 The meaning of `own` here

**`own` = the prospects whose `assignee` is me.** Activities, follow-ups and notes follow their prospect: I may see
them exactly when I may see the prospect. `FollowUp` adds one more owner field, its own `assignee`, for "My
follow-ups" (a follow-up is listed to me if I am its assignee **and** I may see its prospect).

- In `core/querysets.py` terms: `ProspectQuerySet.owner_field = "assignee"`; `ProspectActivityQuerySet` and
  `FollowUpQuerySet` use `prospect__assignee`. rbac's startup check (an `own`-scoped permission needs an owner field)
  holds.
- **The creator is not an owner** (CQ10, recommended). A prospect reassigned away disappears from the old assignee's
  view at once, whoever created it. A new prospect is assigned to its creator by default, so a sales person sees what
  they add.
- **Unassigned** prospects are visible only at scope `all`.
- **Assignment is a grant** (SECURITY_AND_PERMISSIONS.md §6.1 rule 10, written for clients; the same here): assigning
  a prospect extends the assignee's `own`-scoped CRM permissions to it. So, on **every** path that sets or changes an
  assignee (assign, reassign, bulk assign, self-assignment, choosing an assignee at creation, and a follow-up's
  assignee when it is someone else), all three checks apply:
  1. the actor holds `crm.assign`, which exists at scope `all` only;
  2. the new assignee holds `crm.view` (400 `assignee_cannot_see`);
  3. **rule 3 of §6.1**: the actor holds, at a scope covering this prospect, **every** `own`-scoped CRM permission
     the assignee holds (`crm.view`, `crm.manage`). An actor with `crm.manage` own cannot assign an unassigned or
     someone else's prospect to themselves or to a colleague with `crm.manage` own; 403 `assign_exceeds_actor`.
  Creating a prospect with no `crm.assign` assigns it to the creator only. A follow-up's assignee other than the
  prospect's assignee needs the same three checks.
- **Does the same definition fit PR 3f's deployments?** The shape fits: "own" is always "rows assigned to me",
  reached through an owner field; for deployments the field would be the client's account manager or assignees
  (rule 2 already says so), which do not exist yet. It should **not** be switched on there with this note: under rule
  10 every client assignment would then grant dangerous deploy access, so assigning a client would need the dangerous
  grant rules (step-up, 24 h, all Owners told). `deploy.*` stays `all` only until the fleet's account-manager field
  and that rule are designed together (PHASES.md already lists it).

### 4.2 New permissions

In `crm/permission_catalog.py`. None is dangerous; `crm.erase` needs a step-up at each use.

| Permission | Scopes | What |
| --- | --- | --- |
| `crm.view` | all, own | prospects (without contact data), their activities, follow-ups and notes; "My follow-ups"; the board and the list |
| `crm.manage` | all, own | also: create prospects, edit them, reveal contact data (§2.6), log activities and notes, set, complete and cancel follow-ups, move stages, mark lost, reopen, and convert (with `clients.manage`) |
| `crm.assign` | all | assign, reassign and unassign prospects (also in bulk, at most 50 explicit ids) |
| `crm.erase` | all | erase a prospect's personal data on request (§2.7), with a step-up (`crm.erase`) |
| `pipeline.configure` | all | (catalog v0, registered here) stages, lost reasons and sources (§2.2) |

- **Reading contact data needs `crm.manage`**, not `crm.view`: a viewer (a manager reading the pipeline) never needs
  a phone number. This is a permission on an action (reveal), not a field-level permission (decision 8): the list
  and detail answers carry no contact data for anyone.
- **Conversion** needs `crm.manage` on the prospect **and** `clients.manage` (the existing key that creates clients;
  catalog v0's finer `clients.create` is still covered by it, SECURITY_AND_PERMISSIONS.md §6.2a). No step-up (CQ6).
- **Default roles (CQ11).** Only the Owner role is seeded in code; it holds every key. Recommended: the owner creates
  a "Sales" role (`crm.view` own, `crm.manage` own) and a "Sales lead" role (`crm.view`, `crm.manage` and `crm.assign`
  at `all`; `clients.manage` only if sales leads convert). `crm.erase` and `pipeline.configure` stay with the Owner.
- The CRM grants nothing on servers, releases, deployments, business numbers or finance (decision 21).

### 4.3 Audit events

Flat details, ids and keys only, never a name, phone, email or free text: `crm.prospect_created` (`prospect_id`,
`assignee_id`, `source`), `crm.prospect_updated` (`fields`), `crm.prospect_assigned` (`assignee_id`,
`previous_assignee_id`, `bulk`), `crm.stage_changed` (`from_stage`, `to_stage`), `crm.prospect_lost` (`reason`),
`crm.prospect_reopened`, `crm.prospect_converted` (`client_id`, `contact_copied`), `crm.prospect_erased`
(`automatic`), `crm.contact_revealed` (`field`), `crm.activity_logged` (`activity_id`, `kind`),
`crm.followup_set` / `crm.followup_done` / `crm.followup_cancelled` (`followup_id`), and `crm.stage_saved`,
`crm.lost_reason_saved`, `crm.source_saved` (`key`, `fields`). Refused writes are recorded as refused, as elsewhere.

## 5. Follow-ups and reminders

### 5.1 Due and overdue

As §2.4: `upcoming` → `due` (the day it is due, or 30 minutes before its time) → `overdue` (after the end of the
Cairo day, or 30 minutes after its time). `done` and `cancelled` end it. Colours follow the Deal CRM's reminder
status (pending, upcoming, delayed) with the panel's status tokens.

### 5.2 Reminders (CQ7)

Recommended (option 1), using **only existing channels** (decision 18):

- **In-app, always.** "My follow-ups" in the sidebar carries a count of due and overdue items. When the panel is
  open, a follow-up that becomes `due` shows one toast with its title and a link (the query refetches every 60 s,
  like the Deal CRM's reminder poll; `reminded_at` makes it fire once per follow-up, across tabs and devices).
- **A daily digest** (§11: its channel is still open, so it is not built yet; the email design below stays the proposal) at 08:00 Africa/Cairo to each assignee with something due today or overdue, through the
  existing SMTP outbox (`notifications.Notification`, channel `email`, recipient id only). **The body carries counts
  and a link only** ("3 due today, 2 overdue: open My follow-ups"), never a prospect's name, so personal data does not
  leave for mailboxes. One per person per Cairo day (dedupe key `crm.digest:<user id>:<date>`), so a retry or a
  second beat run never sends it twice; a beat that missed 08:00 catches up on start until noon. An assignee who has
  been deactivated or lost `crm.view` meanwhile is skipped, as alert emails are.
- **No Telegram.** Decision 12 keeps Telegram for critical alerts, and it goes to one shared chat: a follow-up is
  neither critical nor for everyone.
- Not alerts: the `Alert` model is for conditions shown to all `alerts.view` holders; follow-ups are personal.

### 5.3 For leads at scope `all`

"My follow-ups" has an assignee filter for holders of `crm.view` at `all` ("Overdue, everyone"), so a sales lead
sees who is behind. No email goes to the lead about others' follow-ups in v1.

### 5.4 Messaging prospects (CQ8)

**Out of scope.** The panel sends nothing to a prospect: no WhatsApp, no email, no SMS. That would be a new outbound
destination (a WhatsApp Business provider) or a new use of SMTP towards people outside the company, both of which
need an owner decision under decision 18. Staff message prospects from their own phones and log it as a `whatsapp`
activity. CQ8 also asks about the Deal CRM's "chat on WhatsApp" link: it makes no panel connection, but it puts the
number in a `wa.me` URL (history, the browser's referrer to WhatsApp), which decision 20's rule for contacts avoids;
recommended: no link, the number is revealed and typed.

## 6. Screens

All in the Business group of the sidebar (decision 21), shown only to holders of a CRM permission, built from the
panel's CRM kit (`components/crm/*`: `PageHeader`, `StatusPills`, `ListToolbar`, `FilterDrawer`, `CrmDataTable`,
`SelectionBar`, `InfoCard`, `DateRangePicker`; dnd-kit at the Deal CRM's versions, already pinned). Each screen PR
merges only after the owner approves before and after screenshots.

| Screen | Copies (Deal CRM) | What it shows and does |
| --- | --- | --- |
| **Prospects: list** (`/crm`) | `pages/leads/AllLeads.tsx` and `MyLeads.tsx`: the hero `PageHeader`, `StageFilterSlider` pill tabs with counts, toolbar, filter drawer, `LeadsTable` (the panel's Clients list already copies these) | pills per stage with counts (plus "All open", "Mine", "No next step", "Lost", "Converted"); columns: name, brand, stage badge, assignee, source, subject, next follow-up (status colour), last activity, created. **No phone or email column.** Selection bar: assign only (with `crm.assign`); no export, no bulk delete, no "select all matching" |
| **Prospects: board** (`/crm?view=board`) | `components/deals/kanban/` (`deals-kanban.tsx`, `kanban-column.tsx`, `deal-card.tsx`, `kanban-actions.tsx`) and the table/board toggle of `pages/deals/Deals.tsx` | one column per active open stage, then Lost and Converted (collapsed, read-only). Card: name, brand, assignee, next follow-up status. Drag between open stages moves the stage (version checked; on 409 the card returns and the toast says why). Dropping on Lost opens the lost-reason dialog (as the CRM's `closed-by-modal.tsx` opens on a drop into Closed). Converted is not a drop target. At most 50 cards per column with "Show more". The view is in the URL, not in `localStorage` |
| **Prospect sheet** (`/crm/<id>`) | `pages/leads/LeadProfile.tsx` (action bar, avatar header, `ProfileDetails` grid, tabs) with `components/leads/ActivityTab.tsx` and `activity/ActivityCard.tsx` | action bar: Log activity, Edit, Assign, Mark lost or Reopen, **Convert**; header: initials avatar, name, brand, stage badge; details grid: stage, assignee, source, subject, created by and when, last activity, lost reason, converted client (link), and the masked contacts with "Show"; tabs: **History** (the timeline, system rows in muted text), **Follow-ups** (open first, with Done and Cancel), **Notes** (activities of kind `note`, newest first, and the standing `notes` field) |
| **Log activity** (dialog on the sheet) | `components/leads/AddAction.tsx` (stage, feedback, reminder date, cancel reason) | kind, outcome, when, duration, text; optional "move to stage", "completes follow-up …", "next follow-up" (kind, date, time, title) |
| **My follow-ups** (`/crm/follow-ups`) | `pages/todos/Todos.tsx` with `components/todos/DaysList.tsx`, `SpecificTodos.tsx`, `TodoItem.tsx` | pill tabs Overdue / Today / Upcoming / Done with counts, a strip of the next 7 days with counts, items with the prospect's name, kind, due time and status colour; Done (optionally logging the activity) and Cancel; assignee filter at scope `all` |
| **Convert to client** (dialog on the sheet) | the Deal CRM's "Create deal" from a lead (`pages/deals/CreateDeal.tsx`), reduced to the panel's form dialog | what will be created (a customer client in UAT), the client name (prefilled), the slug to type, "Copy the contact" (checked), what stays on the prospect; Convert is disabled while the request runs. Success: links to the client (and, after finance F1, "Record the contract") |
| **Pipeline settings** (Admin settings area: Stages, Lost reasons, Sources) | `pages/stages/Stages.tsx` inside the panel's `SettingsLayout` | add, rename, reorder (drag), recolour, deactivate; system stages marked and protected. Only if CQ1 keeps stages editable; otherwise the seeded rows are shown read-only |

## 7. Search and filters; no export

- **Search box** (list and board): name and brand, substring. A value that looks like a phone number or an email is
  sent as a `POST` lookup (§2.6), exact match on the digest, and is never put in the URL.
- **Filters** (the filter drawer, kept in the URL): stage, assignee (me, unassigned, or a person: the person filter
  only at scope `all`), source, subject (substring), created between, last activity between, next follow-up status
  (none, upcoming, due, overdue), lost reason, and "include lost / converted".
- **Counts** (the pills and the board's column headers) are computed on the caller's scoped queryset, never on all
  prospects (§9.2).
- **Sort**: last activity, next follow-up, created, name.
- **Pagination**: server-side, at most 50 rows per page; the board loads at most 50 cards per column.
- **No export (decision 22)**: no CSV or Excel button (the Deal CRM's `ExportSpecificLeads` and Excel export are not
  copied), no "copy all", no print view, no file built in the browser. The frontend guard that already fails on such
  code covers the new pages.

## 8. The PR split

Neutral = buildable before the owner answers. Every PR with screens merges only after the owner approves before and
after screenshots.

| # | PR | Screens | Neutral? | Needs |
| --- | --- | --- | --- | --- |
| C0 | this design note; PHASES.md's phase 4 row | no | yes | — |
| C1 | **`crm` app, prospects backend**: `Prospect`, `Stage` (seeded), `LostReason`, `Source`, the five permissions, `for_user` with the owner fields, encrypted contacts with digests and the `POST` lookup, duplicate check at creation, reveal (audited, throttled), create/edit/assign/bulk-assign/stage/lost/reopen services with version checks, audit events, import-linter contract (`fleet` never imports `crm`), `own`-scope tests per endpoint | no | yes, with CQ3 (1) as the default; CQ3 (2) would drop the encryption before merge | — |
| C2 | **Activities, notes and follow-ups backend**: `ProspectActivity` (append-only), `FollowUp` with derived status, the log-activity endpoint (move stage, complete, next follow-up), "My follow-ups" API, reassignment moving open follow-ups, lost cancelling them | no | yes | C1 |
| C3 | **List and prospect sheet**: `/crm`, `/crm/<id>`, log-activity dialog, assign, mark lost, reopen, reveal | **yes** | yes | C1, C2 |
| C4 | **Board**: kanban by stage, drag to move, drop on Lost, table/board toggle in the URL | **yes** | yes | C3 |
| C5 | **My follow-ups and reminders**: the page, the sidebar count, the one-time due toast; the daily digest email | **yes** | the page and in-app: yes (built in #78); the digest waits for its channel (§11) | C2, C3 |
| C6 | **Conversion**: the service (one transaction through fleet's services, the once-only rules), the dialog, "Sales history" on the client page | **yes** | yes (§11: no undo, no step-up); the finance link after finance F1 | C3 |
| C7 | **Pipeline settings**: stages, lost reasons, sources (API and screens) | **yes** | yes (§11: editable, the seeded list) | C1 |
| C8 | **Retention and erasure**: erase on request (`crm.erase`, step-up) and the daily job for lost prospects | small (the erase action on the sheet) | the period is answered (12 months, §11); waits for Q9's legal check | C2 |

Order: C1, C2, then C3, then C4, C5, C6 and C7 in any order, C8 last. Import (CQ9) and messaging (CQ8) are not in
the split: both stay out unless the owner adds them.

## 9. Threat model

### 9.1 Personal-data exposure

- **At rest**: contacts encrypted under `DATA_KEK`; a dump or backup alone does not hold them (the KEK is never in
  the backup, SECURITY_AND_PERMISSIONS.md §3). Names and free text are plain, and are erased on the retention clock.
- **In answers**: the board, counts and "My follow-ups" carry no contact data; the leads list (Screen 70) carries the phone
  **masked**, as the detail does, and its next follow-up's title; the detail carries it masked;
  only a reveal by a `crm.manage` holder returns one field, audited and throttled (a burst beyond the limit is 429,
  recorded as refused, so an insider copying contacts one by one shows in the audit log).
- **Elsewhere**: never in the audit log, a notification, a log line, a URL (the lookup is a `POST`) or browser
  storage; the digest email has counts only: never a follow-up title, a prospect name or any contact.
- **Accepted**: someone who can read the server's environment and the database together reads everything, as for
  every other encrypted field (§3 there).

### 9.2 An assignee seeing others' prospects under `own`

- Every queryset is `for_user(user, permission)`: prospects by `assignee`, activities and follow-ups by
  `prospect__assignee`. A nested endpoint (`/prospects/<id>/activities/`) first finds the prospect through `for_user`
  and answers 404 for one the caller may not see, the same as for one that does not exist, so ids cannot be probed.
- Counts, board columns, stage pills, filters and the lookup all run on the scoped queryset; the assignee filter is
  offered and accepted only at scope `all`.
- The duplicate check at creation looks across all prospects (it must, or duplicates slip in under `own`). It answers
  only "a prospect with this phone or email exists" (409 `duplicate_contact`), never which one, its name or its
  assignee. That reveals existence, which is accepted (the person can ask a lead), but it is **throttled like a reveal** (per
  user, the same limit), so it cannot be used to test a list of numbers.
- Reassignment removes the old assignee's access in the same transaction; their open follow-ups move with it.
- A follow-up's assignee must be able to see its prospect (§2.4); "My follow-ups" filters by both.
- Tests per endpoint (PHASES.md phase 4: "`own` scope hides other clients (tests per endpoint)"), table-driven over
  `all`, `own`, and not held.

### 9.3 A conversion done twice

Double clicks, two tabs or two people: the dialog disables its button while the request runs; the service locks the
prospect row and checks its version, so the second request gets 409 `stale_version` or `already_converted`; the
unique `converted_client` and the database check (stage `won` exactly when `converted_client` is set) refuse any path
that bypasses the service. A failure in the client's creation (a taken slug) rolls back everything, so there is never
a client without a converted prospect or the reverse. Tested with two concurrent requests.

### 9.4 An imported list (CQ9)

Decision 22 forbids export, not import, but an import is a bulk entry of personal data whose origin the panel cannot
check (a bought list, a scraped group), it is the Deal CRM's largest attack surface (file parsing), and it would
skip the duplicate check one by one. Recommended (CQ9 option 1): **no import** in v1; prospects are typed one by one.
If volume later needs it, option 2 (a pasted list of at most 200 rows, previewed, duplicate-checked, created with a
source, one audited event) is the smaller step than a file upload.

### 9.5 Others

- **Assignment as escalation**: the three checks of §4.1 on every assignment path, including self-assignment and
  bulk: `crm.assign` (all), the assignee holds `crm.view`, and rule 3 (the actor holds every `own`-scoped CRM
  permission of the assignee at a scope covering the prospect). Tests: self-assignment by a `crm.manage` own actor is
  refused; a bulk assign with one prospect outside the actor's scope is refused as a whole. It extends nothing beyond
  CRM permissions.
- **A deactivated stage or reason** keeps its rows; nothing is deleted, so no history is lost.
- **Stored text**: activity text and notes are rendered as text, never HTML (React escapes; no
  `dangerouslySetInnerHTML`, and the lint rule against `innerHTML` already applies).
- **Conversion as a back door to fleet**: it calls fleet's own `create_client` and `add_contact`, so every fleet rule
  (slug, reserved names, audit, registry sync) applies, and it needs `clients.manage` anyway.

## 10. Owner questions (for Moataz, morning, 9 Dec)

Also in the Supervisor's `QUESTIONS.md`, under "For Moataz (morning, 9 Dec): CRM".

- **CQ1. Stages: fixed or editable?** (1) data: names, order, colour and active flag editable with
  `pipeline.configure`; `converted` and `lost` are system stages; transitions in code; (2) fixed in code, changed by a
  PR; (3) fully editable, including the won and lost stages. [Recommend (1): it is what decision 13 and the phase 4
  row already say.]
- **CQ2. The seeded stages**: New, Contacted, Qualified, Demo booked, Demo done, Offer sent, Negotiating, then
  Converted and Lost. (1) as listed; (2) shorter: New, Contacted, Demo, Offer, Converted, Lost; (3) your own list.
  [Recommend (1); with (1) of CQ1 they can be changed later without code.]
- **CQ3. Contact data (phone, WhatsApp, email).** (1) encrypted at rest, exact-match search only, hidden in lists,
  revealed per prospect with `crm.manage`, each reveal audited and throttled. Note: at conversion the contacts are
  copied into the client's `ClientContact`, which is plain today (a PHASES follow-up encrypts it the same way);
  (2) plain like client contacts today,
  partial search, shown on the sheet; (3) as (1) but always shown on the sheet (no reveal step). [Recommend (1).]
- **CQ4. Retention of a lost prospect's personal data.** Erase (keep the anonymous row for counts): (1) 6 months
  after lost; (2) 12 months; (3) 24 months; (4) never automatically, only on request. Plus erasure on request at any
  time. [Recommend (2), and confirm with the lawyer of Q9 before real data.]
- **CQ5. Can a conversion be undone?** (1) no: a mistake is fixed by archiving the client; (2) within 24 h, if the
  client has no server and no contract: the client is archived and the prospect reopened; (3) yes, at any time.
  [Recommend (1).]
- **CQ6. Conversion confirmation.** (1) no step-up; the person types the new slug; (2) a step-up (fresh TOTP), like
  dangerous actions. [Recommend (1): creating a client by hand needs none, and it deploys nothing.]
- **CQ7. Follow-up reminders.** (1) in-app (count and a one-time toast) plus a daily 08:00 Cairo digest email with
  counts only; (2) as (1) plus an email for each follow-up when due; (3) in-app only. Telegram is not offered
  (decision 12). [Recommend (1).]
- **CQ8. Messaging prospects from the panel.** (1) out of scope: staff message from their own phones and log it;
  no `wa.me` link; (2) a "chat on WhatsApp" link (`wa.me`, the panel itself sends nothing, but the number is in a
  URL); (3) the panel sends WhatsApp or email to prospects: a new outbound destination, needing a new written decision
  (decision 18). [Recommend (1).]
- **CQ9. Importing prospects.** (1) no import; one by one; (2) a pasted list, at most 200 rows, previewed and
  duplicate-checked; (3) a CSV or Excel upload. [Recommend (1) now, (2) only if volume needs it.]
- **CQ10. What `own` means.** (1) prospects assigned to me; (2) assigned to me or created by me; (3) also my team's
  (needs teams, later). [Recommend (1).]
- **CQ11. Roles.** (1) Owner only at install; you create "Sales" (`crm.view`, `crm.manage` at own) and "Sales lead"
  (`crm.*` at all except `crm.erase`) when needed; (2) the same roles created by a migration; (3) give Admin the CRM
  keys too. [Recommend (1).]
- **CQ12. Money on a prospect.** (1) none: the price is the contract's (finance); (2) an expected plan (a package
  name), no amount; (3) an expected monthly value, shown only with `clients.business_metrics`. [Recommend (1).]

## 11. The owner's answers (Moataz, 2026-12-09, through the Supervisor; decision 43)

- **CQ1: (1), stages are editable.** People with `pipeline.configure` can edit names, order, colour and the active
  flag. Converted and Lost are system stages, and the transitions stay in code. This unblocks C7.
- **CQ7: in-app reminders.** My follow-ups, the sidebar count and the one-time toast (C5). The digest's channel
  (email or Telegram) is **still open**, so no digest is built yet. Telegram would need its own decision (decision 12).
- **The other CQs follow the recommendations above:**
  - CQ2: (1), the seeded list.
  - CQ3: (1), contacts encrypted and revealed per prospect.
  - CQ4: (2), 12 months after lost. Confirm with the lawyer before real data.
  - CQ5: (1), a conversion is not undone.
  - CQ6: (1), conversion needs no step-up.
  - CQ8: (1), no messaging from the panel.
  - CQ9: (1), no import.
  - CQ10: (1), `own` means assigned to me.
  - CQ11: (1), Owner only at install; roles are created by hand.
  - CQ12: (1), no money on a prospect.
- **The PR split after the answers:**
  - C6 (conversion) and C7 (pipeline settings) can be built.
  - C8 waits for the lawyer's check (Q9) before it runs on real data.
  - The digest part of C5 waits for the channel decision.

## 12. The redesign of 27 December 2026 (boards 70 to 74): what the API gives

**The leads list (Screen 70)**, `GET /api/crm/prospects/`. Each row has, besides the fields above:

- `last_action`: what a person last did (`kind`, `outcome`, `by`, `by_name`, `at`), with the first line of what was written, any phone number or email address in it shown as `•••`
  (`text`, at most 160 characters) and `more` when the timeline has more. What the services recorded is not an action.
- `never_contacted`: nobody ever called, messaged or met the lead. A note alone does not count as contact.
- `next_follow_up` with its `id`, `kind`, `title` and `version`, so it can be done or snoozed from the row.
- `priority` (`high`, `medium`, `low`; `medium` for every lead there was), `phone_masked` and `has_whatsapp`.

The saved filters: `assignee=me`, `next=today`, `next=overdue`, `never_contacted=true`; also `priority=` and the sort `-priority`.
`counts/` gives `mine`, `due_today`, `overdue` and `never_contacted` over the open leads, as those filters list them.

**As a file**: dataset `leads` of `POST /api/exports/` (SECURITY_AND_PERMISSIONS.md §6.2zh) takes the same filters and sort,
and gives the same rows, whole, with the phone masked.

**In bulk**: `POST /api/crm/prospects/assign/` as before, and `POST /api/crm/prospects/move/` (`stage`, `items` of `id` and
`version`, at most 50): all or nothing, to an open stage only. Lost needs a reason and converted a client.

**The quick log (Screens 71 and 72)** is one request, `POST /api/crm/prospects/<id>/activities/`, as before (what was done, the
stage, the follow-up it completes, the next one), with three additions:

- **How the lead took it**: `call_back_later`, `interested` and `not_interested` are results of a call, a message, a meeting and a
  demo, next to the kind's own ones.
- **`lost`** (`reason`, `description`, with the prospect's `version`): the lead is marked lost in the same step. There is then no stage
  to move to and no next follow-up, and its other open follow-ups are cancelled, as by "Mark as lost". Won stays the conversion.
- **A contact that was shown is on the timeline**: kind `revealed`, with `outcome` = `phone`, `whatsapp` or `email`, who and when; never
  the contact itself. «اظهر», the call button and the WhatsApp button all go through the reveal, so each is one entry, one
  audit event and one of the reveal budget. It is not an action: `last_action` and `never_contacted` do not count it.

"Snooze" is the follow-up's reschedule.

**CRM Activity (Screen 73)**, for `crm.view` or `crm.manage`; under `own`, the actions on the caller's own leads.

- `GET /api/crm/activity/`: what people did, newest first, 50 a page at most. Each row: who, when, the lead (id, name, brand, stage
  now), `kind`, `outcome`, `body` (contacts typed into it shown as `•••`), and `from_stage` and `to_stage` when the action moved the lead. `days` gives each day of the page
  with its count over the whole filtered list, for the headings.
  Filters: `seller` (`me`, or an id at scope `all`), `kind`, `outcome`, `stage`, and `period` with `from` and `to`; "today" and
  "yesterday" are `period=custom` with that day twice.
- A move without an action (the board, a bulk move) is not in the default list; `kind=stage_changed` lists the moves.
- `GET /api/crm/activity/summary/`: `totals` and `sellers`, each with calls today and how many were answered, WhatsApp messages and
  meetings today, and since **Saturday**: calls, leads contacted, follow-ups done; and follow-ups still overdue. "Answered" is a call
  with any result but no answer, busy or wrong number. A lead two sellers spoke to counts once in the total and for each of them.
- **As a file**: dataset `crm_activity` of `POST /api/exports/` (SECURITY_AND_PERMISSIONS.md §6.2zh) takes the same filters and
  gives the same rows, whole, in CSV or Excel.

**Sales Today (Screen 74)**, `GET /api/crm/today/`, for `crm.view` or `crm.manage`. `assignee` = `me` (default), or `anyone` or an id at
scope `all`. One request holds the page:

- `groups.overdue`, `groups.today` and `groups.never_contacted`, each with its `count` and its first 100 rows. A row is the leads list's
  own; its `next_follow_up` is the follow-up that put the lead there. A lead is on the page once: overdue before today.
- "Never contacted" is here only for open leads with **nothing planned**; one with a first call planned for Thursday comes up on Thursday.
  The list's own filter counts both.
- `done` and `to_go`: leads. Done is a follow-up completed today or a first contact made today, on a lead that is in no group any more.
  A snoozed follow-up is not done and not to go.
- `tomorrow`: its count and its first 5 follow-ups. The team's figures come from the activity summary.
