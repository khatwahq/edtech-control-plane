import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";

import { useFilterSet } from "./useFilterSet";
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

it("keeps an earlier change when a handler from an older render writes after it", async () => {
  // A navigation renders in a transition, so the next event can run with the previous render's setters. The test calls
  // a setter captured before the first change landed: it must build on that change, not on the URL it was rendered with.
  const captured: ((value: string) => void)[] = [];
  function Filters() {
    const [, setRole] = useUrlFilter("role", "");
    const [, setQuery] = useUrlFilter("q", "");
    if (captured.length === 0) captured.push(setRole, setQuery);
    return null;
  }
  const router = createMemoryRouter([{ path: "/", element: <Filters /> }], { initialEntries: ["/?q=ann"] });
  render(<RouterProvider router={router} />);
  const [setRole, setQuery] = captured as [(value: string) => void, (value: string) => void];
  await act(async () => setRole("tutor"));
  expect(router.state.location.search).toBe("?q=ann&role=tutor");
  await act(async () => setQuery(""));
  expect(router.state.location.search).toBe("?role=tutor");
});

it("keeps a change made from one render when a handler from a later, still stale render writes next", async () => {
  // Choose a role (render 1 shows it), clear the search with a render-0 handler, then pick a status with a render-1
  // handler before the clear has rendered: the status write must build on the clear, not on render 1's query.
  type Setters = { role: (v: string) => void; query: (v: string) => void; status: (v: string) => void };
  const renders: Setters[] = [];
  function Filters() {
    const [, role] = useUrlFilter("role", "");
    const [, query] = useUrlFilter("q", "");
    const [, status] = useUrlFilter("status", "all");
    renders.push({ role, query, status });
    return null;
  }
  const router = createMemoryRouter([{ path: "/", element: <Filters /> }], { initialEntries: ["/?status=invited&q=ann"] });
  render(<RouterProvider router={router} />);
  const first = renders.at(-1)!;
  await act(async () => first.role("tutor"));
  const second = renders.at(-1)!;
  expect(second).not.toBe(first);
  await act(async () => {
    first.query("");
    await Promise.resolve();
    second.status("all");
  });
  expect(router.state.location.search).toBe("?role=tutor");
});

it("starts from the new URL after a navigation from elsewhere", async () => {
  let setRole: (value: string) => void = () => {};
  function Filters() {
    [, setRole] = useUrlFilter("role", "");
    return null;
  }
  const router = createMemoryRouter([{ path: "/", element: <Filters /> }], { initialEntries: ["/?q=ann"] });
  render(<RouterProvider router={router} />);
  await act(async () => router.navigate("/?status=active"));
  await act(async () => setRole("tutor"));
  expect(router.state.location.search).toBe("?status=active&role=tutor");
});

it("builds on a filter-set write that has not rendered yet", async () => {
  // A list page writes its search through useFilterSet and its tab through useUrlFilter: a tab chosen straight after
  // applying a search must keep the search.
  let apply: (next: { search?: string }) => void = () => {};
  let setStage: (value: string) => void = () => {};
  function Filters() {
    ({ apply } = useFilterSet(["search"] as const));
    [, setStage] = useUrlFilter("stage", "all");
    return null;
  }
  const router = createMemoryRouter([{ path: "/", element: <Filters /> }], { initialEntries: ["/?page=2"] });
  render(<RouterProvider router={router} />);
  await act(async () => {
    apply({ search: "Client A" });
    setStage("live");
  });
  expect(router.state.location.search).toBe("?search=Client+A&stage=live");
});
