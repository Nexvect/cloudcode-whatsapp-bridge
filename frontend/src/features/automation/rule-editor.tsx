"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader, PermissionDenied } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useRule,
  useRuleMutations,
  type Action,
  type Condition,
  type Rule,
  type Trigger,
} from "@/features/automation/api";
import {
  ACTION_LABELS,
  CONDITION_LABELS,
  conditionTypesFor,
  MAX_ACTIONS,
  MAX_CONDITIONS,
  newAction,
  newCondition,
  splitList,
  TRIGGER_LABELS,
  WEEKDAYS,
  type ActionType,
  type ConditionType,
} from "@/features/automation/rule-form";
import { Checkbox, MultiPick, usePhoneNumbers } from "@/features/automation/shared";
import { useTags } from "@/features/contacts/api";
import { useMembers, useTeams } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useTemplates } from "@/features/whatsapp/api";
import { useAuth } from "@/lib/auth/auth-provider";

export function RuleEditor({ ruleId }: { ruleId: string | null }) {
  return (
    <RequirePermission permission="automation.read" what="automations">
      {(organizationId) => <LoadRule organizationId={organizationId} ruleId={ruleId} />}
    </RequirePermission>
  );
}

function LoadRule({ organizationId, ruleId }: { organizationId: string; ruleId: string | null }) {
  const { can } = useAuth();
  const rule = useRule(organizationId, ruleId);
  if (!can("automation.manage")) return <PermissionDenied what="changing automations" />;
  if (ruleId && rule.isPending) return <Loading />;
  if (ruleId && rule.error) return <QueryError query={rule} what="this rule" />;
  return <Editor organizationId={organizationId} rule={rule.data ?? null} />;
}

type Draft = {
  name: string;
  description: string;
  trigger: Trigger;
  noReplyMinutes: string;
  cooldownSeconds: string;
  dryRun: boolean;
  enabled: boolean;
  phoneNumberIds: string[];
  conditions: Condition[];
  actions: Action[];
};

function draftOf(rule: Rule | null): Draft {
  return {
    name: rule?.name ?? "",
    description: rule?.description ?? "",
    trigger: rule?.trigger ?? "message_received",
    noReplyMinutes: rule?.no_reply_minutes ? String(rule.no_reply_minutes) : "",
    cooldownSeconds: String(rule?.cooldown_seconds ?? 600),
    // A new rule starts in dry run, so it can be watched in the run log before it answers anyone.
    dryRun: rule?.dry_run ?? true,
    enabled: rule ? rule.status === "active" : true,
    phoneNumberIds: rule?.phone_number_ids ?? [],
    conditions: rule?.definition.conditions ?? [],
    actions: rule?.definition.actions ?? [newAction("reply_text")],
  };
}

