"use client";

import { ArrowDown, ArrowUp, CircleAlert, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, type FormEvent, type ReactNode } from "react";

import { buttonClasses } from "@/components/ui/button";
import { SectionCard } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { Button, ErrorSummary, FormError, SelectField, TextField } from "@/components/ui/form";
import { Menu, MenuItem } from "@/components/ui/menu";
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
  actionId,
  CONDITION_LABELS,
  conditionId,
  conditionTypesFor,
  describeRule,
  MAX_ACTIONS,
  MAX_CONDITIONS,
  newAction,
  newCondition,
  RULE_ACTIONS_ID,
  RULE_COOLDOWN_ID,
  RULE_NAME_ID,
  RULE_NO_REPLY_ID,
  ruleProblems,
  splitList,
  TRIGGER_LABELS,
  triggerNoun,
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
import { useUnsavedChanges } from "@/lib/forms/use-unsaved-changes";
import { knownTimeZone } from "@/lib/time-zones";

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
  if (ruleId && rule.isPending) return <Loading shape="form" rows={4} />;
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
  const [initial] = useState<Draft>(() => draftOf(rule));
  const [draft, setDraft] = useState<Draft>(initial);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  const conditionTypes = conditionTypesFor(draft.trigger);
  // Problems show once someone tries to save, then update as they fix them.
  const [tried, setTried] = useState(false);
  const [problemFocus, setProblemFocus] = useState(0);
  const problems = useMemo(() => ruleProblems(draft, knownTimeZone), [draft]);
  const shown = tried ? problems : [];
  const problemFor = (fieldId: string) =>
    shown.find((problem) => problem.fieldId === fieldId)?.message;
  const saving = create.isPending || update.isPending;
  const saved = create.isSuccess || update.isSuccess;
  useUnsavedChanges(!saving && !saved && JSON.stringify(draft) !== JSON.stringify(initial));

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    setTried(true);
    if (problems.length > 0) {
      setProblemFocus((key) => key + 1);
      return;
    }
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

  const moveAction = (index: number, by: -1 | 1) => {
    const actions = [...draft.actions];
    const [moved] = actions.splice(index, 1);
    actions.splice(index + by, 0, moved!);
    set({ actions });
  };

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader
        title={rule ? `Edit ${rule.name}` : "New rule"}
        description={describeRule({
          trigger: draft.trigger,
          noReplyMinutes: Number(draft.noReplyMinutes) || null,
          conditions: draft.conditions.length,
          actions: draft.actions.length,
        })}
      >
        <Link href="/automations/" className={buttonClasses({ variant: "ghost" })}>
          Back to rules
        </Link>
      </PageHeader>

      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <ErrorSummary problems={shown} focusKey={problemFocus} title="Fix these to save the rule" />
        <SectionCard title="About this rule">
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField
              id={RULE_NAME_ID}
              label="Name"
              required
              maxLength={100}
              error={problemFor(RULE_NAME_ID)}
              value={draft.name}
              onChange={(event) => set({ name: event.target.value })}
            />
            <TextField
              label="Description"
              maxLength={1000}
              value={draft.description}
              onChange={(event) => set({ description: event.target.value })}
            />
          </div>
        </SectionCard>

        <Block word="When" tone="info" title="What starts the rule">
          <div className="space-y-3">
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
            {rule ? (
              <p className="text-fg-muted -mt-1 text-xs">
                A rule keeps its trigger. Make a new rule for a different one.
              </p>
            ) : null}
            {draft.trigger === "no_reply" ? (
              <TextField
                id={RULE_NO_REPLY_ID}
                label="Minutes the customer waits without a reply"
                type="number"
                inputMode="numeric"
                required
                min={1}
                max={10080}
                hint="Up to 10080 minutes (a week)."
                error={problemFor(RULE_NO_REPLY_ID)}
                value={draft.noReplyMinutes}
                onChange={(event) => set({ noReplyMinutes: event.target.value })}
              />
            ) : null}
            <MultiPick
              legend="Only for these numbers (none ticked means every number)"
              options={phoneNumbers}
              selected={draft.phoneNumberIds}
              onChange={(phoneNumberIds) => set({ phoneNumberIds })}
              empty="No WhatsApp numbers are connected yet."
            />
          </div>
        </Block>

        <Joint />

        <Block
          word="If"
          tone="note"
          title={draft.conditions.length ? "All of these hold" : "Every time (no conditions)"}
          actions={
            <AddMenu
              label="Add condition"
              disabled={draft.conditions.length >= MAX_CONDITIONS}
              options={conditionTypes.map((type) => ({
                value: type,
                label: CONDITION_LABELS[type],
              }))}
              onAdd={(type) =>
                set({ conditions: [...draft.conditions, newCondition(type as ConditionType)] })
              }
            />
          }
        >
          {draft.conditions.length === 0 ? (
            <p className="text-fg-muted text-sm">
              With no conditions the rule acts on every {triggerNoun(draft.trigger)}. Add one to
              narrow it down.
            </p>
          ) : (
            <ol className="space-y-2">
              {draft.conditions.map((condition, index) => (
                <li key={`${index}-${condition.type}`}>
                  {index > 0 ? <Connector word="and" /> : null}
                  <Item
                    id={conditionId(index)}
                    problem={problemFor(conditionId(index))}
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
                </li>
              ))}
            </ol>
          )}
        </Block>

        <Joint />

        <Block
          word="Then"
          tone="success"
          title="Do these, in order"
          description="If one fails, the others still run and the run log says which."
          actions={
            <AddMenu
              label="Add action"
              disabled={draft.actions.length >= MAX_ACTIONS}
              options={(Object.keys(ACTION_LABELS) as ActionType[]).map((type) => ({
                value: type,
                label: ACTION_LABELS[type],
              }))}
              onAdd={(type) => set({ actions: [...draft.actions, newAction(type as ActionType)] })}
            />
          }
        >
          {problemFor(RULE_ACTIONS_ID) ? (
            <p
              id={RULE_ACTIONS_ID}
              tabIndex={-1}
              className="text-danger-fg mb-3 flex items-start gap-1.5 text-sm outline-none"
            >
              <CircleAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
              {problemFor(RULE_ACTIONS_ID)}
            </p>
          ) : null}
          {draft.actions.length === 0 ? (
            <p className="text-fg-muted text-sm">Add at least one action.</p>
          ) : (
            <ol className="space-y-2">
              {draft.actions.map((action, index) => (
                <li key={`${index}-${action.type}`}>
                  {index > 0 ? <Connector word="then" /> : null}
                  <Item
                    id={actionId(index)}
                    problem={problemFor(actionId(index))}
                    number={index + 1}
                    title={ACTION_LABELS[action.type]}
                    onRemove={() =>
                      set({ actions: draft.actions.filter((_, other) => other !== index) })
                    }
                    onMoveUp={index > 0 ? () => moveAction(index, -1) : undefined}
                    onMoveDown={
                      index < draft.actions.length - 1 ? () => moveAction(index, 1) : undefined
                    }
                  >
                    <ActionFields
                      organizationId={organizationId}
                      action={action}
                      onChange={(next) =>
                        set({
                          actions: draft.actions.map((old, other) =>
                            other === index ? next : old,
                          ),
                        })
                      }
                    />
                  </Item>
                </li>
              ))}
            </ol>
          )}
        </Block>

        <SectionCard title="Safety">
          <div className="space-y-3">
            <TextField
              id={RULE_COOLDOWN_ID}
              label="Wait before acting on the same conversation again (seconds)"
              type="number"
              inputMode="numeric"
              min={0}
              max={86400}
              hint="Stops the rule answering the same chat over and over. 600 is ten minutes."
              error={problemFor(RULE_COOLDOWN_ID)}
              value={draft.cooldownSeconds}
              onChange={(event) => set({ cooldownSeconds: event.target.value })}
            />
            <Checkbox
              label="Dry run: record what the rule would do, without doing it"
              checked={draft.dryRun}
              onChange={(dryRun) => set({ dryRun })}
            />
            <Checkbox label="On" checked={draft.enabled} onChange={(enabled) => set({ enabled })} />
          </div>
        </SectionCard>

        <FormError error={create.error ?? update.error} />
        <div className="flex justify-end gap-2">
          <Link href="/automations/" className={buttonClasses({ variant: "ghost" })}>
            Cancel
          </Link>
          <Button type="submit" busy={saving}>
            Save rule
          </Button>
        </div>
      </form>
    </div>
  );
}

