import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type Rule = Schemas["RuleRead"];
export type RuleCreate = Schemas["RuleCreate"];
export type RuleUpdate = Schemas["RuleUpdate"];
export type RuleDefinition = Schemas["RuleDefinition"];
export type Condition = NonNullable<RuleDefinition["conditions"]>[number];
export type Action = RuleDefinition["actions"][number];
export type Trigger = Rule["trigger"];
export type TestRequest = Schemas["RuleTestRequest"];
export type TestResult = Schemas["RuleTestResult"];
export type Execution = Schemas["ExecutionRead"];
export type ExecutionStatus = Execution["status"];

type Page<T> = { items: T[]; next_cursor?: string | null };

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}/automation`;

export const automationKeys = {
  all: (id: string) => [id, "automation"] as const,
  rules: (id: string) => [id, "automation", "rules"] as const,
  rule: (id: string, ruleId: string) => [id, "automation", "rules", ruleId] as const,
  executions: (id: string, status: string, after: string | null) =>
    [id, "automation", "executions", status, after] as const,
};

export function useRules(organizationId: string) {
  return useQuery({
    queryKey: automationKeys.rules(organizationId),
    queryFn: () => apiFetch<Rule[]>(`${base(organizationId)}/rules`),
  });
}

export function useRule(organizationId: string, ruleId: string | null) {
  return useQuery({
    queryKey: automationKeys.rule(organizationId, ruleId ?? ""),
    queryFn: () => apiFetch<Rule>(`${base(organizationId)}/rules/${ruleId}`),
    enabled: Boolean(ruleId),
  });
}

export function useRuleMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: automationKeys.all(organizationId) });
  return {
    create: useMutation({
      mutationFn: (body: RuleCreate) =>
        apiFetch<Rule>(`${base(organizationId)}/rules`, { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    update: useMutation({
      mutationFn: ({ ruleId, body }: { ruleId: string; body: RuleUpdate }) =>
        apiFetch<Rule>(`${base(organizationId)}/rules/${ruleId}`, { method: "PATCH", json: body }),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (ruleId: string) =>
        apiFetch<void>(`${base(organizationId)}/rules/${ruleId}`, { method: "DELETE" }),
      onSuccess: refresh,
    }),
    reorder: useMutation({
      mutationFn: (ruleIds: string[]) =>
        apiFetch<Rule[]>(`${base(organizationId)}/rules/order`, {
          method: "PUT",
          json: { rule_ids: ruleIds },
        }),
      onSuccess: refresh,
    }),
  };
}

export function useRuleTest(organizationId: string) {
  return useMutation({
    mutationFn: (body: TestRequest) =>
      apiFetch<TestResult>(`${base(organizationId)}/test`, { method: "POST", json: body }),
  });
}

export function useExecutions(organizationId: string, status: string, after: string | null) {
  const params = new URLSearchParams({ limit: "50" });
  if (status) params.set("status", status);
  if (after) params.set("after", after);
  return useQuery({
    queryKey: automationKeys.executions(organizationId, status, after),
    queryFn: () => apiFetch<Page<Execution>>(`${base(organizationId)}/executions?${params}`),
    placeholderData: keepPreviousData,
  });
}
