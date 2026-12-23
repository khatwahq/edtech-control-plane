/** A client's own page, the hub (`/clients/<id>`), where an alert, a lead or a converted client links to. */
export function clientPagePath(clientId: string): string {
  return `/clients/${encodeURIComponent(clientId)}`;
}

/** The Clients page with one client's sheet open: editing, contacts, suspend, pin, package and deployments live there until the hub carries them. */
export function clientSheetPath(clientId: string): string {
  return `/clients?client=${encodeURIComponent(clientId)}`;
}
