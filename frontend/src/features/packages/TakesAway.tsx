import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel } from "./featureRules";
import type { CatalogFeature } from "./packagesApi";
import type { RunsNow } from "./useRunsNow";

const NOTE = "m-0 rounded-lg bg-warn-tint px-3.5 py-2.5 text-[13px] leading-[1.65] text-warn-text";

/**
 * The modules that the set about to be recorded or signed takes away, by name: those that run on the client's servers
 * now, and those that only a newer file has, signed or sent and not confirmed. When what runs is not known it says that,
 * never that nothing is taken away. `features` is undefined when the set itself is not known here.
 */
export function TakesAway({ now, features, catalog }: { now: RunsNow; features: string[] | undefined; catalog: CatalogFeature[] | undefined }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (now.checking) return <p role="status" className="m-0 text-[12.5px] text-t3">{fill("Checking what runs on the servers now…")}</p>;
  // "none" is the panel's own knowledge: a server may still run a file installed by hand, so only no server means nothing to lose
  if (now.running.state === "none" && now.noServer) return null;
  const names = (keys: string[]) => keys.map((key) => fill(featureLabel(catalog, key))).join(language === "ar" ? "، " : ", ");
  const lost = (keys: string[]) => keys.filter((key) => features && !features.includes(key));
  const running = now.running.state === "known" ? lost(now.running.modules) : [];
  const coming = lost(now.coming);
  return (
    <>
      {(now.running.state !== "known" || !features) && (
        <p className={NOTE}>{fill("What runs on the servers now is not known, so this cannot say which modules it takes away.")}</p>
      )}
      {running.length > 0 && <p className={`${NOTE} font-medium`}>{fill("This takes away: {modules}", { modules: names(running) })}</p>}
      {coming.length > 0 && <p className={`${NOTE} font-medium`}>{fill("This takes away, from a file on its way to the server: {modules}", { modules: names(coming) })}</p>}
    </>
  );
}
