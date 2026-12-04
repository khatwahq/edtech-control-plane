import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { ListToolbar } from "./ListToolbar";

/** A page whose URL catches up with a search only when the test says so, as a slow render does. */
function Page({ sent }: { sent: string[] }) {
  const [value, setValue] = useState("");
  (Page as unknown as { catchUp: (next: string) => void }).catchUp = setValue;
  return <ListToolbar value={value} onSearch={(next) => { sent.push(next); }} aria-label="Search" placeholder="" filter={null} />;
}
const catchUp = (next: string) => (Page as unknown as { catchUp: (next: string) => void }).catchUp(next);

const pause = (ms: number) => act(() => new Promise((resolve) => setTimeout(resolve, ms)));

it("keeps what was typed while its own search was still rendering", async () => {
  const user = userEvent.setup();
  const sent: string[] = [];
  render(<Page sent={sent} />);
  const box = screen.getByRole("searchbox", { name: "Search" });
  await user.type(box, "w");
  await waitFor(() => expect(sent).toEqual(["w"]));
  await user.type(box, "e"); // typed before the page shows "w"
  act(() => catchUp("w"));
  expect(box).toHaveValue("we");
  await user.type(box, "b");
  await waitFor(() => expect(sent).toEqual(["w", "web"]));
});

it("takes a change made elsewhere and drops the search still waiting", async () => {
  const user = userEvent.setup();
  const sent: string[] = [];
  render(<Page sent={sent} />);
  const box = screen.getByRole("searchbox", { name: "Search" });
  await user.type(box, "ann");
  act(() => catchUp("lee")); // Back, or a link, before the debounce ran
  expect(box).toHaveValue("lee");
  await pause(450);
  expect(sent).toEqual([]);
});
