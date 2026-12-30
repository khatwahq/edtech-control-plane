import { describeApiError } from "@/lib/api/errorMessages";
import type { FilledText } from "@/pages/designV2/useBoardText";

/** A refusal of a team or role action in the reader's language: the panel's own sentence for its code. */
export const rbacErrorText = (error: unknown, fill: FilledText): string => fill(describeApiError(error));
