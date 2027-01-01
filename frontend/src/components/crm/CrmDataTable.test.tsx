import { render, screen } from "@testing-library/react";

import { readSources } from "@/test/files";

import { CrmDataTable, type ColumnDef } from "./CrmDataTable";

type Row = { id: string; name: string };
const columns: ColumnDef<Row, unknown>[] = [{ id: "name", accessorKey: "name", meta: { label: "Name" }, header: "Name" }];

function renderTable(stickyFooter?: boolean) {
  return render(
    <CrmDataTable label="Things" noun="things" data={[{ id: "1", name: "One" }]} columns={columns} getRowId={(row) => row.id}
      loading={false} fetching={false} count={1} page={1} hasNext={false} hasPrevious={false} onPage={() => undefined}
      stickyFooter={stickyFooter} />,
  );
}

describe("CrmDataTable columns", () => {
  it("no page that uses the table centres or end-aligns a column: its headings are at the start", () => {
    const users = readSources([".tsx"]).filter(([path, text]) => !path.endsWith(".test.tsx") && /<CrmDataTable\b/.test(text));
    expect(users.length).toBeGreaterThan(0);
    const aligned = users.flatMap(([path, text]) => [...text.matchAll(/\bmeta: \{[^}]*\}/g)].map((match) => match[0])
      .filter((meta) => /text-(center|right|end)|className: [A-Z]/.test(meta)).map((meta) => `${path}: ${meta}`));
    expect(aligned).toEqual([]);
  });
});

describe("CrmDataTable footer", () => {
  it("sticks to the bottom of the window on a full page, as before", () => {
    renderTable();
    expect(screen.getByText("Showing 1 to 1 of 1 things").closest(".border-t")).toHaveClass("sticky", "bottom-1", "z-20");
  });

  it("sits below its rows when the table is inside a scrolling sheet", () => {
    renderTable(false);
    const footer = screen.getByText("Showing 1 to 1 of 1 things").closest(".border-t");
    expect(footer).not.toHaveClass("sticky");
    expect(footer).toHaveClass("border-t", "bg-white", "rounded-b-[8px]");
  });
});
