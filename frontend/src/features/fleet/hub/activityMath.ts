import type { Orders } from "@/features/business/businessApi";

/**
 * The orders as one count: the sum over the currencies. An empty list is no orders at all when the server says the
 * day's orders were measured (`known`), and otherwise not measured (null), as is a list with no counts.
 */
export function orderCount(orders: Orders[], known = false): number | null {
  if (!orders.length) return known ? 0 : null;
  const counts = orders.map((order) => order.count).filter((value): value is number => value !== null);
  return counts.length ? counts.reduce((sum, value) => sum + value, 0) : null;
}

/** The top of a chart's scale: a round number above the largest value (9 gives 10, 1,260 gives 1,400, 188 gives 200). */
export function niceMax(max: number): number {
  if (!(max > 0)) return 2;
  if (max < 10) return Math.max(2, Math.ceil(max / 2) * 2);
  const unit = 10 ** Math.floor(Math.log10(max));
  const steps = [1.2, 1.4, 1.6, 2, 2.5, 3, 4, 5, 6, 8, 10];
  return (steps.find((step) => step * unit >= max) ?? 10) * unit;
}
