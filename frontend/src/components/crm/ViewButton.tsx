import type { MouseEventHandler } from "react";
import { Eye } from "lucide-react";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { Button } from "../ui/button";

export function ViewButton({ onClick }: { onClick: MouseEventHandler<HTMLButtonElement> }) {
  const tx = useBoardText();
  return (
    <Button variant="outline" size="sm" className="space-x-2" onClick={onClick}>
      <Eye className="w-4 h-4" />
      <span>{tx("View")}</span>
    </Button>
  );
}
