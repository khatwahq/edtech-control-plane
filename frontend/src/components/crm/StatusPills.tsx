import { useState, useRef, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";

interface Stage {
  name: string;
  count: number | undefined;
  value: string;
}

interface StatusPillsProps {
  stages: Stage[];
  selectedStage: string;
  onStageChange: (stage: string) => void;
  "aria-label": string;
}

export const StatusPills = ({
  stages,
  selectedStage,
  onStageChange,
  "aria-label": label,
}: StatusPillsProps) => {
  const [showLeftArrow, setShowLeftArrow] = useState(false);
  const [showRightArrow, setShowRightArrow] = useState(false);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const checkScroll = () => {
    const container = scrollContainerRef.current;
    if (!container) return;

    const { scrollLeft, scrollWidth, clientWidth } = container;

    setShowLeftArrow(scrollLeft > 0);
    setShowRightArrow(scrollLeft + clientWidth < scrollWidth - 1);
  };

  useEffect(() => {
    checkScroll();
    window.addEventListener("resize", checkScroll);
    return () => window.removeEventListener("resize", checkScroll);
  }, [stages]);

  const scroll = (direction: "left" | "right") => {
    const container = scrollContainerRef.current;
    if (!container) return;

    const scrollAmount = 300;
    const newScrollLeft =
      direction === "left"
        ? container.scrollLeft - scrollAmount
        : container.scrollLeft + scrollAmount;

    container.scrollTo({
      left: newScrollLeft,
      behavior: "smooth",
    });
  };

  return (
    <div role="group" aria-label={label} className="relative flex items-center gap-2">
      {showLeftArrow && (
        <Button
          variant="ghost"
          size="icon"
          className="absolute left-0 z-10 h-8 w-8 rounded-full bg-ui-card shadow-md hover:bg-ui-sunken"
          aria-label="Scroll left"
          onClick={() => scroll("left")}
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
      )}

      <div
        ref={scrollContainerRef}
        onScroll={checkScroll}
        className="flex items-center gap-2 overflow-x-auto scrollbar-hide scroll-smooth px-1 py-1"
        style={{
          scrollbarWidth: "none",
          msOverflowStyle: "none",
          WebkitOverflowScrolling: "touch",
        }}
      >
        {stages.map((stage) => (
            <Button
              key={stage.value}
              onClick={() => onStageChange(stage.value)}
              aria-pressed={selectedStage === stage.value}
              variant={selectedStage === stage.value ? "default" : "ghost"}
              className={`gap-2 rounded-xl font-normal shadow-none ${selectedStage === stage.value ? "" : "bg-ui-sunken text-ui-ink-soft hover:bg-ui-tint-primary hover:text-ui-ink"}`}
            >
              {stage.name}
              {stage.count === undefined ? <Skeleton className="h-6 w-6 rounded-md bg-ui-line-strong" /> : <span
                className={`${selectedStage === stage.value ? "bg-white/20 text-ui-on-primary" : "bg-ui-tint-primary text-ui-primary-ink"} border-none rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums`}
              >
                {stage.count}
              </span>}
            </Button>
          ))}
      </div>

      {showRightArrow && (
        <Button
          variant="ghost"
          size="icon"
          className="absolute right-0 z-10 h-8 w-8 rounded-full bg-ui-card shadow-md hover:bg-ui-sunken"
          aria-label="Scroll right"
          onClick={() => scroll("right")}
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
};
