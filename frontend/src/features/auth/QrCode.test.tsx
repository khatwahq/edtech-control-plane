import { render, screen } from "@testing-library/react";

import { QrCode } from "./QrCode";

describe("QrCode", () => {
  it("stays on white in dark mode, where bg-white is repainted as the panel colour", () => {
    render(<QrCode rows={["10", "01"]} label="code" />);
    const code = screen.getByRole("img", { name: "code" });
    expect(code).not.toHaveClass("bg-white");
    expect(code.querySelector("rect")).toHaveAttribute("fill", "white");
  });
});
