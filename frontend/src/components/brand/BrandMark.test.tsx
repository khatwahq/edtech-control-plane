import { render, screen } from "@testing-library/react";

import { PreferencesContext } from "@/i18n/context";
import { translate, usePreferences } from "@/i18n";

import { BrandMark } from "./BrandMark";

describe("BrandMark", () => {
  it("shows the wordmark with its English name", () => {
    render(<BrandMark />);
    const mark = screen.getByRole("img", { name: "Khatwa" });
    expect(mark.getAttribute("src")).toContain("khatwa-wordmark-carbon");
  });

  it("uses the Arabic wordmark name in the sidebar", () => {
    function Arabic({ children }: { children: React.ReactNode }) {
      const base = usePreferences();
      return (
        <PreferencesContext.Provider value={{ ...base, language: "ar", dir: "rtl", t: (key, params) => translate("ar", key, params) }}>
          {children}
        </PreferencesContext.Provider>
      );
    }
    render(<Arabic><BrandMark sidebar /></Arabic>);
    expect(screen.getByRole("img", { name: "خطوة" })).toHaveAttribute("src", expect.stringContaining("khatwa-wordmark-carbon"));
  });

  it("shows the k symbol alone, decorative, when the label is off (a collapsed sidebar, a narrow header)", () => {
    const { container } = render(<BrandMark showLabel={false} />);
    const symbol = container.querySelector("img");
    expect(symbol?.getAttribute("src")).toContain("khatwa-k-carbon");
    expect(symbol).toHaveAttribute("alt", "");
    expect(symbol).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("uses the sidebar sizes: the wordmark expanded, the symbol collapsed", () => {
    const { container, rerender } = render(<BrandMark sidebar />);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-wordmark-carbon");
    rerender(<BrandMark sidebar showLabel={false} />);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-k-carbon");
  });

  it("uses the white files on a coloured panel, for both the wordmark and the symbol", () => {
    const { container, rerender } = render(<BrandMark light />);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-wordmark-white");
    rerender(<BrandMark light showLabel={false} />);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-k-white");
  });

  it("picks the white files in the dark theme, by theme and not by a CSS filter", () => {
    function Dark({ children }: { children: React.ReactNode }) {
      const base = usePreferences();
      return <PreferencesContext.Provider value={{ ...base, theme: "dark" }}>{children}</PreferencesContext.Provider>;
    }
    const { container, rerender } = render(<Dark><BrandMark sidebar /></Dark>);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-wordmark-white");
    rerender(<Dark><BrandMark showLabel={false} /></Dark>);
    expect(container.querySelector("img")?.getAttribute("src")).toContain("khatwa-k-white");
  });

  it("never inverts the file with CSS", () => {
    const { container } = render(<BrandMark sidebar />);
    expect(container.querySelector("img")?.getAttribute("class")).not.toMatch(/invert|filter/);
  });
});
