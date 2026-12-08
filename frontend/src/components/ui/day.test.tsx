import { render, screen } from "@testing-library/react";

import { Day } from "./day";

describe("Day", () => {
  it("writes a calendar day unambiguously, as a <time> with the day the server sent", () => {
    render(<Day value="2027-03-07" />);
    const day = screen.getByText("7 Mar 2027");
    expect(day.tagName).toBe("TIME");
    expect(day).toHaveAttribute("datetime", "2027-03-07");
    expect(day.textContent).not.toMatch(/\d+\/\d+\/\d+/);
  });

  it("keeps the same calendar day whatever the browser's time zone", () => {
    const before = process.env.TZ;
    try {
      for (const zone of ["America/Los_Angeles", "Pacific/Kiritimati"]) {
        process.env.TZ = zone;
        const { unmount } = render(<Day value="2027-01-01" />);
        expect(screen.getByText("1 Jan 2027")).toBeInTheDocument();
        unmount();
      }
    } finally {
      process.env.TZ = before;
    }
  });

  it("shows a dash for no day, and for a value that is not one", () => {
    const { container } = render(<><Day value={null} /><Day value="3/7/2027" /></>);
    expect(container).toHaveTextContent(/^——$/);
    expect(container.querySelector("time")).toBeNull();
  });
});
