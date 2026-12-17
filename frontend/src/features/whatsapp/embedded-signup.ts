/**
 * Meta Embedded Signup in the browser (spec sections 7.2-7.3).
 *
 *   our page ──FB.login({config_id, extras: {version: "v5"}})──► Meta popup
 *      ▲                                                            │
 *      ├── window "message" {type: "WA_EMBEDDED_SIGNUP", data} ◄────┤ session info (IDs)
 *      └── FB.login callback {authResponse: {code}} ◄────────────────┘ one-time code
 *
 * We send BOTH to our backend. The code is useless without our App Secret, which only the
 * backend has. The IDs are hints the backend double-checks with Meta.
 *
 * The SDK is loaded only on the WhatsApp page, not on every page: less third-party code where
 * it is not needed.
 *
 * Unsure: Meta documents the v5 extras and event names; if Meta changes them, update
 * `SIGNUP_EXTRAS` and `parseSignupMessage` (both covered by tests).
 */

export type SessionInfo = {
  business_id?: string | null;
  phone_number_id?: string | null;
  messaging_account_ids?: string[];
  waba_id?: string | null;
  primary_waac_ids?: string[];
  is_on_biz_app?: boolean;
};

export type SignupEventName =
  "FINISH" | "FINISH_ONLY_WABA" | "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING";

export type SignupMessage =
  | { kind: "finish"; event: SignupEventName; sessionInfo: SessionInfo }
  | { kind: "cancel"; step: string | null }
  | { kind: "error"; message: string | null };

export type SignupResult =
  | { kind: "finish"; code: string; event: SignupEventName; sessionInfo: SessionInfo }
  | { kind: "cancel"; step: string | null }
  | { kind: "error"; message: string | null };

const FINISH_EVENTS = new Set<string>([
  "FINISH",
  "FINISH_ONLY_WABA",
  "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
]);

export const SIGNUP_EXTRAS = { version: "v5", setup: {} } as const;

/** Only messages from Meta's own origins count: any site can call postMessage on us. */
export function isMetaOrigin(origin: string): boolean {
  try {
    const { protocol, hostname } = new URL(origin);
    return (
      protocol === "https:" && (hostname === "facebook.com" || hostname.endsWith(".facebook.com"))
    );
  } catch {
    return false;
  }
}

export function parseSignupMessage(origin: string, raw: unknown): SignupMessage | null {
  if (!isMetaOrigin(origin)) return null;
  let message: unknown = raw;
  if (typeof raw === "string") {
    try {
      message = JSON.parse(raw);
    } catch {
      return null; // the SDK also posts non-JSON messages; ignore them
    }
  }
  if (typeof message !== "object" || message === null) return null;
  const { type, event, data } = message as { type?: unknown; event?: unknown; data?: unknown };
  if (type !== "WA_EMBEDDED_SIGNUP" || typeof event !== "string") return null;
  const payload = (typeof data === "object" && data !== null ? data : {}) as Record<
    string,
    unknown
  >;
  if (FINISH_EVENTS.has(event)) {
    return { kind: "finish", event: event as SignupEventName, sessionInfo: payload as SessionInfo };
  }
  if (event === "CANCEL") {
    return {
      kind: "cancel",
      step: typeof payload.current_step === "string" ? payload.current_step : null,
    };
  }
  if (event === "ERROR") {
    return {
      kind: "error",
      message: typeof payload.error_message === "string" ? payload.error_message : null,
    };
  }
  return null;
}

type FacebookSdk = {
  init: (options: Record<string, unknown>) => void;
  login: (
    callback: (response: { authResponse?: { code?: string } | null; status?: string }) => void,
    options: Record<string, unknown>,
  ) => void;
};

declare global {
  interface Window {
    FB?: FacebookSdk;
    fbAsyncInit?: () => void;
  }
}

let sdkPromise: Promise<FacebookSdk> | null = null;

export function loadFacebookSdk(appId: string, graphApiVersion: string): Promise<FacebookSdk> {
  sdkPromise ??= new Promise((resolve, reject) => {
    window.fbAsyncInit = () => {
      window.FB?.init({ appId, autoLogAppEvents: true, xfbml: false, version: graphApiVersion });
      if (window.FB) resolve(window.FB);
      else reject(new Error("Meta SDK did not initialise"));
    };
    const script = document.createElement("script");
    script.src = "https://connect.facebook.net/en_US/sdk.js";
    script.async = true;
    script.crossOrigin = "anonymous";
    script.onerror = () => {
      sdkPromise = null;
      reject(new Error("Could not load the Meta SDK. Check your connection or ad blocker."));
    };
    document.body.appendChild(script);
  });
  return sdkPromise;
}

/** How long to wait for the session message after the code arrived (it can come later). */
const MESSAGE_GRACE_MS = 3000;

/**
 * Open the popup and combine its two outputs into one result:
 *
 *   CANCEL / ERROR message        → that, at once
 *   code + FINISH message         → finish
 *   code, no message after 3 s    → finish with empty session info (the backend uses the
 *                                   assets the token was granted, so it still works)
 *   no code (popup closed)        → cancel
 */
export function launchEmbeddedSignup(sdk: FacebookSdk, configId: string): Promise<SignupResult> {
  return new Promise((resolve) => {
    let message: SignupMessage | null = null;
    let settled = false;

    const settle = (result: SignupResult) => {
      if (settled) return;
      settled = true;
      window.removeEventListener("message", onMessage);
      resolve(result);
    };
    const onMessage = (event: MessageEvent) => {
      const parsed = parseSignupMessage(event.origin, event.data);
      if (!parsed) return;
      message = parsed;
      if (parsed.kind !== "finish") settle(parsed);
    };
    window.addEventListener("message", onMessage);

    sdk.login(
      (response) => {
        const code = response.authResponse?.code;
        if (!code) {
          settle(message && message.kind !== "finish" ? message : { kind: "cancel", step: null });
          return;
        }
        const finishWith = () => {
          const info = message?.kind === "finish" ? message : null;
          settle({
            kind: "finish",
            code,
            event: info?.event ?? "FINISH",
            sessionInfo: info?.sessionInfo ?? {},
          });
        };
        if (message?.kind === "finish") finishWith();
        else setTimeout(finishWith, MESSAGE_GRACE_MS);
      },
      {
        config_id: configId,
        response_type: "code",
        override_default_response_type: true,
        extras: SIGNUP_EXTRAS,
      },
    );
  });
}
