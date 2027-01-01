import {
  cairoPlusHour, cairoToday, formatClock, formatLongDay, formatDay, formatDayShort, formatExact, formatInstantDay, formatInstantDayShort, formatMonth,
  formatFeedTimeIn, formatRelative, formatRelativeDay, formatWeekday, formatDayIn, formatInstantDayIn, formatRelativeIn, formatMonthIn, formatDayShortIn, formatMonthNameIn,
  formatDaysAgoIn,
} from "./datetime";

describe("panel dates and times (Africa/Cairo, unambiguous)", () => {
  it("shows an instant on Cairo's clock as '7 Dec 2026, 14:55'", () => {
    // 12:55 UTC is 14:55 in Cairo in winter (UTC+2)
    expect(formatExact("2026-12-07T12:55:00Z")).toBe("7 Dec 2026, 14:55");
    // and 15:00 in summer, when Egypt keeps daylight saving time (UTC+3)
    expect(formatExact("2026-07-01T12:00:00Z")).toBe("1 Jul 2026, 15:00");
  });

  it("crosses midnight into Cairo's next day", () => {
    expect(formatExact("2026-12-31T22:30:00Z")).toBe("1 Jan 2027, 00:30");
    expect(formatClock("2026-12-31T22:30:00Z")).toBe("00:30");
    expect(formatInstantDayShort("2026-12-31T22:30:00Z")).toBe("1 Jan");
    expect(formatInstantDay("2026-12-31T22:30:00Z")).toBe("1 Jan 2027");
  });

  it("does not depend on the browser's own time zone", () => {
    const before = process.env.TZ;
    try {
      process.env.TZ = "America/New_York";
      expect(formatExact("2026-12-07T12:55:00Z")).toBe("7 Dec 2026, 14:55");
      process.env.TZ = "Asia/Tokyo";
      expect(formatExact("2026-12-07T12:55:00Z")).toBe("7 Dec 2026, 14:55");
    } finally {
      process.env.TZ = before;
    }
  });

  it("never writes a numeric month/day/year date, and uses a 24-hour clock", () => {
    for (const value of ["2026-12-07T00:05:00Z", "2026-03-04T11:00:00Z", "2026-09-09T21:59:00Z"]) {
      const text = formatExact(value);
      expect(text).toMatch(/^\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2}$/);
      expect(text).not.toMatch(/\d+\/\d+\/\d+|AM|PM/);
    }
    expect(formatExact("2026-12-07T22:00:00Z")).toBe("8 Dec 2026, 00:00");
    expect(formatExact("2026-09-09T21:59:00Z")).toBe("10 Sep 2026, 00:59");
  });

  it("shows '—' for no value or one that is not a date", () => {
    expect(formatExact(null)).toBe("—");
    expect(formatExact("not a date")).toBe("—");
    expect(formatClock("nope")).toBe("—");
    expect(formatDay("2026-13-01")).toBe("—");
    expect(formatDay("7/12/2026")).toBe("—");
    expect(formatMonth("2026-00")).toBe("—");
    expect(formatInstantDay(null)).toBe("—");
    expect(formatInstantDay("not a date")).toBe("—");
  });

  it("shows calendar days and months without a zone shift", () => {
    expect(formatDay("2026-12-07")).toBe("7 Dec 2026");
    expect(formatDayShort("2026-01-31")).toBe("31 Jan");
    expect(formatMonth("2026-12")).toBe("Dec 2026");
    expect(formatWeekday("2026-12-09")).toBe("Wednesday");
    expect(formatWeekday("2026-12-13")).toBe("Sunday");
    expect(formatWeekday("not a day")).toBe("—");
  });

  it("says how long ago, or how soon, against the given clock", () => {
    const now = "2026-12-07T12:00:00Z";
    expect(formatRelative(null, now)).toBe("never");
    expect(formatRelative("2026-12-07T11:59:30Z", now)).toBe("just now");
    expect(formatRelative("2026-12-07T11:55:00Z", now)).toBe("5 min ago");
    expect(formatRelative("2026-12-07T09:00:00Z", now)).toBe("3 h ago");
    expect(formatRelative("2026-12-04T12:00:00Z", now)).toBe("3 days ago");
    expect(formatRelative("2026-12-07T14:00:00Z", now)).toBe("in 2 h");
    expect(formatRelative("2026-12-07T12:10:00Z", now)).toBe("in 10 min");
    expect(formatRelative("garbage", now)).toBe("—");
  });

  it("says how far a calendar day is from Cairo's today", () => {
    expect(formatRelativeDay("2026-12-07", "2026-12-07")).toBe("today");
    expect(formatRelativeDay("2026-12-06", "2026-12-07")).toBe("yesterday");
    expect(formatRelativeDay("2026-12-08", "2026-12-07")).toBe("tomorrow");
    expect(formatRelativeDay("2027-01-01", "2026-12-07")).toBe("in 25 days");
    expect(formatRelativeDay("2026-11-27", "2026-12-07")).toBe("10 days ago");
    expect(formatRelativeDay(null, "2026-12-07")).toBe("—");
  });

  it("takes today from Cairo's calendar, not the browser's", () => {
    // 23:30 UTC on 7 Dec is already 8 Dec in Cairo
    expect(cairoToday(new Date("2026-12-07T23:30:00Z"))).toBe("2026-12-08");
    expect(cairoToday(new Date("2026-12-07T21:30:00Z"))).toBe("2026-12-07");
  });
});

