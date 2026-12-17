import { render, screen } from "@testing-library/react";

import { PageHeader } from "./PageHeader";

describe("PageHeader", () => {
  it("is the large tinted banner with the title and the building image, in one variant only", () => {
    const { container } = render(<PageHeader title="Fleet status" />);
    const banner = screen.getByRole("heading", { name: "Fleet status", level: 2 }).closest("section");
    expect(banner).toHaveClass("h-32", "rounded-2xl", "bg-ui-tint-primary", "border-ui-line");
    expect(banner).not.toHaveAttribute("data-variant");
    expect(screen.getByRole("heading", { level: 2 })).toHaveClass("text-3xl", "text-ui-ink");
    // the building image is decorative: hidden from assistive technology, with an empty text alternative
    const image = container.querySelector("img")!;
    expect(image).toHaveAttribute("alt", "");
    expect(image).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelectorAll("section")).toHaveLength(1);
  });

  it("shows a one-line subtitle under the title only when a page gives one", () => {
    const { rerender } = render(<PageHeader title="Business numbers" subtitle="What this page shows" />);
    const banner = screen.getByRole("heading", { name: "Business numbers", level: 2 }).closest("section")!;
    expect(banner).toHaveTextContent("Business numbersWhat this page shows");
    expect(screen.getByText("What this page shows").tagName).toBe("P");
    // it grows to fit the subtitle on a narrow screen, where the picture is left out
    expect(banner).toHaveClass("h-32", "max-sm:h-auto", "max-sm:min-h-32");
    expect(banner.querySelector("img")).toHaveClass("max-sm:hidden");
    rerender(<PageHeader title="Business numbers" />);
    expect(screen.queryByText("What this page shows")).toBeNull();
  });
});
