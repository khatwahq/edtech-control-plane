import { useT } from "@/i18n";
import type { Language } from "@/i18n/core";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { StaffAction } from "./staffActions";

/** A number of permissions, as Arabic counts them. */
export function permissionsText(n: number, language: Language): string {
  if (language === "en") return `${n} ${n === 1 ? "permission" : "permissions"}`;
  return n === 1 ? "صلاحية واحدة" : n === 2 ? "صلاحيتين" : `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "صلاحيات" : "صلاحية"}`;
}

/** How many people hold a role, as Arabic counts them. */
export function holdersText(n: number, language: Language): string {
  if (language === "en") return n === 0 ? "No one has it" : `${n} ${n === 1 ? "person has" : "people have"} it`;
  if (n === 0) return "مش مع حد";
  return n === 1 ? "مع شخص واحد" : n === 2 ? "مع شخصين" : `مع ${n} ${n % 100 >= 3 && n % 100 <= 10 ? "أشخاص" : "شخص"}`;
}

/** The names of a person's roles; the Owner role is the panel's own word, the others are what this team called them. */
export function useRoleNames() {
  const fill = useFilledBoardText();
  const { language } = useT();
  return (roles: { name: string; is_system: boolean }[]) =>
    roles.map((role) => (role.is_system ? fill("Owner · rule") : role.name)).join(language === "ar" ? "، " : ", ") || fill("No role");
}

export type LifecycleAction = Exclude<StaffAction, "assign">;

export const LIFECYCLE: Record<LifecycleAction, { label: string; title: string; detail: string; success: string }> = {
  resend: { label: "Resend invitation", title: "Resend invitation for {name}?", detail: "They will receive a new invitation email.", success: "Invitation resent." },
  cancel: { label: "Cancel invitation", title: "Cancel invitation for {name}?", detail: "Their invitation link stops working, and they can only come back through a new invitation.", success: "Invitation cancelled." },
  deactivate: { label: "Deactivate", title: "Deactivate {name}?", detail: "They are signed out everywhere, their links and recovery codes stop working, and they can only come back through a new invitation.", success: "The account is stopped." },
  reinvite: { label: "Re-invite", title: "Re-invite {name}?", detail: "Choose their roles for the new invitation.", success: "Invitation sent." },
};
