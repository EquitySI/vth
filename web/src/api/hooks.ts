import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";

export const useAlphas = () =>
  useQuery({ queryKey: ["alphas"], queryFn: () => unwrap(api.GET("/api/v1/alphas")) });

export const useAlphaSource = (name: string | undefined) =>
  useQuery({
    queryKey: ["alpha-source", name],
    enabled: !!name,
    queryFn: () =>
      unwrap(api.GET("/api/v1/alphas/{name}/source", { params: { path: { name: name! } } })),
  });

export const useDatasets = () =>
  useQuery({ queryKey: ["datasets"], queryFn: () => unwrap(api.GET("/api/v1/datasets")) });

export const useProfiles = () =>
  useQuery({ queryKey: ["profiles"], queryFn: () => unwrap(api.GET("/api/v1/profiles")) });

export const useRun = (id: string | undefined) =>
  useQuery({
    queryKey: ["run", id],
    enabled: !!id,
    queryFn: () => unwrap(api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: id! } } })),
  });

export const useEquity = (id: string | undefined, maxPoints = 2000) =>
  useQuery({
    queryKey: ["equity", id, maxPoints],
    enabled: !!id,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/runs/{run_id}/equity", {
          params: { path: { run_id: id! }, query: { max_points: maxPoints } },
        }),
      ) as Promise<Record<string, (string | number | null)[]>>,
  });

export interface RunsFilter {
  alpha?: string;
  dataset?: string;
  state?: string;
  sort?: string;
  desc?: boolean;
  page?: number;
  page_size?: number;
}

export const useRuns = (filter: RunsFilter) =>
  useQuery({
    queryKey: ["runs", filter],
    queryFn: () => unwrap(api.GET("/api/v1/runs", { params: { query: filter } })),
    refetchInterval: 5000,
  });

export const useSources = () =>
  useQuery({ queryKey: ["sources"], queryFn: () => unwrap(api.GET("/api/v1/sources")), staleTime: 60_000 });

export const useJobs = () =>
  useQuery({
    queryKey: ["jobs"],
    queryFn: () => unwrap(api.GET("/api/v1/jobs")),
    refetchInterval: 1500,
  });
