"use client";

import { useState } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, Notice, SelectField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { RequirePermission } from "@/features/settings/require-permission";
import {
  useConnections,
  useSignupConfig,
  useTemplates,
  useWhatsAppMutations,
  type Connection,
  type PhoneNumber,
  type Template,
} from "@/features/whatsapp/api";
import { useConnectFlow, type FakeScenario } from "@/features/whatsapp/connect-flow";
import { useAuth } from "@/lib/auth/auth-provider";

const STATE_LABELS: Record<Connection["state"], { label: string; tone: string }> = {
  created: { label: "Starting", tone: "bg-muted text-fg" },
  in_progress: { label: "Waiting for Meta", tone: "bg-muted text-fg" },
  code_received: { label: "Connecting", tone: "bg-info-subtle text-info-fg" },
  token_exchanged: { label: "Connecting", tone: "bg-info-subtle text-info-fg" },
  assets_discovered: { label: "Connecting", tone: "bg-info-subtle text-info-fg" },
  webhook_subscribed: { label: "Connecting", tone: "bg-info-subtle text-info-fg" },
  syncing: { label: "Syncing", tone: "bg-info-subtle text-info-fg" },
  validating: { label: "Checking", tone: "bg-info-subtle text-info-fg" },
  active: { label: "Active", tone: "bg-success-subtle text-success-fg" },
  action_required: { label: "Action required", tone: "bg-warning-subtle text-warning-fg" },
  failed: { label: "Failed", tone: "bg-danger-subtle text-danger-fg" },
  disconnected: { label: "Disconnected", tone: "bg-muted text-fg-muted" },
};

