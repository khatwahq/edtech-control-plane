# The data layer: answer any question later without collecting again

Status: **proposal**, 2026-12-25, extended on 2026-12-28 with §13, the numbers of the Learning report; its direction is approved
(Supervisor, 28 December) and §13.7 to §13.11 answer that review. Docs only, nothing is built. The owner's goal: keep every number of the first clients'
first months, so that a question nobody asked yet can be answered from data that is already there.

**Fact** = read in the platform's code (`main` at `7a7641a`). **Measured** = on synthetic rows on a laptop (§5).
**Assumption** and **Question** are marked. No client's data was looked at.

## 1. The short version

**There are two tracks, and they do not wait for each other.**

- **Track A, counts (§13):** each client's server sends one signed document of counts for every closed day. No row about a
  person leaves the server. It feeds the Learning report. It can start as soon as this document is approved.
- **Track B, rows (§2 to §12):** pseudonymised rows in a store of their own, for questions nobody asked yet. It waits for the
  contract and the lawyer (§7).

Both need the same thing first: that the client's server **records** what it does not record today (§3).

1. **What is urgent is recording, not exporting.** Raw rows stay on the client's server, so an export can start later
   and still reach back. What is not recorded today is lost for good. The gaps are listed in §3 and come first. The largest, which minutes were watched, is
   already closed in the platform's code (`main`) and waits for its release.
2. **Pseudonyms are random, not a keyed hash.** With a hash, whoever holds the key can compute the pseudonym again from
   the student's id, so nothing can be "dropped". A random id in a table on the client's own server can (§6).
3. **The store is PostgreSQL 17, partitioned by month, next to compressed files that are never changed.** ClickHouse
   waits for a size we can name (§5). The files make that change a reload, not a new collection.
4. **Off by default for each client**, and nothing leaves a server before that client's contract allows it (§7).

## 2. The four layers

| | Layer | Where | What | State |
| --- | --- | --- | --- | --- |
| 1 | Raw | each client's server | every row the platform writes, with names; kept, never purged | exists, with the gaps of §3 |
| 2 | Research store | one server of ours, only for this | pseudonymised rows of every client that agreed | this proposal |
| 3 | Daily numbers | the panel | counts only: `edtech-report`, `BusinessDay` | exists (decision 33) |
| 4 | Questions | next to the store | read-only SQL views and a BI tool | this proposal |

- The panel is **not** in the path of layer 2. It holds the switch per client and shows whether last night's export
  arrived. A break-in at the panel then reaches no student rows, and one at the store reaches no panel.
- Layer 3 stays the only source for the screens and for money. The store never feeds an invoice.

## 3. What is missing at the source (facts, to fix first)

| | Today | Why it matters | Proposal (platform) |
| --- | --- | --- | --- |
| S1 | **Watch beats are not stored on any client's server yet.** Each one updates one `LectureProgress` row per student and lecture (`courses/progress.py`), so only the last state remains, and the study seconds per student and day (`StudyDay`). | no way to say which minutes were watched, watched twice or skipped, or when | **built and merged, not released:** platform PRs #319 and #321 add `WatchBeat`, append-only: one row about every 15 s of play, with the parts played since the last one. They are in the next release |
| S2 | The redesigned student page sends no beat at all until #319 is released; the older screens send none, also after it. Older players send no parts. | watch time before that is missing, not zero | write the date down per client (§8) |
| S3 | **Every scroll tick is one event** (`frontend/src/lib/tracker.ts`), with no limit. | this can become most of the largest table, and it answers one question only: how far down | one event per page view with the deepest point |
| S4 | A click stores up to 50 characters of what was clicked, and a copy up to 100 characters of the text. | can hold a name or an answer | keep the element's kind and a fixed name; never the text |
| S5 | `WatchBeat` does not hold the playback speed. It can be estimated from the parts and the time between beats. | "do they watch faster?" is answered roughly | one more field, if the owner wants it exact (Question O6); better early |

| S6 | **The device is only a browser text.** An iPad calls itself a Mac, so tablets count as computers. | the devices figure is wrong for tablets, and cannot be corrected later | one word per session (phone, tablet, computer), worked out in the browser: a small platform PR is open |
| S7 | **Only the first and last opening of a lecture are kept.** | "active in March" is not known for a client without the tracker, except from exams and study days | one row per opening, like `WatchBeat` |
| S8 | **Deleting a user deletes the usage with it** (below). | against the rule "never delete usage data" | keep the rows without the student, as `WatchBeat` does: **approved** for right after 1 January 2027 (§13.11, O8) |

Two more facts to know:

- Behaviour rows, sessions, progress, attempts, speaking attempts, enrolments and orders are deleted with the user
  (`on_delete=CASCADE`); only the sales events stay, and `WatchBeat` rows, which then name no student. For the rest, "kept for ever" means "until
  the account is deleted".
