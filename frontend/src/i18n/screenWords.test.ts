import { expect, it } from "vitest";

import { AI_AR } from "@/features/khatwa-ai/text";

import { BOARD_AR } from "./designBoards";
import { FINANCE_PAGE_AR } from "./designBoardsFinancePage";

const sources = import.meta.glob<string>(["../features/**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}"], { eager: true, query: "?raw", import: "default" });
const ARABIC: Record<string, string> = { ...AI_AR, ...BOARD_AR, ...FINANCE_PAGE_AR };

/**
 * Where a screen means something else by a phrase than the others do, it uses a key of its own. This reads the screen
 * itself: one that goes back to the plain phrase would show the other screens' Arabic, and no list could tell.
 */
it.each([
  ["crm/leads/LeadCards.tsx", "Contact · section", "بيانات التواصل"],
  ["crm/leads/LeadHeader.tsx", "Medium · state", "متوسطة"],
  ["crm/leads/LeadsTable.tsx", "Lead · section", "العميل"],
  ["crm/leads/LeadMenus.tsx", "Lead · section", "العميل"],
  ["crm/leads/FeedTable.tsx", "Lead · section", "العميل"],
  ["crm/leads/FeedTable.tsx", "When · control", "الساعة"],
  ["crm/leads/LogSheet.tsx", "Time · control", "الساعة"],
  ["crm/leads/LogSheet.tsx", "Minutes · control", "دقايق"],
  ["crm/FollowUpItem.tsx", "Cancelled · state", "اتلغت"],
  ["crm/PipelineDialogs.tsx", "Description · control", "التفاصيل"],
  ["deployments/DeploymentPage.tsx", "Deployment · section", "نشر"],
  ["releases/ReleaseRebuilds.tsx", "Superseded · state", "جه بعده أحدث"],
  ["packages/FeaturesFile.tsx", "Requested · section", "مين طلبه"],
  ["packages/FeaturesFile.tsx", "Issued · section", "اتعمل"],
  ["packages/signerLabels.ts", "Renewal · state", "تجديد"],
  ["video/VideoLibraryCard.tsx", "Not reported · state", "مش معروف"],
  ["onboarding/wizardSteps.ts", "Create server · section", "إنشاء السيرفر"],
  ["fleet/hub/PlatformTab.tsx", "Health · section", "الصحة"],
  ["finance/ServerTabs.tsx", "Health · section", "الصحة"],
  ["finance/ClientFinancePage.tsx", "Version · section", "النسخة"],
  ["finance/ClientFinancePage.tsx", "None · state", "مفيش"],
  ["finance/Plan.tsx", "None · state", "مفيش"],
  ["finance/Plan.tsx", "Billing · section", "الفوترة"],
  ["finance/ContractDialogs.tsx", "Billing · section", "الفوترة"],
  ["finance/Plan.tsx", "Period · section", "المدة"],
  ["finance/Invoices.tsx", "To · section", "إلى"],
  ["finance/RevenuePage.tsx", "No provider · section", "من غير مزوّد"],
  ["finance/ConflictPage.tsx", "Field · section", "البيان"],
  ["finance/ConflictPage.tsx", "What happens · section", "إيه اللي هيحصل"],
  ["finance/codes.ts", "Payment · state", "دفعة"],
  ["finance/codes.ts", "Overdue · state", "متأخرة"],
  ["finance/Transactions.tsx", "Payment · state", "دفعة"],
  ["finance/expenses/helpers.ts", "Subscription · control", "اشتراك شهري"],
  ["finance/expenses/ProfitLossPage.tsx", "Custom · control", "فترة معينة"],
  ["finance/expenses/ProfitLossPage.tsx", "Margin · section", "الهامش"],
  ["finance/expenses/VendorForm.tsx", "Not set · control", "من غير تحديد"],
  ["finance/expenses/VendorForm.tsx", "What it is for · section", "بنستخدمه في إيه"],
  ["finance/expenses/VendorsPage.tsx", "What it is for · section", "بنستخدمه في إيه"],
  ["khatwa-ai/Packs.tsx", "Remove · control", "احذف"],
  ["khatwa-ai/Packs.tsx", "Keep it · control", "سيبها زي ما هي"],
  ["khatwa-ai/ProvidersTab.tsx", "Model · control", "الموديل"],
  ["khatwa-ai/ClientsTab.tsx", "No plan yet · control", "مفيش اشتراك لسه"],
])("%s says “%s” in its own Arabic", (file, key, arabic) => {
  const source = sources[`../features/${file}`]!.replace(/\/\*[\s\S]*?\*\//g, ""); // a comment may name the phrase
  expect(source).toContain(`"${key}"`);
  expect(source).not.toContain(`"${key.replace(/ · \w+$/, "")}"`);
  expect(ARABIC[key]).toBe(arabic);
});
