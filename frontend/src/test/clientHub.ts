import { screen, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

/** From the Clients list, opens a client's own page by its row, on `tab` when one is named. The answer reads the page's content only. */
export async function openClientHub(user: UserEvent, tab?: string | RegExp, name = "Client A") {
  await user.click(await screen.findByRole("link", { name }));
  await screen.findByRole("heading", { name, level: 1 });
  if (tab) await user.click(screen.getByRole("tab", { name: tab }));
  return within(screen.getByRole("main"));
}