function Editor({ organizationId, rule }: { organizationId: string; rule: Rule | null }) {
  const router = useRouter();
  const { create, update } = useRuleMutations(organizationId);
  const phoneNumbers = usePhoneNumbers(organizationId);
  const [draft, setDraft] = useState<Draft>(() => draftOf(rule));
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  const conditionTypes = conditionTypesFor(draft.trigger);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const changes = {
      name: draft.name.trim(),
      description: draft.description.trim() || null,
      no_reply_minutes: draft.trigger === "no_reply" ? Number(draft.noReplyMinutes) || null : null,
      cooldown_seconds: Number(draft.cooldownSeconds) || 0,
      dry_run: draft.dryRun,
      enabled: draft.enabled,
      phone_number_ids: draft.phoneNumberIds,
      definition: {
        schema_version: 1 as const,
        conditions: draft.conditions,
        actions: draft.actions,
      },
    };
    const done = { onSuccess: () => router.push("/automations/") };
    if (rule) {
      // The trigger cannot change after creation; a different trigger is a different rule.
      update.mutate({ ruleId: rule.id, body: { ...changes, version: rule.version } }, done);
    } else {
      create.mutate({ ...changes, trigger: draft.trigger }, done);
    }
  };

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader title={rule ? `Edit ${rule.name}` : "New rule"}>
        <Link href="/automations/" className="text-sm underline">
          Back to rules
        </Link>
      </PageHeader>

      <form onSubmit={onSubmit} className="space-y-6">
        <section className="space-y-3">
          <TextField
            label="Name"
            required
            maxLength={120}
            value={draft.name}
            onChange={(event) => set({ name: event.target.value })}
          />
          <TextField
            label="Description"
            maxLength={500}
            value={draft.description}
            onChange={(event) => set({ description: event.target.value })}
          />
          <SelectField
            label="When to check this rule"
            value={draft.trigger}
            disabled={Boolean(rule)}
            onChange={(event) => {
              const trigger = event.target.value as Trigger;
              const allowed = new Set(conditionTypesFor(trigger));
              set({
                trigger,
                conditions: draft.conditions.filter((condition) => allowed.has(condition.type)),
              });
            }}
          >
            {Object.entries(TRIGGER_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </SelectField>
          {draft.trigger === "no_reply" ? (
            <TextField
              label="Minutes the customer waits without a reply"
              type="number"
              required
              min={1}
              max={10080}
              value={draft.noReplyMinutes}
              onChange={(event) => set({ noReplyMinutes: event.target.value })}
            />
          ) : null}
          <TextField
            label="Wait before acting on the same conversation again (seconds)"
            type="number"
            min={0}
            max={86400}
            value={draft.cooldownSeconds}
            onChange={(event) => set({ cooldownSeconds: event.target.value })}
          />
          <MultiPick
            legend="Only for these numbers (none ticked means every number)"
            options={phoneNumbers}
            selected={draft.phoneNumberIds}
            onChange={(phoneNumberIds) => set({ phoneNumberIds })}
            empty="No WhatsApp numbers are connected yet."
          />
          <Checkbox
            label="Dry run: record what the rule would do, without doing it"
            checked={draft.dryRun}
            onChange={(dryRun) => set({ dryRun })}
          />
          <Checkbox label="On" checked={draft.enabled} onChange={(enabled) => set({ enabled })} />
        </section>

        <ListSection
          title="Conditions"
          hint="All conditions must hold. With none, the rule acts every time."
          addLabel="Add condition"
          options={conditionTypes.map((type) => ({ value: type, label: CONDITION_LABELS[type] }))}
          canAdd={draft.conditions.length < MAX_CONDITIONS}
          onAdd={(type) =>
            set({ conditions: [...draft.conditions, newCondition(type as ConditionType)] })
          }
        >
          {draft.conditions.map((condition, index) => (
            <Item
              key={`${index}-${condition.type}`}
              title={CONDITION_LABELS[condition.type]}
              onRemove={() =>
                set({ conditions: draft.conditions.filter((_, other) => other !== index) })
              }
            >
              <ConditionFields
                organizationId={organizationId}
                condition={condition}
                onChange={(next) =>
                  set({
                    conditions: draft.conditions.map((old, other) =>
                      other === index ? next : old,
                    ),
                  })
                }
              />
            </Item>
          ))}
        </ListSection>

        <ListSection
          title="Actions"
          hint="Done in this order. If one fails, the others still run and the run log says which."
          addLabel="Add action"
          options={(Object.keys(ACTION_LABELS) as ActionType[]).map((type) => ({
            value: type,
            label: ACTION_LABELS[type],
          }))}
          canAdd={draft.actions.length < MAX_ACTIONS}
          onAdd={(type) => set({ actions: [...draft.actions, newAction(type as ActionType)] })}
        >
          {draft.actions.map((action, index) => (
            <Item
              key={`${index}-${action.type}`}
              title={ACTION_LABELS[action.type]}
              onRemove={() => set({ actions: draft.actions.filter((_, other) => other !== index) })}
            >
              <ActionFields
                organizationId={organizationId}
                action={action}
                onChange={(next) =>
                  set({
                    actions: draft.actions.map((old, other) => (other === index ? next : old)),
                  })
                }
              />
            </Item>
          ))}
        </ListSection>

        <FormError error={create.error ?? update.error} />
        <Button type="submit" busy={create.isPending || update.isPending}>
          Save rule
        </Button>
      </form>
    </div>
  );
}

function ListSection({
  title,
  hint,
  addLabel,
  options,
  canAdd,
  onAdd,
  children,
}: {
  title: string;
  hint: string;
  addLabel: string;
  options: { value: string; label: string }[];
  canAdd: boolean;
  onAdd: (value: string) => void;
  children: ReactNode;
}) {
  const [choice, setChoice] = useState(options[0]?.value ?? "");
  const value = options.some((option) => option.value === choice) ? choice : options[0]?.value;
  return (
    <section className="space-y-3">
      <h2 className="font-semibold">{title}</h2>
      <p className="text-fg-muted text-sm">{hint}</p>
      <div className="space-y-3">{children}</div>
      <div className="flex items-end gap-2">
        <SelectField
          label={`${addLabel}: type`}
          value={value}
          onChange={(event) => setChoice(event.target.value)}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </SelectField>
        <Button
          variant="secondary"
          disabled={!canAdd || !value}
          onClick={() => value && onAdd(value)}
        >
          {addLabel}
        </Button>
      </div>
    </section>
  );
}

