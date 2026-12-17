import { useContext, useEffect, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { RailContext } from "./rail";

/** Puts its children in the shell's right rail (a 320 px column beside the page, hidden below 1280 px). Without a shell it shows nothing. */
export function RightRail({ children }: { children: ReactNode }) {
  const rail = useContext(RailContext);
  const register = rail?.register;
  useEffect(() => register?.(), [register]);
  return rail?.node ? createPortal(children, rail.node) : null;
}
