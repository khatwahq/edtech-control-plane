import type { SiteServer } from "./siteSettingsApi";
import { FIELDS, changeOf, clean, hintsOf, inOrder, isPastAlarm, latinDigits, linesOf, openExams, problemOf, reasonOf, sameValue, secondAgrees, tidy, type FieldKey, valuesOn } from "./siteSettingsRules";

const ALL = { contact: true, payment: true };
const server = (id: string, over: Partial<SiteServer> = {}): SiteServer => ({
  server: id, name: `sample-${id}`, stage: "live", state: "known", unfinished_change: false, read_at: "2026-12-31T10:00:00Z",
  contact: { phone: null, whatsapp: "+20 000 000 0000", email: "", address: null, address_en: null },
  payment: { instapay: "sample@example", wallet: null, instructions: "" }, open_timed_exams: 0, changed_at: null, changed_by: null, job: null, last_change: null, ...over,
});

describe("what is sent", () => {
  it("only the keys that change: an untouched null, and a value typed back to what it was, are not in it", () => {
    const servers = [server("1")];
    const lines = linesOf({ "contact.whatsapp": " +20 000 000 0000 ", "contact.email": "a@example.test" }, servers, ALL);
    expect(changeOf(lines, servers, 7, {}, false)).toEqual({
      version: 7, servers: ["1"], contact: { email: "a@example.test" }, payment: {}, confirm_payment: {}, accept_open_exams: false,
    });
  });

  it("an emptied field is \"\"; a contact null is not the same as \"\", a payment null is", () => {
    const servers = [server("1")];
    const lines = linesOf({ "contact.phone": "", "contact.whatsapp": "", "payment.wallet": "", "payment.instapay": "" }, servers, ALL);
    expect(lines.map((line) => line.field.key)).toEqual(["contact.phone", "contact.whatsapp", "payment.instapay"]);
    const change = changeOf(lines, servers, 1, { instapay: true }, true);
    expect(change.contact).toEqual({ phone: "", whatsapp: "" });
    expect(change.payment).toEqual({ instapay: "" });
    expect(change.confirm_payment).toEqual({ instapay: "" });
  });

  it("a block the person may not change is never in it", () => {
    expect(linesOf({ "payment.instapay": "x", "contact.phone": "00000000" }, [server("1")], { contact: true, payment: false }).map((line) => line.field.key)).toEqual(["contact.phone"]);
  });

  it("a value one server has and another does not is a change once the person chose it", () => {
    const servers = [server("1"), server("2", { payment: { instapay: "other@example", wallet: "", instructions: "" } })];
    expect(valuesOn(servers, "payment.wallet")).toHaveLength(1); // null and "" are one
    expect(valuesOn(servers, "payment.instapay").map((group) => group.value)).toEqual(["sample@example", "other@example"]);
    expect(linesOf({}, servers, ALL)).toEqual([]);
    expect(linesOf({ "payment.instapay": "sample@example" }, servers, ALL)).toHaveLength(1);
  });
});

describe("the second typing", () => {
  const line = (value: string) => linesOf({ "payment.wallet": value, "contact.phone": "00000000" }, [server("1", { payment: { instapay: "", wallet: "000", instructions: "" } })], ALL);
  it("agrees only letter by letter; other fields need none", () => {
    const [phone, wallet] = line("0000 000 001") as [never, never];
    expect(secondAgrees(phone, {})).toBe(true);
    expect(secondAgrees(wallet, {})).toBe(false);
    expect(secondAgrees(wallet, { wallet: "0000 000 002" })).toBe(false);
    expect(secondAgrees(wallet, { wallet: true })).toBe(false);
    expect(secondAgrees(wallet, { wallet: " 0000 000 001 " })).toBe(true);
  });
  it("emptying a number is a tick on purpose, never an empty second field", () => {
    const wallet = line("")[1]!;
    expect(secondAgrees(wallet, {})).toBe(false);
    expect(secondAgrees(wallet, { wallet: "" })).toBe(false);
    expect(secondAgrees(wallet, { wallet: true })).toBe(true);
  });
  it("marks nobody sees, brought by a paste, do not get into a value", () => {
    expect(clean("\u200f000\u202c 111\ufeff ")).toBe("000 111");
    for (const mark of ["\u061c", "\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u202a", "\u202e", "\u2060", "\u2066", "\u2069", "\ufeff", "\u00ad", "\u0000", "\ue000", "\u3164"]) expect(clean(`0${mark}1`), mark.charCodeAt(0).toString(16)).toBe("01");
  });
  it("the instructions keep the two joiners, which Arabic and emoji are written with; the server takes them there", () => {
    expect(clean("a\u200cb\u200dc\u200f", "payment.instructions")).toBe("a\u200cb\u200dc");
  });
});

