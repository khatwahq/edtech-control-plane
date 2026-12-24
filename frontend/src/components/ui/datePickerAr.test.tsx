import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DatePicker } from "./date-picker";

// the panel in Arabic: Arabic month names, Latin digits (panel rule), as the dates on the pages
vi.mock("@/i18n", () => ({ useT: () => ({ language: "ar", dir: "rtl" }) }));

describe("DatePicker in Arabic", () => {
  it("shows the chosen day with an Arabic month and Latin digits, and the calendar names the month in Arabic", async () => {
    const user = userEvent.setup();
    render(<DatePicker value="2026-12-15" onChange={() => undefined} aria-label="التاريخ" />);
    const trigger = screen.getByRole("button", { name: "التاريخ" });
    expect(trigger).toHaveTextContent("ديسمبر");
    expect(trigger).toHaveTextContent("2026");
    expect(trigger.textContent).toMatch(/15/);
    expect(trigger.textContent).not.toMatch(/[٠-٩]/);
    await user.click(trigger);
    expect(await screen.findByRole("combobox", { name: /month|الشهر/i })).toHaveTextContent("ديسمبر");
    // the weekday header is one letter per column, so seven columns fit (the full names overlapped)
    const headers = document.querySelectorAll("th");
    expect(headers).toHaveLength(7);
    // the previous/next arrows mirror in a right-to-left page
    expect(document.querySelectorAll("button svg.rtl\\:rotate-180").length).toBeGreaterThanOrEqual(2);
    expect([...headers].every((cell) => (cell.textContent ?? "").length <= 2)).toBe(true);
  });
});
