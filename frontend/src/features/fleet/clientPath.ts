/** The Clients page with one client's sheet open (the same page `/clients/<id>` redirects to, PR F6). */
export function clientPagePath(clientId: string): string {
  return `/clients?client=${encodeURIComponent(clientId)}`;
}