describe("cairoPlusHour", () => {
  it("is one hour later on Cairo's clock, across midnight too", () => {
    expect(cairoPlusHour(new Date("2026-12-09T09:30:00Z"))).toEqual({ due_on: "2026-12-09", due_time: "12:30" });
    expect(cairoPlusHour(new Date("2026-12-09T21:30:00Z"))).toEqual({ due_on: "2026-12-10", due_time: "00:30" }); // 23:30 in Cairo
  });
});

describe("formatLongDay", () => {
  it("writes the date line in English and in Arabic, with Western digits", () => {
    expect(formatLongDay("2026-12-17", "en")).toBe("Thu 17 Dec 2026");
    expect(formatLongDay("2026-12-17", "ar")).toBe("الخميس، 17 ديسمبر 2026");
    expect(formatLongDay("nope", "en")).toBe("—");
  });
});

describe("the language-aware day and relative text", () => {
  it("English is the existing text", () => {
    expect(formatDayIn("2026-12-02", "en")).toBe(formatDay("2026-12-02"));
    expect(formatInstantDayIn("2026-12-02T10:00:00Z", "en")).toBe("2 Dec 2026");
    expect(formatRelativeIn("2026-12-23T08:00:00Z", "2026-12-23T22:00:00Z", "en")).toBe("14 h ago");
  });

  it("Arabic: Arabic month, Latin digits, Egyptian relative words", () => {
    expect(formatDayIn("2026-12-02", "ar")).toBe("2 ديسمبر 2026");
    expect(formatInstantDayIn("2026-12-02T10:00:00Z", "ar")).toBe("2 ديسمبر 2026");
    expect(formatRelativeIn("2026-12-23T08:00:00Z", "2026-12-23T22:00:00Z", "ar")).toBe("من 14 ساعة");
    expect(formatRelativeIn("2026-12-23T21:59:50Z", "2026-12-23T22:00:00Z", "ar")).toBe("دلوقتي");
    expect(formatRelativeIn("2026-12-26T22:00:00Z", "2026-12-23T22:00:00Z", "ar")).toBe("بعد 3 أيام");
    const ago = (minutes: number) => formatRelativeIn(new Date(Date.UTC(2026, 11, 23) - minutes * 60_000).toISOString(), "2026-12-23T00:00:00Z", "ar");
    expect([1, 2, 5, 14].map(ago)).toEqual(["من دقيقة", "من دقيقتين", "من 5 دقايق", "من 14 دقيقة"]);
    expect([2, 5, 10, 11].map((hours) => ago(hours * 60))).toEqual(["من ساعتين", "من 5 ساعات", "من 10 ساعات", "من 11 ساعة"]);
    expect([2, 10, 11, 103].map((days) => ago(days * 1440))).toEqual(["من يومين", "من 10 أيام", "من 11 يوم", "من 103 أيام"]);
    expect(formatRelativeIn("2026-12-23T18:00:00Z", "2026-12-23T22:00:00Z", "ar")).toBe("من 4 ساعات");
    expect(formatRelativeIn("2026-12-23T21:58:00Z", "2026-12-23T22:00:00Z", "ar")).toBe("من دقيقتين");
    expect(formatDayIn(null, "ar")).toBe("—");
  });

  it("a month in both languages", () => {
    expect(formatMonthIn("2026-12", "en")).toBe("Dec 2026");
    expect(formatMonthIn("2026-12", "ar")).toBe("ديسمبر 2026");
    expect(formatMonthIn("2026-01", "ar")).toBe("يناير 2026");
    expect(formatMonthIn("nope", "ar")).toBe("—");
  });

  it("a day without its year, and a month's name alone, in both languages", () => {
    expect(formatDayShortIn("2026-12-05", "en")).toBe("5 Dec");
    expect(formatDayShortIn("2026-12-05", "ar")).toBe("5 ديسمبر");
    expect(formatMonthNameIn("2026-12", "en")).toBe("Dec");
    expect(formatMonthNameIn("2026-11", "ar")).toBe("نوفمبر");
    expect(formatMonthNameIn("x", "ar")).toBe("—");
  });
});

