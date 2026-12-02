import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchDataUpdateSettings, saveDataUpdateSettings } from "@/lib/api/updateBase";
import type { DataUpdateSettings } from "@/lib/bridge/types";

import { errorText, queryState } from "./model";

/** GLOSSARY "History range": the span of past fiscal years a data update fetches. */
export type HistoryRange = "3" | "5" | "10" | "2010";

export const HISTORY_RANGE_OPTIONS: Array<{ value: HistoryRange; label: string }> = [
  { value: "3", label: "Last 3 years" },
  { value: "5", label: "Last 5 years (default)" },
  { value: "10", label: "Last 10 years" },
  { value: "2010", label: "Since 2010" },
];

export function historyRangeYears(range: HistoryRange, endYear: number): Pick<DataUpdateSettings, "start_year" | "end_year"> {
  return { start_year: range === "2010" ? 2010 : endYear - Number(range) + 1, end_year: endYear };
}

export function historyRangeOf(
  years: Pick<DataUpdateSettings, "start_year" | "end_year">,
  endYear: number,
): HistoryRange | "custom" {
  const match = HISTORY_RANGE_OPTIONS.find(({ value }) => {
    const option = historyRangeYears(value, endYear);
    return option.start_year === years.start_year && option.end_year === years.end_year;
  });
  return match?.value ?? "custom";
}

/** The saved History range and its save, for the CVM statements source's Settings. */
export function useHistoryRange(bridgeReady: boolean) {
  const queryClient = useQueryClient();
  const settingsQuery = useQuery({
    queryKey: ["data-update-settings"],
    queryFn: fetchDataUpdateSettings,
    enabled: bridgeReady,
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: saveDataUpdateSettings,
    onSuccess: (settings) => queryClient.setQueryData(["data-update-settings"], { mode: "desktop", settings }),
  });
  // The bridge rolls a saved range forward each year, so presets keep matching.
  const endYear = new Date().getFullYear();
  const settings = settingsQuery.data?.settings ?? null;
  return {
    read: queryState(settingsQuery, bridgeReady),
    settings,
    current: settings ? historyRangeOf(settings, endYear) : null,
    saving: save.isPending,
    saved: save.isSuccess && !save.isPending,
    error: save.error ? errorText(save.error) : null,
    onChange: (range: HistoryRange) => {
      if (settings) save.mutate({ ...settings, ...historyRangeYears(range, endYear) });
    },
  };
}
