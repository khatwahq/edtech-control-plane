import { Navigate, useParams } from "react-router";

/** A release's own path (a mirror alert's link, R2): the Releases page with that release's sheet open. The page itself
 * checks the permission, as for any visit. */
export function ReleaseLinkRedirect() {
  const { releaseId = "" } = useParams();
  return <Navigate to={`/releases?release=${encodeURIComponent(releaseId)}`} replace />;
}
