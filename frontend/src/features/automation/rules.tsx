"use client";

import { ArrowDown, ArrowUp, Ellipsis, Pencil, Plus, Trash2, Workflow } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { EmptyState } from "@/components/ui/empty-state";
import { Menu, MenuItem, MenuLinkItem } from "@/components/ui/menu";
import { Switch } from "@/components/ui/switch";
import { notifyError, toast } from "@/components/ui/toaster";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  type Rule,
  ruleQuery,
  type TestResult,
  type Trigger,
  useRuleMutations,
  useRuleQuickActions,
  useRules,
  useRuleTest,
} from "@/features/automation/api";
import {
  describeAction,
  describeCondition,
  moveRule,
  splitList,
  TRIGGER_LABELS,
  type Names,
} from "@/features/automation/rule-form";
import { AutomationNav, Checkbox, useNames } from "@/features/automation/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { usePrefetch } from "@/lib/query/prefetch";

export function AutomationRules() {
  return (
    <RequirePermission permission="automation.read" what="automations">
      {(organizationId) => <Rules organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Rules({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const canManage = can("automation.manage");
  const rules = useRules(organizationId);
  const names = useNames(organizationId);
  const { remove } = useRuleMutations(organizationId);
  const quick = useRuleQuickActions(organizationId);
  const prefetch = usePrefetch();
  const confirm = useConfirm();

  const ordered = [...(rules.data ?? [])].sort((a, b) => a.priority - b.priority);
  const ids = ordered.map((rule) => rule.id);
  // The rule whose on/off change is on its way: its switch waits, so a second flip cannot
  // reach the server with an old version.
  const toggling = quick.setEnabled.isPending ? quick.setEnabled.variables?.rule.id : undefined;

  const deleteRule = async (rule: Rule) => {
    const ok = await confirm({
      title: `Delete the rule “${rule.name}”?`,
      description: "It stops running straight away. Its run log stays.",
      confirmLabel: "Delete rule",
      tone: "danger",
    });
    if (!ok) return;
    remove.mutate(rule.id, {
      onSuccess: () => toast.success(`${rule.name} was deleted.`),
      onError: (error) => notifyError(error, "Couldn't delete the rule"),
    });
  };

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader
        title="Automations"
        description="Rules are checked from top to bottom on each customer message. The first live rule that matches acts, and the rest are skipped. Rules in dry run only record what they would do."
      >
        {canManage ? (
          <Link href="/automations/edit/" className={buttonClasses()}>
            <Plus aria-hidden="true" />
            New rule
          </Link>
        ) : null}
      </PageHeader>
      <AutomationNav current="/automations/" />

      {rules.isPending ? (
        <Loading label="Loading rules…" shape="list" />
      ) : rules.isError ? (
        <QueryError query={rules} what="rules" />
      ) : ordered.length === 0 ? (
        <EmptyState
          icon={Workflow}
          title="No rules yet"
          action={
            canManage ? (
              <Link href="/automations/edit/" className={buttonClasses({ variant: "secondary" })}>
                Add a rule
              </Link>
            ) : undefined
          }
        >
          {canManage
            ? "Add one to answer or route conversations automatically."
            : "An administrator can add rules that answer or route conversations."}
        </EmptyState>
      ) : (
        <ol className="space-y-3">
          {ordered.map((rule, index) => {
            const on = rule.status === "active";
            return (
              <li
                key={rule.id}
                className={cn(
                  "border-line bg-surface rounded-xl border p-4 shadow-xs transition-opacity",
                  !on && "opacity-80",
                )}
              >
                <div className="flex flex-wrap items-start gap-4">
                  <span
                    aria-hidden="true"
                    className="bg-muted text-fg-secondary flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums"
                  >
                    {index + 1}
                  </span>
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <p className="text-fg flex flex-wrap items-center gap-2 font-medium">
                      <span>
                        <span className="sr-only">{index + 1}. </span>
                        {rule.name}
                      </span>
                      <Badge tone={on ? "success" : "neutral"} dot>
                        {on ? "On" : "Off"}
                      </Badge>
                      {rule.dry_run ? <Badge tone="warning">Dry run</Badge> : null}
                    </p>
                    <RuleSummary rule={rule} names={names} />
                  </div>
                  {canManage ? (
                    <div className="flex items-center gap-1">
                      <Switch
                        checked={on}
                        disabled={toggling === rule.id}
                        aria-label={`${rule.name} on`}
                        onCheckedChange={(enabled) => quick.setEnabled.mutate({ rule, enabled })}
                        className="mr-2"
                      />
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Move ${rule.name} up`}
                        disabled={index === 0}
                        onClick={() => quick.reorder.mutate(moveRule(ids, index, -1))}
                      >
                        <ArrowUp aria-hidden="true" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Move ${rule.name} down`}
                        disabled={index === ordered.length - 1}
                        onClick={() => quick.reorder.mutate(moveRule(ids, index, 1))}
                      >
                        <ArrowDown aria-hidden="true" />
                      </Button>
                      <Menu
                        trigger={
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`More for ${rule.name}`}
                          >
                            <Ellipsis aria-hidden="true" />
                          </Button>
                        }
                      >
                        <MenuLinkItem
                          render={
                            <Link
                              href={`/automations/edit/?id=${rule.id}`}
                              {...prefetch(ruleQuery(organizationId, rule.id))}
                            />
                          }
                        >
                          <Pencil aria-hidden="true" />
                          Edit
                        </MenuLinkItem>
                        <MenuItem tone="danger" onClick={() => void deleteRule(rule)}>
                          <Trash2 aria-hidden="true" />
                          Delete
                        </MenuItem>
                      </Menu>
                    </div>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ol>
      )}

      <TestPanel organizationId={organizationId} rules={ordered} names={names} />
    </div>
  );
}

function RuleSummary({ rule, names }: { rule: Rule; names: Names }) {
  const conditions = rule.definition.conditions ?? [];
  return (
    <dl className="text-fg-secondary grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
      <dt className="text-fg-muted">When</dt>
      <dd>
        {TRIGGER_LABELS[rule.trigger]}
        {rule.trigger === "no_reply" && rule.no_reply_minutes
          ? ` (${rule.no_reply_minutes} min)`
          : ""}
      </dd>
      <dt className="text-fg-muted">If</dt>
      <dd>
        {conditions.length === 0
          ? "always"
          : conditions.map((condition) => describeCondition(condition, names)).join("; ")}
      </dd>
      <dt className="text-fg-muted">Then</dt>
      <dd>{rule.definition.actions.map((action) => describeAction(action, names)).join("; ")}</dd>
    </dl>
  );
}

/**
 * Try a made-up message against the current rules. Nothing is sent or changed; the server only
 * reports which rule would act and why the others did not.
 */
function TestPanel({
  organizationId,
  rules,
  names,
}: {
  organizationId: string;
  rules: Rule[];
  names: Names;
}) {
  const test = useRuleTest(organizationId);
  const [trigger, setTrigger] = useState<Trigger>("message_received");
  const [text, setText] = useState("");
  const [firstMessage, setFirstMessage] = useState(false);
  const [reopened, setReopened] = useState(false);
  const [minutes, setMinutes] = useState("");
  const [tagIds, setTagIds] = useState("");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    test.mutate({
      trigger,
      text: trigger === "no_reply" ? null : text,
      message_type: "text",
      first_message: trigger === "conversation_opened" || firstMessage,
      conversation_reopened: trigger === "conversation_reopened" || reopened,
      no_reply_minutes: trigger === "no_reply" ? Number(minutes) || null : null,
      contact_tag_ids: splitList(tagIds)
        .map((name) => [...names.tags].find(([, tagName]) => tagName === name)?.[0])
        .filter((id): id is string => Boolean(id)),
    });
  };

  return (
    <section aria-labelledby="test-heading" className="bg-subtle space-y-3 rounded p-4">
      <h2 id="test-heading" className="font-semibold">
        Test the rules
      </h2>
      <p className="text-fg-muted text-sm">
        Nothing is sent. This shows which rule would act on a message like this one right now.
      </p>
      <form onSubmit={onSubmit} className="grid gap-3 sm:grid-cols-2">
        <SelectField
          label="What happens"
          value={trigger}
          onChange={(event) => setTrigger(event.target.value as Trigger)}
        >
          {Object.entries(TRIGGER_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
        {trigger === "no_reply" ? (
          <TextField
            label="Minutes without a reply"
            type="number"
            min={1}
            value={minutes}
            onChange={(event) => setMinutes(event.target.value)}
          />
        ) : (
          <TextField
            label="Customer message"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        )}
        <TextField
          label="Contact tags"
          hint="Tag names, separated by commas"
          value={tagIds}
          onChange={(event) => setTagIds(event.target.value)}
        />
        <div className="space-y-1 pt-6">
          {trigger === "message_received" ? (
            <>
              <Checkbox
                label="First message from this customer"
                checked={firstMessage}
                onChange={setFirstMessage}
              />
              <Checkbox
                label="Conversation was resolved before"
                checked={reopened}
                onChange={setReopened}
              />
            </>
          ) : null}
        </div>
        <div className="sm:col-span-2">
          <Button type="submit" busy={test.isPending}>
            Test
          </Button>
        </div>
      </form>
      <FormError error={test.error} />
      {test.data ? <TestOutcome result={test.data} rules={rules} names={names} /> : null}
    </section>
  );
}

function TestOutcome({
  result,
  rules,
  names,
}: {
  result: TestResult;
  rules: Rule[];
  names: Names;
}) {
  const nameOf = (id: string) => rules.find((rule) => rule.id === id)?.name ?? "a rule";
  return (
    <div className="space-y-2 text-sm" aria-live="polite">
      <p className="font-medium">
        {result.matched_rule_id
          ? `${nameOf(result.matched_rule_id)} would act.`
          : "No rule would act. The conversation keeps its usual routing."}
      </p>
      {result.actions.length > 0 ? (
        <ul className="list-disc pl-5">
          {result.actions.map((action, index) => (
            <li key={index}>{describeAction(action, names)}</li>
          ))}
        </ul>
      ) : null}
      {result.dry_run_rule_ids.length > 0 ? (
        <p>Also recorded in dry run: {result.dry_run_rule_ids.map(nameOf).join(", ")}</p>
      ) : null}
      {result.not_checked.length > 0 ? (
        <p className="text-fg-muted">Not checked here: {result.not_checked.join(", ")}</p>
      ) : null}
      <details>
        <summary className="cursor-pointer">Why each rule did or did not match</summary>
        <ul className="mt-2 space-y-1">
          {result.rules.map((rule) => (
            <li key={rule.rule_id}>
              <span className="font-medium">{rule.name}</span>:{" "}
              {!rule.listens
                ? "listens for something else"
                : rule.matched
                  ? "matches"
                  : rule.checks
                      .filter((check) => !check.matched)
                      .map((check) => check.note ?? check.type)
                      .join(", ") || "does not match"}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
