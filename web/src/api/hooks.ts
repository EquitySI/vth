import { useQuery } from "@tanstack/react-query";
import {
  alphaSource,
  alphasList,
  datasetsList,
  equityOf,
  paperStatus,
  getRun,
  libraryRows,
  ohlcvCatalog,
  poolOf,
  profilesList,
  runsList,
  sourcesList,
  suggestName,
  type RunsFilter,
} from "./commands";

export type { RunsFilter } from "./commands";
export { useJobs } from "./jobs";

export const useAlphas = () => useQuery({ queryKey: ["alphas"], queryFn: alphasList });

export const useAlphaSource = (name: string | undefined) =>
  useQuery({ queryKey: ["alpha-source", name], enabled: !!name, queryFn: () => alphaSource(name!) });

export const useDatasets = () => useQuery({ queryKey: ["datasets"], queryFn: datasetsList });

export const useProfiles = () => useQuery({ queryKey: ["profiles"], queryFn: profilesList });

export const useRun = (id: string | undefined) =>
  useQuery({ queryKey: ["run", id], enabled: !!id, queryFn: () => getRun(id!) });

export const useEquity = (id: string | undefined, maxPoints = 2000) =>
  useQuery({ queryKey: ["equity", id, maxPoints], enabled: !!id, queryFn: () => equityOf(id!, maxPoints) });

export const useRuns = (filter: RunsFilter) =>
  useQuery({ queryKey: ["runs", filter], queryFn: () => runsList(filter), refetchInterval: 5000 });

export const useSources = () => useQuery({ queryKey: ["sources"], queryFn: sourcesList, staleTime: 60_000 });

export const useLibrary = () => useQuery({ queryKey: ["library"], queryFn: libraryRows, refetchInterval: 15_000 });

export const usePool = (alphas: string[]) =>
  useQuery({ queryKey: ["pool", alphas.join(",")], enabled: alphas.length > 0, queryFn: () => poolOf(alphas) });

export const useOhlcvCatalog = () => useQuery({ queryKey: ["ohlcv-catalog"], queryFn: ohlcvCatalog });

export const useSuggestedName = () =>
  useQuery({ queryKey: ["suggest-name"], queryFn: suggestName, staleTime: 0, gcTime: 0 });

export const usePaperStatus = () =>
  useQuery({ queryKey: ["paper-status"], queryFn: paperStatus, refetchInterval: 3000, retry: false });
