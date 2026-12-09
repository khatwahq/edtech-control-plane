import { looksLikeContact, maySearchAsYouType } from "./format";

describe("CRM search text (review note on #73: no partial contact in the URL)", () => {
  it("never searches as you type while the text could be the start of a phone or an email", () => {
    for (const text of ["0", "010", "+20 10", "01000", "john.smith", "john@", "a@b", "Sample 1"]) {
      expect(maySearchAsYouType(text)).toBe(false);
    }
    for (const text of ["Sample", "Sample Prospect", "Maths Hub"]) expect(maySearchAsYouType(text)).toBe(true);
  });

  it("sends any phone-character text with a digit, however short, and any text with @, through the POST lookup", () => {
    for (const text of ["010", "+20 100", "(010) 00", "01000000001", "x@y.z", "john@"]) {
      expect(looksLikeContact(text)).toBe(true);
    }
    for (const text of ["Sample Prospect 1", "Maths Hub", "john.smith", "-"]) expect(looksLikeContact(text)).toBe(false);
  });
});
