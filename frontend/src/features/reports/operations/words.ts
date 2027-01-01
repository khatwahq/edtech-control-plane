/** Two decimals, for 99.93% and 99.99% are not the same news. */
export const uptimeText = (bp: number) => `${(bp / 100).toFixed(2)}%`;

/** The days of a period from its first one, as YYYY-MM-DD. */
export function dayAt(first: string, index: number): string {
  return new Date(Date.parse(`${first}T00:00:00Z`) + index * 86_400_000).toISOString().slice(0, 10);
}
