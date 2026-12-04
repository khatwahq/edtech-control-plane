import type { MouseEventHandler } from "react";
import { Eye } from "lucide-react";
import { Button } from "../ui/button";

export function ViewButton({ onClick }: { onClick: MouseEventHandler<HTMLButtonElement> }) {
  return (
    <Button variant="outline" size="sm" className="space-x-2" onClick={onClick}>
      <Eye className="w-4 h-4" />
      <span>View</span>
    </Button>
  );
}
