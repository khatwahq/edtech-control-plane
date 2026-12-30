import { useState, useRef, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { useBoardText } from "@/pages/designV2/useBoardText";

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
  const tx = useBoardText();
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
          className="absolute left-0 z-10 h-8 w-8 rounded-full bg-white shadow-md hover:bg-gray-100"
          aria-label={tx("Scroll left")}
          onClick={() => scroll("left")}
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
      )}

      <div
        ref={scrollContainerRef}
        onScroll={checkScroll}
        className="flex items-center gap-2 overflow-x-auto scrollbar-hide scroll-smooth px-8"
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
              className={`font-normal gap-y-3 gap-x-2 ${selectedStage === stage.value ? "" : "bg-gray-100"}`}
            >
              {stage.name}
              {stage.count === undefined ? <Skeleton className="h-6 w-6 rounded-md bg-gray-200" /> : <span
                className={`${selectedStage === stage.value ? "bg-primary-strong text-white" : "bg-gray-200 text-gray-700"} border-none rounded-md px-2 py-1 text-xs font-medium`}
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
          className="absolute right-0 z-10 h-8 w-8 rounded-full bg-white shadow-md hover:bg-gray-100"
          aria-label={tx("Scroll right")}
          onClick={() => scroll("right")}
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
};
