import {
  keepPreviousData,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type Job = Schemas["JobRead"];
export type JobCreate = Schemas["JobCreate"];
export type JobUpdate = Schemas["JobUpdate"];
export type JobDefinition = Schemas["JobDefinition"];
export type Variable = NonNullable<JobDefinition["variables"]>[number];
export type JobVersion = Schemas["JobVersionRead"];
export type Preview = Schemas["PreviewResult"];
export type Run = Schemas["RunRead"];
export type RunSummary = Schemas["RunSummary"];
export type RunStatus = Schemas["RunStatus"];
export type Recipient = Schemas["RecipientRead"];
export type RunEvent = Schemas["RunEventRead"];

type Page<T> = { items: T[]; next_cursor?: string | null };

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}/bulk`;

/** A run that may still send, so its screen keeps refreshing. */
export const UNFINISHED: readonly RunStatus[] = [
  "preparing",
  "queued",
  "running",
  "pause_requested",
  "paused",
  "cancel_requested",
];

export const bulkKeys = {
  all: (id: string) => [id, "bulk"] as const,
  jobs: (id: string) => [id, "bulk", "jobs"] as const,
  job: (id: string, jobId: string) => [id, "bulk", "jobs", jobId] as const,
  versions: (id: string, jobId: string) => [id, "bulk", "jobs", jobId, "versions"] as const,
  runs: (id: string, jobId: string, after: string | null) =>
    [id, "bulk", "runs", jobId, after] as const,
  run: (id: string, runId: string) => [id, "bulk", "run", runId] as const,
  recipients: (id: string, runId: string, state: string, after: string | null) =>
    [id, "bulk", "run", runId, "recipients", state, after] as const,
  events: (id: string, runId: string) => [id, "bulk", "run", runId, "events"] as const,
};

export function useJobs(organizationId: string) {
  return useQuery({
    queryKey: bulkKeys.jobs(organizationId),
    queryFn: () => apiFetch<Job[]>(`${base(organizationId)}/jobs`),
  });
}

/** One job. Shared by the editor and by links that prefetch it. */
export const jobQuery = (organizationId: string, jobId: string) =>
  queryOptions({
    queryKey: bulkKeys.job(organizationId, jobId),
    queryFn: () => apiFetch<Job>(`${base(organizationId)}/jobs/${jobId}`),
  });

export function useJob(organizationId: string, jobId: string | null) {
  return useQuery({ ...jobQuery(organizationId, jobId ?? ""), enabled: Boolean(jobId) });
}

export function useJobVersions(organizationId: string, jobId: string | null) {
  return useQuery({
    queryKey: bulkKeys.versions(organizationId, jobId ?? ""),
    queryFn: () => apiFetch<JobVersion[]>(`${base(organizationId)}/jobs/${jobId}/versions`),
    enabled: Boolean(jobId),
  });
}

export function useRuns(organizationId: string, jobId: string, after: string | null) {
  const params = new URLSearchParams({ limit: "25" });
  if (jobId) params.set("job_id", jobId);
  if (after) params.set("after", after);
  return useQuery({
    queryKey: bulkKeys.runs(organizationId, jobId, after),
    queryFn: () => apiFetch<Page<RunSummary>>(`${base(organizationId)}/runs?${params}`),
    placeholderData: keepPreviousData,
  });
}

/** One run. Shared by the run page and by links that prefetch it. */
export const runQuery = (organizationId: string, runId: string) =>
  queryOptions({
    queryKey: bulkKeys.run(organizationId, runId),
    queryFn: () => apiFetch<Run>(`${base(organizationId)}/runs/${runId}`),
  });

export function useRun(organizationId: string, runId: string) {
  return useQuery({
    ...runQuery(organizationId, runId),
    enabled: Boolean(runId),
    refetchInterval: (query) =>
      query.state.data && UNFINISHED.includes(query.state.data.status) ? 3000 : false,
  });
}

export function useRecipients(
  organizationId: string,
  runId: string,
  state: string,
  after: string | null,
  live: boolean,
) {
  const params = new URLSearchParams({ limit: "50" });
  if (state) params.set("state", state);
  if (after) params.set("after", after);
  return useQuery({
    queryKey: bulkKeys.recipients(organizationId, runId, state, after),
    queryFn: () =>
      apiFetch<Page<Recipient>>(`${base(organizationId)}/runs/${runId}/recipients?${params}`),
    enabled: Boolean(runId),
    placeholderData: keepPreviousData,
    refetchInterval: live ? 5000 : false,
  });
}

export function useRunEvents(organizationId: string, runId: string, live: boolean) {
  return useQuery({
    queryKey: bulkKeys.events(organizationId, runId),
    queryFn: () => apiFetch<RunEvent[]>(`${base(organizationId)}/runs/${runId}/events`),
    enabled: Boolean(runId),
    refetchInterval: live ? 5000 : false,
  });
}

export function usePreview(organizationId: string) {
  return useMutation({
    mutationFn: (definition: JobDefinition) =>
      apiFetch<Preview>(`${base(organizationId)}/preview`, {
        method: "POST",
        json: { definition },
      }),
  });
}

export function useJobMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: bulkKeys.all(organizationId) });
  const url = base(organizationId);
  return {
    create: useMutation({
      mutationFn: (body: JobCreate) => apiFetch<Job>(`${url}/jobs`, { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    update: useMutation({
      mutationFn: ({ jobId, body }: { jobId: string; body: JobUpdate }) =>
        apiFetch<Job>(`${url}/jobs/${jobId}`, { method: "PATCH", json: body }),
      onSuccess: refresh,
    }),
    activate: useMutation({
      mutationFn: (job: Job) =>
        apiFetch<Job>(`${url}/jobs/${job.id}/activate`, {
          method: "POST",
          json: { revision: job.revision },
        }),
      onSuccess: refresh,
    }),
    clone: useMutation({
      mutationFn: (jobId: string) =>
        apiFetch<Job>(`${url}/jobs/${jobId}/clone`, { method: "POST", json: {} }),
      onSuccess: refresh,
    }),
    archive: useMutation({
      mutationFn: (jobId: string) => apiFetch<void>(`${url}/jobs/${jobId}`, { method: "DELETE" }),
      onSuccess: refresh,
    }),
    start: useMutation({
      mutationFn: ({
        job,
        scheduledAt,
        idempotencyKey,
      }: {
        job: Job;
        scheduledAt: string | null;
        idempotencyKey: string;
      }) =>
        apiFetch<Run>(`${url}/jobs/${job.id}/runs`, {
          method: "POST",
          json: { expected_version: job.latest_version, scheduled_at: scheduledAt },
          idempotencyKey,
        }),
      onSuccess: refresh,
    }),
  };
}

function useRunControl(organizationId: string, runId: string, action: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<Run>(`${base(organizationId)}/runs/${runId}/${action}`, { method: "POST" }),
    onSuccess: (run) => {
      queryClient.setQueryData(bulkKeys.run(organizationId, runId), run);
      return queryClient.invalidateQueries({ queryKey: bulkKeys.all(organizationId) });
    },
  });
}

export function useRunControls(organizationId: string, runId: string) {
  return {
    pause: useRunControl(organizationId, runId, "pause"),
    resume: useRunControl(organizationId, runId, "resume"),
    cancel: useRunControl(organizationId, runId, "cancel"),
  };
}
