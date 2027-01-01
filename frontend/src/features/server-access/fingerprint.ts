/** The fingerprint of a public key as the panel shows it (SHA256:…), made in the browser. null: this browser cannot, or it is no key. */
export async function fingerprintOf(publicKey: string): Promise<string | null> {
  try {
    const bytes = Uint8Array.from(atob(publicKey.trim().split(/\s+/)[1]!), (one) => one.charCodeAt(0));
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return `SHA256:${btoa(String.fromCharCode(...hash)).replace(/=+$/, "")}`;
  } catch {
    return null;
  }
}