export function StateBadge({ state }: { state: Connection["state"] }) {
  const { label, tone } = STATE_LABELS[state];
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${tone}`}>{label}</span>;
}

export function WhatsAppAccounts() {
  return (
    <RequirePermission permission="meta_accounts.read" what="WhatsApp accounts">
      {(organizationId) => <Accounts organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Accounts({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const canManage = can("meta_accounts.manage");
  const connections = useConnections(organizationId);
  const config = useSignupConfig(organizationId, canManage);
  const flow = useConnectFlow(organizationId, config.data);
  const [fakeScenario, setFakeScenario] = useState<FakeScenario>("standard");

  const connectButton = canManage ? (
    <div className="flex items-end gap-2">
      {config.data?.mode === "fake" ? (
        <SelectField
          label="Test scenario (fake Meta)"
          value={fakeScenario}
          onChange={(event) => setFakeScenario(event.target.value as FakeScenario)}
        >
          <option value="standard">Standard number</option>
          <option value="coex">Coexistence (Business App)</option>
          <option value="noscope">No account shared</option>
          <option value="badcode">Expired sign-in</option>
        </SelectField>
      ) : null}
      <Button
        busy={flow.busy}
        disabled={!config.data?.configured}
        onClick={() => void flow.connect({ fakeScenario })}
      >
        Connect WhatsApp
      </Button>
    </div>
  ) : null;

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="WhatsApp accounts">{connectButton}</PageHeader>
      <p className="text-fg-muted text-sm">
        Connect your WhatsApp Business Account through Meta. Your business pays Meta directly for
        WhatsApp conversations; CloudCode never charges for messages.
      </p>
      {config.data?.mode === "fake" ? (
        <p className="bg-note-subtle text-note-fg rounded px-3 py-2 text-sm">
          Development mode: a pretend Meta is used. No real WhatsApp account is connected.
        </p>
      ) : null}
      {canManage && config.data && !config.data.configured ? (
        <p className="bg-warning-subtle rounded px-3 py-2 text-sm">
          WhatsApp connections are not configured on this server yet. Contact the platform team.
        </p>
      ) : null}
      <FormError error={flow.error ?? config.error} />
      {flow.cancelled ? (
        <Notice>The Meta window was closed. You can try again any time.</Notice>
      ) : null}

      {connections.isPending ? (
        <Loading shape="list" rows={2} />
      ) : connections.isError ? (
        <QueryError query={connections} what="WhatsApp numbers" />
      ) : connections.data.length === 0 ? (
        <p className="border-line-strong text-fg-muted rounded border border-dashed p-6 text-center text-sm">
          No WhatsApp account connected yet.
        </p>
      ) : (
        connections.data.map((connection) => (
          <ConnectionCard
            key={connection.id}
            organizationId={organizationId}
            connection={connection}
            canManage={canManage}
            onReconnect={() => void flow.connect({ connectionId: connection.id, fakeScenario })}
          />
        ))
      )}

      {connections.data?.some((c) => c.mode === "coexistence") ? <CoexistenceNote /> : null}
      {connections.data?.some((c) => c.messaging_accounts.length > 0) ? (
        <Templates organizationId={organizationId} connections={connections.data} />
      ) : null}
    </div>
  );
}

function ConnectionCard({
  organizationId,
  connection,
  canManage,
  onReconnect,
}: {
  organizationId: string;
  connection: Connection;
  canManage: boolean;
  onReconnect: () => void;
}) {
  const mutations = useWhatsAppMutations(organizationId);
  const confirm = useConfirm();
  const state = connection.state;
  const businessName = connection.messaging_accounts[0]?.business_name;
  const canRecheck = state === "active" || state === "action_required";
  const canReconnect = ["action_required", "failed", "disconnected", "in_progress"].includes(state);

  return (
    <section
      aria-label={`Connection ${businessName ?? connection.id}`}
      className="border-line space-y-3 rounded border p-4"
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-medium">{businessName ?? "WhatsApp connection"}</h2>
        <StateBadge state={state} />
        {connection.mode === "coexistence" ? (
          <span className="bg-note-subtle text-note-fg rounded px-2 py-0.5 text-xs">
            Coexistence
          </span>
        ) : null}
        {canManage ? (
          <span className="ml-auto flex gap-2">
            {canRecheck ? (
              <Button
                variant="secondary"
                busy={mutations.revalidate.isPending}
                onClick={() => mutations.revalidate.mutate(connection.id)}
              >
                Check again
              </Button>
            ) : null}
            {canReconnect ? (
              <Button variant="secondary" onClick={onReconnect}>
                Reconnect
              </Button>
            ) : null}
            {state !== "disconnected" ? (
              <Button
                variant="danger"
                busy={mutations.disconnect.isPending}
                onClick={async () => {
                  const ok = await confirm({
                    title: "Disconnect this WhatsApp account?",
                    description:
                      "Sending stops immediately, and you will need to connect it again to use it.",
                    confirmLabel: "Disconnect",
                    tone: "danger",
                  });
                  if (ok) mutations.disconnect.mutate(connection.id);
                }}
              >
                Disconnect
              </Button>
            ) : null}
          </span>
        ) : null}
      </div>
      <p className="text-fg-secondary text-sm" aria-live="polite">
        {connection.is_working ? "⏳ " : ""}
        {connection.next_action}
      </p>
      {connection.last_error_message && (state === "action_required" || state === "failed") ? (
        <p role="alert" className="bg-danger-subtle text-danger-fg rounded px-3 py-2 text-sm">
          {connection.last_error_message}
        </p>
      ) : null}
      <FormError
        error={mutations.revalidate.error ?? mutations.disconnect.error ?? mutations.pause.error}
      />
      {connection.messaging_accounts.map((account) => (
        <div key={account.id} className="space-y-2">
          <p className="text-fg-muted text-sm">
            WhatsApp Business Account <span className="font-mono">{account.meta_waba_id}</span>
            {account.name ? ` · ${account.name}` : ""}
            {account.webhook_verified_at ? " · message updates on" : " · message updates off"}
          </p>
          <PhoneTable
            phones={account.phone_numbers ?? []}
            canManage={canManage && state === "active"}
            onPause={(phone, paused) => mutations.pause.mutate({ phoneId: phone.id, paused })}
          />
        </div>
      ))}
    </section>
  );
}

function PhoneTable({
  phones,
  canManage,
  onPause,
}: {
  phones: PhoneNumber[];
  canManage: boolean;
  onPause: (phone: PhoneNumber, paused: boolean) => void;
}) {
  if (phones.length === 0) return null;
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-fg-muted border-b">
        <tr>
          <th className="py-1">Number</th>
          <th>Display name</th>
          <th>Meta status</th>
          <th>Quality</th>
          <th>Type</th>
          <th>Sending</th>
        </tr>
      </thead>
      <tbody>
        {phones.map((phone) => (
          <tr key={phone.id} className="border-b">
            <td className="py-1 font-mono">{phone.display_phone_number}</td>
            <td>{phone.verified_name ?? "—"}</td>
            <td>{phone.status === "disconnected" ? "Disconnected" : (phone.meta_status ?? "—")}</td>
            <td>{phone.quality_rating ?? "—"}</td>
            <td>
              {phone.is_coexistence
                ? `Coexistence · max ${phone.max_messages_per_second ?? 20}/s`
                : "Cloud API"}
              {phone.is_coexistence && phone.coexistence_sync_state === "requested"
                ? " · history sync running"
                : ""}
            </td>
            <td>
              <span className="flex items-center gap-2">
                {phone.sending_paused ? "Paused" : "On"}
                {canManage ? (
                  <button
                    type="button"
                    className="text-link underline"
                    onClick={() => onPause(phone, !phone.sending_paused)}
                  >
                    {phone.sending_paused ? "Resume" : "Pause"}
                  </button>
                ) : null}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function CoexistenceNote() {
  return (
    <aside className="border-note-line bg-note-subtle text-note-fg rounded border p-4 text-sm">
      <p className="font-medium">About Coexistence (WhatsApp Business App + CloudCode)</p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>
          Keep the WhatsApp Business App open on your phone while history and contacts sync. Meta
          allows 24 hours after signup for this.
        </li>
        <li>Only recent 1:1 history is imported, as Meta provides it; group chats are not.</li>
        <li>
          Disappearing and view-once messages, live location, broadcast lists and calls are not
          available through CloudCode.
        </li>
        <li>Sending is limited to 20 messages per second for these numbers.</li>
      </ul>
    </aside>
  );
}

function Templates({
  organizationId,
  connections,
}: {
  organizationId: string;
  connections: Connection[];
}) {
  const templates = useTemplates(organizationId);
  const { syncTemplates } = useWhatsAppMutations(organizationId);
  const accounts = connections
    .filter((c) => c.state === "active")
    .flatMap((c) => c.messaging_accounts);

  return (
    <section aria-label="Message templates" className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="text-lg font-medium">Message templates</h2>
        <span className="text-fg-muted text-sm">
          Create and edit templates in Meta WhatsApp Manager; they appear here after a sync.
        </span>
      </div>
      {accounts.map((account) => (
        <div key={account.id} className="flex items-center gap-3 text-sm">
          <span>
            {account.name ?? account.meta_waba_id}: last synced{" "}
            {account.templates_synced_at
              ? new Date(account.templates_synced_at).toLocaleString()
              : "never"}
          </span>
          <Button
            variant="secondary"
            busy={syncTemplates.isPending && syncTemplates.variables === account.id}
            onClick={() => syncTemplates.mutate(account.id)}
          >
            Sync now
          </Button>
        </div>
      ))}
      <FormError error={syncTemplates.error ?? templates.error} />
      {templates.data && templates.data.length > 0 ? (
        <TemplateTable templates={templates.data} />
      ) : templates.isPending ? (
        <Loading shape="table" columns={4} rows={4} />
      ) : (
        <p className="text-fg-muted text-sm">No templates yet.</p>
      )}
    </section>
  );
}

function TemplateTable({ templates }: { templates: Template[] }) {
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-fg-muted border-b">
        <tr>
          <th className="py-1">Name</th>
          <th>Language</th>
          <th>Category</th>
          <th>Status</th>
          <th>Usable</th>
        </tr>
      </thead>
      <tbody>
        {templates.map((template) => (
          <tr key={template.id} className="border-b">
            <td className="py-1 font-mono">{template.name}</td>
            <td>{template.language}</td>
            <td>{template.category ?? "—"}</td>
            <td>{template.status ?? "—"}</td>
            <td>{template.is_sendable ? "Yes" : "No"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
