import { readFrontendFile, readSources } from "@/test/files";

import { ar } from "./ar";
import { browserLanguage, directionOf, formatNumber, translate, translateCount } from "./core";
import { en } from "./en";

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
const ARABIC = /[؀-ۿ]/;
const ARABIC_INDIC_DIGITS = /[٠-٩۰-۹]/;
const PLURAL_ONLY_IN_ARABIC = /\.(zero|two|few|many)$/;

describe("the catalogues", () => {
  it("give every English key an Arabic string, and add only plural forms of their own", () => {
    const missing = Object.keys(en).filter((key) => !(key in ar));
    expect(missing).toEqual([]);
    const extra = Object.keys(ar).filter((key) => !(key in en) && !PLURAL_ONLY_IN_ARABIC.test(key));
    expect(extra).toEqual([]);
  });

  it("fill the same {placeholders} in both languages", () => {
    for (const [key, text] of Object.entries(en)) {
      // an Arabic singular or dual says the number in words ("متابعة واحدة"), so it carries no {count}
      if (/\.(one|two)$/.test(key)) continue;
      expect(placeholders(ar[key as keyof typeof en]), key).toEqual(placeholders(text));
    }
  });

  it("keep Arabic out of the English strings (but for the language's own name) and have real Arabic in the Arabic ones", () => {
    for (const [key, text] of Object.entries(en)) {
      if (key !== "language.ar") expect(text, key).not.toMatch(ARABIC);
    }
    const sameAsEnglish = Object.entries(ar).filter(([key, text]) => text === en[key as keyof typeof en] && !ARABIC.test(text));
    // only names that are not translated: the language's own name, the sample records' names, and the product words that stay Latin in Arabic (design "Language": UAT, Live)
    expect(sameAsEnglish.map(([key]) => key).sort()).toEqual(["ds2.stageLive", "ds2.stageUat", "language.en", "sheet.toastMeta"]);
  });

  it("write digits as 0-9 in both languages", () => {
    for (const [key, text] of Object.entries(ar)) expect(text, key).not.toMatch(ARABIC_INDIC_DIGITS);
    expect(formatNumber(1234567)).toBe("1,234,567");
  });

  it("never write an empty string, a placeholder left in or a doubled space", () => {
    for (const catalogue of [en, ar] as Record<string, string>[]) {
      for (const [key, text] of Object.entries(catalogue)) {
        expect(text.trim(), key).not.toBe("");
        expect(text, key).not.toMatch(/ {2}|TODO|XXX/);
      }
    }
  });
});

describe("translate", () => {
  it("fills placeholders, numbers as Western digits", () => {
    expect(translate("en", "userMenu.open", { name: "Op Erator" })).toBe("User menu: Op Erator");
    expect(translate("ar", "sheet.progressLabel", { done: 5, total: 10 })).toBe("التجهيز: 5 من 10 خطوات");
    expect(translate("en", "nav.followUpsDue.other", { count: 1200 })).toBe("1,200 due or overdue");
  });

  it("picks the plural form of the language: Arabic has one, two, few, many and other", () => {
    expect(translateCount("ar", "nav.followUpsDue", 1)).toBe("متابعة واحدة مستحقة أو متأخرة");
    expect(translateCount("ar", "nav.followUpsDue", 2)).toBe("متابعتين مستحقتين أو متأخرتين");
    expect(translateCount("ar", "nav.followUpsDue", 5)).toBe("5 متابعات مستحقة أو متأخرة");
    expect(translateCount("ar", "nav.followUpsDue", 12)).toBe("12 متابعة مستحقة أو متأخرة");
    expect(translateCount("ar", "nav.followUpsDue", 100)).toBe("100 متابعة مستحقة أو متأخرة");
    expect(translateCount("en", "nav.followUpsDue", 3)).toBe("3 due or overdue");
  });

  it("gives a language its direction", () => {
    expect(directionOf("ar")).toBe("rtl");
    expect(directionOf("en")).toBe("ltr");
  });
});

