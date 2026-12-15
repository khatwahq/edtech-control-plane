/**
 * A fixed table column, as the CRM table's sticky column (components/crm/CrmDataTable.tsx): above the scrolled cells
 * (z-10), opaque in both themes and on hover, square (a head's rounded corners would let the cells behind show
 * through), with the sticky edge shadow on the side the scrolled cells pass under. The revenue table's Client column
 * and the leads table's Actions column share it.
 */
const OPAQUE = "z-10 rounded-none bg-white hover:bg-white dark:bg-gray-900 dark:hover:bg-gray-900";

/** Fixed at the start edge (the shadow falls on the cells that scroll beside it). */
export const STICKY_START = `sticky left-0 ${OPAQUE} shadow-sticky`;

/** Fixed at the end edge. */
export const STICKY_END = `sticky right-0 ${OPAQUE} shadow-sticky-end`;

/** A table head's opaque tint (the CRM's gray-50 head), with `cn(STICKY_END, STICKY_HEAD)`, which lets it replace the body's white. */
export const STICKY_HEAD = "bg-gray-50 hover:bg-gray-50 dark:bg-gray-800 dark:hover:bg-gray-800";

/**
 * Phones (below 480 px), a table that leads with a label and an amount: the two first cells keep less padding, and the
 * label is cut to about 40% of the visible table (its full text in `title`), so the amount beside it shows whole
 * without a sideways scroll. Wider screens are unchanged.
 */
export const PHONE_CELL = "max-[479px]:px-2";

/** The cut label: put it on a span inside the first cell, with `title` holding the full text. */
export const PHONE_LABEL = "max-[479px]:block max-[479px]:max-w-[28vw] max-[479px]:truncate";
