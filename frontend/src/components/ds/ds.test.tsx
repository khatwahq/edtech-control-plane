import { act, render, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { Button } from "@/components/ui/button";

import { Dot } from "./Dot";
import { FleetSquares } from "./FleetSquares";
import { Kbd } from "./Kbd";
import { KpiStrip } from "./KpiStrip";
import { ListRow, ListRows } from "./ListRow";
import { Num } from "./Num";
import { SectionHeader } from "./SectionHeader";
import { SegmentedProgress } from "./SegmentedProgress";
import { Tag } from "./Tag";
import { ToastCard } from "./Toast";
import { useListKeys } from "./useListKeys";

describe("Button", () => {
  it("is 28 px tall with the primary black, secondary white and ghost text-only looks, and a 36 px page size", () => {
    render(<>
      <Button>Primary</Button>
      <Button variant="secondary">Secondary</Button>
      <Button variant="ghost">Ghost</Button>
      <Button size="page">Page</Button>
    </>);
    const primary = screen.getByRole("button", { name: "Primary" });
    expect(primary).toHaveClass("h-7", "rounded-md", "bg-action", "text-action-foreground", "text-btn", "font-medium");
    expect(screen.getByRole("button", { name: "Secondary" })).toHaveClass("h-7", "border", "border-line-panel", "bg-surface", "text-t2");
    const ghost = screen.getByRole("button", { name: "Ghost" });
    expect(ghost).toHaveClass("h-7", "text-t2");
    expect(ghost.className).not.toMatch(/\bbg-(?!soft)/);
    expect(screen.getByRole("button", { name: "Page" })).toHaveClass("h-9");
  });
});

describe("the small pieces", () => {
  it("Kbd is a mono key hint, Tag a neutral 20 px chip", () => {
    render(<><Kbd>⌘K</Kbd><Tag>Follow-up</Tag></>);
    expect(screen.getByText("⌘K").tagName).toBe("KBD");
    expect(screen.getByText("⌘K")).toHaveClass("font-mono", "rounded-sm", "border-line-panel");
    expect(screen.getByText("Follow-up")).toHaveClass("h-5", "rounded-sm", "bg-soft", "border-line", "text-t2");
  });

  it("Dot is a 7 px status dot, named only when it stands alone", () => {
    render(<><Dot status="danger" label="Overdue" /><Dot status="success" /></>);
    const named = screen.getByRole("img", { name: "Overdue" });
    expect(named).toHaveClass("size-[7px]", "rounded-full", "bg-danger");
    expect(document.querySelector("[data-status=success]")).toHaveAttribute("aria-hidden", "true");
  });

  it("Num isolates a number left-to-right in the mono face", () => {
    render(<Num>11:16</Num>);
    const number = screen.getByText("11:16");
    expect(number.tagName).toBe("BDI");
    expect(number).toHaveAttribute("dir", "ltr");
    expect(number).toHaveClass("tabular-nums");
  });

  it("SegmentedProgress draws 10 segments, the filled ones blue", () => {
    render(<SegmentedProgress value={3} label="Onboarding" />);
    const bar = screen.getByRole("progressbar", { name: "Onboarding" });
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar).toHaveAttribute("aria-valuemax", "10");
    const segments = [...bar.children];
    expect(segments).toHaveLength(10);
    expect(segments.filter((segment) => segment.classList.contains("bg-primary"))).toHaveLength(3);
    expect(segments[9]).toHaveClass("bg-line", "h-1");
  });

  it("FleetSquares draws one 18 px square per server, coloured by its status", () => {
    render(<FleetSquares statusLabel={(status) => `is ${status}`} servers={[
      { id: "a", name: "alpha", status: "success" }, { id: "b", name: "beta", status: "danger" },
    ]} />);
    const squares = screen.getAllByRole("listitem");
    expect(squares).toHaveLength(2);
    expect(squares[0]).toHaveClass("size-[18px]", "rounded-sm", "bg-success");
    expect(squares[1]).toHaveAttribute("aria-label", "beta: is danger");
  });

  it("SectionHeader shows the count and the filters, the active one in t1/500", async () => {
    const user = userEvent.setup();
    function Section() {
      const [active, setActive] = useState("all");
      return <SectionHeader title="Needs you" count={6} active={active} onFilter={setActive} filters={[{ key: "all", label: "All" }, { key: "money", label: "Money" }]} />;
    }
    render(<Section />);
    expect(screen.getByRole("heading", { name: "Needs you" })).toHaveClass("text-section", "font-semibold");
    expect(screen.getByText("6").tagName).toBe("BDI");
    expect(screen.getByRole("button", { name: "All" })).toHaveClass("font-medium", "text-t1");
    await user.click(screen.getByRole("button", { name: "Money" }));
    expect(screen.getByRole("button", { name: "Money" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "false");
  });

  it("KpiStrip has a label, a 30 px value and a coloured subline for each figure, in lines not a box", () => {
    const { container } = render(<KpiStrip items={[
      { label: "Follow-ups due", value: 5, subline: "2 overdue", tone: "danger" },
      { label: "Servers up", value: "7 / 7", subline: "All reporting", tone: "success" },
    ]} />);
    expect(container.firstElementChild).toHaveClass("border-y", "border-line", "sm:grid-cols-[repeat(4,minmax(0,1fr))]");
    expect(container.firstElementChild?.className).not.toMatch(/\bshadow|\brounded|\bbg-/);
    expect(screen.getByText("5").parentElement).toHaveClass("text-kpi", "font-semibold");
    expect(screen.getByText("2 overdue")).toHaveClass("text-danger", "text-meta");
    expect(screen.getByText("All reporting")).toHaveClass("text-positive");
  });

  it("ToastCard is 340 px wide, radius 12, with the eyebrow, title, meta and buttons", () => {
    render(<ToastCard eyebrow="Due now" status="danger" time="11:16" title="Call back" meta="Sample" actions={<Button>Done</Button>} />);
    const toast = screen.getByRole("status");
    expect(toast).toHaveClass("w-[340px]", "rounded-xl", "border-line-panel", "shadow-float");
    expect(within(toast).getByText("Due now", { exact: false })).toHaveClass("text-eyebrow", "tracking-eyebrow");
    expect(within(toast).getByText("11:16").tagName).toBe("BDI");
    expect(within(toast).getByText("Sample")).toHaveClass("text-meta");
    expect(within(toast).getByRole("button", { name: "Done" })).toBeInTheDocument();
  });
});

describe("ListRow", () => {
  it("is the 64 px time | dot | tag, title and meta | actions grid with the hover and selected tint", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    const act = vi.fn();
    render(<ListRows label="Needs you">
      <ListRow time="11:16" status="danger" statusLabel="Overdue" tag="Follow-up" title="Call back" meta="Sample" selected onOpen={open}
        actions={<Button onClick={act}>Call</Button>} />
    </ListRows>);
    const row = screen.getByRole("listitem");
    expect(row).toHaveClass("grid-cols-[64px_14px_minmax(0,1fr)_auto]", "rounded-lg", "px-4", "py-[13px]", "bg-brand-soft", "hover:bg-brand-soft");
    expect(row.className).not.toMatch(/\bborder/);
    expect(within(row).getByText("11:16").tagName).toBe("BDI");
    expect(within(row).getByRole("img", { name: "Overdue" })).toBeInTheDocument();
    expect(within(row).getByText("Follow-up")).toHaveClass("h-5");
    expect(within(row).getByText("Call back")).toHaveClass("text-row", "font-medium");
    await user.click(within(row).getByRole("button", { name: "Call" }));
    expect(act).toHaveBeenCalledTimes(1);
    expect(open).not.toHaveBeenCalled(); // a button in the actions does not also open the row
    await user.click(within(row).getByText("Call back"));
    expect(open).toHaveBeenCalledTimes(1);
  });
});

describe("useListKeys", () => {
  function List({ onOpen }: { onOpen: (index: number) => void }) {
    const { active, rowProps } = useListKeys({ count: 3, onOpen });
    return (<div>
      <p data-testid="active">{active}</p>
      <input aria-label="search" />
      {[0, 1, 2].map((index) => <ListRow key={index} status="neutral" title={`Row ${index}`} {...rowProps(index)} />)}
    </div>);
  }

  it("moves with J and K, stops at both ends, and opens the row in focus with Enter", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    render(<List onOpen={open} />);
    await user.keyboard("{Enter}");
    expect(open).not.toHaveBeenCalled(); // no row in focus yet
    await user.keyboard("j");
    expect(screen.getByTestId("active")).toHaveTextContent("0");
    await user.keyboard("jjj");
    expect(screen.getByTestId("active")).toHaveTextContent("2");
    await user.keyboard("k");
    expect(screen.getByTestId("active")).toHaveTextContent("1");
    expect(screen.getAllByRole("listitem")[1]).toHaveAttribute("data-selected", "true");
    await user.keyboard("{Enter}");
    expect(open).toHaveBeenCalledWith(1);
    await user.keyboard("kkkk");
    expect(screen.getByTestId("active")).toHaveTextContent("0");
  });

  it("stands aside while someone types in a field or holds a modifier key", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    render(<List onOpen={open} />);
    await user.click(screen.getByLabelText("search"));
    await user.keyboard("jjk");
    expect(screen.getByTestId("active")).toHaveTextContent("-1");
    await user.click(document.body);
    await user.keyboard("{Control>}j{/Control}");
    expect(screen.getByTestId("active")).toHaveTextContent("-1");
  });

  it("does nothing for an empty list", () => {
    const { result } = renderHook(() => useListKeys({ count: 0 }));
    act(() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })));
    expect(result.current.active).toBe(-1);
  });
});
