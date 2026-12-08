import { describe, expect, it } from "vitest";

import { fileStateLabel } from "./fileStateLabel";
import type { Deliveries, Delivery } from "./signerApi";

const server = (id: string) => ({ id, label: id }) as Deliveries["servers"][number];
const row = (serverId: string, state: Delivery["state"], result: string | null = null, at = "2026-12-08T10:00:00Z") =>
  ({ file: "f1", server: serverId, state, result, created_at: at }) as unknown as Delivery;
const deliveries = (servers: string[], results: Delivery[]): Deliveries => ({
  servers: servers.map(server),
  confirmed: null,
  results,
});

describe("the features file's label", () => {
  const file = { id: "f1", state: "delivered" } as const;

  it("reads Delivered only when every in-service server confirmed", () => {
    expect(fileStateLabel(file, deliveries(["a", "b"], [row("a", "confirmed"), row("b", "confirmed")]))).toBe("Delivered");
  });

  it("reads Partly delivered with counts when the servers are mixed", () => {
    const mixed = deliveries(["a", "b", "c"], [row("a", "refused", "below_floor"), row("b", "unknown")]);
    expect(fileStateLabel(file, mixed)).toBe("Partly delivered · 1 refused · 1 unknown · 1 not sent");
  });

  it("counts a confirmed server, a server that cannot receive yet, and only the newest attempt per server", () => {
    const mixed = deliveries(
      ["a", "b"],
      [
        row("a", "unknown", null, "2026-12-08T09:00:00Z"),
        row("a", "confirmed", null, "2026-12-08T10:00:00Z"),
        row("b", "refused", "server_cannot_receive_features"),
      ],
    );
    expect(fileStateLabel(file, mixed)).toBe("Partly delivered · 1 confirmed · 1 cannot receive yet");
  });

  it("keeps the other states' labels", () => {
    const none = deliveries(["a"], []);
    expect(fileStateLabel({ id: "f1", state: "signed" }, none)).toBe("Signed, not delivered");
    expect(fileStateLabel({ id: "f1", state: "confirmed" }, none)).toBe("Confirmed by the server");
    expect(fileStateLabel(file, undefined)).toBe("Delivered");
  });
});
