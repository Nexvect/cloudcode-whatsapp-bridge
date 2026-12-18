"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, Notice, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import {
  useRuleMutations,
  useRules,
  useRuleTest,
  type Rule,
  type TestResult,
  type Trigger,
} from "@/features/automation/api";
import {
  describeAction,
  describeCondition,
  moveRule,
  splitList,
  TRIGGER_LABELS,
  type Names,
} from "@/features/automation/rule-form";
import { AutomationNav, Badge, Checkbox, useNames } from "@/features/automation/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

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
  const mutations = useRuleMutations(organizationId);
  const confirm = useConfirm();
  const [notice, setNotice] = useState<string | null>(null);

  const ordered = [...(rules.data ?? [])].sort((a, b) => a.priority - b.priority);
  const ids = ordered.map((rule) => rule.id);
  const busy =
    mutations.reorder.isPending || mutations.update.isPending || mutations.remove.isPending;
  const error = mutations.reorder.error ?? mutations.update.error ?? mutations.remove.error;

  const move = (index: number, delta: number) => {
    setNotice(null);
    mutations.reorder.mutate(moveRule(ids, index, delta));
  };
  const toggle = (rule: Rule) => {
    setNotice(null);
    mutations.update.mutate(
      { ruleId: rule.id, body: { enabled: rule.status !== "active", version: rule.version } },
      {
        onSuccess: (saved) =>
          setNotice(`${saved.name} is ${saved.status === "active" ? "on" : "off"}.`),
      },
    );
  };
  const remove = async (rule: Rule) => {
    const ok = await confirm({
      title: `Delete the rule “${rule.name}”?`,
      description: "It stops running straight away. Its run log stays.",
      confirmLabel: "Delete rule",
      tone: "danger",
    });
    if (!ok) return;
    setNotice(null);
    mutations.remove.mutate(rule.id, { onSuccess: () => setNotice(`${rule.name} was deleted.`) });
  };

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Automations">
        {canManage ? (
          <Link
            href="/automations/edit/"
            className="bg-accent text-on-accent hover:bg-accent-hover inline-flex h-9 items-center rounded-md px-3 text-sm font-medium shadow-xs transition-colors"
          >
            New rule
          </Link>
        ) : null}
      </PageHeader>
      <AutomationNav current="/automations/" />
      <p className="text-fg-muted text-sm">
        Rules are checked from top to bottom on each customer message. The first live rule that
        matches acts, and the rest are skipped. Rules in dry run only record what they would do.
      </p>

      <FormError error={error} />
      {notice ? <Notice>{notice}</Notice> : null}

      {rules.isPending ? <Loading /> : null}
      <FormError error={rules.error} />
      {rules.data && ordered.length === 0 ? (
        <p className="border-line-strong text-fg-muted rounded border border-dashed p-6 text-sm">
          No rules yet. {canManage ? "Add one to answer or route conversations automatically." : ""}
        </p>
      ) : null}

      <ol className="space-y-3">
        {ordered.map((rule, index) => (
          <li key={rule.id} className="border-line rounded border p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <p className="font-medium">
                  {index + 1}. {rule.name}{" "}
                  <Badge tone={rule.status === "active" ? "green" : "gray"}>
                    {rule.status === "active" ? "On" : "Off"}
                  </Badge>{" "}
                  {rule.dry_run ? <Badge tone="amber">Dry run</Badge> : null}
                </p>
                <p className="text-fg-muted text-sm">
                  {TRIGGER_LABELS[rule.trigger]}
                  {rule.trigger === "no_reply" && rule.no_reply_minutes
                    ? ` (${rule.no_reply_minutes} min)`
                    : ""}
                </p>
                <RuleSummary rule={rule} names={names} />
              </div>
              {canManage ? (
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    aria-label={`Move ${rule.name} up`}
                    disabled={busy || index === 0}
                    onClick={() => move(index, -1)}
                  >
                    Up
                  </Button>
                  <Button
                    variant="secondary"
                    aria-label={`Move ${rule.name} down`}
                    disabled={busy || index === ordered.length - 1}
                    onClick={() => move(index, 1)}
                  >
                    Down
                  </Button>
                  <Button variant="secondary" disabled={busy} onClick={() => toggle(rule)}>
                    {rule.status === "active" ? "Turn off" : "Turn on"}
                  </Button>
                  <Link
                    href={`/automations/edit/?id=${rule.id}`}
                    className="border-line-strong rounded border px-3 py-2 text-sm font-medium"
                  >
                    Edit
                  </Link>
                  <Button variant="danger" disabled={busy} onClick={() => remove(rule)}>
                    Delete
                  </Button>
                </div>
              ) : null}
            </div>
          </li>
        ))}
      </ol>

      <TestPanel organizationId={organizationId} rules={ordered} names={names} />
    </div>
  );
}

function RuleSummary({ rule, names }: { rule: Rule; names: Names }) {
  const conditions = rule.definition.conditions ?? [];
  return (
    <div className="text-sm">
      <p>
        <span className="text-fg-muted">When: </span>
        {conditions.length === 0
          ? "always"
          : conditions.map((condition) => describeCondition(condition, names)).join("; ")}
      </p>
      <p>
        <span className="text-fg-muted">Then: </span>
        {rule.definition.actions.map((action) => describeAction(action, names)).join("; ")}
      </p>
    </div>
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