- Behaviour events exist only while the client's `behavior_tracking` flag is on. Rows without an `event_id` (all the
  older ones) may hold the same event twice after a bad connection.

## 4. The nightly export

### 4.1 What goes and what never goes

| Table in the store | From | Kind | Kept | Left out |
| --- | --- | --- | --- | --- |
| `student` | user, profile | state | pseudonym, registration **day**, track, grade, age **band**, gender, governorate, approved, suspended | name, phones, email, school, parents, documents, notes, exact age |
| `course`, `lecture`, `exam`, `question` | courses | state | ids, order, price, duration, limits, question type, topic, difficulty, a fingerprint of the content (so an edited question is a new one) | descriptions, question and answer texts, files. **Titles only if the client agrees** |
| `enrollment` | `Enrollment` | state | course, source, start, end | |
| `order`, `order_item` | `Order` | state | status, gateway, amount in **integer minor units** (`amount_minor`, with `currency` and its `exponent`), made, paid | reference, transfer number, proof, notes, reasons |
| `sale_event` | `SaleEvent` | event | paid or reversed, `amount_minor` with `currency` and `exponent`, time | order reference |
| `exam_attempt` | `AssessmentAttempt`, `AssessmentStart` | state | started, submitted, duration, marks, late, attempt number | teacher's feedback |
| `answer` | the attempt's `answers`, `AnswerReview` | state | question, right or wrong, marks, option **ids** | written answers |
| `checkpoint_answer` | `CheckpointAttempt` | event | checkpoint, attempt number, right or wrong | text answers |
| `speaking_attempt`, `speaking_refusal` | speaking | state, event | status, seconds, score and the score of each criterion, refusal code | recording, transcript, feedback text |
| `lecture_progress` | `LectureProgress` | state | watched seconds, furthest point, opened, completed | |
| `study_day` | `StudyDay` | state | study seconds per student and day | |
| `watch_segment` | `WatchBeat` | event | course, lecture, from second, to second, start, and how many beats it joins | |
| `session` | `BehaviorSession` | state | start, end, idle seconds, device class (phone, tablet, computer), system and browser family | IP address, the full user agent, versions |
| `event` | `BehaviorEvent` | event | kind, page **type** with its course and lecture ids, position | scroll ticks, click and copy text, the full address |

- **An allow-list, not a block-list.** A column that is not named in the schema is not exported. A test on the platform fails
  when a text field is added to the export.
- **Beats are joined:** following beats of one student and lecture become one row per stretch of play. An hour of video is
  about 240 beats and only a few stretches. The parts are what the player said; what the server believed (at most twice
  the real time) is `LectureProgress.covered` and goes with `lecture_progress`.
- **Money is never a decimal or a float:** whole minor units (piastres, cents), as in `edtech-sales`, on the server, in the files and in the
  store.
- **Times are cut to the minute**, a registration to the day. Staff, parents and demo students are not exported.
- An event is written once and never changes. A state is sent again on each night that it changed; the store keeps every
  version with its night, so "what did it look like in March" has an answer.

### 4.2 How it moves

A command on the client's server runs each night at a quiet hour. It writes one compressed file per table and a
manifest (schema version, night, first and last row id, rows and sha256 per file) and sends them over HTTPS to a
receiver on the store's server. The receiver has its own token per client, bound to the registered address, as the
report does. It is **not** the report's token: the two hold different rights.

| What can go wrong | What happens |
| --- | --- |
| the server was away for days | the position moves only when the store has confirmed a file, so the next night sends everything since |
| the same night arrives twice | the same sha256: answered "already here". Another content for a confirmed night: refused, with an alert |
| a student's app sends events days late | rows are taken by their id, not by the event's time, so late ones go with the night they arrived in |
| a row is committed late, behind a higher id | the export stops an hour before now; each night both sides also compare the rows up to the last position |
| the client's database is restored from a backup | the manifest names the last confirmed row and its fingerprint. If the server no longer has it, a new **epoch** starts where both still agree, and the views leave out the older epoch's rows after that point |
| the schema changes | new optional columns: the same version. Anything else: a new version, and the store learns it **before** any server sends it (the rule of `edtech-report`) |
| a new token, or a move to another server | the pseudonyms live in the client's database and move with it, so students stay the same |

### 4.3 Proof that nothing is missing

- Each night, for each table: rows on the server and rows in the store. A difference raises an alert and is shown per client.
  For `watch_segment` the beats it joins are compared. Rows that name no student any more, or one who opted out, are counted
  apart: they are not sent.
- The manifest also carries that day's final business numbers, made by the same code as the daily report. The store counts
  them again from its own rows: registrations, active students, paid orders and their sum per currency, exam submissions,
  completions, speaking attempts and minutes.
- They may differ only for a reason with a name: students who opted out, events that arrived after the day, or an order that
  changed later. The comparison lists these apart. Anything else is a defect.