describe("the contract's rules", () => {
  it.each([
    ["contact.phone", "0000 0000"], ["contact.phone", "+20 000 000"], ["contact.whatsapp", "+20 000 000 0000"], ["contact.email", "a@example.test"],
    ["contact.address", "1 Sample street"], ["payment.instapay", "sample@example"], ["payment.instructions", "one\ntwo"], ["contact.whatsapp", ""],
  ] as const)("%s takes %j", (key, value) => expect(problemOf(key, value)).toBeUndefined());
  it.each([
    ["contact.phone", "0000000"], ["contact.phone", "0".repeat(25)], ["contact.phone", "٠١٠٠٠٠٠٠"], ["contact.phone", "000-000-000"], ["contact.whatsapp", "0000000000"],
    ["contact.whatsapp", "+"], ["contact.whatsapp", "+0 000 000 000"], ["contact.whatsapp", "+20 0"], ["contact.email", "é@example.test"], ["payment.wallet", "０１０"], ["contact.email", "a@example"], ["contact.address", "a <b>"], ["contact.address_en", "x".repeat(201)],
    ["payment.wallet", "x".repeat(201)], ["payment.instapay", "a\nb"], ["payment.wallet", "010\t010"], ["contact.phone", "0100 0000\n0100"], ["contact.address", "a\u2028b"], ["contact.email", "a@example.test\x85b"], ["payment.instructions", "x".repeat(1001)],
  ] as const)("%s does not take %j", (key, value) => expect(problemOf(key, value)).toBeTruthy());
});

const field = (key: FieldKey) => FIELDS.find((item) => item.key === key)!;
const REVERSED = "Students may see this number in reverse order. Save it again in 0-9 digits.";

describe("a money number that looks wrong: a hint, never a stop", () => {
  const MOBILE = "This does not look like an Egyptian mobile number. Check it before you go on.";
  it.each(["010 0000 0000", "01100000000", "012 0000 0000", "015 0000 0000", "+20 100 000 0000", "0020 100 000 0000", " 010 0000 0000 ", "", "sample@example", "Sample 000", "010-0000"])("says nothing about %j", (value) => {
    expect(hintsOf(field("payment.wallet"), value)).toEqual([]);
    expect(hintsOf(field("payment.instapay"), value)).toEqual([]);
  });
  it.each(["010 0000 000", "010 0000 00000", "013 0000 0000", "0000", "100 000 0000", "+00 000 000 0000", "+20 010 0000 0000", "+20 200 000 0000"])("asks to check %j", (value) => {
    expect(hintsOf(field("payment.wallet"), value)).toEqual([MOBILE]);
    expect(hintsOf(field("payment.instapay"), value)).toEqual([MOBILE]);
    expect(problemOf("payment.wallet", value)).toBeUndefined();
  });
  it("a contact number is not asked to be an Egyptian mobile, and nothing or null has no hint", () => {
    expect(hintsOf(field("contact.phone"), "0000 0000")).toEqual([]);
    expect(hintsOf(field("payment.wallet"), null)).toEqual([]);
  });
});

describe("Arabic digits", () => {
  it("both kinds become 0-9, one for one, and the rest stays as typed", () => {
    expect(latinDigits("٠١٢٣٤٥٦٧٨٩ ۰۱۲۳۴۵۶۷۸۹")).toBe("0123456789 0123456789");
    expect(latinDigits("Sample٠١@example عينة")).toBe("Sample01@example عينة");
  });
  it.each(["contact.phone", "contact.whatsapp", "payment.instapay", "payment.wallet"] as const)("%s: a value on a server is pointed out, a typed one is sent in 0-9", (key) => {
    expect(hintsOf(field(key), "٠١٠ ٠٠٠٠ ٠٠٠٠")).toEqual([REVERSED]);
    expect(hintsOf(field(key), "۰۱۰ ۰۰۰۰ ۰۰۰۰")).toEqual([REVERSED]);
    expect(linesOf({ [key]: "+٠٠ ۰۰۰" }, [server("1")], { contact: true, payment: true })[0]!.value).toBe("+00 000");
  });
  it("the second typing agrees in either kind, and what is sent is 0-9", () => {
    const lines = linesOf({ "payment.wallet": "٠١٠ ٠٠٠٠ ٠٠٠٠" }, [server("1")], { contact: true, payment: true });
    for (const wallet of ["010 0000 0000", "٠١٠ ٠٠٠٠ ٠٠٠٠", "۰۱۰ ۰۰۰۰ ۰۰۰۰"]) {
      expect(secondAgrees(lines[0]!, { wallet })).toBe(true);
      expect(changeOf(lines, [server("1")], 1, { wallet }, false)).toMatchObject({ payment: { wallet: "010 0000 0000" }, confirm_payment: { wallet: "010 0000 0000" } });
    }
    expect(secondAgrees(lines[0]!, { wallet: "٠١٠ ٠٠٠٠ ٠٠٠١" })).toBe(false);
  });
  it("stand in the order they were typed", () => {
    for (const value of ["٠١٠ ٠٠٠", "۰۱۰ ۰۰۰", "+00 000"]) expect(inOrder(value)?.unicodeBidi).toBe("isolate-override");
    expect(inOrder("sample@example")).toBeUndefined();
  });
  it("the free text is sent as typed; numbers with spaces in it are pointed out", () => {
    const text = "حوّل على ٠١٠ ٠٠٠";
    expect(linesOf({ "payment.instructions": text }, [server("1")], { contact: true, payment: true })[0]!.value).toBe(text);
    for (const value of [text, "Send to 010 0000", "۰۱۰ ۰۰۰"]) expect(hintsOf(field("payment.instructions"), value)).toEqual(["Numbers with spaces can appear in reverse order in Arabic text. Write them without spaces."]);
    for (const value of ["Send to 0100000", "Order ٠١٠ then pay", "1\n2"]) expect(hintsOf(field("payment.instructions"), value)).toEqual([]);
    expect(problemOf("payment.instructions", text)).toBeUndefined();
  });
});