function Item({
  title,
  onRemove,
  children,
}: {
  title: string;
  onRemove: () => void;
  children: ReactNode;
}) {
  return (
    <fieldset className="border-line space-y-3 rounded border p-3">
      <div className="flex items-center justify-between">
        <legend className="font-medium">{title}</legend>
        <Button variant="secondary" aria-label={`Remove: ${title}`} onClick={onRemove}>
          Remove
        </Button>
      </div>
      {children}
    </fieldset>
  );
}

function TextArea({
  label,
  value,
  onChange,
  maxLength,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  maxLength: number;
}) {
  return (
    <label className="block text-sm font-medium">
      {label}
      <textarea
        required
        maxLength={maxLength}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="border-line-strong mt-1 w-full rounded border px-3 py-2 font-normal"
        rows={3}
      />
    </label>
  );
}

function ConditionFields({
  organizationId,
  condition,
  onChange,
}: {
  organizationId: string;
  condition: Condition;
  onChange: (condition: Condition) => void;
}) {
  const tags = useTags(organizationId);
  switch (condition.type) {
    case "keywords":
      return (
        <>
          <TextField
            label="Keywords"
            hint="Separate words or phrases with commas"
            required
            defaultValue={condition.keywords.join(", ")}
            onChange={(event) =>
              onChange({ ...condition, keywords: splitList(event.target.value) })
            }
          />
          <SelectField
            label="Match"
            value={condition.mode ?? "contains"}
            onChange={(event) =>
              onChange({ ...condition, mode: event.target.value as typeof condition.mode })
            }
          >
            <option value="contains">Message contains a keyword</option>
            <option value="starts_with">Message starts with a keyword</option>
            <option value="exact">Message is exactly a keyword</option>
          </SelectField>
          <Checkbox
            label="Match upper and lower case exactly"
            checked={condition.case_sensitive ?? false}
            onChange={(case_sensitive) => onChange({ ...condition, case_sensitive })}
          />
        </>
      );
    case "regex":
      return (
        <>
          <TextField
            label="Pattern"
            hint="A regular expression. Very slow patterns count as no match."
            required
            value={condition.pattern}
            onChange={(event) => onChange({ ...condition, pattern: event.target.value })}
          />
          <Checkbox
            label="Match upper and lower case exactly"
            checked={condition.case_sensitive ?? false}
            onChange={(case_sensitive) => onChange({ ...condition, case_sensitive })}
          />
        </>
      );
    case "business_hours":
      return (
        <>
          <SelectField
            label="Applies"
            value={condition.inside === false ? "outside" : "inside"}
            onChange={(event) =>
              onChange({ ...condition, inside: event.target.value === "inside" })
            }
          >
            <option value="inside">Inside opening hours</option>
            <option value="outside">Outside opening hours</option>
          </SelectField>
          <TextField
            label="Time zone"
            hint="For example Asia/Karachi"
            required
            value={condition.timezone}
            onChange={(event) => onChange({ ...condition, timezone: event.target.value })}
          />
          {condition.windows.map((window, index) => {
            const setWindow = (patch: Partial<typeof window>) =>
              onChange({
                ...condition,
                windows: condition.windows.map((old, other) =>
                  other === index ? { ...old, ...patch } : old,
                ),
              });
            return (
              <div key={index} className="bg-subtle space-y-2 rounded p-2">
                <MultiPick
                  legend={`Opening hours ${index + 1}: days`}
                  options={WEEKDAYS.map((day) => ({ id: day, label: day }))}
                  selected={window.days}
                  onChange={(days) => setWindow({ days: days as typeof window.days })}
                />
                <div className="flex gap-2">
                  <TextField
                    label="Opens"
                    type="time"
                    required
                    value={window.start}
                    onChange={(event) => setWindow({ start: event.target.value })}
                  />
                  <TextField
                    label="Closes"
                    type="time"
                    required
                    value={window.end}
                    onChange={(event) => setWindow({ end: event.target.value })}
                  />
                </div>
                {condition.windows.length > 1 ? (
                  <Button
                    variant="secondary"
                    onClick={() =>
                      onChange({
                        ...condition,
                        windows: condition.windows.filter((_, other) => other !== index),
                      })
                    }
                  >
                    Remove these hours
                  </Button>
                ) : null}
              </div>
            );
          })}
          <Button
            variant="secondary"
            onClick={() =>
              onChange({
                ...condition,
                windows: [...condition.windows, { days: ["sat"], start: "10:00", end: "14:00" }],
              })
            }
          >
            Add opening hours
          </Button>
        </>
      );
    case "contact_tags":
      return (
        <>
          <SelectField
            label="Contact has"
            value={condition.match ?? "any"}
            onChange={(event) =>
              onChange({ ...condition, match: event.target.value as typeof condition.match })
            }
          >
            <option value="any">Any of these tags</option>
            <option value="all">All of these tags</option>
            <option value="none">None of these tags</option>
          </SelectField>
          <MultiPick
            legend="Tags"
            options={(tags.data ?? []).map((tag) => ({ id: tag.id, label: tag.name }))}
            selected={condition.tag_ids}
            onChange={(tag_ids) => onChange({ ...condition, tag_ids })}
            empty="No contact tags yet."
          />
        </>
      );
    case "first_message":
      return (
        <SelectField
          label="Message is"
          value={condition.value === false ? "no" : "yes"}
          onChange={(event) => onChange({ ...condition, value: event.target.value === "yes" })}
        >
          <option value="yes">The customer&apos;s first message</option>
          <option value="no">Not the customer&apos;s first message</option>
        </SelectField>
      );
    case "message_type":
      return (
        <TextField
          label="Message types"
          hint="Separate with commas: text, image, audio, video, document, location"
          required
          defaultValue={condition.message_types.join(", ")}
          onChange={(event) =>
            onChange({ ...condition, message_types: splitList(event.target.value) })
          }
        />
      );
  }
}

