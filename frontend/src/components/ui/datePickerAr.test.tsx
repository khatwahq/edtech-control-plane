import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DatePicker } from "./date-picker";

let language: "en" | "ar" = "ar";
vi.mock("@/i18n", async (original) => ({ ...await original<object>(), useT: () => ({ language, dir: language === "ar" ? "rtl" : "ltr", t: (key: string) => key }) }));

const heads = () => [...document.querySelectorAll("thead th")];

describe("the date picker", () => {
  it("is Arabic in Arabic: the months, the weekdays from Saturday, the arrows and each day's name", async () => {
    language = "ar";
    const chosen = vi.fn();
    const user = userEvent.setup();
    render(<DatePicker value="2026-12-15" onChange={chosen} aria-label="التاريخ" />);
    await user.click(screen.getByRole("button", { name: "التاريخ" }));
    expect(await screen.findByRole("combobox", { name: "اختار الشهر" })).toHaveTextContent("ديسمبر");
    expect(screen.getByRole("combobox", { name: "اختار السنة" })).toHaveTextContent("2026");
    expect(heads().map((head) => head.textContent)).toEqual(["س", "ح", "ن", "ث", "ر", "خ", "ج"]);
    expect(heads().map((head) => head.getAttribute("aria-label"))).toEqual(["السبت", "الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة"]);
    // 1 December 2026 is a Tuesday: the fourth column of a week that begins on Saturday
    expect(document.querySelector('[data-day="2026-12-01"]')!.closest("tr")!.querySelectorAll("td")[3]).toContainElement(document.querySelector<HTMLElement>('button[data-day="2026-12-01"]'));
    expect(screen.getByRole("button", { name: "الثلاثاء، 15 ديسمبر 2026، مختار" })).toHaveTextContent("15");
    const calendar = within(screen.getByRole("dialog"));
    expect(document.querySelector(".rdp-root, [data-mode]")).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("dialog").textContent).not.toMatch(/[A-Za-z٠-٩]/);
    await user.click(calendar.getByRole("button", { name: "الشهر الجاي" }));
    expect(screen.getByRole("combobox", { name: "اختار الشهر" })).toHaveTextContent("يناير");
    await user.click(calendar.getByRole("button", { name: "الشهر اللي فات" }));
    await user.click(screen.getByRole("combobox", { name: "اختار الشهر" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual(["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]);
    await user.click(screen.getByRole("option", { name: "أكتوبر" }));
    await user.click(screen.getByRole("button", { name: /^السبت، 3 أكتوبر 2026/ }));
    expect(chosen).toHaveBeenCalledWith("2026-10-03");
  });

  it("keeps English as it was: the week from Sunday", async () => {
    language = "en";
    const user = userEvent.setup();
    render(<DatePicker value="2026-12-15" onChange={() => undefined} aria-label="Date" />);
    await user.click(screen.getByRole("button", { name: "Date" }));
    expect(await screen.findByRole("combobox", { name: /month/i })).toHaveTextContent("December");
    expect(heads().map((head) => head.textContent)).toEqual(["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]);
    expect(screen.getByRole("button", { name: "Go to the Previous Month" })).toBeVisible();
  });

  it("has the arrows beside the month and the year, never over them", async () => {
    language = "ar";
    const user = userEvent.setup();
    render(<DatePicker value="2026-09-15" onChange={() => undefined} aria-label="التاريخ" />);
    await user.click(screen.getByRole("button", { name: "التاريخ" }));
    const title = (await screen.findByRole("combobox", { name: "اختار الشهر" })).closest(".dropdowns")!.parentElement!;
    expect(title).toHaveClass("pe-[68px]"); // the two arrows' room, at the end of the line
    expect(screen.getByRole("button", { name: "الشهر الجاي" }).parentElement).toHaveClass("end-3");
  });
});
