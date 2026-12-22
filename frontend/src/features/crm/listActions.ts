import { Archive, ArchiveRestore, RotateCcw, Trash2 } from "lucide-react";

import type { ListAction } from "./crmApi";

/** What the person types to confirm a permanent delete (the server compares it again). */
export const PURGE_WORD = "purge";

interface Words {
  label: string;
  permission: string;
  icon: typeof Archive;
  title: (count: number, noun: string) => string;
  body: string;
  confirm: string;
  done: (count: number, noun: string) => string;
  danger?: boolean;
}

/**
 * The lead lists' actions (docs/design/crm.md §12), each with its own permission (the server decides; the screen only
 * offers what the person holds). Plain words: what will happen, what it does not do, and whether it can be undone.
 */
export const LIST_ACTIONS: Record<ListAction, Words> = {
  archive: {
    label: "Archive", permission: "crm.archive", icon: Archive,
    title: (n, noun) => `Archive ${n} ${noun}?`,
    body: "Archived leads leave the work lists and become read-only. Their open follow-ups are cancelled. You can unarchive them later from the Archived list.",
    confirm: "Archive", done: (n, noun) => `${n} ${noun} archived.`,
  },
  unarchive: {
    label: "Unarchive", permission: "crm.archive", icon: ArchiveRestore,
    title: (n, noun) => `Unarchive ${n} ${noun}?`,
    body: "They go back to the work lists. Follow-ups cancelled by the archive are not brought back.",
    confirm: "Unarchive", done: (n, noun) => `${n} ${noun} unarchived.`,
  },
  delete: {
    label: "Delete", permission: "crm.delete", icon: Trash2,
    title: (n, noun) => `Delete ${n} ${noun}?`,
    body: "They move to the Deleted list, where someone with permission can restore them. Nothing is lost yet. Their open follow-ups are cancelled.",
    confirm: "Delete", done: (n, noun) => `${n} ${noun} moved to Deleted.`, danger: true,
  },
  restore: {
    label: "Restore", permission: "crm.restore", icon: RotateCcw,
    title: (n, noun) => `Restore ${n} ${noun}?`,
    body: "They come back to the lists as they were. Follow-ups cancelled by the delete are not brought back.",
    confirm: "Restore", done: (n, noun) => `${n} ${noun} restored.`,
  },
  purge: {
    label: "Delete for good", permission: "crm.purge", icon: Trash2,
    title: (n, noun) => `Delete ${n} ${noun} for good?`,
    body: "This removes the leads with their history, notes and follow-ups. It cannot be undone and nothing can bring them back.",
    confirm: "Delete for good", done: (n, noun) => `${n} ${noun} deleted for good.`, danger: true,
  },
};
