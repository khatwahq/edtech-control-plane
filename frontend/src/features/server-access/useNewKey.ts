import { useState } from "react";

import { KEY_ERRORS, isPrivateKey, pastedProblem } from "./keyText";

/** A new person's name and public key. A private key never stays in a field: it is refused here, and the field is emptied. */
export function useNewKey() {
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [wasPrivate, setWasPrivate] = useState(false);
  const take = (set: (text: string) => void) => (text: string) => {
    const secret = isPrivateKey(text);
    setWasPrivate(secret);
    set(secret ? "" : text);
  };
  const problem = wasPrivate ? KEY_ERRORS.private_key! : pastedProblem(key);
  return { name, key, typeName: take(setName), typeKey: take(setKey), problem, ready: Boolean(name.trim() && key.trim()) && !problem, body: { name: name.trim(), public_key: key.trim() } };
}
