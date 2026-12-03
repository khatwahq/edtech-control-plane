import { replayListEdits, replayMapEdits, sameMembers } from "./merge";

describe("replaying an editor's changes on the current value", () => {
  it("keeps a grant another administrator added and does not restore one they removed", () => {
    const opened = { "users.view": "own", "roles.manage": "all" };
    const current = { "users.view": "own", "sessions.revoke": "all" }; // roles.manage removed, sessions.revoke added meanwhile
    const draft = { "users.view": "all", "roles.manage": "all" }; // this editor only widened users.view
    expect(replayMapEdits(current, opened, draft)).toEqual({ "users.view": "all", "sessions.revoke": "all" });
  });

  it("removes only what this editor removed", () => {
    expect(replayMapEdits({ a: 1, b: 2, c: 3 }, { a: 1, b: 2 }, { a: 1 })).toEqual({ a: 1, c: 3 });
  });

  it("keeps a role assigned meanwhile and applies this editor's additions and removals", () => {
    expect(replayListEdits(["tutor", "reader"], ["tutor"], ["support"])).toEqual(["reader", "support"]);
    expect(replayListEdits(["tutor"], ["tutor"], ["tutor"])).toEqual(["tutor"]);
  });

  it("compares lists as sets", () => {
    expect(sameMembers(["a", "b"], ["b", "a"])).toBe(true);
    expect(sameMembers(["a"], ["a", "b"])).toBe(false);
  });
});
