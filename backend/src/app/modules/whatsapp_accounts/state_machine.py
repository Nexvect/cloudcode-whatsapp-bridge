"""The connection state machine (spec section 7.6).

Why not a boolean ``connected``? Because "not connected" has a dozen different causes, each
with a different fix. The state says exactly where onboarding stopped and what to do next.

Happy path (standard):
  CREATED → IN_PROGRESS → CODE_RECEIVED → TOKEN_EXCHANGED → ASSETS_DISCOVERED
          → WEBHOOK_SUBSCRIBED → VALIDATING → ACTIVE
Coexistence adds SYNCING between WEBHOOK_SUBSCRIBED and VALIDATING.

Any step can end in FAILED (onboarding broke) or ACTION_REQUIRED (a person must do
something, e.g. grant a missing permission). From those, a new Embedded Signup attempt goes
back to IN_PROGRESS. DISCONNECTED is the end of a connection; reconnecting starts again.

Illegal moves raise instead of being "fixed up": a jump from CREATED straight to ACTIVE would
mean a bug skipped the token or webhook checks, and we want to hear about that loudly.
"""

from __future__ import annotations

from app.core.errors import ConflictError
from app.modules.whatsapp_accounts.models import ConnectionState as S

_ALWAYS = frozenset({S.FAILED, S.DISCONNECTED})

TRANSITIONS: dict[S, frozenset[S]] = {
    S.CREATED: frozenset({S.IN_PROGRESS}) | _ALWAYS,
    S.IN_PROGRESS: frozenset({S.CODE_RECEIVED}) | _ALWAYS,
    S.CODE_RECEIVED: frozenset({S.TOKEN_EXCHANGED, S.ACTION_REQUIRED}) | _ALWAYS,
    S.TOKEN_EXCHANGED: frozenset({S.ASSETS_DISCOVERED, S.ACTION_REQUIRED}) | _ALWAYS,
    S.ASSETS_DISCOVERED: frozenset({S.WEBHOOK_SUBSCRIBED, S.ACTION_REQUIRED}) | _ALWAYS,
    S.WEBHOOK_SUBSCRIBED: frozenset({S.SYNCING, S.VALIDATING, S.ACTION_REQUIRED}) | _ALWAYS,
    S.SYNCING: frozenset({S.VALIDATING, S.ACTION_REQUIRED}) | _ALWAYS,
    S.VALIDATING: frozenset({S.ACTIVE, S.ACTION_REQUIRED}) | _ALWAYS,
    # A health check or manual refresh re-validates an active connection.
    S.ACTIVE: frozenset({S.VALIDATING, S.ACTION_REQUIRED, S.DISCONNECTED}),
    # Fix by reconnecting (new signup) or by re-checking after the customer fixed it in Meta.
    S.ACTION_REQUIRED: frozenset({S.IN_PROGRESS, S.VALIDATING, S.DISCONNECTED}),
    S.FAILED: frozenset({S.IN_PROGRESS, S.DISCONNECTED}),
    S.DISCONNECTED: frozenset({S.IN_PROGRESS}),
}

# States where a background step is running and the customer only has to wait.
WORKING_STATES = frozenset(
    {
        S.CODE_RECEIVED,
        S.TOKEN_EXCHANGED,
        S.ASSETS_DISCOVERED,
        S.WEBHOOK_SUBSCRIBED,
        S.SYNCING,
        S.VALIDATING,
    }
)

NEXT_ACTIONS: dict[S, str] = {
    S.CREATED: "Continue in the Meta window to connect your WhatsApp account.",
    S.IN_PROGRESS: "Finish the steps in the Meta window.",
    S.CODE_RECEIVED: "Connecting to Meta. This usually takes a few seconds.",
    S.TOKEN_EXCHANGED: "Finding your WhatsApp accounts and phone numbers.",
    S.ASSETS_DISCOVERED: "Subscribing to message updates.",
    S.WEBHOOK_SUBSCRIBED: "Preparing your phone numbers.",
    S.SYNCING: (
        "Syncing with the WhatsApp Business App. Keep the app open on your phone until this "
        "finishes."
    ),
    S.VALIDATING: "Running final checks.",
    S.ACTIVE: "Ready. You can send and receive messages.",
    S.ACTION_REQUIRED: "Fix the problem shown, then reconnect or check again.",
    S.FAILED: "Connection failed. Try connecting again.",
    S.DISCONNECTED: "Disconnected. Connect again to use this account.",
}


class IllegalStateTransitionError(ConflictError):
    code = "ILLEGAL_STATE_TRANSITION"
    default_message = "This action is not possible in the connection's current state."


def can_transition(current: S, target: S) -> bool:
    return target in TRANSITIONS[current]


def check_transition(current: S, target: S) -> None:
    if not can_transition(current, target):
        raise IllegalStateTransitionError(details={"from": current.value, "to": target.value})
