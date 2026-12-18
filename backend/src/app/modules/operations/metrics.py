"""Prometheus metrics in the text exposition format, collected on each scrape.

Hand-written (no client library): a handful of gauges read from Postgres and Redis. Every
value is a count or an age, never content, and nothing is labelled by organization, so the
endpoint reveals nothing about customers.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.infrastructure.outbox import outbox_stats
from app.modules.bulk import active_run_counts
from app.modules.messaging import pause_overview, recent_outbound_outcomes
from app.modules.webhooks import webhook_backlog

# Must match ``app.workers.queues.QueueName`` (a test checks the two stay equal).
CELERY_QUEUES = (
    "default",
    "webhooks",
    "outbound",
    "media",
    "bulk",
    "automation",
    "notifications",
)


@dataclass(slots=True)
class Gauge:
    name: str
    help: str
    samples: list[tuple[dict[str, str], float]] = field(default_factory=list)

    def add(self, value: float, **labels: str) -> None:
        self.samples.append((labels, value))

    def render(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} gauge"
        for labels, value in self.samples:
            label_text = ",".join(f'{key}="{_escape(val)}"' for key, val in sorted(labels.items()))
            yield (
                f"{self.name}{{{label_text}}} {value:g}" if label_text else f"{self.name} {value:g}"
            )


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def collect(session: Session, redis: Redis | None) -> list[Gauge]:
    gauges: list[Gauge] = []

    queue_depth = Gauge("cloudcode_queue_depth", "Tasks waiting in each Celery queue.")
    up = Gauge("cloudcode_redis_up", "1 if Redis answered the metrics scrape.")
    try:
        if redis is None:
            raise RedisError("no client")
        for queue in CELERY_QUEUES:
            queue_depth.add(float(redis.llen(queue)), queue=queue)
        up.add(1)
    except (RedisError, OSError):
        up.add(0)
    gauges += [queue_depth, up]

    outbox = outbox_stats(session)
    gauge = Gauge("cloudcode_outbox_events", "Outbox events by status (pending, dead).")
    gauge.add(outbox.pending, status="pending")
    gauge.add(outbox.dead, status="dead")
    lag = Gauge("cloudcode_outbox_lag_seconds", "Age of the oldest pending outbox event.")
    lag.add(outbox.oldest_pending_seconds or 0)
    gauges += [gauge, lag]

    webhooks = webhook_backlog(session)
    waiting = Gauge("cloudcode_webhooks_waiting", "Stored webhooks not processed yet.")
    waiting.add(webhooks.waiting)
    webhook_lag = Gauge("cloudcode_webhook_lag_seconds", "Age of the oldest webhook still waiting.")
    webhook_lag.add(webhooks.oldest_waiting_seconds or 0)
    by_state = Gauge(
        "cloudcode_webhooks_last_day", "Webhooks received in the last 24 hours, by outcome."
    )
    for state, count in webhooks.by_state_last_day.items():
        by_state.add(count, state=state)
    gauges += [waiting, webhook_lag, by_state]

    sends = Gauge(
        "cloudcode_outbound_messages_recent",
        "Outbound messages created in the last 15 minutes, by processing state.",
    )
    for state, count in sorted(recent_outbound_outcomes(session, minutes=15).items()):
        sends.add(count, state=state)
    runs = Gauge("cloudcode_bulk_runs_active", "Bulk runs not finished, by status.")
    for state, count in sorted(active_run_counts(session).items()):
        runs.add(count, status=state)
    platform_paused, paused_orgs = pause_overview(session)
    pauses = Gauge("cloudcode_outbound_paused", "Kill switches on: platform (0/1), organizations.")
    pauses.add(1 if platform_paused else 0, scope="platform")
    pauses.add(len(paused_orgs), scope="organization")
    gauges += [sends, runs, pauses]
    return gauges


def render_metrics(session: Session, redis: Redis | None) -> str:
    lines: list[str] = []
    for gauge in collect(session, redis):
        lines.extend(gauge.render())
    return "\n".join(lines) + "\n"