const BLOCK_TONES = {
  info: "bg-info-subtle text-info-fg border-info-line",
  note: "bg-note-subtle text-note-fg border-note-line",
  success: "bg-success-subtle text-success-fg border-success-line",
} as const;

/** One part of the sentence "When … If … Then …". */
function Block({
  word,
  tone,
  title,
  description,
  actions,
  children,
}: {
  word: string;
  tone: keyof typeof BLOCK_TONES;
  title: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={`${word}: ${title}`}
      className="border-line bg-surface rounded-xl border shadow-xs"
    >
      <header className="border-line-subtle flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3">
        <div className="flex items-center gap-3">
          <span
            className={cn(
              "rounded-md border px-2 py-0.5 text-xs font-bold tracking-wide uppercase",
              BLOCK_TONES[tone],
            )}
          >
            {word}
          </span>
          <div>
            <h2 className="text-fg text-sm font-semibold">{title}</h2>
            {description ? <p className="text-fg-muted text-xs">{description}</p> : null}
          </div>
        </div>
        {actions}
      </header>
      <div className="p-5">{children}</div>
    </section>
  );
}

/** The short line between two blocks. */
function Joint() {
  return <div aria-hidden="true" className="bg-line-strong mx-auto -my-2 h-4 w-px" />;
}

