import campusUrl from "@/assets/page-header/campus.png";

interface IProps {
  title: string;
  /** Show the title exactly as written ("My follow-ups") instead of capitalising each word, as C3's tabs do. */
  sentenceCase?: boolean;
}

/**
 * The CRM's PageHeader (components/layout/page-header/PageHeader.tsx): the banner with the page title and a picture
 * set into its bottom right corner. The CRM shows a city skyline; the panel shows a campus (Moataz, 2026-12-04). The
 * picture is decorative, so it has no text alternative.
 */
export const PageHeader = ({ title, sentenceCase }: IProps) => {
  return (
    <section className="relative bg-gradient-to-r from-primary via-brand-light to-brand-soft rounded-[20px] h-32 flex justify-start items-center p-10 overflow-hidden mt-4">
      <h2 className={`text-3xl font-medium text-white ${sentenceCase ? "" : "capitalize"}`}>{title}</h2>

      <img src={campusUrl} alt="" aria-hidden="true" className="w-[420px] absolute -bottom-3 right-5 pointer-events-none select-none" />
    </section>
  );
};
