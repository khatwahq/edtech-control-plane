import { ControlsBoard } from "./designV2/ControlsBoard";
import { DataFeedbackBoard } from "./designV2/DataFeedbackBoard";
import { FoundationsBoard } from "./designV2/FoundationsBoard";
import { ClientHubTabsBoard } from "./designV2/ClientHubTabsBoard";
import { ClientHubBoard } from "./designV2/ClientHubBoard";
import { ClientHubPeopleActivityBoard } from "./designV2/ClientHubPeopleActivityBoard";
import { ShellBoard } from "./designV2/ShellBoard";
import { SmartFormsBoard } from "./designV2/SmartFormsBoard";

/** The Panel v2 design system, board by board, built from the real components (reference only; no data, no permission). */
export function DesignV2Page() {
  return (
    <div className="flex flex-col gap-10 overflow-x-auto">
      <FoundationsBoard />
      <ShellBoard />
      <ClientHubBoard />
      <ClientHubTabsBoard />
      <ClientHubPeopleActivityBoard />
      <ControlsBoard />
      <SmartFormsBoard />
      <DataFeedbackBoard />
    </div>
  );
}
