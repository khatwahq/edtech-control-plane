import campusUrl from "@/assets/page-header/campus.png";

interface IProps {
  title: string;
  /** Show the title exactly as written ("My follow-ups") instead of capitalising each word, as C3's tabs do. */
  sentenceCase?: boolean;
  /** One line under the title saying what the page shows ("Daily students, orders and sales per client, …"). */
  subtitle?: string;
}

/**
 * The CRM's PageHeader (components/layout/page-header/PageHeader.tsx): the banner with the page title and a picture
 * set into its bottom right corner. The CRM shows a city skyline; the panel shows a campus (Moataz, 2026-12-04). The
 * picture is decorative, so it has no text alternative.
 */
export const PageHeader = ({ title, sentenceCase, subtitle }: IProps) => {
  return (
    // Every banner is h-32. Only below the sm breakpoint does a banner with a subtitle grow to fit the wrapped text
    // (never below h-32), and there the picture, which would sit under that text, is left out.
    <section className={`relative bg-gradient-to-r from-primary via-brand-light to-brand-soft rounded-[20px] flex justify-start items-center overflow-hidden mt-4 ${
      subtitle ? "h-32 max-sm:h-auto max-sm:min-h-32 max-sm:px-6 max-sm:py-6 sm:p-10" : "h-32 p-10"
    }`}>
      <div className="relative z-10 min-w-0">
        <h2 className={`text-3xl font-medium text-white ${sentenceCase ? "" : "capitalize"}`}>{title}</h2>
        {subtitle && <p className="mt-2 max-w-xl text-sm text-white/90">{subtitle}</p>}
      </div>

      <img src={campusUrl} alt="" aria-hidden="true" className={`w-[420px] absolute -bottom-3 right-5 pointer-events-none select-none ${subtitle ? "max-sm:hidden" : ""}`} />
    </section>
  );
};
