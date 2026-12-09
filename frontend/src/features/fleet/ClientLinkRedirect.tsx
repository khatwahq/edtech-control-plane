import { Navigate, useParams } from "react-router";

/**
 * `/clients/<id>`: a client's own path, as an alert links to it (an alert's link is a panel path with no query, PR F6's
 * suspension proposal), goes to the Clients page with that client's sheet open (`/clients?client=<id>`), where its
 * Suspend action is. It grants nothing: the Clients route checks the permission again.
 */
export function ClientLinkRedirect() {
  const { clientId = "" } = useParams();
  return <Navigate to={`/clients?client=${encodeURIComponent(clientId)}`} replace />;
}
