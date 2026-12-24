import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { PreferencesContext } from "@/i18n/context";
import { translate, usePreferences } from "@/i18n";
import { DEFAULT_CHOICE, type PeriodChoice, type PeriodName } from "@/lib/period";
import { chooseDay, chooseOption, optionsOf } from "@/test/api";

import { PeriodFilter } from "./period-filter";

function Harness({ only, defaultLabel, seen, start = DEFAULT_CHOICE }: {
  only?: readonly PeriodName[]; defaultLabel?: string; seen: PeriodChoice[]; start?: PeriodChoice;
}) {
  const [value, setValue] = useState(start);
  return <PeriodFilter value={value} only={only} defaultLabel={defaultLabel} onChange={(next) => { seen.push(next); setValue(next); }} />;
}

function Arabic({ children }: { children: React.ReactNode }) {
  const base = usePreferences();
  return (
    <PreferencesContext.Provider value={{ ...base, language: "ar", dir: "rtl", t: (key, params) => translate("ar", key, params) }}>
      {children}
    </PreferencesContext.Provider>
  );
}

describe("PeriodFilter", () => {
  it("offers the page's window first, then every period in order", async () => {
    const user = userEvent.setup();
    render(<Harness seen={[]} defaultLabel="Last 12 months" />);
    const select = screen.getByRole("combobox", { name: "Period" });
    expect(select).toHaveTextContent("Last 12 months");
    expect((await optionsOf(user, select)).map((o) => o.name)).toEqual(
      ["Last 12 months", "7 days", "30 days", "This month", "Last month", "This year", "Custom", "Lifetime"],
    );
  });

  it("offers only what the page's endpoint answers", async () => {
    const user = userEvent.setup();
    render(<Harness seen={[]} only={["30d", "this_month", "lifetime"]} start={{ name: "30d", from: "", to: "" }} />);
    expect((await optionsOf(user, screen.getByRole("combobox", { name: "Period" }))).map((o) => o.name)).toEqual(["30 days", "This month", "Lifetime"]);
  });

  it.each([
    ["7 days", "7d"], ["30 days", "30d"], ["This month", "this_month"], ["Last month", "last_month"],
    ["This year", "this_year"], ["Lifetime", "lifetime"], ["Custom", "custom"],
  ])("choosing %s gives %s", async (label, name) => {
    const user = userEvent.setup();
    const seen: PeriodChoice[] = [];
    render(<Harness seen={seen} />);
    await chooseOption(user, screen.getByRole("combobox", { name: "Period" }), label);
    expect(seen.at(-1)?.name).toBe(name);
    // the two day pickers show for a custom range only
    expect(screen.queryByRole("button", { name: "From" }) !== null).toBe(name === "custom");
  });

  it("a custom range takes two days through the date pickers and says when they do not fit", async () => {
    const user = userEvent.setup();
    const seen: PeriodChoice[] = [];
    render(<Harness seen={seen} start={{ name: "custom", from: "", to: "" }} />);
    await user.click(screen.getByRole("button", { name: "From" }));
    await chooseDay(user, "2026-03-10");
    await user.click(screen.getByRole("button", { name: "To" }));
    await chooseDay(user, "2026-03-05");
    expect(seen.at(-1)).toEqual({ name: "custom", from: "2026-03-10", to: "2026-03-05" });
    expect(screen.getByRole("alert")).toHaveTextContent("Pick two days");
    expect(screen.getByRole("button", { name: "From" })).toHaveTextContent("Tue 10 Mar 2026");
  });

  it("speaks warm Egyptian Arabic with Latin digits", async () => {
    const user = userEvent.setup();
    render(<Arabic><Harness seen={[]} defaultLabel="آخر 12 شهر" start={{ name: "custom", from: "2026-03-10", to: "2026-03-12" }} /></Arabic>);
    const select = screen.getByRole("combobox", { name: "الفترة" });
    expect((await optionsOf(user, select)).map((o) => o.name)).toEqual(
      ["آخر 12 شهر", "7 أيام", "30 يوم", "الشهر ده", "الشهر اللي فات", "السنة دي", "مخصص", "مدى الحياة"],
    );
    expect(select).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("button", { name: "من" })).toHaveTextContent("الثلاثاء، 10 مارس 2026");
    expect(screen.getByRole("button", { name: "لحد" })).toHaveTextContent("الخميس، 12 مارس 2026");
  });
});
