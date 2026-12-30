# Video billing: one plan for each client (design; steps 1 and 2 of §8 are built)

The hosted-video service (VStream) is bought on **one account with one prepaid balance**, with **one library for each
client**. The panel reads each library's use, works out what it cost, and bills the client by that client's own plan.
Everything here is behind `VIDEO_BILLING_ENABLED` (off by default). No price is written in this repository: prices are
data typed in the panel.

## 1. What the service's API gives, and what it does not

Read from its public OpenAPI document (version 1.0.0) on 30 December 2026.

| Needed | API | Note |
| --- | --- | --- |
| Storage of a library | `GET /api/v1/libraries/{library}/analytics` → `storage_bytes` | the value now; no history |
| Bandwidth | the same → `bandwidth_bytes`, `bandwidth_trend_daily[{date, bandwidth_bytes, views}]` | no period parameter; how far back the trend goes is not said |
| Views, play time | the same → `views_count`, `play_duration_seconds` | not billed |
| DRM and security settings | `GET /api/v1/libraries/{library}` → `drm_policy` (`none`, `aes128_signed`, `widevine_fairplay`), `enterprise_drm_billing_mode` | settings, not use |
| **GPU minutes** | none | gap |
| **MP4 fallback and 2K use** | none | gap |
| **Price list** | none | typed in the panel |
| **Wallet balance and charges** | `/api/wallet/*` exists but refuses API keys | gap |

**How the service charges** (as published to the account): storage per GB-month with every quality included; delivery
per GB viewed, Basic DRM included; **Enterprise DRM as a higher price per GB viewed, which includes the delivery**;
standard encoding free; GPU processing per hour after a few free hours a month; a small monthly minimum; all paid from
the wallet in Egyptian pounds. So a library's Enterprise DRM cost follows from its bandwidth and its `drm_policy`: no
licence count is needed. (The billing mode `monthly_plus_licenses` cannot be computed from the API: the panel refuses a
plan for it.)

**Questions for the service.** (1) Can GPU minutes be read for each library (the dashboard shows a processing cost)?
(2) Is there a way to read the balance and the monthly charges with a key? (3) How is storage billed: average of the
month, peak, or the last day? (4) Is a GB 10⁹ bytes? (5) Which time zone ends a day in the trend, and how many days
does it keep? **Open:** until answered, a trend day is kept under the service's own date, and today's storage under the
Cairo date, so the two may differ by some hours at a month's edge. Is a day without any view in the trend (as 0), or
left out? Until answered, a day left out counts as missing. (6) Which exchange rate turns the price into pounds, and on
which day?

**The key** is a separate one with `analytics:read` only. The document does not say which scope reading a library's
settings needs; if this key cannot, the DRM tier is the plan's alone and the mismatch alert is left out. It does
not say either whether the analytics stand inside `data`, as a library's answer does: both are read.

Until answered: what has no API is **typed by a person** (and shown as typed), and what is not known is shown as not
known, never as 0.

## 2. Data

A new app, `video`. Costs are integer micro US dollars; wallet money is integer piasters; sizes are integer bytes.
Every table below except the library link (dated once, when unlinked) and the library jobs is **append-only** (model,
queryset and database triggers) and is never purged.

| Table | What it holds |
| --- | --- |
| `VideoLibrary` | client (one each) ↔ library uuid; who linked it, from when until when |
| `VideoLibraryJob` | one request to create, check, apply or connect a library, run by the ssh-worker (`remote/vstream.py`), the only one with the account-wide key |
| `VideoRate` | versioned cost list typed by an Owner: storage per GB-month, delivery per GB viewed with Basic and with Enterprise DRM, GPU per hour, free GPU hours and the minimum charge a month (both of the whole account); `starts_on` |
| `VideoPrice` | versioned selling price list, typed by an Owner: what a client on the `price_list` plan pays per unit |
| `VideoPlan` | versioned, per client: mode (`price_list`, the default, `pass_through`, `markup`, `package`), `markup_bp`, package price, storage and bandwidth limits, DRM tier agreed, GPU allowed, `starts_on` |
| `VideoUsageReading` | client, library uuid, day, storage bytes, bandwidth bytes, views, the library's total play seconds, the DRM policy and billing mode seen, `read_at`. A value the service did not give is null, never 0. A later reading of a day is a new row; of each value the newest that is not null counts |
| `VideoExtraUsage` | versioned: the GPU minutes (no API) of a client and a month, who typed them |
| `VideoMonth` | a closed month of a client: the use, the rate and plan versions, the exchange rate, cost, price, margin, days read and days missing |
| `VideoWalletEntry` | top-ups and reconciled balances, as `AiWalletEntry` does |