describe("the browser's language", () => {
  const set = (languages: string[], language = languages[0]) => {
    vi.stubGlobal("navigator", { languages, language });
  };
  afterEach(() => vi.unstubAllGlobals());

  it("is Arabic for ar and ar-XX, English for everything else", () => {
    set(["ar"]);
    expect(browserLanguage()).toBe("ar");
    set(["ar-EG", "en"]);
    expect(browserLanguage()).toBe("ar");
    set(["en-US", "ar"]);
    expect(browserLanguage()).toBe("en");
    set(["fr-FR"]);
    expect(browserLanguage()).toBe("en");
    set([], "");
    expect(browserLanguage()).toBe("en");
  });
});

describe("the stylesheet and the markup follow the language rules", () => {
  const css = readFrontendFile("src/index.css");

  it("writes the letter-spacing only for English: Arabic is never tracked", () => {
    const english = /:lang\(en\) \{([^}]*)\}/.exec(css)?.[1] ?? "";
    expect(english).toMatch(/--tracking-title: -0\.035em/);
    expect(english).toMatch(/--tracking-eyebrow: 0\.08em/);
    expect(english).toMatch(/--tracking-kpi: -0\.03em/);
    const arabic = /:lang\(ar\) \{([^}]*)\}/.exec(css)?.[1] ?? "";
    expect(arabic).toMatch(/--tracking-title: 0em/);
    expect(arabic).toMatch(/--tracking-eyebrow: 0em/);
    // no other place gives a tracking token a value
    const values = [...css.matchAll(/--tracking-[\w-]+: ([^;]+);/g)].map((match) => match[1]);
    expect(values.filter((value) => value !== "0em").length).toBe(3);
  });

  it("sets Arabic in Alexandria, a size larger, with taller lines, and Arabic is never in the mono stack alone", () => {
    expect(css).toMatch(/--font-arabic: "Alexandria"/);
    expect(css).toMatch(/:lang\(ar\) \{[^}]*--font-sans: var\(--font-arabic\)/);
    expect(css).toMatch(/--text-row: 15px/);
    expect(css).toMatch(/--text-meta: 13px/);
    expect(css).toMatch(/:lang\(ar\) :is\(h1, h2, h3\) \{\s*line-height: 1\.3/);
    expect(css).toMatch(/--font-mono: "Geist Mono", "Alexandria"/);
  });

  it("uses logical properties in the shell, the page header and the core components (no left/right, ml/mr, pl/pr, text-left/right)", () => {
    const touched = readSources([".tsx"]).filter(([file]) =>
      /src\/(components\/(ds|layout)\/|components\/crm\/PageHeader|components\/ui\/(button|dialog|sheet|dropdown-menu|toaster)|i18n\/|pages\/DesignSheetPage|features\/auth\/(AuthCard|LoginPage|ForgotPasswordPage|ResetPasswordPage|EnrolPage|RecoveryCodes|StepUpDialog))/.test(file)
      && !/\.test\.tsx$/.test(file));
    expect(touched.length).toBeGreaterThan(20);
    // physical utilities: ml-*, mr-*, pl-*, pr-*, left-*, right-*, text-left, text-right, rounded-l/r, border-l/r, space-x-*
    const physical = /(?<![\w-])(?:-?m[lr]-|p[lr]-|(?:left|right)-(?!\[50%\])|text-(?:left|right)\b|rounded-[lr](?:-|\b)|border-[lr](?:-|\b)|space-x-)/;
    const hits = touched.flatMap(([file, text]) => text.split("\n")
      // slide-in-from-left/right animations and the centred dialog's left-[50%] are mirrored by their own pairs
      .map((line, index) => ({ line: line.replace(/(?:data-\[[^\]]+\]:)?(?:slide-(?:in|out)-(?:from|to)-(?:left|right))/g, "").replace(/left-\[50%\]/g, ""), at: `${file}:${index + 1}` }))
      .filter(({ line }) => physical.test(line)).map(({ at }) => at));
    expect(hits).toEqual([]);
  });
});
