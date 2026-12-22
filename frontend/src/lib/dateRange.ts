// IST calendar-day ranges for "when" filters (Topics' Created, the Activity log's When): a choice of Any time / Today /
// 7 days / 30 days / Custom becomes [from, to] as "YYYY-MM-DD" IST dates, both included, or [null, null] for any time.

export type DayRangeChoice = "any" | "today" | "7d" | "30d" | "custom";
export type DateRange = [string | null, string | null];

// Matches the backend's IST calendar date (research_agent.cache.ist_today),
// not the browser's local timezone, so "today" means the same day here as
// it does in the generated topics' dates.
export function todayIST(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

// "2026-12-04" minus n days, as a calendar date (no time zone involved).
export function shiftDays(isoDate: string, days: number): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

export function dayRange(choice: DayRangeChoice, custom: DateRange): DateRange {
  const today = todayIST();
  switch (choice) {
    case "today":
      return [today, today];
    case "7d":
      return [shiftDays(today, -6), today];
    case "30d":
      return [shiftDays(today, -29), today];
    case "custom":
      return custom;
    default:
      return [null, null];
  }
}
