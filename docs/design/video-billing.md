# Video billing: one plan for each client (design, no code yet)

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
| **Enterprise DRM use (licences)** | none | gap |
| **MP4 fallback and 2K use** | none | gap |
| **Price list, invoices, wallet balance** | none | gap |

**Questions for the service.** (1) Can GPU minutes and Enterprise DRM licences be read for each library? (2) Can the
account's balance and charges be read? (3) How is storage billed: average of the month, peak, or the last day? (4) Is a
TB 10¹² bytes? (5) Which time zone ends a day in the trend, and how many days does it keep? (6) Is there a key that can
only read libraries and analytics?

Until answered: what has no API is **typed by a person** (and shown as typed), and what is not known is shown as not
known, never as 0.

## 2. Data

A new app, `video`. Money is integer micro US dollars; sizes are integer bytes. Every table below except the library
link is **append-only** (model, queryset and database triggers) and is never purged.

| Table | What it holds |
| --- | --- |
| `VideoLibrary` | client (one each) ↔ library uuid; who linked it |
| `VideoRate` | versioned cost list typed by an Owner: storage per TB-month, bandwidth per TB, GPU per hour, free GPU hours a month (of the whole account), DRM items; `starts_on` |
| `VideoPlan` | versioned, per client: mode (`pass_through`, `markup`, `package`), `markup_bp`, package price, storage and bandwidth limits, DRM tier agreed, GPU allowed, `starts_on` |
| `VideoUsageReading` | client, day, storage bytes, bandwidth bytes, views, play seconds, the DRM settings seen, `read_at`. A later reading of a day is a new row; the newest counts |
| `VideoExtraUsage` | a typed amount with no API (GPU minutes, DRM licences) for a client and a month, who typed it |
| `VideoMonth` | a closed month of a client: the use, the rate and plan versions, cost, price, margin, days read and days missing |
| `VideoWalletEntry` | top-ups and reconciled balances, as `AiWalletEntry` does |

## 3. Reading

A management command, hourly, in the `web` service, as `aireviewer_usage_snapshot` runs: **no worker holds the key**.
`VSTREAM_ACCOUNT_KEY` is read from the server's environment, typed there by the Owner, and is never stored, logged or
returned. The client code allows one host, verifies the certificate, follows no redirect, and parses strictly (a wrong
type is a failed read, not a zero).

For each linked library it reads the analytics and the settings, stores today's storage, and stores each day of the
bandwidth trend it has not stored with that value. A day nobody read stays missing: it cannot be filled later for
storage. **So reading starts as soon as the switch is on, before any billing.**

## 4. A month

- Storage: the mean of the daily readings of the month (to be changed to the service's own method, question 3).
- Bandwidth: the sum of the newest value of each day.
- Cost = use × the rate in force on the day, computed in integers and rounded **once**, at the end. The account's free
  GPU hours are shared: each client's share is by its minutes.
- Price: `pass_through` = cost; `markup` = cost × (10000 + `markup_bp`) / 10000; `package` = the package price (by days
  for a plan that starts inside the month).
- Margin = price − cost. Cost and margin need `video.costs`.
- **Over a package's limit: a warning** (alert and screen), never a stop, and no extra charge is made by itself.
- A month with missing days, or with a typed item not typed yet, is **not closed**: the screen says what is missing.

**The charge.** The panel proposes it; a person with `finance.manage` approves it. Approval records one
`finance.ServiceCharge` (service `vstream`, new kind `video_month`, source `video`, reference client and month, so it is
recorded once) and it goes on the client's next invoice, as every service charge does. A mistake is reversed there.

## 5. The balance

No API gives it. As for the AI providers' wallets: what is left = the last reconciled balance + top-ups since − the
computed cost since. An alert when it would last fewer than a set number of days. A top-up is one expense under the
`vstream` service and one entry, in one transaction.

## 6. API (all under `/api/video/`, 404 while the switch is off)

| Route | Method | Needs |
| --- | --- | --- |
| `clients/` , `clients/<id>/` (use now, plan, months) | GET | `video.view` |
| `clients/<id>/library/` | PUT, DELETE (unlink only, the history stays) | `video.manage`, step-up |
| `clients/<id>/plan/` | POST a new version | `video.manage`, step-up |
| `rates/` | GET; POST a new version | `video.costs`; Owner, step-up |
| `clients/<id>/months/<yyyy-mm>/extra/` | POST typed GPU or DRM amounts | `video.manage` |
| `clients/<id>/months/<yyyy-mm>/charge/` | POST approve | `finance.manage`, step-up |
| `wallet/`, `wallet/topups/`, `wallet/reconcile/` | GET, POST | as the AI wallets |

Alerts: `video.wallet_low`, `video.over_package`, `video.reading_missing`, `video.setting_differs` (a library's DRM
setting is not the plan's tier). Each, and each audit action, comes with its Arabic and English words.

## 7. Not in this design

- Uploading and playing videos (the platform's side).
- Creating libraries or changing their settings from the panel: by hand at the service until asked for.
- Screens: after the API, with the panel's design.

## 8. Order of the pull requests

1. Models, library link, plans and rates (switch off).
2. The reader and the hourly command. **Turn on as soon as merged**, so that days are not lost.
3. The month, and the charge into Finance.
4. The balance and its alert.
