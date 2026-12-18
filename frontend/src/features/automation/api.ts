import {
  keepPreviousData,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";
import { useOptimisticMutation } from "@/lib/query/optimistic";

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

/** One rule. Shared by the editor and by links that prefetch it. */
export const ruleQuery = (organizationId: string, ruleId: string) =>
  queryOptions({
    queryKey: automationKeys.rule(organizationId, ruleId),
    queryFn: () => apiFetch<Rule>(`${base(organizationId)}/rules/${ruleId}`),
  });

export function useRule(organizationId: string, ruleId: string | null) {
  return useQuery({ ...ruleQuery(organizationId, ruleId ?? ""), enabled: Boolean(ruleId) });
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

/** Apply the new order to a cached rule list: priorities follow the order of `ruleIds`. */
export function reorderRules(data: unknown, ruleIds: readonly string[]): unknown {
  if (!Array.isArray(data)) return data;
  const rank = new Map(ruleIds.map((id, index) => [id, index + 1]));
  return (data as Rule[]).map((rule) => {
    const priority = rank.get(rule.id);
    return priority === undefined ? rule : { ...rule, priority };
  });
}

/** Turn one cached rule on or off. */
export function setRuleEnabled(data: unknown, ruleId: string, enabled: boolean): unknown {
  if (!Array.isArray(data)) return data;
  return (data as Rule[]).map((rule) =>
    rule.id === ruleId ? { ...rule, status: enabled ? "active" : "disabled" } : rule,
  );
}

/**
 * The rule list's quick changes, shown before the server answers (pattern B). A version
 * conflict (409) puts the old state back and says someone else changed the rule.
 */
export function useRuleQuickActions(organizationId: string) {
  const rulesKey = automationKeys.rules(organizationId);
  const mutationKey = [organizationId, "automation", "quick"];
  return {
    setEnabled: useOptimisticMutation({
      mutationKey,
      scope: `${organizationId}-rules`,
      mutationFn: ({ rule, enabled }: { rule: Rule; enabled: boolean }) =>
        apiFetch<Rule>(`${base(organizationId)}/rules/${rule.id}`, {
          method: "PATCH",
          json: { enabled, version: rule.version },
        }),
      changes: ({ rule, enabled }) => [
        { queryKey: rulesKey, update: (data) => setRuleEnabled(data, rule.id, enabled) },
      ],
      errorTitle: "Could not change the rule",
    }),
    reorder: useOptimisticMutation({
      mutationKey,
      scope: `${organizationId}-rules`,
      mutationFn: (ruleIds: string[]) =>
        apiFetch<Rule[]>(`${base(organizationId)}/rules/order`, {
          method: "PUT",
          json: { rule_ids: ruleIds },
        }),
      changes: (ruleIds) => [{ queryKey: rulesKey, update: (data) => reorderRules(data, ruleIds) }],
      errorTitle: "Could not reorder the rules",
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
