import { initials, contactIn, maySearchAsYouType } from "./format";

describe("CRM search text (review note on #73: no partial contact in the URL)", () => {
  it("never searches as you type while the text could be the start of a phone or an email", () => {
    for (const text of ["0", "010", "+20 10", "01000", "john.smith", "john@", "a@b", "Sample 1", "٠", "٠١٠", "۰۱۰", "أحمد ٠١٠"]) {
      expect(maySearchAsYouType(text)).toBe(false);
    }
    for (const text of ["Sample", "Sample Prospect", "Maths Hub"]) expect(maySearchAsYouType(text)).toBe(true);
  });

  it("sends any phone-character text with a digit, however short, and any text with @, through the POST lookup", () => {
    for (const text of ["010", "+20 100", "(010) 00", "01000000001", "x@y.z", "john@"]) {
      expect(contactIn(text)).not.toBeNull();
    }
    for (const text of ["Sample Prospect 1", "Maths Hub", "john.smith", "-"]) expect(contactIn(text)).toBeNull();
  });

  it("knows a number in Arabic or Persian digits, and one written beside a name", () => {
    expect(contactIn("٠١٠ ٠٠٠ ٠٠٠٠١")).toEqual({ phone: "010 000 00001" });
    expect(contactIn("\u200f۰۱۰")).toEqual({ phone: "010" });
    expect(contactIn("Ali 01000000001")).toEqual({ phone: "01000000001" });
    expect(contactIn("أحمد +٢٠ ١٠٠ ٠٠٠ ٠٠٠١ فيزياء")).toEqual({ phone: "+20 100 000 0001" });
    expect(contactIn("Ali ali@example.test")).toEqual({ email: "ali@example.test" });
    expect(contactIn("٠١٠٬٠٠٠٠٬٠٠٠١")).toEqual({ phone: "01000000001" });
    expect(contactIn("Ali 010•000•0001")).toEqual({ phone: "0100000001" });
    expect(contactIn("سنتر ٢٠٢٦")).toBeNull();
  });
});

describe("initials", () => {
  it("takes letters and numbers, never a bracket or a dot", () => {
    expect(["منى سامي (Cairo).", "Sample Prospect 04", "(Demo)", "...", ""].map(initials)).toEqual(["مC", "S0", "DE", "?", "?"]);
  });
});
