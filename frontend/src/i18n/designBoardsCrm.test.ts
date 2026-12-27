import { ACTIVITY_KIND_TEXT, CONVERT_REFUSAL_TEXT, CRM_REFUSAL_TEXT, OUTCOME_TEXT } from "@/features/crm/codes";
import { FEED_KINDS, FEED_PERIODS } from "@/features/crm/leads/feedViews";
import { LEAD_COLUMNS } from "@/features/crm/leads/leadColumns";
import { PRIORITY } from "@/features/crm/leads/leadLook";
import { LEAD_VIEWS } from "@/features/crm/leads/leadViews";
import { readSources } from "@/test/files";

import { BOARD_AR } from "./designBoards";

const missing = (texts: string[]) => texts.filter((text) => !Object.hasOwn(BOARD_AR, text));

describe("The leads in Arabic", () => {
  it("every sentence of the list, the lead's page and their forms has its Arabic", () => {
    const files = readSources([".tsx"]).filter(([path]) => (path.includes("features/crm/leads/") || /crm\/(ProspectForm|CrmActivityPage|SalesTodayPage|ProspectPage|PipelineDialogs|ConvertDialog)\.tsx$/.test(path)) && !path.includes(".test."));
    expect(files.length).toBeGreaterThan(5);
    const texts = files.flatMap(([, source]) => [...source.matchAll(/\b(?:tx|fill)\(((?:[^()"]|"(?:[^"\\]|\\.)*")*)/g)]
      .flatMap(([, inside]) => [...inside!.replace(/, \{.*$/s, "").replace(/===? "[^"]*"/g, "").matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!)));
    expect(missing([...new Set(texts)].filter((text) => /[A-Za-z]{2}/.test(text)))).toEqual([]);
  });

  it("so do the columns, the views, the priorities, the results and the refusals", () => {
    expect(missing([
      ...LEAD_COLUMNS.map(({ head }) => head), ...LEAD_VIEWS.map(({ name }) => name), ...Object.values(PRIORITY).map(({ text }) => text),
      ...Object.values(OUTCOME_TEXT), ...Object.values(CRM_REFUSAL_TEXT), ...Object.values(CONVERT_REFUSAL_TEXT), ...Object.values(ACTIVITY_KIND_TEXT),
      ...FEED_KINDS.map(({ name }) => name), ...FEED_PERIODS.map(({ name }) => name), "Overdue", "Today · section", "Never contacted", "Calls", "Answered · state", "WhatsApp", "Meetings", "Who", "Lead", "Kind", "What was said", "Stage change", "Calls today", "Leads contacted", "Calls this week", "Salesperson", "Follow-ups: done · overdue",
      "Call · control", "Show the email", "Calls", "Meetings", "Email shown", "Number shown", "Hide the email", "Follow-up moved.", "Snooze", "Snooze “{title}”", "Now due {day}.",
    ])).toEqual([]);
  });
});