describe("what is said", () => {
  const job = { id: "j", action: "set" as const, state: "failed" as const, result: null, field: null, at: "2026-12-31T10:00:00Z" };
  it("only a failed way back sounds like the site may be down", () => {
    const reasons = ["changed_meanwhile", "open_timed_exams", "bad_value", "unfinished_change", "config", "not_offered", "deploy_running", "unfinished_deploy", "not_healthy_before", "unreachable", "rolled_back", "rollback_failed", "no_answer", "not_applied", "not_allowed", "write_failed", "internal", "something_new", null];
    expect(reasons.filter((reason) => reasonOf({ ...job, reason }).site === "down")).toEqual(["rollback_failed"]);
  });
  it("a failed way back speaks of the past only after an hour: nothing that is read since ends it", () => {
    const at = Date.parse(job.at), change = { ...job, reason: "rollback_failed" };
    expect(isPastAlarm(change, at + 1_000)).toBe(false);
    expect(isPastAlarm(change, at + 3_600_000)).toBe(false);
    expect(isPastAlarm(change, at + 3_600_001)).toBe(true);
    expect(isPastAlarm({ ...change, reason: "rolled_back" }, at + 9_999_999)).toBe(false);
  });
  it("students in an exam: not known without a fresh read, or when a change stopped because of them", () => {
    expect(openExams(server("1"), true)).toBe(0);
    expect(openExams(server("1"), false)).toBeNull();
    expect(openExams(server("1", { open_timed_exams: null }), true)).toBeNull();
    expect(openExams(server("1", { job: { ...job, reason: "open_timed_exams" } }), true)).toBeNull();
    expect(openExams(server("1", { open_timed_exams: 3, job: { ...job, reason: "open_timed_exams" } }), true)).toBe(3);
  });
});

describe("line breaks and tabs, as the API takes them", () => {
  it("one line: kept inside, so that two numbers never become one, and taken off at the ends", () => {
    for (const mark of ["\n", "\t", "\v", "\f", "\r", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]) {
      expect(tidy(field("payment.wallet"), `010${mark}020`)).toBe(`010${mark}020`);
      expect(problemOf("payment.wallet", `010${mark}020`)).toBe("One line only: take out the line breaks and tabs.");
      expect(tidy(field("payment.wallet"), `${mark}010${mark}`)).toBe("010");
      expect(clean(`${mark}010${mark}`, "payment.wallet")).toBe("010");
    }
  });
  it("the instructions: every break is a line break, a tab a space", () => {
    expect(clean("one\r\ntwo\rthree\u2028four\tfive", "payment.instructions")).toBe("one\ntwo\nthree\nfour five");
  });
  it("spaces that somebody wrote around a value by hand are no difference", () => {
    expect(sameValue("payment.wallet", " 010 ", "010")).toBe(true);
    expect(sameValue("contact.email", null, "")).toBe(false);
  });
});

describe("the second typing and spaces", () => {
  it.each([["010\u00a00000 0000", "010 0000 0000"], ["010 0000 0000", "010\u00a00000\u202f0000"]])("%j and %j are the same, and the normal space is sent both times", (first, again) => {
    const servers = [server("1")], lines = linesOf({ "payment.wallet": first }, servers, ALL);
    expect(secondAgrees(lines[0]!, { wallet: again })).toBe(true);
    expect(changeOf(lines, servers, 1, { wallet: again }, false)).toMatchObject({ payment: { wallet: "010 0000 0000" }, confirm_payment: { wallet: "010 0000 0000" } });
  });
  it("another digit still differs", () => {
    expect(secondAgrees(linesOf({ "payment.wallet": "010 0000 0000" }, [server("1")], ALL)[0]!, { wallet: "010\u00a00000 0001" })).toBe(false);
  });
});
