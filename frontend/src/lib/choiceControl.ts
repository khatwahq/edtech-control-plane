/** The number of options decides the control (design "Smart forms", "Which control"): so nobody wonders. */
export type ChoiceControl = "switch" | "segmented" | "select" | "search";

export function choiceControl(count: number): ChoiceControl {
  if (count <= 1) throw new Error("A single allowed value is a badge, not a control");
  if (count === 2) return "switch";
  if (count <= 4) return "segmented";
  if (count <= 20) return "select";
  return "search";
}

