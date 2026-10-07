import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "@/lib/api";

export function useRun(runId: string | undefined) {
  return useQuery({ queryKey: ["run", runId], queryFn: () => api.run(runId!), enabled: Boolean(runId) });
}

/** Refresh everything that depends on a run after an action. */
export function useRefreshRun(runId: string | undefined) {
  const client = useQueryClient();
  return useCallback(async () => {
    await client.invalidateQueries({ predicate: (q) => q.queryKey.includes(runId) || q.queryKey[0] === "runs" });
  }, [client, runId]);
}

export function useArtifactContent(runId: string | undefined, artifactId: string | null | undefined) {
  return useQuery({
    queryKey: ["artifact", runId, artifactId],
    queryFn: () => api.artifactContent(runId!, artifactId!),
    enabled: Boolean(runId && artifactId),
    staleTime: Infinity, // artifact versions are immutable
  });
}
