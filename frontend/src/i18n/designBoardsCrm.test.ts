import { ACTIVITY_KIND_TEXT, CRM_REFUSAL_TEXT, OUTCOME_TEXT } from "@/features/crm/codes";
import { LEAD_COLUMNS } from "@/features/crm/leads/leadColumns";
import { PRIORITY } from "@/features/crm/leads/leadLook";
import { LEAD_VIEWS } from "@/features/crm/leads/leadViews";
import { readSources } from "@/test/files";

import { BOARD_AR } from "./designBoards";

const missing = (texts: string[]) => texts.filter((text) => !Object.hasOwn(BOARD_AR, text));

describe("The leads in Arabic", () => {
  it("every sentence of the list, its menus and the lead's form has its Arabic", () => {
    const files = readSources([".tsx"]).filter(([path]) => (path.includes("features/crm/leads/") || path.endsWith("crm/ProspectForm.tsx")) && !path.includes(".test."));
    expect(files.length).toBeGreaterThan(5);
    const texts = files.flatMap(([, source]) => [...source.matchAll(/\b(?:tx|fill)\(((?:[^()"]|"(?:[^"\\]|\\.)*")*)/g)]
      .flatMap(([, inside]) => [...inside!.replace(/, \{.*$/s, "").replace(/===? "[^"]*"/g, "").matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!)));
    expect(missing([...new Set(texts)].filter((text) => /[A-Za-z]{2}/.test(text)))).toEqual([]);
  });

  it("so do the columns, the views, the priorities, the results and the refusals", () => {
    const { note, call, whatsapp, meeting, demo } = ACTIVITY_KIND_TEXT;
    expect(missing([
      ...LEAD_COLUMNS.map(({ head }) => head), ...LEAD_VIEWS.map(({ name }) => name), ...Object.values(PRIORITY).map(({ text }) => text),
      ...Object.values(OUTCOME_TEXT), ...Object.values(CRM_REFUSAL_TEXT), note!, call!, whatsapp!, meeting!, demo!,
    ])).toEqual([]);
  });
});
