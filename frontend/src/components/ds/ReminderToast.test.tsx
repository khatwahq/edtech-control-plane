import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";

import { Provider } from "react-redux";

import { store } from "@/app/store";
import { PreferencesProvider } from "@/i18n";
import { Toaster } from "@/components/ui/toaster";

import { ReminderToastCard, type ReminderFollowUp } from "./ReminderToast";
import { reminderToastId, showReminderToast } from "./showReminderToast";

const FOLLOW_UP: ReminderFollowUp = { id: "f1", prospect: "p1", prospect_name: "Sample Prospect 04", title: "Call back about the offer", due_time: "11:16:00" };

const handlers = () => ({ onDone: vi.fn(), onSnooze: vi.fn(), onOpen: vi.fn() });

afterEach(() => { act(() => { toast.dismiss(); }); });

describe("the reminder toast", () => {
  it("has the eyebrow with a red dot and 'Due now' with the time in mono, the title, the lead and the three buttons", () => {
    render(<ReminderToastCard followUp={FOLLOW_UP} handlers={handlers()} dismiss={() => undefined} />);
    const card = screen.getByRole("status");
    expect(card).toHaveClass("w-[340px]", "rounded-xl", "border-line-panel", "shadow-float");
    expect(card.querySelector("[data-status=danger]")).not.toBeNull();
    expect(within(card).getByText("Due now")).toHaveClass("uppercase");
    const time = within(card).getByText("11:16");
    expect(time.tagName).toBe("BDI");
    expect(time).toHaveAttribute("dir", "ltr");
    expect(within(card).getByText("Call back about the offer")).toBeVisible();
    expect(within(card).getByText("Sample Prospect 04")).toBeVisible();
    const [done, snooze, open] = within(card).getAllByRole("button");
    expect([done, snooze, open].map((button) => button!.textContent)).toEqual(["Done", "Snooze 1 h", "Open lead"]);
    expect(done).toHaveClass("bg-action"); // the primary is black
    expect(snooze).toHaveClass("border-line-panel");
  });

  it("says 'Due today' without a time for a follow-up that has a day only", () => {
    render(<ReminderToastCard followUp={{ ...FOLLOW_UP, due_time: null }} handlers={handlers()} dismiss={() => undefined} />);
    expect(screen.getByText("Due today")).toBeVisible();
    expect(screen.queryByText("Due now")).toBeNull();
  });

  it("runs the handler of the button pressed and closes; Open lead closes without waiting", async () => {
    const dismiss = vi.fn();
    const on = handlers();
    render(<ReminderToastCard followUp={FOLLOW_UP} handlers={on} dismiss={dismiss} />);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(dismiss).toHaveBeenCalledTimes(1));
    expect(on.onDone).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Snooze 1 h" }));
    await waitFor(() => expect(dismiss).toHaveBeenCalledTimes(2));
    expect(on.onSnooze).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Open lead" }));
    expect(on.onOpen).toHaveBeenCalledTimes(1);
    expect(dismiss).toHaveBeenCalledTimes(3);
  });

  it("stays open when a handler answers false (the write was refused)", async () => {
    const dismiss = vi.fn();
    const on = { ...handlers(), onDone: vi.fn(async () => false) };
    render(<ReminderToastCard followUp={FOLLOW_UP} handlers={on} dismiss={dismiss} />);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(on.onDone).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole("button", { name: "Done" })).toBeEnabled());
    expect(dismiss).not.toHaveBeenCalled();
  });

  it("is shown by showReminderToast in the Toaster until closed, once per follow-up", async () => {
    render(<Toaster />);
    act(() => { showReminderToast(FOLLOW_UP, handlers()); });
    expect(await screen.findByText("Call back about the offer")).toBeVisible();
    act(() => { showReminderToast(FOLLOW_UP, handlers()); }); // the same id replaces it
    expect(screen.getAllByText("Call back about the offer")).toHaveLength(1);
    expect(reminderToastId("f1")).toBe("reminder-f1");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByText("Call back about the offer")).toBeNull());
  });

  it("speaks Arabic with the time still in LTR mono, and no Arabic digits", () => {
    vi.stubGlobal("navigator", { languages: ["ar"], language: "ar" });
    render(<Provider store={store}><PreferencesProvider><ReminderToastCard followUp={FOLLOW_UP} handlers={handlers()} dismiss={() => undefined} /></PreferencesProvider></Provider>);
    const card = screen.getByRole("status");
    expect(within(card).getByText("مستحق دلوقتي")).toBeVisible();
    expect(within(card).getByText("11:16").tagName).toBe("BDI");
    expect(within(card).getAllByRole("button").map((button) => button.textContent)).toEqual(["خلصت", "أجّلها ساعة", "افتح العميل المحتمل"]);
    expect(card.textContent).not.toMatch(/[٠-٩]/);
  });
});
