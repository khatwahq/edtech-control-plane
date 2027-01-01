# Khatwa AI: setting up the first client

For the owner. It says how to connect the panel to the AI service, how to give a client its minutes, and what the
provider cards show at the start. Screen names are written as the panel shows them in Arabic, with the English in brackets.

Checked against the code on 27 December 2026. Part 5 says what the panel cannot do yet: **read it before you promise a date.**

## The three kinds of minutes

| What | Meaning | Where it is set |
|---|---|---|
| Client's monthly pool | All the minutes the client's students share in a month. It starts again on the renewal day | Panel: **Khatwa AI → العملاء → «ضيف عميل»** |
| Minutes per student | The most one student can use in a month. The service starts every client at **20** | The client's own staff dashboard: **AI Speaking Reviewer → دقايق كل طالب**. It is the teacher's decision, not the panel's |
| Extra minutes | A pack the client asks for when the pool runs low. It is added to this month's pool only | Client asks, you approve in the panel |

The student limit does not reserve anything. 1,000 students with 20 minutes each may use up to 20,000 minutes together;
if the pool is smaller than that, it can run out before the students reach their limits.

## 1. Connect the panel to the AI service

Do this after the AI service is running on its own server.

1. **Update the panel first**, then start or update the AI service. The other way round, changes to a client can fail.
2. On the **AI server**, `deploy/.env` must have:
   - `AISR_ADMIN_IPS`: the panel server's public IPv4 address;
   - `AISR_ADMIN_KEY`: the admin key. The AI service's setup script makes it.
3. On the **panel server**, type these two lines into `/opt/control-plane/deploy/.env` yourself. Never send the key in a chat:

   ```
   AI_REVIEWER_BASE_URL=https://AI_DOMAIN
   AI_REVIEWER_ADMIN_KEY=
   ```

   The address starts with `https://` and has nothing after the domain. The key is the same value as `AISR_ADMIN_KEY`.
4. Still on the panel server:

   ```sh
   cd /opt/control-plane
   C="docker compose -f deploy/compose.prod.yml"
   if grep -q '^PANEL_MODE=proxy$' deploy/.env; then C="$C -f deploy/compose.proxy.yml"; fi
   $C ps --format 'table {{.Service}}\t{{.Status}}'
   ```

   **You should see:** the running panel's services. **An empty table means the wrong stack: stop.** Then:

   ```sh
   deploy/scripts/check-env.sh && $C up -d --no-deps backend
   sleep 40; $C ps backend
   ```

   **You should see:** `OK` from the check, then `backend` healthy. The panel is away for a few seconds.
5. Open **Khatwa AI**. If it still says «اللوحة مش متوصّلة بخدمة الـ AI.» (The panel is not connected to the AI service.),
   one of the two lines is empty or the backend was not started again.
6. Open **المزودين** (Providers) and press **«اختبر الاتصال»** (Test connection) on Azure Speech and on Claude. Each press is
   a real call that costs a fraction of a cent.
7. Add the hourly usage line from [`deploy/RUNBOOK.md`](../deploy/RUNBOOK.md), section 16b. Without it, a month's usage that nobody opened
   before the renewal day is lost.

## 2. Give the client its minutes

The client must already exist in the panel's client list.

1. Open **Khatwa AI → العملاء** (Clients) and press **«ضيف عميل»** (Add client).
2. **العميل** (Client): choose the client.
3. **الاشتراك** (Subscription):
   - **«مدرس: 400 دولار لـ 20,000 دقيقة»** (Teacher) is the standard one;
   - **«مخصص»** (Custom) asks for **السعر كل شهر** (Price every month, in USD) and **الدقايق كل شهر** (Minutes every month).
4. **يوم التجديد** (Renewal day): 1 to 28. The pool starts again on this day every month.
5. Press **«ضيف عميل»** and type your authenticator code.

If the panel says the client was set up but the subscription was not saved, add the same client again from the same button.

To change the price, the minutes or the renewal day later, press **«عدّل»** (Edit) beside the client. A new renewal day starts a new
month at once: the used minutes go back to 0, and extra minutes approved this month no longer count. The dialog says so too.

The subscription does **not** send an invoice. The monthly price is invoiced from the client's contract, in
**المالية** (Finance). Inside Khatwa AI it is used for the figures of the **الفلوس** (Money) tab.

**Minutes per student:** in the client's staff dashboard, open **AI Speaking Reviewer**. In the card **دقايق كل طالب** (Minutes per
student), write the number under **الافتراضي لكل الطلاب** (Default for every student) and press **احفظ** (Save). The card also shows
the number of minutes times the number of students, so you can compare it with the pool.

