import { supportLinkError } from "./supportLink";

const CODE = "DemoInviteCode0000000";

describe("supportLinkError: the server's rule, client-side", () => {
  it("accepts an invite link, with surrounding spaces, and an empty value (none)", () => {
    expect(supportLinkError(`https://chat.whatsapp.com/${CODE}`)).toBeNull();
    expect(supportLinkError(`  https://chat.whatsapp.com/${CODE}  `)).toBeNull();
    expect(supportLinkError("")).toBeNull();
    expect(supportLinkError("   ")).toBeNull();
  });

  it.each([
    `http://chat.whatsapp.com/${CODE}`,
    `https://wa.me/${CODE}`,
    `https://chat.whatsapp.com.evil.com/${CODE}`,
    `https://evilchat.whatsapp.com/${CODE}`,
    `https://user@chat.whatsapp.com/${CODE}`,
    `https://chat.whatsapp.com:443/${CODE}`,
    `https://chat.whatsapp.com/${CODE}?x=1`,
    `https://chat.whatsapp.com/${CODE}#top`,
    `https://chat.whatsapp.com/${CODE}/more`,
    `https://chat.whatsapp.com/Demo\u0007InviteCode000000`,
    `https://chat.whatsapp.com/Demo\nInviteCode0000000`,
    `https://chat.whatsapp.com/${"A".repeat(25)}`,
    "https://chat.whatsapp.com/Short0000",
  ])("refuses %j", (value) => {
    expect(supportLinkError(value)).toMatch(/^Only a WhatsApp group invite link/);
  });
});
