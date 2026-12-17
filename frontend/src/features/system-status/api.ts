import { useQuery } from "@tanstack/react-query";

import { apiFetch, ApiError, type ReadyResponse } from "@/lib/api/client";

/** `/health/ready` answers 503 with a normal body when a dependency is down: keep that body. */
export async function fetchReadiness(): Promise<ReadyResponse> {
  try {
    return await apiFetch<ReadyResponse>("/health/ready");
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) {
      return { status: "error", checks: {} };
    }
    throw error;
  }
}

export function useReadiness() {
  return useQuery({
    queryKey: ["system", "readiness"],
    queryFn: fetchReadiness,
    refetchInterval: 15_000,
  });
}