describe("formatFeedTimeIn", () => {
  const now = "2026-12-24T10:00:00Z"; // 12:00 in Cairo
  it("is the clock for today, Yesterday, then the day, on Cairo's calendar", () => {
    expect(formatFeedTimeIn("2026-12-24T07:12:00Z", now, "en")).toBe("09:12");
    expect(formatFeedTimeIn("2026-12-23T10:00:00Z", now, "en")).toBe("Yesterday");
    expect(formatFeedTimeIn("2026-12-04T10:00:00Z", now, "en")).toBe("4 Dec");
    expect(formatFeedTimeIn("2026-12-23T22:30:00Z", now, "en")).toBe("00:30"); // 00:30 Cairo on the 24th is still today
  });
  it("is Egyptian Arabic with Latin digits", () => {
    expect(formatFeedTimeIn("2026-12-23T10:00:00Z", now, "ar")).toBe("امبارح");
    expect(formatFeedTimeIn("2026-12-04T10:00:00Z", now, "ar")).toBe("4 ديسمبر");
    expect(formatFeedTimeIn("2026-12-24T07:12:00Z", now, "ar")).toBe("09:12");
  });
  it("adds the year for another year and says a dash for a bad value", () => {
    expect(formatFeedTimeIn("2025-12-04T10:00:00Z", now, "en")).toBe("4 Dec 2025");
    expect(formatFeedTimeIn("nope", now, "en")).toBe("—");
  });
});

describe("formatDaysAgoIn", () => {
  const now = new Date("2026-12-27T13:00:00Z"); // 15:00 in Cairo
  it.each([
    ["2026-12-27T12:59:40Z", "just now", "دلوقتي"], ["2026-12-27T12:57:00Z", "3 min ago", "من 3 دقايق"], ["2026-12-27T11:00:00Z", "2 h ago", "من ساعتين"],
    ["2026-12-26T21:00:00Z", "Yesterday", "امبارح"], ["2026-12-25T21:59:00Z", "2 days ago", "من يومين"], ["2026-12-24T09:00:00Z", "3 days ago", "من 3 أيام"], ["2026-12-10T09:00:00Z", "17 days ago", "من 17 يوم"],
  ])("%s", (value, en, ar) => {
    expect(formatDaysAgoIn(value, now, "en")).toBe(en);
    expect(formatDaysAgoIn(value, now, "ar")).toBe(ar);
  });
});
