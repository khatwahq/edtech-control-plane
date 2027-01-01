import { describe, expect, it } from "vitest";

import type { Deployment, DeploymentStep } from "./deploymentsApi";
import { plainSteps, tookText } from "./progress";

const step = (name: string, status = "ok"): DeploymentStep => ({ phase: "run", seq: 0, step: name, status, exit_status: 0, duration_ms: 1 });
const row = (fields: Partial<Deployment>) => ({ state: "running", kind: "update", steps: [], ...fields }) as Deployment;
const read = (fields: Partial<Deployment>) => plainSteps(row(fields)).map((one) => `${one.id}:${one.status}`).join(" ");

describe("the four plain steps", () => {
  it("wait while the run is queued", () => expect(read({ state: "queued" })).toBe("copy:later ready:later update:later check:later"));
  it("start with the safety copy", () => expect(read({ steps: [step("preflight"), step("images")] })).toBe("copy:now ready:later update:later check:later"));
  it("move on with what the server reported", () => {
    expect(read({ steps: [step("backup")] })).toBe("copy:done ready:now update:later check:later");
    expect(read({ steps: [step("backup"), step("features_gate")] })).toBe("copy:done ready:done update:now check:later");
    expect(read({ steps: [step("backup"), step("migrate"), step("switch")] })).toBe("copy:done ready:done update:done check:now");
  });
  it("do not move on a step that failed", () => expect(read({ steps: [step("backup", "failed")] })).toBe("copy:now ready:later update:later check:later"));
  it("leave the last one open until the panel verified it", () => expect(read({ state: "verifying", steps: [step("backup"), step("switch"), step("verify")] })).toBe("copy:done ready:done update:done check:now"));
  it("claim no safety copy where none was taken", () => {
    expect(read({ kind: "first", steps: [step("preflight")] })).toBe("ready:now update:later check:later");
    expect(read({ steps: [step("backup", "skipped"), step("switch")] })).toBe("ready:done update:done check:now");
  });
});

describe("how long it took", () => {
  const took = (seconds: number, language: "en" | "ar") => tookText({ started_at: "2026-12-08T10:00:00Z", finished_at: new Date(Date.UTC(2026, 11, 8, 10, 0, seconds)).toISOString() }, language);
  it.each([[102, "1 min 42 s", "دقيقة و42 ثانية"], [70, "1 min 10 s", "دقيقة و10 ثواني"], [120, "2 min", "دقيقتين"], [2, "2 s", "ثانيتين"], [660, "11 min", "11 دقيقة"], [0, "", ""]] as const)("%i seconds", (seconds, en, ar) => {
    expect(took(seconds, "en")).toBe(en);
    expect(took(seconds, "ar")).toBe(ar);
  });
  it("is empty when it is not known", () => expect(tookText({ started_at: null, finished_at: "2026-12-08T10:00:00Z" }, "en")).toBe(""));
});
