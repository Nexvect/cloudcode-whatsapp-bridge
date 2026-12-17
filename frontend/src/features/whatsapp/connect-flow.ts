"use client";

/**
 * "Connect WhatsApp", start to finish:
 *
 *   1. POST /onboarding-sessions          → session id + one-time `state`
 *   2. Meta popup (or the fake dialog)    → code + session info, or cancel/error
 *   3. POST .../complete (or .../cancel)  → backend continues in the background
 *   4. the connection list polls until the state settles
 */
import { useState } from "react";

import { useWhatsAppMutations, type SignupConfig } from "@/features/whatsapp/api";
import {
  launchEmbeddedSignup,
  loadFacebookSdk,
  type SignupResult,
} from "@/features/whatsapp/embedded-signup";

export type FakeScenario = "standard" | "coex" | "noscope" | "badcode";

export function fakeSignupResult(scenario: FakeScenario): SignupResult {
  const random = crypto.randomUUID().slice(0, 8);
  const coexistence = scenario === "coex";
  return {
    kind: "finish",
    code: `fake-${scenario}-${random}`,
    event: coexistence ? "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING" : "FINISH",
    sessionInfo: { is_on_biz_app: coexistence },
  };
}

export function useConnectFlow(organizationId: string, config: SignupConfig | undefined) {
  const mutations = useWhatsAppMutations(organizationId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [cancelled, setCancelled] = useState(false);

  async function connect(options: { connectionId?: string; fakeScenario?: FakeScenario } = {}) {
    if (!config?.configured) return;
    setBusy(true);
    setError(null);
    setCancelled(false);
    try {
      const started = await mutations.start.mutateAsync(options.connectionId);
      let result: SignupResult;
      if (config.mode === "fake") {
        result = fakeSignupResult(options.fakeScenario ?? "standard");
      } else {
        const sdk = await loadFacebookSdk(config.app_id ?? "", config.graph_api_version);
        result = await launchEmbeddedSignup(sdk, config.config_id ?? "");
      }
      if (result.kind === "finish") {
        await mutations.complete.mutateAsync({
          sessionId: started.session_id,
          state: started.state,
          code: result.code,
          event: result.event,
          session_info: {
            ...result.sessionInfo,
            messaging_account_ids: result.sessionInfo.messaging_account_ids ?? [],
            primary_waac_ids: result.sessionInfo.primary_waac_ids ?? [],
            is_on_biz_app: result.sessionInfo.is_on_biz_app ?? false,
          },
        });
      } else {
        await mutations.cancel.mutateAsync({
          sessionId: started.session_id,
          state: started.state,
          reason: result.kind === "cancel" ? "cancelled" : "error",
          current_step: result.kind === "cancel" ? result.step : null,
          error_message: result.kind === "error" ? result.message : null,
        });
        setCancelled(result.kind === "cancel");
      }
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return { connect, busy, error, cancelled };
}
