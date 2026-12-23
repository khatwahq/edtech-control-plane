/** A client's own page, the hub (`/clients/<id>`), where a lead or a converted client links to. */
export function clientPagePath(clientId: string): string {
  return `/clients/${encodeURIComponent(clientId)}`;
}

/** The Clients page with one client's sheet open: editing, contacts, suspend, pin, package and deployments live there until the hub carries them. */
export function clientSheetPath(clientId: string): string {
  return `/clients?client=${encodeURIComponent(clientId)}`;
}

/**
 * An alert's link: the backend still writes `/clients/<id>` for a client alert (the suspension proposal), whose action
 * (Suspend) lives in the Clients sheet; the hub does not carry it yet, so that one goes to the sheet. Any other link as is.
 */
export function alertTarget(link: string): string {
  const match = /^\/clients\/([^/?#]+)$/.exec(link);
  return match ? `/clients?client=${match[1]}` : link;
}
