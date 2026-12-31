import type { SiteServer } from "./siteSettingsApi";
import { changeOf, clean, hintsOf, linesOf, openExams, problemOf, reasonOf, secondAgrees, valuesOn } from "./siteSettingsRules";

const ALL = { contact: true, payment: true };
const server = (id: string, over: Partial<SiteServer> = {}): SiteServer => ({
  server: id, name: `sample-${id}`, stage: "live", state: "known", contact_supported: true, read_at: "2026-12-31T10:00:00Z",
  contact: { phone: null, whatsapp: "+20 000 000 0000", email: "", address: null, address_en: null },
  payment: { instapay: "sample@example", wallet: null, instructions: "" }, open_timed_exams: 0, changed_at: null, changed_by: null, job: null, ...over,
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
  });
});

describe("the contract's rules", () => {
  it.each([
    ["contact.phone", "0000 0000"], ["contact.phone", "+20 000 000"], ["contact.whatsapp", "+20 000 000 0000"], ["contact.email", "a@example.test"],
    ["contact.address", "1 Sample street"], ["payment.instapay", "sample@example"], ["payment.instructions", "one\ntwo"], ["contact.whatsapp", ""],
  ] as const)("%s takes %j", (key, value) => expect(problemOf(key, value)).toBeUndefined());
  it.each([
    ["contact.phone", "0000000"], ["contact.phone", "0".repeat(25)], ["contact.phone", "٠١٠٠٠٠٠٠"], ["contact.phone", "000-000-000"], ["contact.whatsapp", "0000000000"],
    ["contact.whatsapp", "+"], ["contact.email", "a@example"], ["contact.address", "a <b>"], ["contact.address_en", "x".repeat(201)],
    ["payment.wallet", "x".repeat(201)], ["payment.instapay", "a\nb"], ["payment.instructions", "x".repeat(1001)],
  ] as const)("%s does not take %j", (key, value) => expect(problemOf(key, value)).toBeTruthy());
});

describe("a money number that looks wrong: a hint, never a stop", () => {
  const MOBILE = "This does not look like an Egyptian mobile number. Check it before you go on.", DIGITS = "Write it in 0-9 digits, so that students can copy it.";
  it.each(["010 0000 0000", "01100000000", "012 0000 0000", "015 0000 0000", "+20 100 000 0000", "0020 100 000 0000", " 010 0000 0000 ", "", "sample@example", "Sample 000", "010-0000"])("says nothing about %j", (value) => {
    expect(hintsOf("payment.wallet", value)).toEqual([]);
    expect(hintsOf("payment.instapay", value)).toEqual([]);
  });
  it.each(["010 0000 000", "010 0000 00000", "013 0000 0000", "0000", "100 000 0000", "+00 000 000 0000", "+20 010 0000 0000", "+20 200 000 0000"])("asks to check %j", (value) => {
    expect(hintsOf("payment.wallet", value)).toEqual([MOBILE]);
    expect(hintsOf("payment.instapay", value)).toEqual([MOBILE]);
    expect(problemOf("payment.wallet", value)).toBeUndefined();
  });
  it("Arabic digits count as digits, are pointed out, and are not converted", () => {
    expect(hintsOf("payment.wallet", "٠١٠ ٠٠٠٠ ٠٠٠٠")).toEqual([DIGITS]);
    expect(hintsOf("payment.wallet", "٠١٠ ٠٠٠٠")).toEqual([MOBILE, DIGITS]);
    expect(hintsOf("payment.instapay", "sample٠@example")).toEqual([DIGITS]);
    expect(problemOf("payment.wallet", "٠١٠ ٠٠٠٠ ٠٠٠٠")).toBeUndefined();
    expect(clean("٠١٠ ٠٠٠٠ ٠٠٠٠")).toBe("٠١٠ ٠٠٠٠ ٠٠٠٠");
  });
  it("only the two money numbers have hints, and nothing or null has none", () => {
    expect(hintsOf("contact.phone", "0000")).toEqual([]);
    expect(hintsOf("payment.instructions", "0000")).toEqual([]);
    expect(hintsOf("payment.wallet", null)).toEqual([]);
  });
});

describe("what is said", () => {
  const job = { id: "j", action: "set" as const, state: "failed" as const, result: null, field: null, at: "2026-12-31T10:00:00Z" };
  it("only a failed way back sounds like the site may be down", () => {
    const reasons = ["changed_meanwhile", "open_timed_exams", "bad_value", "contact_unsupported", "not_offered", "deploy_running", "unfinished_deploy", "not_healthy_before", "unreachable", "rolled_back", "rollback_failed", "no_answer", "internal", "something_new", null];
    expect(reasons.filter((reason) => reasonOf({ ...job, reason }).site === "down")).toEqual(["rollback_failed"]);
  });
  it("students in an exam: not known without a fresh read, or when a change stopped because of them", () => {
    expect(openExams(server("1"), true)).toBe(0);
    expect(openExams(server("1"), false)).toBeNull();
    expect(openExams(server("1", { open_timed_exams: null }), true)).toBeNull();
    expect(openExams(server("1", { job: { ...job, reason: "open_timed_exams" } }), true)).toBeNull();
    expect(openExams(server("1", { open_timed_exams: 3, job: { ...job, reason: "open_timed_exams" } }), true)).toBe(3);
  });
});