## 5. Which store

### 5.1 Size

**Measured**, 3 million synthetic events in the shape of §4.1, PostgreSQL 14 and DuckDB on a laptop:

| | Bytes per event | Two typical questions over all 3 million |
| --- | --- | --- |
| PostgreSQL, table and three indexes | 148 (85 + 63) | 0.8 s and 0.1 s |
| Parquet, zstd | 8 (made-up values; expect 10 to 20 with real ones) | 0.3 s and under 0.1 s |
| the platform's own raw table, for comparison | about 290 | |

**Assumption:** the clients' real activity is not known here. The two columns are meant to be a normal and a high case; the
first week of real counts replaces them.

| Two clients, 6 months | Normal | High |
| --- | --- | --- |
| students active a day, per client | 1,000 | 3,000 |
| events kept for each, a day (without scroll ticks; watching already joined into stretches) | 150 | 300 |
| events | 54 million | 324 million |
| events in PostgreSQL | 8 GB | 48 GB |
| beats on the clients' servers, at 40 minutes of video a day | 58 million | 173 million |
| the other tables (answers, progress, orders, speaking) | about 1 GB | about 3 GB |
| the files, at 20 bytes an event, others included | under 2 GB | under 8 GB |

With scroll ticks a single active reader can add thousands of rows a day. No estimate is safe before S3.

### 5.2 PostgreSQL or ClickHouse

| | PostgreSQL 17, monthly partitions | ClickHouse |
| --- | --- | --- |
| Up to about 500 million events | fits one small server; heavy questions take seconds to a minute | faster, not needed |
| Billions | slow and large | made for it |
| Memory | works well from 8 GB | the makers advise 32 GB or more; less needs tuning |
| Changed rows, removing one student | normal | possible, but it rewrites data in the background |
| Joins of many small tables (most of §9) | its strength | works, with care |
| What we know today | the panel and the platform run on it; the same backups and tools | a second database to learn, watch and update |

**Recommendation: PostgreSQL now.** Move the `event` and `watch_segment` tables to ClickHouse when one of these is
true, not before: more than 500 million events, or the daily questions take longer than a minute after tuning. Both read
the same files, so the move is a reload.

**The files are the real archive.** Every confirmed night stays as it came, compressed, in write-once storage. The
database can be built again from them at any time; a test does that every quarter.

### 5.3 Server, cost, backups

| | Choice | Cost a month, about |
| --- | --- | --- |
| Server | its own, 8 cores, 24 GB memory, 200 GB disk; nothing else runs on it | EUR 14 to 17 |
| Archive files | object storage, 250 GB, in another place | EUR 2.5 to 3 |
| BI tool | Metabase, open source, on the same server | 0 |
| **Total** | | **under EUR 25** |

Prices are from public listings in 2026, before tax. Check them on the order page.

