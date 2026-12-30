import { ExternalLink, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { FileBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatInstantDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Mono, Soon } from "./bits";
import { expenseErrorKey } from "./codes";
import { type Expense, type Receipt, useAddReceiptMutation, useWithdrawReceiptMutation } from "./expensesApi";
import { V2Field, V2Input } from "./fields";
import { PanelDialog } from "./overlays";
import { RECEIPT_ACCEPT, fileSize, receiptProblem } from "./receiptFile";

/** Where a receipt is dropped or chosen (the board's dashed box). The API checks the file again, by its own bytes. */
export function ReceiptDrop({ onFile, onProblem, disabled, compact }: { onFile: (file: File) => void; onProblem: (key: string | null) => void; disabled?: boolean; compact?: boolean }) {
  const tx = useBoardText();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  function take(file: File | undefined) {
    if (!file || disabled) return;
    const problem = receiptProblem(file);
    onProblem(problem);
    if (!problem) onFile(file);
  }
  return (
    <div onDragOver={(event) => { event.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(event) => { event.preventDefault(); setOver(false); take(event.dataTransfer.files[0]); }}
      className={cn("flex w-full items-center justify-center gap-2 rounded-lg border border-dashed border-line-panel px-4 text-[12.5px] text-t3", compact ? "py-3" : "py-5", over && "border-primary bg-blue-tint")}>
      <Upload aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Drop the receipt here or")}{" "}
      <Button variant="bare" size="bare" type="button" disabled={disabled} onClick={() => input.current?.click()} className="font-medium text-primary-text hover:underline">{tx("choose a file")}</Button>
      <input ref={input} type="file" accept={RECEIPT_ACCEPT} aria-label={tx("Receipt")} className="sr-only" tabIndex={-1} disabled={disabled}
        onChange={(event) => { take(event.target.files?.[0]); event.target.value = ""; }} />
    </div>
  );
}

/** The chosen file before the expense is saved: its name, its size and Remove. */
export function ChosenReceipt({ file, onRemove }: { file: File; onRemove: () => void }) {
  const tx = useBoardText();
  return (
    <div className="flex min-h-[42px] items-center gap-2.5 rounded-lg border border-line-panel px-3.5">
      <FileBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-4 flex-none text-t2" />
      <bdi dir="ltr" className="min-w-0 truncate font-mono text-[12.5px] text-t1">{file.name}</bdi>
      <Mono className="flex-none text-[12px] text-t3">{fileSize(file.size)}</Mono>
      <Button variant="ghost" size="compact" type="button" onClick={onRemove} className="ms-auto flex-none">{tx("Remove · section")}</Button>
    </div>
  );
}

/** What each kind of row says about its receipts. */
const WITHDRAW_TEXT = {
  expense: "It stays with the expense, marked as withdrawn. You cannot undo this.",
  payment: "It stays with the payment, marked as withdrawn. You cannot undo this.",
};

/**
 * The receipts of an expense or a payment: add, withdraw. The API keeps no file name, so a row says the type, the size and the day. Open is
 * off: the API gives the file as a download only, and the panel offers no download without the owner's decision (22). A withdrawn one stays listed with its reason; nothing is deleted.
 */
export function ReceiptList({ of, receipts, manages, canAdd, adding, onAdd, onWithdraw }: {
  of: keyof typeof WITHDRAW_TEXT; receipts: Receipt[]; manages: boolean; canAdd: boolean; adding: boolean;
  /** Sends it; gives back why it was refused, or null. */
  onAdd: (file: File) => Promise<string | null>;
  onWithdraw: (receipt: string, reason: string) => Promise<string | null>;
}) {
  const tx = useBoardText();
  const { language } = useT();
  const [problem, setProblem] = useState<string | null>(null);
  const [withdrawing, setWithdrawing] = useState<Receipt | null>(null);

  async function send(file: File) {
    setProblem(null);
    const refused = await onAdd(file);
    if (refused !== null) setProblem(refused);
    else toast.success(tx("Receipt attached"));
  }

  return (
    <>
      {receipts.length === 0 && <span className="text-[12.5px] text-t3">{tx("No receipt attached")}</span>}
      {receipts.map((receipt) => (
        <div key={receipt.id} className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <Mono className={cn("text-[12.5px]", receipt.withdrawn ? "text-t3 line-through" : "text-t1")}>{receipt.type.toUpperCase()}</Mono>
            <Mono className="text-[12px] text-t3">{fileSize(receipt.size)}</Mono>
            <span className="text-[12px] text-t3">{formatInstantDayShortIn(receipt.added_at, language)}</span>
            <span className="ms-auto flex flex-none gap-1.5">
              {manages && !receipt.withdrawn && <Button variant="ghost" size="compact" onClick={() => setWithdrawing(receipt)}>{tx("Withdraw…")}</Button>}
              <Soon><Button variant="secondary" size="compact" disabled><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Open")}</Button></Soon>
            </span>
          </div>
          {receipt.withdrawn && <span className="text-[12px] leading-[1.5] text-t3">{tx("Withdrawn")}. {tx("Reason:")} <span dir="auto">{receipt.withdrawn_reason}</span></span>}
        </div>
      ))}
      {canAdd && <ReceiptDrop compact disabled={adding} onFile={(file) => void send(file)} onProblem={setProblem} />}
      {problem && <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{tx(problem)}</p>}
      {withdrawing && <WithdrawDialog text={tx(WITHDRAW_TEXT[of])} onWithdraw={(reason) => onWithdraw(withdrawing.id, reason)} onClose={() => setWithdrawing(null)} />}
    </>
  );
}

/** An expense's receipts on its page, under a drawing of one (the board's). */
export function ReceiptsCard({ expense, manages }: { expense: Expense; manages: boolean }) {
  const [add, adding] = useAddReceiptMutation();
  const [withdraw] = useWithdrawReceiptMutation();
  const refusal = (result: { error?: unknown }) => (result.error ? expenseErrorKey(result.error) : null);
  return (
    <>
      <div className="flex h-[150px] items-end justify-center overflow-hidden rounded-lg bg-soft">
        <div className="box-border flex h-32 w-[170px] flex-col gap-[9px] rounded-t-md border border-b-0 border-line-panel bg-raised p-4" aria-hidden="true">
          <span className="h-2.5 w-[44%] rounded-[3px] bg-track" /><span className="h-[7px] w-[70%] rounded-[3px] bg-track" /><span className="h-[7px] w-full rounded-[3px] bg-track" /><span className="h-[7px] w-full rounded-[3px] bg-track" /><span className="h-[7px] w-[56%] rounded-[3px] bg-track" />
        </div>
      </div>
      <ReceiptList of="expense" receipts={expense.receipts ?? []} manages={manages} canAdd={manages && expense.kind === "expense"} adding={adding.isLoading}
        onAdd={async (file) => refusal(await add({ id: expense.id, file }))} onWithdraw={async (receipt, reason) => refusal(await withdraw({ id: expense.id, receipt, reason }))} />
    </>
  );
}

function WithdrawDialog({ text, onWithdraw, onClose }: { text: string; onWithdraw: (reason: string) => Promise<string | null>; onClose: () => void }) {
  const tx = useBoardText();
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit() {
    if (busy) return;
    if (!reason.trim()) { setProblem("Say why you are withdrawing it."); return; }
    setProblem(null);
    setBusy(true);
    const refused = await onWithdraw(reason.trim());
    setBusy(false);
    if (refused !== null) { setProblem(refused); return; }
    toast.success(tx("Receipt withdrawn"));
    onClose();
  }
  return (
    <PanelDialog open onOpenChange={(open) => { if (!open) onClose(); }} title={tx("Withdraw this receipt?")}
      description={text}>
      <V2Field label={tx("Why are you withdrawing it?")} required error={problem ? tx(problem) : null} htmlFor="withdraw-reason">
        <V2Input id="withdraw-reason" value={reason} maxLength={300} onChange={(event) => setReason(event.target.value)} />
      </V2Field>
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Keep it")}</Button>
        <Button variant="dangerConfirm" size="large" loading={busy} onClick={() => void submit()}>{tx("Withdraw receipt")}</Button>
      </div>
    </PanelDialog>
  );
}
