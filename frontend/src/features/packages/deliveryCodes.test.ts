import { readFrontendFile } from "@/test/files";

import { DELIVERY_TEXT, deliveryText } from "./refusals";

/** The codes a features delivery ends with, read from the backend (CI checks out the whole repository). */
const DELIVERY = readFrontendFile("../backend/deployments/delivery.py");
const MODELS = readFrontendFile("../backend/deployments/models.py");
const PRECHECKS = readFrontendFile("../backend/deployments/prechecks.py");
const REMOTE = readFrontendFile("../backend/remote/services.py");
const TRANSPORT = readFrontendFile("../backend/remote/transport.py");

/** Codes remote.services refuses with for a deploy or a prepare only (a features install never reaches them). */
const NOT_A_DELIVERY = [
  "client_changed",
  "invalid_mode",
  "invalid_password",
  "invalid_version",
  "release_json_mismatch",
  "release_not_deployable",
  "release_not_found",
];

function codes(text: string, pattern: RegExp): string[] {
  return [...text.matchAll(pattern)].map((match) => match[1]!);
}

function body(text: string, name: string): string {
  const start = text.indexOf(`def ${name}(`);
  expect(start).toBeGreaterThan(-1);
  const end = text.indexOf("\ndef ", start + 1);
  return text.slice(start, end === -1 ? undefined : end);
}

function deliveryCodes(): string[] {
  return [
    ...codes(DELIVERY, /refuse\("([a-z0-9_]+)"\)/g),
    ...codes(DELIVERY, /Mapped\(D\.[A-Z]+, "([a-z0-9_]+)"/g),
    ...codes(DELIVERY, /return "((?:requester|permission)_[a-z_]+)"/g),
    ...codes(MODELS, /^(?:CANNOT_RECEIVE|CANNOT_ROTATE|INSTALLER_REFUSED) = "([a-z_]+)"/gm),
    ...codes(body(PRECHECKS, "_check_server"), /refuse\("([a-z_]+)"\)/g),
    ...codes(REMOTE, /RemoteRefused\("([a-z_]+)"\)/g).filter((code) => !NOT_A_DELIVERY.includes(code)),
    ...codes(TRANSPORT, /ConnectFailed\("([a-z_]+)"\)/g),
    "installed", "unchanged", "rotated", // the installer's own statuses, stored as the result of a confirmed delivery
  ];
}

describe("delivery codes in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(deliveryCodes()).toEqual(expect.arrayContaining([
      "server_cannot_receive_features", "installer_refused", "lost", "mismatch", "server_busy", "host_hold",
      "no_ssh_key", "requester_session_ended", "file_too_large", "unreachable", "nothing_to_deliver",
      "server_cannot_rotate", "rotation_pair_needs_rotate", "rotation_expired", "file_not_the_pair", "rotation_framing",
    ]));
  });

  it("covers every code a delivery ends or is refused with", () => {
    const missing = [...new Set(deliveryCodes())].filter((code) => !Object.hasOwn(DELIVERY_TEXT, code));
    expect(missing).toEqual([]);
  });

  it("writes each in words, never the code", () => {
    for (const [code, text] of Object.entries(DELIVERY_TEXT)) {
      expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
  });

  it("says what the contract says for a server without the installer", () => {
    expect(deliveryText("server_cannot_receive_features")).toBe(
      "This server cannot receive features files yet: the platform's installer is not on it.",
    );
    expect(deliveryText("something_new")).toBe("something_new");
    expect(deliveryText("constructor")).toBe("constructor");
  });
});
