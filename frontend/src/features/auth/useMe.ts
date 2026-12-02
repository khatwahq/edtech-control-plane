import { useOutletContext } from "react-router";

import type { Me } from "@/lib/api/api";

/** The signed-in user inside the protected layout (provided by RequireAuth). */
export function useMe(): Me {
  return useOutletContext<Me>();
}
