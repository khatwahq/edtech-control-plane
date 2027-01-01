import type { Announcements } from "@dnd-kit/core";

import type { FilledText } from "@/pages/designV2/useBoardText";

/** What a screen reader hears while a column is moved by the keyboard, in the reader's language (the library's own words are English). */
export function spokenColumnDrag(fill: FilledText, nameOf: (id: string) => string, order: string[]): { announcements: Announcements; screenReaderInstructions: { draggable: string } } {
  const said = (id: unknown) => nameOf(String(id));
  const placeOf = (id: unknown) => order.indexOf(String(id)) + 1;
  return {
    screenReaderInstructions: { draggable: fill("Press Space to pick the column up, the arrows to move it, Space again to put it down, and Escape to leave it where it was.") },
    announcements: {
      onDragStart: ({ active }) => fill("Picked up {name}.", { name: said(active.id) }),
      onDragOver: ({ active, over }) => (over ? fill("{name} is at place {place}.", { name: said(active.id), place: placeOf(over.id) }) : undefined),
      onDragEnd: ({ active, over }) => (over ? fill("{name} was put at place {place}.", { name: said(active.id), place: placeOf(over.id) }) : undefined),
      onDragCancel: ({ active }) => fill("{name} was not moved.", { name: said(active.id) }),
    },
  };
}
