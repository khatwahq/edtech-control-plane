/**
 * Where a person signs in to each provider's own console. Fixed here, never read from the API: a server's provider is text
 * someone typed, so it only picks an entry. A provider that is not listed gets no button. Add one only with an address
 * checked at the provider.
 */
const CONSOLES: ReadonlyMap<string, { name: string; url: string }> = new Map([
  ["contabo", { name: "Contabo", url: "https://my.contabo.com/" }],
  ["hetzner", { name: "Hetzner", url: "https://console.hetzner.com/" }],
  ["digitalocean", { name: "DigitalOcean", url: "https://cloud.digitalocean.com/" }],
]);

export const consoleOf = (provider: string | null | undefined) => CONSOLES.get((provider ?? "").trim().toLowerCase());
