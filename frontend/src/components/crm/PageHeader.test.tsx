import { render, screen } from "@testing-library/react";

import { PageHeader } from "./PageHeader";

describe("PageHeader", () => {
  it("is the large gradient banner with the title and the building image, in one variant only", () => {
    const { container } = render(<PageHeader title="Fleet status" />);
    const banner = screen.getByRole("heading", { name: "Fleet status", level: 2 }).closest("section");
    expect(banner).toHaveClass("h-32", "rounded-[20px]", "bg-gradient-to-r", "from-primary");
    expect(banner).not.toHaveAttribute("data-variant");
    expect(screen.getByRole("heading", { level: 2 })).toHaveClass("text-3xl");
    // the building image is decorative: hidden from assistive technology, with an empty text alternative
    const image = container.querySelector("img")!;
    expect(image).toHaveAttribute("alt", "");
    expect(image).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelectorAll("section")).toHaveLength(1);
  });
});
