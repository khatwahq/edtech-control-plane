import { describe, expect, it } from "vitest";

import { STATE_INFO } from "@/features/deployments/codes";

import { BOARD_AR } from "./designBoards";

const sources = import.meta.glob<string>(["../features/deployments/{DeploymentsPage,DeploymentsFrame,DeploymentsError,NewDeployment,DeployDialog,FirstGatedDialog,DeploymentPage,DeploymentDetails}.tsx", "../features/releases/{releaseState,pollErrors}.ts", "../features/releases/{ReleasesPage,ReleaseSheet,ReleaseChecks,ReleaseRebuilds}.tsx"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of the Deployments pages", () => {
  const all = Object.values(sources).join("\n");
  // every text between quotes that starts with a capital or a {value} and is passed to fill/tx, or names a label, a word or a reason
  const texts = new Set([...all.matchAll(/(?:\b(?:fill|tx)\(|\b(?:label|word|why): |\? |: |\?\? )"([A-Z{][^"]*)"/g)].map((match) => match[1]!));

  // fill(a ? "X" : "Y") and labels in arrays or records
  for (const match of all.matchAll(/(?:fill|tx)\([^"()]*\? "([^"]+)"/g)) texts.add(match[1]!);

  // the two stages keep their own names in Arabic
  for (const stage of ["Live", "UAT"]) texts.delete(stage);

  it("finds them", () => expect(texts.size).toBeGreaterThan(30));

  it.each([...texts, ...Object.values(STATE_INFO).map((state) => state.label)])("has Arabic for %s, with its values", (text) => {
    expect(BOARD_AR[text]).toBeTruthy();
    expect(places(BOARD_AR[text]!)).toEqual(places(text));
  });
});
