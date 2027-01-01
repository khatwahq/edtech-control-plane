import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SelectField } from "./select-field";

const NAME = "Sample International Academy for Languages and Sciences";
const draw = (label = NAME) => render(<SelectField aria-label="Client" value="c1" onValueChange={() => undefined} options={[{ value: "c1", label }]} />);

describe("a long name in the shared select", () => {
  afterEach(() => vi.restoreAllMocks());

  it("reads in its own direction and ends in dots, so an English name keeps its start on the Arabic panel", () => {
    draw();
    const box = screen.getByRole("combobox", { name: "Client" });
    expect(screen.getByText(NAME, { selector: "[role=combobox] > span" })).toHaveAttribute("dir", "auto");
    expect(box).toHaveClass("[&>span:first-child]:truncate", "[&>span:first-child]:min-w-0");
  });

  it("shows the whole name on hover only while it is cut", () => {
    draw();
    const box = screen.getByRole("combobox", { name: "Client" });
    fireEvent.pointerEnter(box);
    expect(box.title).toBe("");
    // the test browser has no layout: say that the name is wider than its place
    vi.spyOn(Element.prototype, "scrollWidth", "get").mockReturnValue(400);
    vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(120);
    (box.firstElementChild as HTMLElement).style.textOverflow = "ellipsis";
    fireEvent.pointerEnter(box);
    expect(box.title).toBe(NAME);
    expect(box).toHaveAccessibleName("Client");
  });
});