## The client's key

The client's platform needs a key to use the AI service. In **Khatwa AI → العملاء**, last card, **«مفاتيح منصات العملاء»** (Client platform keys):

1. Choose the client and press **«مفتاح جديد»** (New key), then **«اعمل المفتاح»** (Make the key), and type your authenticator code.
2. The whole key is shown **once**. Click it to select it, copy it, and put it in the client server's settings as `AISR_API_KEY`, next to
   `AISR_URL` (the AI service's address). Never send it in a chat or an email.
3. Later only its first characters are shown. If it is lost, make a new one, put it on the server, then press **«إلغاء المفتاح»** (Revoke) on the old one.

## 3. Extra minutes

**Prepare the packs once.** In **Khatwa AI → العملاء**, card **«باقات الدقايق الزيادة»** (Extra-minute packs): choose the client, press
**«ضيف باقة»** (Add pack), write the minutes and the price in USD, then **«احفظ الباقة»** (Save pack). A client with no packs has
nothing to choose from.

**Then, for each request:**

1. The client presses **اطلب دقايق زيادة** (Request more minutes) on its AI Speaking Reviewer page and picks a pack.
2. The request appears in **Khatwa AI → العملاء**, card **«طلبات الدقايق المستنية»** (Pending minute requests).
3. Press **«وافق»** (Approve) or **«ارفض»** (Decline). Approving asks for your authenticator code.
4. After you approve, the minutes are in the pool at once and the price goes on the client's next invoice. If the client has
   no contract in force, the price waits until there is one.

Nobody is charged automatically, and the extra minutes do not carry over to the next month.

## 4. What the cards show at first

Open **Khatwa AI → المزودين**. These are normal on the first day:

| Card | What you see | What to do |
|---|---|---|
| Azure Speech, Claude, DeepSeek: status | «مش معروف» (Unknown) until the first call | Press «اختبر الاتصال» |
| Any provider: status «مش متظبط» (Not set up) | Its key is not on the AI server | Type the key on the AI server. The panel never shows or keeps it. DeepSeek is optional |
| Claude and DeepSeek: «الباقي في الرصيد» (Balance left) | «—», and a line asking for the first top-up | See below |
| Azure Speech: money | Only «المصروف النهارده» and «المصروف الشهر ده» (Spent today, Spent this month) | Nothing. Azure is billed on the card after use, so it has no balance |
| Azure Speech: «دقايق Azure المجانية الشهر ده» (Azure free minutes this month) | Shown only while the AI service uses Azure's free tier | Watch it: see below |
| Balances: «خدمة الـ AI لسه مبتبعتش المصروف لكل مزوّد.» | The AI service on the server is older than the balance reports | Update the AI service. Reviews are not affected |

**Start a balance** in one of two ways:

- **«طابق الرصيد»** (Match the balance): type the balance the provider's own page shows. Use this for credit you already have.
- **«سجّل شحن»** (Record a top-up): for money you have just paid. It also records an expense, so first add the provider in **المالية → المورّدين**
  (Finance → Vendors) with a category.

If you record a payment made on the day you matched the balance, the panel asks whether that balance already had it: answer
carefully, or the money is counted twice or not at all. After that the panel counts down by itself and warns you in
**الوارد** (Inbox) when a balance runs low. The figures are the AI service's own estimate, so match the balance now and then.

**Azure's free tier is for testing only.** Azure gives 300 minutes a month and the AI service stops at 280. With the free tier
alone (`F0`), later recordings wait for the next month. Before real students start, the AI server must use the paid tier (`S0`), or `auto`,
which uses the free minutes first and then the paid tier. The steps are in the AI service's go-live runbook.

## 5. What is still missing (27 December 2026)

**The panel cannot turn AI Speaking on for a client yet.** The feature is still marked "not released" in the panel, so a package or a
client's own set that has it is refused. It needs, in this order: a platform release that has Speaking; a panel update that marks the
feature as released; that release on the client's server, with the new student and staff screens on. Then choose it for the client,
because it is a paid extra that no client gets by itself.

## 6. Before students start

- [ ] «اختبر الاتصال» works for Azure Speech and Claude.
- [ ] The AI server uses `S0` or `auto`, not `F0`.
- [ ] The client is in the **العملاء** list with the right pool and renewal day.
- [ ] The client has at least one extra-minute pack.
- [ ] The minutes per student are right in the client's staff dashboard.
- [ ] AI Speaking is on for the client (part 5) and its AI key is on its server.
- [ ] A test student recorded one answer, got a result, and the minutes used went up in **Khatwa AI → العملاء**.
