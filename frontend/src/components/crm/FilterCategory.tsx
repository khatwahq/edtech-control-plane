import { Button } from "@/components/ui/button";
import { type ReactNode, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { cn } from "@/lib/utils";

interface FilterCategoryProps {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean;
}

export const FilterCategory = ({
  title,
  children,
  defaultOpen = false,
}: FilterCategoryProps) => {
  const [isOpen, setIsOpen] = useState(defaultOpen);

  return (
    <div className="mb-4 border rounded-md overflow-hidden">
      <Button
        variant="ghost"
        aria-expanded={isOpen}
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className="h-auto w-full rounded-none px-3 py-2 font-normal flex items-center justify-between bg-muted/30 hover:bg-muted/50 transition-colors"
      >
        <h3 className="text-sm font-medium">{title}</h3>
        {isOpen ? (
          <ChevronUp className="h-4 w-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="h-4 w-4 text-muted-foreground" />
        )}
      </Button>
      <div
        className={cn(
          "grid transition-all duration-200 ease-in-out",
          isOpen
            ? "grid-rows-[1fr] opacity-100 p-3"
            : "grid-rows-[0fr] opacity-0 p-0"
        )}
      >
        <div className="overflow-hidden">{isOpen && children}</div>
      </div>
    </div>
  );
};