function Connector({ word }: { word: string }) {
  return (
    <p className="text-fg-muted my-1 pl-3 text-xs font-semibold tracking-wide uppercase">{word}</p>
  );
}

function AddMenu({
  label,
  options,
  disabled,
  onAdd,
}: {
  label: string;
  options: { value: string; label: string }[];
  disabled: boolean;
  onAdd: (value: string) => void;
}) {
  return (
    <Menu
      align="end"
      trigger={
        <button
          type="button"
          disabled={disabled || options.length === 0}
          className={buttonClasses({ variant: "secondary", size: "sm" })}
        >
          <Plus aria-hidden="true" />
          {label}
        </button>
      }
    >
      {options.map((option) => (
        <MenuItem key={option.value} onClick={() => onAdd(option.value)}>
          {option.label}
        </MenuItem>
      ))}
    </Menu>
  );
}

function Item({
  id,
  problem,
  title,
  number,
  onRemove,
  onMoveUp,
  onMoveDown,
  children,
}: {
  id: string;
  problem?: string;
  title: string;
  number?: number;
  onRemove: () => void;
  onMoveUp?: () => void;
  onMoveDown?: () => void;
  children: ReactNode;
}) {
  return (
    <fieldset
      id={id}
      tabIndex={-1}
      aria-describedby={problem ? `${id}-problem` : undefined}
      className={cn(
        "bg-surface-raised space-y-3 rounded-lg border p-3 outline-none",
        problem ? "border-danger-line" : "border-line",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <legend className="flex items-center gap-2 text-sm font-medium">
          {number ? (
            <span
              aria-hidden="true"
              className="bg-fg text-surface flex size-5 items-center justify-center rounded-full text-xs tabular-nums"
            >
              {number}
            </span>
          ) : null}
          {title}
        </legend>
        <div className="flex items-center gap-1">
          {onMoveUp || onMoveDown ? (
            <>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Move up: ${title}`}
                disabled={!onMoveUp}
                onClick={onMoveUp}
              >
                <ArrowUp aria-hidden="true" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Move down: ${title}`}
                disabled={!onMoveDown}
                onClick={onMoveDown}
              >
                <ArrowDown aria-hidden="true" />
              </Button>
            </>
          ) : null}
          <Button variant="ghost" size="icon-sm" aria-label={`Remove: ${title}`} onClick={onRemove}>
            <X aria-hidden="true" />
          </Button>
        </div>
      </div>
      {children}
      {problem ? (
        <p id={`${id}-problem`} className="text-danger-fg flex items-start gap-1.5 text-sm">
          <CircleAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
          {problem}
        </p>
      ) : null}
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
        className="border-line-strong bg-surface mt-1 w-full rounded-md border px-3 py-2 font-normal"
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
              className="border-line-strong bg-surface mt-1 w-full rounded-md border px-3 py-2 font-normal"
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
