import { useState } from "react";

import { FleetSquares, type FleetServer } from "@/components/ds/FleetSquares";
import { Kbd } from "@/components/ds/Kbd";
import { KeyHints } from "@/components/ds/KeyHints";
import { KpiStrip } from "@/components/ds/KpiStrip";
import { ListRow, ListRows } from "@/components/ds/ListRow";
import { SectionHeader } from "@/components/ds/SectionHeader";
import { SegmentedProgress } from "@/components/ds/SegmentedProgress";
import { Dot, type Status } from "@/components/ds/Dot";
import { Tag } from "@/components/ds/Tag";
import { ToastCard } from "@/components/ds/Toast";
import { showToast } from "@/components/ds/showToast";
import { useListKeys } from "@/components/ds/useListKeys";
import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";

import { DesignSheetV2 } from "./DesignSheetV2";

const SERVERS: FleetServer[] = [
  ...Array.from({ length: 6 }, (_, index) => ({ id: `s${index}`, name: `server-${index + 1}`, status: "success" as Status })),
  { id: "s7", name: "server-7", status: "warning" },
  { id: "s8", name: "server-8", status: "danger" },
  { id: "s9", name: "server-9", status: "neutral" },
];

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5">
      <h2 className="m-0 text-section font-semibold text-t1">{title}</h2>
      {children}
    </section>
  );
}

/**
 * The v3 building blocks on one page, for reviewing them in both languages and both themes (the owner's component sheet).
 * It is a reference page: nothing on it changes anything.
 */
export function DesignSheetPage() {
  const { t } = useT();
  const [filter, setFilter] = useState("all");
  const rows: { time: string; status: Status; tag: string; title: string; meta: string; action: string; primary?: boolean }[] = [
    { time: "11:16", status: "danger", tag: t("sheet.tagFollowUp"), title: t("sheet.rowCall"), meta: t("sheet.rowCallMeta"), action: t("sheet.actionCall"), primary: true },
    { time: "08:02", status: "danger", tag: t("sheet.tagAlert"), title: t("sheet.rowBackup"), meta: t("sheet.rowBackupMeta"), action: t("sheet.actionOpen") },
    { time: "—", status: "warning", tag: t("sheet.tagMoney"), title: t("sheet.rowInvoice"), meta: t("sheet.rowInvoiceMeta"), action: t("sheet.actionRemind") },
  ];
  const { rowProps } = useListKeys({ count: rows.length });
  return (
    <div className="flex flex-col gap-9">
      <PageHeader title={t("sheet.title")} subtitle={t("sheet.lead")} eyebrow={t("sheet.title")} />
      <Group title={t("sheet.buttons")}>
        <div className="flex flex-wrap items-center gap-2">
          <Button>{t("sheet.primary")}</Button>
          <Button variant="secondary">{t("sheet.secondary")}</Button>
          <Button variant="ghost">{t("sheet.ghost")}</Button>
          <Button size="page">{t("sheet.pageSize")}</Button>
          <Button disabled>{t("sheet.primary")}</Button>
          <Kbd>C</Kbd>
        </div>
      </Group>
      <Group title={t("sheet.tagsDots")}>
        <div className="flex flex-wrap items-center gap-3">
          <Tag>{t("sheet.tagFollowUp")}</Tag><Tag>{t("sheet.tagAlert")}</Tag><Tag>{t("sheet.tagMoney")}</Tag>
          {(["danger", "warning", "success", "neutral"] as Status[]).map((status) => (
            <span key={status} className="flex items-center gap-1.5 text-meta text-t3"><Dot status={status} />{t(`status.${status}`)}</span>
          ))}
        </div>
      </Group>
      <Group title={t("sheet.kpi")}>
        <KpiStrip items={[
          { label: t("sheet.kpiDue"), value: 5, subline: t("sheet.kpiDueSub"), tone: "danger" },
          { label: t("sheet.kpiInvoices"), value: 9, subline: t("sheet.kpiInvoicesSub"), tone: "neutral" },
          { label: t("sheet.kpiAlerts"), value: 2, subline: t("sheet.kpiAlertsSub"), tone: "danger" },
          { label: t("sheet.kpiFleet"), value: "7 / 7", subline: t("sheet.kpiFleetSub"), tone: "success" },
        ]} />
      </Group>
      <Group title={t("sheet.rows")}>
        <div className="flex flex-col gap-1.5">
          <SectionHeader title={t("sheet.rows")} count={rows.length} active={filter} onFilter={setFilter}
            filters={[{ key: "all", label: t("sheet.filterAll") }, { key: "sales", label: t("sheet.filterSales") }, { key: "money", label: t("sheet.filterMoney") }, { key: "fleet", label: t("sheet.filterFleet") }]} />
          <ListRows label={t("sheet.rows")}>
            {rows.map((row, index) => (
              <ListRow key={row.title} time={row.time} status={row.status} statusLabel={t(`status.${row.status}`)} tag={row.tag} title={row.title} meta={row.meta} {...rowProps(index)}
                actions={<Button variant={row.primary ? "default" : "secondary"}>{row.action}</Button>} />
            ))}
          </ListRows>
          <KeyHints />
        </div>
      </Group>
      <Group title={t("sheet.progress")}>
        <div className="grid max-w-md gap-5">
          <SegmentedProgress value={5} label={t("sheet.progressLabel", { done: 5, total: 10 })} />
          <div>
            <h3 className="m-0 mb-2 text-section font-semibold text-t1">{t("sheet.fleet")}</h3>
            <FleetSquares servers={SERVERS} statusLabel={(status) => t(`status.${status}`)} />
          </div>
        </div>
      </Group>
      <Group title={t("sheet.toast")}>
        <ToastCard eyebrow={t("sheet.toastEyebrow")} status="danger" time="11:16" title={t("sheet.toastTitle")} meta={t("sheet.toastMeta")}
          actions={<><Button>{t("sheet.toastDone")}</Button><Button variant="secondary">{t("sheet.toastSnooze")}</Button><Button variant="secondary">{t("sheet.toastOpen")}</Button></>} />
        <div>
          <Button variant="secondary" onClick={() => showToast({
            eyebrow: t("sheet.toastEyebrow"), status: "danger", time: "11:16", title: t("sheet.toastTitle"), meta: t("sheet.toastMeta"), duration: 6000,
            actions: (dismiss) => <Button onClick={dismiss}>{t("sheet.toastDone")}</Button>,
          })}>{t("sheet.toastShow")}</Button>
        </div>
      </Group>
      <DesignSheetV2 />
    </div>
  );
}