function ActionFields({
  organizationId,
  action,
  onChange,
}: {
  organizationId: string;
  action: Action;
  onChange: (action: Action) => void;
}) {
  const teams = useTeams(organizationId);
  const members = useMembers(organizationId);
  const tags = useTags(organizationId);
  const templates = useTemplates(organizationId);
  const teamOptions = (teams.data ?? [])
    .filter((team) => team.status === "active")
    .map((team) => ({ id: team.id, label: team.name }));
  const userOptions = (members.data ?? [])
    .filter((member) => member.status === "active")
    .map((member) => ({ id: member.user_id, label: member.full_name }));

  switch (action.type) {
    case "reply_text":
      return (
        <TextArea
          label="Reply"
          maxLength={4096}
          value={action.text}
          onChange={(text) => onChange({ ...action, text })}
        />
      );
    case "reply_template":
      return (
        <>
          <SelectField
            label="Template"
            required
            value={action.template_id}
            onChange={(event) => onChange({ ...action, template_id: event.target.value })}
          >
            <option value="">Choose a template</option>
            {(templates.data ?? [])
              .filter((template) => template.is_sendable)
              .map((template) => (
                <option key={template.id} value={template.id}>
                  {template.name} ({template.language})
                </option>
              ))}
          </SelectField>
          <label className="block text-sm font-medium">
            Body values, one per line, in order
            <textarea
              defaultValue={(action.body_parameters ?? []).join("\n")}
              onChange={(event) =>
                onChange({
                  ...action,
                  body_parameters: event.target.value
                    .split("\n")
                    .map((line) => line.trim())
                    .filter(Boolean),
                })
              }
              className="border-line-strong mt-1 w-full rounded border px-3 py-2 font-normal"
              rows={3}
            />
          </label>
        </>
      );
    case "assign_team":
      return (
        <SelectField
          label="Team"
          required
          value={action.team_id}
          onChange={(event) => onChange({ ...action, team_id: event.target.value })}
        >
          <option value="">Choose a team</option>
          {teamOptions.map((team) => (
            <option key={team.id} value={team.id}>
              {team.label}
            </option>
          ))}
        </SelectField>
      );
    case "assign_user":
      return (
        <SelectField
          label="Person"
          required
          value={action.user_id}
          onChange={(event) => onChange({ ...action, user_id: event.target.value })}
        >
          <option value="">Choose a person</option>
          {userOptions.map((user) => (
            <option key={user.id} value={user.id}>
              {user.label}
            </option>
          ))}
        </SelectField>
      );
    case "add_tags":
      return (
        <MultiPick
          legend="Tags to add"
          options={(tags.data ?? []).map((tag) => ({ id: tag.id, label: tag.name }))}
          selected={action.tag_ids}
          onChange={(tag_ids) => onChange({ ...action, tag_ids })}
          empty="No contact tags yet."
        />
      );
    case "add_note":
      return (
        <TextArea
          label="Note"
          maxLength={2000}
          value={action.text}
          onChange={(text) => onChange({ ...action, text })}
        />
      );
    case "notify":
      return (
        <>
          <TextArea
            label="Message"
            maxLength={500}
            value={action.message}
            onChange={(message) => onChange({ ...action, message })}
          />
          <MultiPick
            legend="People"
            options={userOptions}
            selected={action.user_ids ?? []}
            onChange={(user_ids) => onChange({ ...action, user_ids })}
          />
          <MultiPick
            legend="Teams"
            options={teamOptions}
            selected={action.team_ids ?? []}
            onChange={(team_ids) => onChange({ ...action, team_ids })}
          />
        </>
      );
  }
}
