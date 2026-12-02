import { render, screen } from "@testing-library/react";

import { PRODUCT_LABEL } from "@/lib/brand";

import { BrandMark } from "./BrandMark";

describe("BrandMark", () => {
  it("shows the label from the single constant", () => {
    render(<BrandMark />);
    expect(screen.getByText(PRODUCT_LABEL)).toBeInTheDocument();
    expect(PRODUCT_LABEL).toBe("Khatwa Control");
  });

  it("keeps the symbol decorative, so the text is the accessible name", () => {
    const { container } = render(<BrandMark />);
    const symbol = container.querySelector("img");
    expect(symbol).toHaveAttribute("alt", "");
    expect(symbol).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("img")).toBeNull();
  });
});
