import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { RelativeDay, RelativeTime } from "./when";

describe("RelativeTime", () => {
  it("shows the relative time, and the exact Cairo time in a tooltip on keyboard focus", async () => {
    const user = userEvent.setup();
    render(<RelativeTime value="2026-12-07T12:50:00Z" now="2026-12-07T12:55:00Z" />);
    const time = screen.getByText("5 min ago");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2026-12-07T12:50:00Z");
    expect(screen.queryByRole("tooltip")).toBeNull();
    await user.tab();
    expect(time).toHaveFocus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("7 Dec 2026, 14:50 Cairo time");
  });

  it("shows the exact time on hover too", async () => {
    const user = userEvent.setup();
    render(<RelativeTime value="2026-12-07T10:00:00Z" now="2026-12-07T12:55:00Z" />);
    await user.hover(screen.getByText("3 h ago"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("7 Dec 2026, 12:00 Cairo time");
  });

  it("shows the fallback text for no value, and nothing focusable", () => {
    render(<><RelativeTime value={null} now="2026-12-07T12:55:00Z" /><RelativeTime value="" now="2026-12-07T12:55:00Z" empty="—" /></>);
    expect(screen.getByText("never").tagName).toBe("SPAN");
    expect(screen.getByText("—")).not.toHaveAttribute("tabindex");
  });

  it("shows '—' for a value that is not a date", () => {
    render(<RelativeTime value="later" now="2026-12-07T12:55:00Z" />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("RelativeDay", () => {
  it("shows a calendar day relative to today, with the exact day on focus", async () => {
    const user = userEvent.setup();
    render(<RelativeDay value="2026-12-20" today="2026-12-07" />);
    const day = screen.getByText("in 13 days");
    await user.tab();
    expect(day).toHaveFocus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("20 Dec 2026");
  });

  it("shows the fallback text for no day", () => {
    render(<RelativeDay value={null} empty="No numbers yet" />);
    expect(screen.getByText("No numbers yet")).toBeInTheDocument();
  });
});
