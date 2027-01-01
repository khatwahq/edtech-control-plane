import type { ApiError } from "@/lib/api/errors";

/** What is wrong with a pasted key, by the server's own codes (backend fleet/access_keys.py). */
export const KEY_ERRORS: Record<string, string> = {
  private_key: "This is the PRIVATE key. Delete it from here and never send it to anyone: paste the file that ends in .pub.",
  not_a_public_key: "This is not a public key. It is one line that starts with ssh-ed25519.",
  key_type: "The servers do not accept this kind of key. Ask for a new one of the kind ssh-ed25519.",
  weak_key: "This key is too short. Ask for a new one of the kind ssh-ed25519.",
  panel_key: "This is one of the panel's own keys, not a person's.",
  recovery_key: "This is the company recovery key. It must not be a login key.",
  already_listed: "This key is already on the list.",
};
export const OTHER_ERRORS: Record<string, string> = {
  not_found: "Someone removed this key already.",
  permission_denied: "Your role may not change this list.",
  step_up_required: "It needs your code. Try again.",
};
export const FAILED = "That did not work. Try again.";

const own = (words: Record<string, string>, code: string | undefined) => (code !== undefined && Object.hasOwn(words, code) ? words[code]! : null);
export const keyError = (error: unknown) => own(KEY_ERRORS, (error as Partial<ApiError>).code);
export const failure = (error: unknown) => own(OTHER_ERRORS, (error as Partial<ApiError>).code) ?? FAILED;

/** No clear answer came back: whether the request was taken is not known. */
export const isLost = (error: unknown) => {
  const { status = 0 } = error as Partial<ApiError>;
  return status === 0 || status >= 500;
};

/** A private key in the forms people have it in: OpenSSH and PEM, the body of an OpenSSH one without its first line, PuTTY. */
export const isPrivateKey = (text: string) => /PRIVATE[ -](?:KEY|LINES)|PuTTY-User-Key-File|b3BlbnNzaC1rZXktdjE/i.test(text);

const TYPES = ["ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"];

/**
 * A first look while the key is pasted; null when it may be sent. A private key is caught here so that it never leaves
 * the browser. The server checks the key itself again.
 */
export function pastedProblem(text: string): string | null {
  const line = text.trim();
  if (!line) return null;
  if (isPrivateKey(line)) return KEY_ERRORS.private_key!;
  const [type = "", body = ""] = line.split(" ");
  if (!TYPES.includes(type)) return /^(ssh-|sk-|ecdsa-)/.test(type) ? KEY_ERRORS.key_type! : KEY_ERRORS.not_a_public_key!;
  return /[\r\n]/.test(line) || !/^[A-Za-z0-9+/]{40,}={0,2}$/.test(body) ? KEY_ERRORS.not_a_public_key! : null;
}
