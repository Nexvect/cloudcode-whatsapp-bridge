"use client";

/**
 * Organization side of support access: who from the platform team can look at this
 * organization's data, why, until when, and a button to end it early.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, FormError, Notice } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { RequirePermission } from "@/features/settings/require-permission";
import { apiFetch, type Schemas } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { useConfirm } from "@/components/ui/confirm";

type Grant = Schemas["SupportGrantRead"];

const path = (organizationId: string) => `/api/v1/organizations/${organizationId}/support-access`;

export function SupportAccessSettings() {
  return (
    <RequirePermission permission="audit.read" what="support access">
      {(organizationId) => <Grants organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Grants({ organizationId }: { organizationId: string }) {
  const confirm = useConfirm();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const key = ["support-access", organizationId] as const;
  const grants = useQuery({
    queryKey: key,
    queryFn: () => apiFetch<Grant[]>(path(organizationId)),
  });
  const end = useMutation({
    mutationFn: (grantId: string) =>
      apiFetch<Grant>(`${path(organizationId)}/${grantId}/end`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key }),
  });

  return (
    <>
      <PageHeader title="Support access" />
      <Notice>
        The platform support team can open read-only access to your organization for up to a few
        hours, with a reason. Every opening is in your audit log, and you can end it here at any
        time.
      </Notice>
      <FormError error={end.error} />
      {grants.isPending ? (
        <Loading shape="list" rows={3} />
      ) : grants.isError ? (
        <QueryError query={grants} what="support access" />
      ) : grants.data.length === 0 ? (
        <p className="text-fg-muted mt-4 text-sm">Nobody has opened support access.</p>
      ) : (
        <table className="mt-4 w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">Opened</th>
              <th>Reason</th>
              <th>Until</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {grants.data.map((grant) => (
              <tr key={grant.id} className="border-b align-top">
                <td className="py-2 whitespace-nowrap">
                  {new Date(grant.created_at).toLocaleString()}
                </td>
                <td>{grant.reason}</td>
                <td className="whitespace-nowrap">
                  {grant.active
                    ? new Date(grant.expires_at).toLocaleString()
                    : `ended ${new Date(grant.ended_at ?? grant.expires_at).toLocaleString()}`}
                </td>
                <td className="text-right">
                  {grant.active && can("organization.update") ? (
                    <Button
                      variant="danger"
                      busy={end.isPending && end.variables === grant.id}
                      onClick={async () => {
                        const ok = await confirm({
                          title: "End support access now?",
                          description:
                            "Support loses access to this organization straight away. They'll need a new grant to look again.",
                          confirmLabel: "End access",
                          tone: "danger",
                        });
                        if (ok) end.mutate(grant.id);
                      }}
                    >
                      End access
                    </Button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