- **Retention:** no automatic deletion of data anywhere (the owner's rule); only the dumps, which are copies, rotate. See Question L3 before calling it "for ever".
- **Backups:** the archive files are one copy of everything; a nightly dump of the database is the second; both are
  encrypted, and one of them is with another provider. A restore is tried every quarter.
- The disk is watched: a warning at 70% leaves months to act.

## 6. Pseudonyms, opt-out, deletion

- Each client's database gets a small table: student, random 128-bit pseudonym. It never leaves that server, no screen shows
  it, and it is in that server's own backups only. The same person at two clients has two pseudonyms, and nothing links them.
- **The store holds no key and no mapping.** Nobody at Khatwa can go from a pseudonym to a name there.
- **This is pseudonymous, not anonymous.** Someone who holds both a client's database and the store could match rows by
  their minutes and scores. So: minutes instead of seconds, bands instead of values, no rare device names, and nobody has both
  by default.

| Request | What happens |
| --- | --- |
| a client says no, or stops | the switch is off: nothing more is sent. What was sent follows its contract (Question O3) |
| a student opts out | no new rows; then as a deletion |
| a student is deleted | the server sends a removal mark; the store clears the `student` row (band, governorate, track) and the session's device; then the mapping row is deleted. The mark is sent also when beats without a student remain on the server. What stays are events with a number that leads to nobody |

- The files cannot be changed, except for this: the `student` and `session` files are kept apart and are written again without
  that student.
- **The store's own backups** hold the `student` row too: nightly dumps are kept for 30 days, so a removal is complete after
  30 days. The removal marks are kept in a list of their own, outside the dumps, and **every restore runs them again** before
  anyone may read.
- The client's own backups still hold the mapping until they expire. The answer to the student has to say so.
- **Whether unlinking is enough, or every row has to go, is Question L4.** The design can do both: rows are found by the
  pseudonym as long as the mapping exists, so the full removal must also run **before** the mapping is dropped.

## 7. The contract and the law

### 7.1 What a client's contract has to say

1. Which data, in the words of §4.1, and that names, phones, emails, texts and recordings never leave the client's server.
2. What for: reports for that client, improving the platform, and market research in numbers over groups. Nothing else, and no
   sale of rows.
3. Who decides and who processes: the client and Khatwa, for each purpose (Question L1).
4. That it is a choice, how to stop, and what happens then to what was sent.
5. How long it is kept, where the server is, and who may read it.
6. That a student or a parent can say no, how a deletion request reaches Khatwa, and in how many days it is done.
7. How a leak is reported, and in how many hours.
8. That another client never sees this client's numbers, alone or in a comparison that gives them away.
9. That the client's own privacy policy tells students and parents about this.

### 7.2 Questions for a lawyer (Egypt, Law 151 of 2020 and its executive regulations)

What follows is from law firms' public summaries, not from the law's text. It is not legal advice.

| | Question | What the summaries say |
| --- | --- | --- |
| L1 | Is Khatwa a processor for the client, a controller of its own for market research, or both? Which licence, and what does it cost? | licences for controllers and for processors; fees by number of records, small databases exempt |
| L2 | Whose consent, for a student who is a minor? Is the consent given at registration enough for this purpose? | written consent of the guardian under 15, says one; no age given by another |
| L3 | May we keep it for ever? **The owner's rule (no usage data is ever deleted) and this answer can disagree: then the owner decides with the lawyer (O7), and nothing is deleted before.** | a period tied to the purpose, and erasure after it. "For ever" probably needs a stated purpose and a review date |
| L4 | Is pseudonymised data still personal data? Does dropping the mapping count as erasure? | none of the summaries says anything about it |
| L5 | May the store be outside Egypt? | a separate licence or permit for transfers, cloud included |
| L6 | Do we need a data protection officer? | yes for legal entities, says one |
| L7 | How fast is a leak reported, and to whom? | the authority in 72 hours; the people concerned in three days |
| L8 | From when is this enforced? | from the end of October or the start of November 2026, so **now**; one mentions possibly the end of 2026 |

Until L1, L2, L4 and L5 are answered, layer 2 can be built and tested with demo data. It sends no real student's row.

## 8. What can be answered about the past

An export that starts later still brings the older rows. This table says from when each is complete, so that no report
compares months that are not alike. The store keeps that date per client and table, and the views show nothing before it
unless asked.

| Data | Complete from | Before that |
| --- | --- | --- |
| registrations, enrolments, orders, exam attempts with their answers | the client's first day | deleted accounts are missing |
| when an order was paid or reversed | the release with `SaleEvent` | only the present status and the payment time |
| watch time and completion | the release with #319 | missing, **not zero** |
| which minutes were watched | the release with #321 | cannot be rebuilt; play, pause and seek events give a rough idea |
| progress as it was on a date | the first export | only the present state |
| behaviour events | the day the flag went on; exact since events have an id | possible doubles |
| speaking | the day the module went on | |
| device | the day the flag went on | |

## 9. The first 15 questions

| | Question | Tables | Possible from |
| --- | --- | --- | --- |
| 1 | Of the students who registered in a month, how many are still active 1, 4, 8 and 12 weeks later? | student, session, watch_segment | tracking on |
| 2 | How long from registration to the first paid order, and how many never pay? | student, order | now |
| 3 | At which point of a lecture do students stop? | watch_segment, lecture | #321 |
| 4 | Which lectures of a course are never opened or never finished? | lecture_progress, enrollment, course | #319 |
| 5 | Which parts are watched twice? (hard, or good) | watch_segment | #321 |
| 6 | Which questions are too hard, too easy, or do not separate strong students from weak ones? | answer, exam_attempt, question | now |
| 7 | Does a second attempt help, and how much? | exam_attempt | now |
| 8 | Do students who practise speaking get better scores, compared with students who began at the same level? | speaking_attempt, exam_attempt, student | speaking on |
| 9 | How do speaking scores move from the 1st to the 20th attempt, for each criterion? | speaking_attempt | speaking on |
| 10 | How many paying students are not active, and since when? | enrollment, order, session | tracking on |
| 11 | What do students do in the two weeks before they stop? | session, watch_segment, exam_attempt | #321 |
| 12 | At which hours and on which days do they study, by grade? | session, watch_segment, student | tracking on |
| 13 | Phone or computer: watch time, completion and scores? | session, watch_segment, exam_attempt | #321 |
| 14 | Which course is bought after which, and what is the income per student over time? | order_item, order, sale_event | now |
| 15 | Does an exam date, a new lecture or a payment method change registrations, study and payments? | exam, lecture, order, student, session | tracking on |

8, 11 and 13 show that two things go together, not that one causes the other. A saved report on them has to say so.

## 10. Who may ask

- **Views, never tables.** The BI tool reads a schema of views with a read-only account that has a time limit per query.
- **A saved report shows no group under 10 students**; it says "fewer than 10". Governorate, grade and age band are not
  combined below that.
- Free SQL cannot be held to that rule. It is for named people only, over the company VPN, with a second factor, and every
  query is logged. There is no export button for others.
- **A client sees its own numbers only**, through the panel. Figures over several clients go outside only from five clients
  on: with two, each can work out the other.

## 11. Order of work

| | Step | Where | Needs |
| --- | --- | --- | --- |
| 1 | release #319 and #321, then S3 and S4 | platform | #319 and #321: a release, **every week without it is lost**; S3 and S4: the owner's yes |
| 2 | a week of row counts per table (counts only), to replace the assumptions of §5 | platform | |
| 3 | the schema and its test vector, as a contract between the two repositories | both | this document approved |
| 4 | the export command, against demo data; off by default | platform | 3 |
| 5 | the store: receiver, tables, files, nightly comparison, backups | a repository of its own, **private** | 3, the server |
| 6 | the switch per client and last night's status in the panel | panel | 5 |
| 7 | the contract text, the privacy policy, the lawyer's answers | owner | §7 |
| 8 | the first real client, from its oldest row | | 4 to 7 |
| 9 | views and the 15 questions in the BI tool | store | 8 |

## 12. Questions for the owner

| | Question | Recommendation |
| --- | --- | --- |
| O1 | Stop storing every scroll tick and the clicked and copied text (S3, S4)? | yes, soon; it does not wait for the rest |
| O2 | Course titles in the store? | yes when the client agrees, else ids |
| O3 | A client leaves: does its data stay? | what was sent stays without names, if the contract says so |
| O4 | Gender and governorate? | yes, never shown for fewer than 10 students |
| O5 | Who may write free SQL? | two named people at most |
| O6 | Store the playback speed with each beat (S5)? | yes if question 5 or 13 matters to you; it is a small field |
| O7 | "Never delete usage data" against a legal period for rows about people (L3)? It concerns Track B only: the counts of Track A name nobody | ask the lawyer first; if a period is needed, keep the numbers over groups for ever and set a review date for the rows |
| O8 | When an account is deleted, do its usage rows stay without the person (S8)? | **Decided 28 Dec 2026: yes**, after 1 January, in one change with the rules for deleting accounts |

## 13. Track A: the numbers of the Learning report (boards 78 and 75)

The facts about the platform are its session's, read on `main` at `09d37c8e`, and checked here against the models.

### 13.1 A document of its own, once a day

**`edtech-learning/1`: one signed document for each closed Cairo day and client.** It is built like `edtech-sales-totals/1`: its own
signing prefix, the server's report key and token, the registered address, retries until the panel has it.

Not `edtech-report/5`, for three reasons. The report goes out every 60 seconds and may hold 64 KB. These figures change once a
day and are heavy to compute. And they grow with the number of courses and questions. The report stays small and stays `/4`.

- **A day can be sent again.** So the days before the feature can be filled from the raw data, and a correction is possible.
  The panel keeps every version; the one with the highest `revision` counts (§13.8).
- **A closed day still changes.** An essay is graded days later, and a browser that was offline sends its events late. So the
  server counts the last 30 days again every night, and sends only the days whose content changed. Only the counts of the day are
  counted again; a state is counted once, on its own night (§13.2).
- **A day is complete or absent.** The server sends it after midnight, for the day that closed.
- **Limit:** 512 KB as JSON, sent compressed, with the caps below. Counted from field sizes, not measured.
- **Off by default**, one switch per client in the panel, like the sales events.

### 13.2 Two kinds of numbers

- A **count of the day** can be added up over any period: attempts, passes, answers, sessions.
- A **state at the end of the day** cannot: how many ever reached lecture 5, how a joining month is doing. The report shows the
  newest one inside the period. It is true for the night it was counted, so it is never counted again for that day, and a day
  filled in from the past has `null` there. The server keeps that state and sends it **with every revision until the panel has confirmed
  one that holds it**; after that, revisions carry the counts only. The panel keeps the first state it stored for a day.

Distinct students of two days can never be added. Where the board asks for them over a period, the server has to count
them itself, or the page shows a daily average. Both are said below.

### 13.3 What is in it, and which figure it feeds

| Block | Kind | Fields | Feeds (board 78) | Known from |
| --- | --- | --- | --- | --- |
| `activity` | state | `active_30d`, `paying_30d`, `active_and_paying_30d` | paying among the active; paying against active by week | the first day; earlier days without the tracker only from exams and study days (S7) |
| `hours` | day | 24 numbers by the clock: distinct students active in each Cairo hour. On the day the clock jumps forward the missing hour is `null`; on the day it goes back, the doubled hour counts its students once | hour by weekday: the panel averages the same weekdays of the period | tracker on, else `null` |
| `devices` | day | sessions on phone, tablet, computer, unknown | devices | tracker on; tablets right only from S6 |
| `courses[]` | state | `id`, and for each lecture in today's order: `id`, `opened`, `completed`, and `reached`: of those who opened lecture 1, how many opened this one | where students stop, lecture by lecture | the first day. The order is today's: a course put in another order changes its old curve |
| `exams[]`, only those handed in that day | day | `id`, `attempts`, `retakes` (not the student's first), `ungraded` (waiting for a teacher), `with_pass_mark` and `passed`, `score_sum_pct`. The last three without the ungraded ones | attempts, pass rate | the first attempt ever |
| `questions[]`, only those answered that day | day | `id`, `exam_id`, `answered`, `marks_earned`, `marks_possible` | difficulty of an exam: marks earned of the possible ones, which also fits essays and speaking | the first attempt ever |
| `cohorts[]`, by month of joining, 24 at most | state | `month`, `joined`, `active`: distinct students active in each calendar month since | still active after 1, 2, 3 months | joining: the first day; activity: as `activity` |
| `speaking` | state, last 30 days | for students with a recording and for those without: `students`, `exam_attempts`, `score_sum_pct`; and for those with one, how many students by average score (`0_20`, `21_40`, `41_60`, `61_80`, `81_100`) and by number of recordings (`1`, `2_5`, `6_20`, `over_20`) | AI users against the others; board 79: the students' level, and whether they come back | the module on, else `null` |
| `rest`, only with the last day of a month | month | the same fields as `exams[]` and `questions[]`: the sum of that month's withheld days (§13.9) | the same figures, over a month or longer | as `exams[]` |
| `measured_by` | | `tracker`: on or off; `watch`: beats, events or none | the words «مش متقاس», per figure and not only per client | |

**Caps:** 50 courses (the most students first), 100 lectures each, 200 exams, 500 questions. A `truncated` flag says when one was
reached. Nothing is cut without saying so.

**Already sent today** by `edtech-report/4`, and not repeated: active students, watch hours, exam attempts, registrations, speaking
minutes. The weekly lines of the board come from those.

**Not from a platform at all:** the CRM's first response time is the panel's own, from a lead's creation to the first call, message
or meeting logged. It needs no document.

**The exact names** are in `learning.document` and its signed test vector `learning/schema/learning-v1.json`. Where they say more than
the table above:

- The document has three parts: `state` (or `null`), `counts` and `rest`.
- An exam has `failed` beside `passed`, so that a small side can be named. A question has `small_side`: `earned`, `lost` or `null`.
- A second word for a withheld number, `"hidden"`: it would give a withheld one away. It says nothing about the size (§13.9).
- `score_sum` is in hundredths of a percent. Marks are in hundredths too.
- "Paying" is sent in both meanings (P3): `with_paid_access` and `paid_30d`, each also among the active.

### 13.4 Definitions the page has to show

- **Active**: as `active_30d` today: opened the platform or a lecture, or handed in an exam. In a joining month's row: did so at least
  once in that calendar month.
- **Reached**: of the students who ever opened the course's first lecture in today's order, how many ever opened this one.
- **Completed**: the platform's own completion mark of the lecture, whenever it was set.
- **Percentage of an attempt**: the teacher's final one when there is one, else the computed one. Each attempt is rounded to hundredths,
  half up, and then added.
- **Ungraded**: the attempt still waits for a teacher. Its percentage is not in `score_sum`. A question that waits for a mark is not in
  `answered`.
- **Pass mark**: the exam's mark on the day of counting, as it is not stored with the attempt. If a teacher changes it, the last 30 days are
  counted by the new one and sent again.
- **Score bands** of the speaking block: the student's average over the recordings of the last 30 days that have a score. A student
  with recordings and no score is in `not_scored`, so the bands add up to the students.
- **A question** may be in several exams, so its row is one per exam and question.
- **Stopped at lecture n**: opened it and never the next one, among students who opened lecture 1. Over several courses the counts are
  added, not the percentages.
- **Pass rate**: only of attempts at exams that have a pass mark, with the number of attempts it covers.
- **Pass rate with retakes and without** are two numbers. The page says which it shows, and that ungraded attempts are left out.
- **Difficulty**, proposed: easy from 80% of the possible marks, medium from 60%, hard below.
- **Hours** come from the student's own clock. A wrong clock gives a wrong hour; the server drops times in the future.
- **Still active after k months**: active in the k-th calendar month after the month of joining. A month that has not ended says «لسه بدري».
  Board 78 shows a figure for November already in December; by this rule it appears on 1 January.
- **AI users against the others** shows a difference and not a cause: better students may simply use it more. The page says so.

### 13.5 In the panel

- One append-only table keeps each document as it was signed: client, server, day, `revision`, `generated_at`, the payload with its
  sha256 and signature. Changes and deletions are refused by the database, as for the sales totals. Nothing is ever purged.
- The reports read views over it: the highest revision of each day, and the state from the newest day that has one. New questions about old days need no new collection, as long as
  the count is in the payload.
- **Size:** about 0.1 GB a client and year in a normal case, 1.3 GB at every cap (§13.7).
- **Permission:** `clients.business_metrics`, as the business numbers today. Every figure carries "measured N of M clients", and
  `null` is «مش متقاس», never 0.
- The panel that accepts the schema is deployed **before** any server sends it, the rule of `edtech-report`.

### 13.6 Open, to be decided before the schema is written

| | Question | Options | Recommendation |
| --- | --- | --- | --- |
| P1 | May exam and course **titles** leave the client's server? The board lists exams by title | ids only ("Exam 12"); titles for clients that agree | titles, with a line in the contract. The schema has the field from the start, `null` until then |
| P2 | **Small groups.** An exam that 3 students took says something about 3 people | decided on 28 December (Supervisor) | under 10 students nothing is given, for a single day as for a total: §13.9 |
| P3 | What is **"paying"**? | running access that was paid for (as `/4`); paid something this month | send both, and the page names which it shows |

### 13.7 Size, with the days sent again

Counted from the field sizes, not measured. A day may be sent once and then again on each of the next 30 nights: **31 revisions at most**.

| A client and year | A normal day (assumed 40 KB: 32 state, 8 counts) | Every cap reached (about 510 KB: 405 state, 105 counts) |
| --- | --- | --- |
| each day sent once | 15 MB | 185 MB |
| each day sent 31 times, whole | 450 MB | 5.8 GB |
| **each day sent 31 times, the state only once** (this design) | **100 MB** | **1.3 GB** |

- The state is four fifths of a document, mostly the lectures, and cannot be counted again for a past night anyway. Leaving it out of
  the later revisions takes the worst case from 31 times the size to about 7.
- 31 revisions of every day means that something changes every night for a month. Late grading touches a few days, so the real number
  should be near the first row. **The first two weeks of a real client are measured** before a second one is switched on.
- PostgreSQL compresses the stored text; that is not counted here.
- The panel shows the revisions received per client and day. More than 31 for one day raises an alert and is still
  stored, since it may be a real correction; from 100 on the day is refused, as a fault at the sender.

### 13.8 Which version of a day counts

**`revision`**: a whole number, 1 for the first document of a day, one more each time its content changes. The server keeps it per day in
its own database. The panel never compares clocks: `generated_at` is only shown.

| What arrives | What the panel does |
| --- | --- |
| a higher revision | stored; it counts from now on |
| the same revision with the same content | "already here"; nothing is written |
| the same revision with **other** content | refused, with an alert. The answer names the highest revision held |
| a lower revision that is not held | stored; it does not count |
| a state, when one is held for that day | refused (`state_twice`): the server sends the document again without it |
| a day before 1 January 2024 | refused (`day_too_old`), since nothing that was kept can be deleted |

A server whose database was restored from a backup may use a number twice. It is then refused, reads the highest number in the answer
and sends its document again one above it. A gap in the numbers is shown and is no error.

### 13.9 Small counts

**Under 10 students, no number about them is given.** The server applies it, so a small number never leaves the client. It holds for every
group in the document: an exam or a question on one day, a lecture, a joining month, an hour, a device, a band of the speaking scores.

- **Three different things are written differently:** `0` is nobody, `null` is not measured, and `"<10"` is withheld. The page says
  «أقل من 10», never 0.
- The group is counted in **distinct students**, not in attempts: 12 attempts of 3 students are withheld.
- **Days do not disappear from a month.** Exams and questions are the only blocks that a page adds up over days. Their withheld days are
  added together and sent as `rest` with the last day of the month, when at least two days were withheld and 10 different students
  stand behind them. Otherwise only the flag "something was withheld" is sent. The running month has no `rest`: a total that is
  given every day would show each small day as the difference of two totals. The 10 students are counted by the server from its rows;
  the panel cannot check that, because distinct students of several days cannot be added.
- **Both sides of a count.** 12 students of whom 11 passed says that one failed. So when 1 to 9 students are on one side of pass / fail,
  or of "earned something" / "lost something" in a question, neither side's number is sent, and the document says which side is small.
  The page can still say «أقل من 10 ما نجحوش» of 120.
- **Nothing can be worked out from the other parts.** Where parts add up to a number that is also sent (the bands of a score), a single
  withheld part would be the difference. Then the next smallest part is withheld too.
- **A part beside its whole** (Supervisor, 28 December 2026). 138 of 140 says that 2 did not. So when the difference is 1 to 9, the part
  is withheld and the whole is given: reached and completed of opened, active of joined, the paying pairs, retakes, ungraded and
  attempts with a pass mark. The panel refuses a document that sends such a pair.
- **A withheld total** is not given away by its parts: when it is `"hidden"`, at least one part is withheld too; when it is `"<10"`, all
  of them are; when it is `null`, all of them are `null`. Passed and failed are also checked beside all the attempts, whatever the
  number with a pass mark is.
- **`reached` has two wholes**: those who opened that lecture, and those who opened lecture 1, since it is a part of the second. It is
  withheld when it is 1 to 9 below either.
- **The month's `rest` at its largest.** Two withheld days have at most 9 students each, so a rest of 18 first attempts over two days says
  9 and 9. The server leaves such a rest out (first attempts = 9 for each withheld day) and sets the flag. Only it can: the panel does
  not know which attempts were first ones of whom.
- **The word may not tell the number.** 18 attempts as `"<10"` passed and `"<10"` failed can only be 9 and 9, and 11 as `"<10"` and
  "at least 10" only 1 and 10. So the word depends on the size of what is left after the given parts, never on the split:
  - what is left is 10 or more, and at least two parts are withheld; otherwise the next smallest part is withheld too;
  - up to 9 for each withheld part (18 for two), all of them are `"hidden"`. Above that, `"<10"` is said for the small ones.
  - The same holds for a part beside its whole: in a whole of up to 18 a withheld part is always `"hidden"`.
  - `"hidden"` therefore says nothing about the size. The page shows it as withheld, not as "10 or more".
- **The score sum** belongs to the graded attempts. When 1 to 9 students are graded it is withheld, also when `ungraded` is `"hidden"`
  or `"<10"`. The panel refuses what it can see (at most 9 graded attempts); the server counts the students.
- **A late grade on a withheld day** also changes the month's `rest`, so the last day of that month gets a new revision too.
- **A later revision** can push a group over or under the limit. Older revisions are kept but no page, export or API shows them.
- The panel applies the same limit once more to what it shows, so a mistake at a server is not passed on.

**What it costs:** a small client will see «أقل من 10» often for single days, and full figures for months.

### 13.10 Changing the schema

| Change | Version |
| --- | --- |
| a new **optional** field or block; a higher cap that still fits 512 KB | stays `edtech-learning/1` |
| a field removed or renamed, another type or unit, a **new meaning** for an old field (what "active" is, when a day ends, the limit of §13.9), a new required field, another way to sign | `edtech-learning/2` |

- An unknown field is **refused** by name, not ignored: a misspelt field must not vanish in silence. So also an optional field reaches the
  panel first and the servers after.
- The panel accepts a version for as long as one server sends it, and keeps every stored document as it came. The views turn old
  versions into today's figures; where an old one has no answer, it is `null`.
- **"The content changed"** means another sha256 of the document without `revision` and `generated_at`, written in one fixed form: UTF-8,
  keys sorted, no spaces, whole numbers only (a percentage is sent in hundredths), text not escaped. The test documents fix the bytes.
- Both repositories hold the same signed test documents, one per version. A change without a new one fails the tests on both sides.

### 13.11 A student who opts out or is deleted

**Track A keeps nothing about a person:** no name, no number of a student, no pseudonym, and no group under 10. So there is no row to find
or to remove in the panel.

- **Opt-out** (§6) is about rows, which only Track B sends. Track A sends none.
- **After a deletion**, documents that were sent stay as they are. Whether the student is in the *later* counts of an old day depends on S8:
  today the usage goes with the account, so a day that is counted again gets smaller; the panel still holds the earlier
  revision.
- **S8 is approved (O8, 28 Dec 2026) for right after 1 January 2027**, as one platform change with its own review: the usage rows stay when an account is deleted
  (`SET_NULL` in place of `CASCADE` for sessions, events, progress, attempts, speaking attempts and enrolments; `WatchBeat` and the lecture openings already do), and everything that says who
  it was goes. The rows of one deleted student, watch beats and openings included, keep one random number that is made at the deletion and stored nowhere else, so that
  "distinct students" stays right. Uniqueness rules that hold the student need a second look in that change. Orders follow the rules
  for accounts, not this one.
- Until then no feature of ours may delete an account in bulk.

### 13.12 Order of work

| | Step | Where | Needs |
| --- | --- | --- | --- |
| 1 | S6 (device word, open), S7 (openings, next) | platform | nothing; **each week without them is lost** |
| 2 | P1 and P3 | owner, Supervisor | |
| 3 | the schema and a signed test vector, in both repositories | panel and platform | not 2: a title is `null` and both meanings of "paying" are sent until they are answered |
| 4 | the panel accepts and stores it, behind a switch that is **off by default**, for the whole panel and per client | panel | 3 |
| 5 | the server computes and sends it; the days before are filled in | platform | 4 deployed |
| 6 | the report's API and page 78 | panel | 4 |
| 7 | S8 (keep usage when an account is deleted, §13.11) | platform | approved (O8); after 1 January |
