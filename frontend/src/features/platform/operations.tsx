"use client";

/**
 * Platform console: health across organizations, the number kill switch, dead background
 * events, webhooks that need a look, and read-only support access.
 */
import { useState } from "react";

import {
  Button,
  ErrorSummary,
  FormError,
  Notice,
  SelectField,
  TextField,
} from "@/components/ui/form";
import { Loading, PageHeader, PermissionDenied } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useDeadEvents,
  useMySupportGrants,
  useOperationsMutations,
  useOrganizationHealth,
  useOrganizationNumbers,
  useOverview,
  useReviewWebhooks,
  useSupportGrantMutations,
  type OrganizationHealth,
  type OrganizationStatus,
} from "@/features/platform/api";
import { formatDuration } from "@/features/reports/api";
import { describeCounts } from "@/features/reports/reports";
import { useAuth } from "@/lib/auth/auth-provider";
import { hasPlatformPermission } from "@/lib/auth/permissions";
import { minLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { useConfirm } from "@/components/ui/confirm";

export function PlatformOperations() {
  const { me } = useAuth();
  if (!hasPlatformPermission(me, "platform.operations.read")) {
    return <PermissionDenied what="the platform console" />;
  }
  const canManage = hasPlatformPermission(me, "platform.operations.manage");
  const canPause = hasPlatformPermission(me, "platform.outbound.pause");
  const canSupport = hasPlatformPermission(me, "platform.support_access");
  return (
    <>
      <PageHeader title="Operations" />
      <OverviewCards />
      <Organizations canPause={canPause} canManage={canManage} />
      <DeadEvents canManage={canManage} />
      <Webhooks canManage={canManage} />
      {canSupport ? <SupportAccess /> : null}
    </>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-line rounded border p-3">
      <div className="text-fg-muted text-xs uppercase">{title}</div>
      <div className="mt-1 text-sm">{children}</div>
    </div>
  );
}

function OverviewCards() {
  const overview = useOverview();
  if (overview.isPending) return <Loading shape="cards" />;
  if (overview.isError) return <QueryError query={overview} what="the overview" />;
  const data = overview.data;
  return (
    <section className="mb-8 grid grid-cols-2 gap-3 md:grid-cols-3">
      <Card title="Sending">
        {data.platform_sending_paused ? (
          <span className="text-danger-fg font-medium">Paused for the whole platform</span>
        ) : (
          "On"
        )}
        {data.paused_organizations ? ` · ${data.paused_organizations} organizations paused` : ""}
      </Card>
      <Card title="Background events">
        {data.outbox.pending} pending (oldest {formatDuration(data.outbox.oldest_pending_seconds)}),{" "}
        <span className={data.outbox.dead ? "text-danger-fg font-medium" : ""}>
          {data.outbox.dead} dead
        </span>
      </Card>
      <Card title="Webhooks waiting">
        {data.webhooks.waiting} (oldest {formatDuration(data.webhooks.oldest_waiting_seconds)})
      </Card>
      <Card title="Webhooks, last day">{describeCounts(data.webhooks.by_state_last_day)}</Card>
      <Card title="Outbound, last 15 min">{describeCounts(data.outbound_last_15_minutes)}</Card>
      <Card title="Bulk runs">{describeCounts(data.bulk_runs_active)}</Card>
    </section>
  );
}

function Organizations({ canPause, canManage }: { canPause: boolean; canManage: boolean }) {
  const health = useOrganizationHealth();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="mb-8">
      <h2 className="mb-2 font-medium">Organizations</h2>
      {health.isPending ? (
        <Loading shape="table" columns={5} />
      ) : health.isError ? (
        <QueryError query={health} what="system health" />
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">Name</th>
              <th>Status</th>
              <th>Connections</th>
              <th>Numbers</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {health.data.items.map((organization) => (
              <OrganizationRow
                key={organization.id}
                organization={organization}
                expanded={open === organization.id}
                onToggle={() => setOpen(open === organization.id ? null : organization.id)}
                canPause={canPause}
                canManage={canManage}
              />
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function OrganizationRow({
  organization,
  expanded,
  onToggle,
  canPause,
  canManage,
}: {
  organization: OrganizationHealth;
  expanded: boolean;
  onToggle: () => void;
  canPause: boolean;
  canManage: boolean;
}) {
  return (
    <>
      <tr className="border-b align-top">
        <td className="py-2">
          {organization.name}
          {organization.sending_paused ? (
            <span className="text-danger-fg ml-2 text-xs">sending paused</span>
          ) : null}
        </td>
        <td>{organization.status}</td>
        <td>{describeCounts(organization.connections_by_state)}</td>
        <td>
          {organization.numbers}
          {organization.numbers_paused ? `, ${organization.numbers_paused} paused` : ""}
          {organization.numbers_low_quality
            ? `, ${organization.numbers_low_quality} low quality`
            : ""}
        </td>
        <td className="text-right">
          <Button variant="secondary" onClick={onToggle}>
            {expanded ? "Hide numbers" : "Numbers"}
          </Button>
        </td>
      </tr>
      {expanded ? (
        <tr className="border-b">
          <td colSpan={5} className="bg-subtle p-3">
            {canManage ? <OrganizationStatusControl organization={organization} /> : null}
            <Numbers organizationId={organization.id} canPause={canPause} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

const STATUS_ACTIONS: { status: OrganizationStatus; label: string; hint: string }[] = [
  { status: "active", label: "Active", hint: "Members can sign in and messages are sent." },
  {
    status: "suspended",
    label: "Suspended",
    hint: "Members are locked out, bulk runs pause and waiting messages are not sent. Data is kept.",
  },
  {
    status: "archived",
    label: "Archived",
    hint: "As suspended, for an organization that has left. Data is kept.",
  },
];

function OrganizationStatusControl({ organization }: { organization: OrganizationHealth }) {
  const { setOrganizationStatus } = useOperationsMutations();
  const [status, setStatus] = useState<OrganizationStatus>(organization.status);
  const [reason, setReason] = useState("");
  const chosen = STATUS_ACTIONS.find((action) => action.status === status);
  const v = useFormValidation({
    fields: {
      status: {
        label: "Organization status",
        onSubmitOnly: true,
        rules: [
          (value) =>
            value === organization.status
              ? `It's already ${chosen?.label.toLowerCase()}. Pick another status.`
              : null,
        ],
      },
      reason: {
        label: "Reason",
        rules: [
          required("Say why, for the audit log."),
          minLength(3, "Write a few words, so the audit log explains it."),
        ],
      },
    },
    serverError: setOrganizationStatus.error,
  });
  const submit = v.handleSubmit(() =>
    setOrganizationStatus.mutate(
      { organizationId: organization.id, status, reason },
      {
        onSuccess: () => {
          setReason("");
          v.reset();
        },
      },
    ),
  );
  return (
    <form {...v.formProps} onSubmit={submit} className="mb-4 space-y-3 text-sm">
      <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
      <div className="flex flex-wrap items-start gap-3">
        <SelectField
          label="Organization status"
          value={status}
          onChange={(event) => setStatus(event.target.value as OrganizationStatus)}
          hint={chosen?.hint}
          className="max-w-xs"
          {...v.field("status")}
        >
          {STATUS_ACTIONS.map((action) => (
            <option key={action.status} value={action.status}>
              {action.label}
            </option>
          ))}
        </SelectField>
        <TextField
          label="Reason (kept in the audit log)"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          className="max-w-md flex-1"
          {...v.field("reason")}
        />
        <Button
          type="submit"
          variant={status === "active" ? "secondary" : "danger"}
          busy={setOrganizationStatus.isPending}
          className="mt-6.5"
        >
          Change status
        </Button>
      </div>
      <FormError error={v.otherError} />
    </form>
  );
}

function Numbers({ organizationId, canPause }: { organizationId: string; canPause: boolean }) {
  const numbers = useOrganizationNumbers(organizationId, true);
  const { pauseNumber, resumeNumber } = useOperationsMutations();
  const [reason, setReason] = useState("");
  if (numbers.isPending) return <Loading shape="list" rows={2} />;
  if (numbers.isError) return <QueryError query={numbers} what="WhatsApp numbers" />;
  if (numbers.data.length === 0) return <p className="text-fg-muted text-sm">No numbers.</p>;
  return (
    <>
      {canPause ? (
        <TextField
          label="Reason for pausing (kept in the audit log)"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          className="mb-3 max-w-md"
        />
      ) : null}
      <ul className="space-y-2 text-sm">
        {numbers.data.map((number) => (
          <li key={number.id} className="flex items-center gap-3">
            <span className="font-mono">{number.display_phone_number}</span>
            <span className="text-fg-muted">quality {number.quality_rating ?? "unknown"}</span>
            {number.sending_paused ? <span className="text-danger-fg">paused</span> : null}
            {canPause ? (
              number.sending_paused ? (
                <Button
                  variant="secondary"
                  busy={resumeNumber.isPending}
                  onClick={() => resumeNumber.mutate({ organizationId, numberId: number.id })}
                >
                  Resume
                </Button>
              ) : (
                <Button
                  variant="danger"
                  busy={pauseNumber.isPending}
                  disabled={reason.trim().length < 3}
                  onClick={() =>
                    pauseNumber.mutate({ organizationId, numberId: number.id, reason })
                  }
                >
                  Pause sending
                </Button>
              )
            ) : null}
          </li>
        ))}
      </ul>
      <FormError error={pauseNumber.error ?? resumeNumber.error} />
    </>
  );
}

function DeadEvents({ canManage }: { canManage: boolean }) {
  const events = useDeadEvents();
  const { replay } = useOperationsMutations();
  return (
    <section className="mb-8">
      <h2 className="mb-2 font-medium">Dead background events</h2>
      <p className="text-fg-muted mb-2 text-sm">
        Events that failed every retry. Replaying runs them again from scratch; handlers skip work
        they already did.
      </p>
      {events.isPending ? (
        <Loading shape="table" columns={4} rows={4} />
      ) : events.isError ? (
        <QueryError query={events} what="failed events" />
      ) : events.data.items.length === 0 ? (
        <p className="text-fg-muted text-sm">None.</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">Created</th>
              <th>Event</th>
              <th>Attempts</th>
              <th>Last error</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {events.data.items.map((event) => (
              <tr key={event.id} className="border-b align-top">
                <td className="py-2 whitespace-nowrap">
                  {new Date(event.created_at).toLocaleString()}
                </td>
                <td className="font-mono text-xs">{event.event_type}</td>
                <td>{event.attempts}</td>
                <td className="text-fg-secondary break-all">{event.last_error ?? "—"}</td>
                <td className="text-right">
                  {canManage ? (
                    <Button
                      variant="secondary"
                      busy={replay.isPending && replay.variables === event.id}
                      onClick={() => replay.mutate(event.id)}
                    >
                      Replay
                    </Button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <FormError error={replay.error} />
    </section>
  );
}

function Webhooks({ canManage }: { canManage: boolean }) {
  const webhooks = useReviewWebhooks();
  const { reprocess } = useOperationsMutations();
  return (
    <section className="mb-8">
      <h2 className="mb-2 font-medium">Webhooks that need a look</h2>
      {webhooks.isPending ? (
        <Loading shape="table" columns={4} rows={4} />
      ) : webhooks.isError ? (
        <QueryError query={webhooks} what="webhook events" />
      ) : webhooks.data.items.length === 0 ? (
        <p className="text-fg-muted text-sm">None.</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">Received</th>
              <th>Field</th>
              <th>State</th>
              <th>Error</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {webhooks.data.items.map((event) => (
              <tr key={event.id} className="border-b align-top">
                <td className="py-2 whitespace-nowrap">
                  {new Date(event.received_at).toLocaleString()}
                </td>
                <td className="font-mono text-xs">{event.field}</td>
                <td>{event.processing_state}</td>
                <td>{event.error_code ?? "—"}</td>
                <td className="text-right">
                  {canManage && event.processing_state !== "unsupported" ? (
                    <Button
                      variant="secondary"
                      busy={reprocess.isPending && reprocess.variables === event.id}
                      onClick={() => reprocess.mutate(event.id)}
                    >
                      Process again
                    </Button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <FormError error={reprocess.error} />
    </section>
  );
}

function SupportAccess() {
  const confirm = useConfirm();
  const health = useOrganizationHealth();
  const grants = useMySupportGrants();
  const { open, end } = useSupportGrantMutations();
  const [organizationId, setOrganizationId] = useState("");
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState("60");
  const names = new Map((health.data?.items ?? []).map((o) => [o.id, o.name]));

  const v = useFormValidation({
    fields: {
      organization_id: {
        label: "Organization",
        rules: [required("Choose the organization to open.")],
      },
      reason: {
        label: "Reason",
        rules: [
          required("Say why you need access. The organization sees this."),
          minLength(10, "Write at least 10 characters, so the organization knows why."),
        ],
      },
    },
    serverError: open.error,
  });

  const submit = v.handleSubmit(() =>
    open.mutate(
      { organization_id: organizationId, reason, minutes: Number(minutes) },
      {
        onSuccess: () => {
          setReason("");
          v.reset();
        },
      },
    ),
  );

  return (
    <section className="mb-8">
      <h2 className="mb-2 font-medium">Support access</h2>
      <Notice>
        Opens read-only access to one organization for a limited time. The organization can see the
        reason and end it at any time.
      </Notice>
      <form {...v.formProps} onSubmit={submit} className="my-3 space-y-3">
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        <div className="flex flex-wrap items-start gap-3">
          <SelectField
            label="Organization"
            value={organizationId}
            onChange={(event) => setOrganizationId(event.target.value)}
            {...v.field("organization_id")}
          >
            <option value="">Choose…</option>
            {(health.data?.items ?? []).map((organization) => (
              <option key={organization.id} value={organization.id}>
                {organization.name}
              </option>
            ))}
          </SelectField>
          <TextField
            label="Reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            hint="The organization sees this."
            className="min-w-72"
            {...v.field("reason")}
          />
          <SelectField
            label="For"
            value={minutes}
            onChange={(event) => setMinutes(event.target.value)}
          >
            <option value="30">30 minutes</option>
            <option value="60">1 hour</option>
            <option value="120">2 hours</option>
            <option value="240">4 hours</option>
          </SelectField>
          <Button type="submit" busy={open.isPending} className="mt-6.5">
            Open access
          </Button>
        </div>
        <FormError error={v.otherError} />
      </form>
      <FormError error={end.error} />
      {grants.isPending ? (
        <Loading shape="list" rows={3} />
      ) : grants.isError ? (
        <QueryError query={grants} what="support access" />
      ) : (
        <ul className="space-y-2 text-sm">
          {grants.data.map((grant) => (
            <li key={grant.id} className="flex items-center gap-3">
              <span>{names.get(grant.organization_id) ?? grant.organization_id}</span>
              <span className="text-fg-muted">{grant.reason}</span>
              {grant.active ? (
                <>
                  <span>until {new Date(grant.expires_at).toLocaleTimeString()}</span>
                  <Button
                    variant="secondary"
                    busy={end.isPending && end.variables?.id === grant.id}
                    onClick={async () => {
                      const ok = await confirm({
                        title: "End your support access now?",
                        description: `You lose access to ${names.get(grant.organization_id) ?? "this organization"} straight away and need a new grant to look again.`,
                        confirmLabel: "End access",
                        tone: "danger",
                      });
                      if (ok) end.mutate(grant);
                    }}
                  >
                    End now
                  </Button>
                </>
              ) : (
                <span className="text-fg-muted">ended</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
