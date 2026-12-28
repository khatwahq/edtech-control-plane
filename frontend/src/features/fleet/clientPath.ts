/** A client's own page, the hub (`/clients/<id>`), where an alert, a lead or a converted client links to. */
export function clientPagePath(clientId: string): string {
  return `/clients/${encodeURIComponent(clientId)}`;
}
