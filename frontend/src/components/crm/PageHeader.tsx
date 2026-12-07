import campusUrl from "@/assets/page-header/campus.png";

interface IProps {
  title: string;
  /**
   * The Operations pages' variant (fleet status, a server's status, servers, clients, alerts; owner, 2026-12-07): the
   * same gradient, radius and title colour at a title bar's height, so the table starts higher. No picture: at this
   * height it would show as a sliver.
   */
  compact?: boolean;
}

/**
 * The CRM's PageHeader (components/layout/page-header/PageHeader.tsx): the banner with the page title and a picture
 * set into its bottom right corner. The CRM shows a city skyline; the panel shows a campus (Moataz, 2026-12-04). The
 * picture is decorative, so it has no text alternative.
 */
export const PageHeader = ({ title, compact = false }: IProps) => {
  if (compact) {
    return (
      <section data-variant="compact"
        className="relative bg-gradient-to-r from-primary via-brand-light to-brand-soft rounded-xl h-12 flex justify-start items-center px-5 overflow-hidden mt-4">
        <h2 className="text-lg font-medium text-white capitalize">{title}</h2>
      </section>
    );
  }
  return (
    <section className="relative bg-gradient-to-r from-primary via-brand-light to-brand-soft rounded-[20px] h-32 flex justify-start items-center p-10 overflow-hidden mt-4">
      <h2 className="text-3xl font-medium text-white capitalize">{title}</h2>

      <img src={campusUrl} alt="" aria-hidden="true" className="w-[420px] absolute -bottom-3 right-5 pointer-events-none select-none" />
    </section>
  );
};
