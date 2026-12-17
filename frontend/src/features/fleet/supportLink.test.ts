import { supportLinkCode, supportLinkError, supportLinkSavedAs } from "./supportLink";

const CODE = "DemoInviteCode0000000";
const LINK = `https://chat.whatsapp.com/${CODE}`;

describe("supportLinkError: the server's rule, client-side", () => {
  it("accepts an invite link, with surrounding spaces, and an empty value (none)", () => {
    expect(supportLinkError(LINK)).toBeNull();
    expect(supportLinkError(`  ${LINK}  `)).toBeNull();
    expect(supportLinkError("")).toBeNull();
    expect(supportLinkError("   ")).toBeNull();
  });

  it.each([
    `${LINK}?mode=gi_t`, // what WhatsApp's "copy link" gives
    ` ${LINK}?mode=gi_t \n`,
    `${LINK}?mode=gi_t&utm_source=x`,
    `${LINK}?`,
    `${LINK}#top`,
    `${LINK}/`,
    `${LINK}/?mode=gi_t`,
    `chat.whatsapp.com/${CODE}`,
    `chat.whatsapp.com/${CODE}?mode=gi_t`,
    `HTTPS://CHAT.WHATSAPP.COM/${CODE}`,
    `Https://Chat.WhatsApp.com/${CODE}?mode=gi_t`,
  ])("recognises the paste %j and says what is saved", (paste) => {
    expect(supportLinkError(paste)).toBeNull();
    expect(supportLinkCode(paste)).toBe(CODE);
    expect(supportLinkSavedAs(paste)).toBe(`chat.whatsapp.com/${CODE}`);
  });

  it.each([
    `http://chat.whatsapp.com/${CODE}`,
    `https://wa.me/${CODE}`,
    `https://chat.whatsapp.com.evil.com/${CODE}`,
    `https://chat.whatsapp.com.evil.com/${CODE}?mode=gi_t`,
    `chat.whatsapp.com.evil.com/${CODE}`,
    `https://evilchat.whatsapp.com/${CODE}`,
    `https://user@chat.whatsapp.com/${CODE}`,
    `https://evil.com@chat.whatsapp.com/${CODE}?mode=gi_t`,
    `https://chat.whatsapp.com@evil.com/${CODE}`,
    `https://chat.whatsapp.com:443/${CODE}`,
    `https://chat.whatsapp.com:8443/${CODE}?mode=gi_t`,
    `https://chat.whatsapp.com/${CODE}/more`,
    `https://chat.whatsapp.com/${CODE}//`,
    `https://chat.whatsapp.com/invite/${CODE}`,
    `https://chat.whatsapp.com/${CODE}?mode=gi\nt`,
    `https://chat.whatsapp.com/${CODE}?mode= gi_t`,
    `https://evil.com/?next=https://chat.whatsapp.com/${CODE}`,
    `javascript:alert(1)//chat.whatsapp.com/${CODE}`,
    `javascript://chat.whatsapp.com/${CODE}`,
    `//chat.whatsapp.com/${CODE}`,
    `https://chat.whatsapp.com/Demo\u0007InviteCode000000`,
    `https://chat.whatsapp.com/Demo\nInviteCode0000000`,
    `https://chat.whatsapp.com/${"A".repeat(25)}`,
    "https://chat.whatsapp.com/Short0000",
    "https://chat.whatsapp.com/Short0000?mode=gi_t",
  ])("refuses %j", (value) => {
    expect(supportLinkError(value)).toMatch(/^Only a WhatsApp group invite link/);
    expect(supportLinkSavedAs(value)).toBeNull();
  });

  it("says nothing will be saved for an empty value", () => {
    expect(supportLinkSavedAs("  ")).toBeNull();
  });
});
