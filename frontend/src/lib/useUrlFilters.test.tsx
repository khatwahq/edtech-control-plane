import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";

import { useUrlFilter } from "./useUrlFilters";

it("merges same-handler filter changes and removes defaults in one replacement", async () => {
  function Filters() {
    const [, setStatus] = useUrlFilter("status", "all");
    const [, setQuery] = useUrlFilter("q", "");
    return <button onClick={() => { setStatus("all"); setQuery("ann"); }}>Filter</button>;
  }
  const router = createMemoryRouter([{ path: "/", element: <Filters /> }], {
    initialEntries: ["/?status=invited&role=r1"],
  });
  render(<RouterProvider router={router} />);
  await userEvent.click(screen.getByText("Filter"));
  expect(router.state.location.search).toBe("?role=r1&q=ann");
  expect(router.state.historyAction).toBe("REPLACE");
});
