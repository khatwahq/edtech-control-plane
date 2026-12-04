import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";

interface TableSkeletonProps {
  columns?: number;
  label?: string;
  rows?: number;
}

export function TableSkeleton({ columns = 3, rows = 5, label = "Loading" }: TableSkeletonProps) {
  return (
    <div role="status" aria-label={label} className="space-y-4 ">
      {/* Header skeleton */}
      <div className="flex items-center justify-between py-4">
        <div className="flex space-x-2 w-full">
          <Skeleton className="h-10 w-80 bg-white border" />
          <Skeleton className="h-10 w-32 bg-white border" />
        </div>
        <Skeleton className="h-11 w-32 ml-4" />
      </div>

      {/* Table skeleton */}
      <div className="rounded-xl border p-4 pt-2 bg-white shadow-md">
        <Table>
          <TableHeader>
            <TableRow>
              {Array.from({ length: columns }).map((_, index) => (
                <TableHead key={index}>
                  <Skeleton className="h-5 w-full max-w-[120px]" />
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {Array.from({ length: rows }).map((_, rowIndex) => (
              <TableRow key={rowIndex}>
                {Array.from({ length: columns }).map((_, cellIndex) => (
                  <TableCell key={cellIndex}>
                    <div className="flex items-center space-x-2">
                      {cellIndex === 0 && (
                        <Skeleton className="h-8 w-8 rounded-full" />
                      )}
                      <div className="space-y-1">
                        <Skeleton
                          className={cn(
                            "h-4",
                            cellIndex === 0 ? "w-32" : "w-20",
                            cellIndex === columns - 1 ? "w-16" : ""
                          )}
                        />
                        {cellIndex === 0 && <Skeleton className="h-3 w-24" />}
                      </div>
                      {cellIndex === columns - 1 && (
                        <div className="ml-auto">
                          <Skeleton className="h-8 w-8 rounded" />
                        </div>
                      )}
                    </div>
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      {/* Numbered pagination skeleton */}
      <div className="py-4">
        <div className="flex items-center justify-between">
          <Skeleton className="h-5 w-32" />
          <div className="flex items-center gap-1">
            <Skeleton className="h-9 w-20" />
            <Skeleton className="h-9 w-9" />
            <Skeleton className="h-9 w-9" />
            <Skeleton className="h-9 w-9" />
            <Skeleton className="h-9 w-9" />
            <Skeleton className="h-9 w-9" />
            <Skeleton className="h-9 w-16" />
          </div>
        </div>
      </div>
    </div>
  );
}
