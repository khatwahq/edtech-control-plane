import { createContext } from "react";

/** The shell's right rail (320 px, beside the page): a page puts content in it with <RightRail>. */
export interface RailContextValue {
  node: HTMLElement | null;
  /** Called while a page has content in the rail; the rail is shown only then. Returns the function that withdraws it. */
  register: () => () => void;
}

export const RailContext = createContext<RailContextValue | null>(null);
