import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { choiceControl } from "@/lib/choiceControl";

import { Button } from "./button";
import { ChoiceField } from "./choice-field";
import { FormField, TextControl } from "./form-field";
import { SearchableSelect, type ChoiceOption } from "./searchable-select";
import { SegmentedControl } from "./segmented-control";
import { StatusBadge } from "./status-badge";

const many = (n: number): ChoiceOption[] => Array.from({ length: n }, (_, i) => ({ value: `v${i}`, label: `Item ${i}` }));

describe("choiceControl: the number of options decides", () => {
  it.each([[2, "switch"], [3, "segmented"], [4, "segmented"], [5, "select"], [20, "select"], [21, "search"]])("%i options -> %s", (count, control) => {
    expect(choiceControl(count)).toBe(control);
  });
  it("refuses one option (a single allowed value is a badge)", () => {
    expect(() => choiceControl(1)).toThrow();
  });
});

describe("StatusBadge", () => {
  it("is 20 px tall with a dot, a word, and a mono left-to-right variant", () => {
    render(<><StatusBadge tone="ok" dot>Healthy</StatusBadge><StatusBadge mono locked>v1.3.1</StatusBadge></>);
    const ok = screen.getByText("Healthy");
    expect(ok).toHaveClass("h-5", "bg-ok-tint", "text-ok-text");
    expect(ok.querySelector("[aria-hidden]")).not.toBeNull();
    expect(screen.getByText("v1.3.1")).toHaveClass("font-mono");
  });
});

describe("SegmentedControl", () => {
  function Harness() {
    const [value, setValue] = useState("a");
    return <SegmentedControl label="Stage" value={value} onValueChange={setValue}
      options={[{ value: "a", label: "A" }, { value: "b", label: "B", locked: true, lockedReason: "after first deploy" }, { value: "c", label: "C" }]} />;
  }
  it("is a radio group, skips a locked option with the arrow keys and ignores a click on it", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("radiogroup", { name: "Stage" })).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /B/ }));
    expect(screen.getByRole("radio", { name: "A" })).toBeChecked();
    screen.getByRole("radio", { name: "A" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "C" })).toBeChecked();
    expect(screen.getByRole("radio", { name: /B/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("after first deploy")).toHaveClass("sr-only");
  });
});

describe("SearchableSelect", () => {
  function Harness({ options }: { options: ChoiceOption[] }) {
    const [value, setValue] = useState("");
    return <SearchableSelect label="Region" placeholder="Choose a region" searchLabel="Search regions" noMatches="Nothing matches." search value={value} onValueChange={setValue} options={options} />;
  }
  it("filters by typing, picks with Enter and shows the chosen label with a check mark", async () => {
    const user = userEvent.setup();
    render(<Harness options={many(10)} />);
    await user.click(screen.getByRole("combobox", { name: "Region" }));
    await user.type(screen.getByRole("searchbox"), "Item 7");
    expect(screen.getAllByRole("option")).toHaveLength(1);
    await user.keyboard("{Enter}");
    expect(screen.getByRole("combobox", { name: "Region" })).toHaveTextContent("Item 7");
  });
  it("says so when nothing matches, and a locked option cannot be chosen", async () => {
    const user = userEvent.setup();
    render(<Harness options={[{ value: "a", label: "Alpha" }, { value: "l", label: "Live", locked: true, lockedReason: "after first deploy" }]} />);
    await user.click(screen.getByRole("combobox"));
    await user.click(screen.getByRole("option", { name: /Live/ }));
    expect(screen.getByRole("combobox")).toHaveTextContent("Choose a region");
    await user.type(screen.getByRole("searchbox"), "zzz");
    expect(screen.getByText("Nothing matches.")).toBeInTheDocument();
  });
  it("a disabled select says what it is waiting for", () => {
    render(<SearchableSelect label="Plan" placeholder="Choose a plan" value="" onValueChange={() => undefined} options={many(3)} disabled disabledHint="Choose a provider first" />);
    expect(screen.getByRole("combobox", { name: "Plan" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Choose a provider first");
  });
});

describe("ChoiceField", () => {
  it("draws 3 options segmented, 6 as a select", () => {
    const { rerender } = render(<ChoiceField value="v0" onValueChange={() => undefined} options={many(3)} label="Pick" placeholder="-" />);
    expect(screen.getByRole("radiogroup", { name: "Pick" })).toBeInTheDocument();
    rerender(<ChoiceField value="v0" onValueChange={() => undefined} options={many(6)} label="Pick" placeholder="-" />);
    expect(screen.getByRole("combobox", { name: "Pick" })).toBeInTheDocument();
  });
});

describe("FormField", () => {
  it("names the control by its label and lets the error replace the help", () => {
    const { rerender } = render(<FormField label="Address" help="Help text"><TextControl /></FormField>);
    expect(screen.getByRole("textbox", { name: "Address" })).toHaveAccessibleDescription("Help text");
    rerender(<FormField label="Address" help="Help text" error="Does not answer"><TextControl /></FormField>);
    expect(screen.getByRole("textbox", { name: "Address" })).toHaveAccessibleDescription("Does not answer");
    expect(screen.getByRole("textbox", { name: "Address" })).toBeInvalid();
    expect(screen.queryByText("Help text")).toBeNull();
  });
});

describe("Button loading and danger-confirm", () => {
  it("is busy, disabled and keeps its label while loading; danger confirm is the red fill", () => {
    render(<><Button loading>Save</Button><Button variant="dangerConfirm">Abandon</Button></>);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Abandon" })).toHaveClass("bg-bad-fill");
  });
});