## 3. Reading

A management command, `video_usage_read`, hourly from cron in the `web` service, as `aireviewer_usage_snapshot` runs: **no
worker holds the key**, and it is not the account-wide key of the library jobs.
`VSTREAM_ACCOUNT_KEY` is read from the server's environment, typed there by the Owner, and is never stored, logged or
returned. The client code allows one host, verifies the certificate, follows no redirect, and parses strictly (a wrong
type is a failed read, not a zero).

For each linked library of a client that is not archived it reads the analytics and the settings, stores today's row at
every run (so `read_at` also says when the last good reading was), and stores each day of the bandwidth trend it has not
stored with that value. Settings that cannot be read stay null and do not fail the reading. A day belongs to the client
that had the library on it; on the day of a move, to the new client alone, so that no day is billed twice. A library that left its
client (unlinked, moved, or the client archived) is read for seven more days, for the traffic of its last days there.
An archived client's days end with `Client.archived_at`, never with the row's last change: a contract's end is written
to it later. A client that is restored had its library all along, so the days between are its use too; whether they are
charged is for the bill (step 3) to say. A
day whose traffic goes down keeps the newest value and is counted in `days_lowered`: a month with one is looked at by a
person before it is billed. A day nobody read stays
missing: it cannot be filled later for storage. **So reading starts as soon as the switch is on, before any billing.**

## 4. A month

- Storage: the mean of the daily readings of the month (to be changed to the service's own method, question 3).
- Delivery: the sum of the newest value of each day, at the Basic or the Enterprise price by the library's `drm_policy`
  on that day.
- Cost = use × the rate in force on the day, computed in integers and rounded **once**, at the end. The account's free
  GPU hours are shared: each client's share is by its minutes. The monthly minimum is the account's, not a client's.
- Price: `pass_through` = cost; `markup` = cost × (10000 + `markup_bp`) / 10000; `package` = the package price (by days
  for a plan that starts inside the month).
- Margin = price − cost. Cost and margin need `video.costs`.
- **Over a package's limit: a warning** (alert and screen), never a stop, and no extra charge is made by itself.
- A month with missing days, with a typed item not typed yet, or with no exchange rate in Finance is **not closed**:
  the screen says what is missing.

**The charge.** The panel proposes it; a person with `finance.manage` approves it. Approval records one
`finance.ServiceCharge` (service `vstream`, new kind `video_month`, source `video`, reference client and month, so it is
recorded once) and it goes on the client's next invoice, as every service charge does. A mistake is reversed there.

## 5. The balance

No key can read it. As for the AI providers' wallets: what is left = the last reconciled balance + top-ups since − the
computed cost since, in pounds by Finance's exchange rate. An alert when it would last fewer than a set number of days.
A top-up is one expense under the `vstream` service and one entry, in one transaction.

## 6. API (all under `/api/video/`, 404 while the switch is off)

| Route | Method | Needs |
| --- | --- | --- |
| `clients/` , `clients/<id>/` (use now, plan, months) | GET | `video.view` |
| `clients/<id>/library/` | PUT, DELETE (unlink only, the history stays) | `video.manage`, step-up |
| `clients/<id>/plan/` | POST a new version | `video.manage`, step-up |
| `rates/` | GET; POST a new version | `video.costs`; Owner, step-up |
| `clients/<id>/library/job/`, `.../create/`, `.../check/`, `.../apply/`, `.../connect/` | GET; POST a job | `video.view`; `video.manage`, step-up but for a check |
| `prices/` | GET; POST a new version | `video.costs`; Owner, step-up |
| `clients/<id>/months/<yyyy-mm>/extra/` | POST a version of the typed GPU minutes | `video.manage` |
| `clients/<id>/months/<yyyy-mm>/charge/` | POST approve | `finance.manage`, step-up |
| `wallet/`, `wallet/topups/`, `wallet/reconcile/` | GET, POST | as the AI wallets |

Alerts: `video.wallet_low`, `video.over_package`, `video.reading_missing`, `video.setting_differs` (a library's DRM
setting is not the plan's tier). Each, and each audit action, comes with its Arabic and English words.

## 7. Not in this design

- Uploading and playing videos (the platform's side).
- Screens: after the API, with the panel's design.

## 8. Order of the pull requests

1. Models, library link, plans and rates (switch off). Built, with the library jobs and the price list.
2. The reader and the hourly command. Built. **Turn on as soon as merged**, so that days are not lost.
3. The month, and the charge into Finance.
4. The balance and its alert.
