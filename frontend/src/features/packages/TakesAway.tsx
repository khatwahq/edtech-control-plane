import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel } from "./featureRules";
import type { CatalogFeature } from "./packagesApi";
import { runningOf } from "./runningModules";
import { useGetDeliveriesQuery, useGetFeatureFilesQuery } from "./signerApi";

/**
 * The modules that run on the client's servers now and are not in the set about to be recorded or signed, by name.
 * When what runs is not known it says that, never that nothing is taken away. `features` is undefined when the set
 * itself is not known here.
 */
export function TakesAway({ clientId, features, catalog }: { clientId: string; features: string[] | undefined; catalog: CatalogFeature[] | undefined }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const deliveries = useGetDeliveriesQuery(clientId);
  const files = useGetFeatureFilesQuery(clientId);
  const running = runningOf(deliveries.currentData, files.currentData?.results);
  if ((!deliveries.currentData && !deliveries.isError) || (!files.currentData && !files.isError)) {
    return <p role="status" className="m-0 text-[12.5px] text-t3">{fill("Checking what runs on the servers now…")}</p>;
  }
  // "none" is the panel's own knowledge: a server may still run a file installed by hand, so only no server means nothing to lose
  if (running.state === "none" && deliveries.currentData?.servers.length === 0) return null;
  if (running.state !== "known" || !features) {
    return <p className="m-0 rounded-lg bg-warn-tint px-3.5 py-2.5 text-[13px] leading-[1.65] text-warn-text">{fill("What runs on the servers now is not known, so this cannot say which modules it takes away.")}</p>;
  }
  const gone = running.modules.filter((key) => !features.includes(key));
  if (!gone.length) return null;
  const modules = gone.map((key) => fill(featureLabel(catalog, key))).join(language === "ar" ? "، " : ", ");
  return <p className="m-0 rounded-lg bg-warn-tint px-3.5 py-2.5 text-[13px] font-medium leading-[1.65] text-warn-text">{fill("This takes away: {modules}", { modules })}</p>;
}
