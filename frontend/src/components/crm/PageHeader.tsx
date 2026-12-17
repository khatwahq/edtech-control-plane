import campusUrl from "@/assets/page-header/campus.png";

interface IProps {
  title: string;
  /** Show the title exactly as written ("My follow-ups") instead of capitalising each word, as C3's tabs do. */
  sentenceCase?: boolean;
  /** One line under the title saying what the page shows ("Daily students, orders and sales per client, …"). */
  subtitle?: string;
}

/**
 * The page banner: the title and a picture set into its bottom right corner (the CRM's PageHeader, with a campus in
 * place of the skyline: Moataz, 2026-12-04), in the platform's v2 look (UI v2 step 1): a tinted card with the primary's
 * tint, a hairline edge and the ink title, so it reads in light and dark. The picture is decorative, so it has no text
 * alternative.
 */
export const PageHeader = ({ title, sentenceCase, subtitle }: IProps) => {
  return (
    // Every banner is h-32. Only below the sm breakpoint does a banner with a subtitle grow to fit the wrapped text
    // (never below h-32), and there the picture, which would sit under that text, is left out.
    <section className={`relative bg-ui-tint-primary border border-ui-line rounded-2xl flex justify-start items-center overflow-hidden mt-4 ${
      subtitle ? "h-32 max-sm:h-auto max-sm:min-h-32 max-sm:px-6 max-sm:py-6 sm:p-10" : "h-32 p-10"
    }`}>
      <div className="relative z-10 min-w-0">
        <h2 className={`font-ui-display text-3xl font-bold text-ui-ink ${sentenceCase ? "" : "capitalize"}`}>{title}</h2>
        {subtitle && <p className="mt-2 max-w-xl text-sm text-ui-ink-soft">{subtitle}</p>}
      </div>

      <img src={campusUrl} alt="" aria-hidden="true" className={`w-[420px] absolute -bottom-3 right-5 pointer-events-none select-none ${subtitle ? "max-sm:hidden" : ""}`} />
    </section>
  );
};
