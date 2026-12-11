"""Stage 44: deterministic subscription lifecycle domain and tests."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent
files = {
"license_server/subscriptions.py": r'''
"""Deterministic subscription lifecycle rules; payment confirmation is always external."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    CANCEL_AT_PERIOD_END = "cancel_at_period_end"
    EXPIRED = "expired"

@dataclass(frozen=True)
class Subscription:
    tier: str
    status: SubscriptionStatus
    expires_at: int
    subscription_id: str = ""

    def __post_init__(self):
        if self.tier not in {"pro", "pro_plus"}:
            raise ValueError("tier must be pro or pro_plus")
        if self.expires_at < 0:
            raise ValueError("expires_at must be a non-negative Unix timestamp")

def effective_status(subscription: Subscription, now: int) -> SubscriptionStatus:
    if now >= subscription.expires_at:
        return SubscriptionStatus.EXPIRED
    return subscription.status

def feature_tier(subscription: Subscription | None, now: int) -> str:
    """Fail closed to free; never delete local user data."""
    if subscription is None:
        return "free"
    if effective_status(subscription, now) == SubscriptionStatus.EXPIRED:
        return "free"
    return subscription.tier

def notifications_due(subscription: Subscription, now: int, sent: set[int] | None = None) -> tuple[int, ...]:
    """Return unsent reminder offsets (7d, 3d, 0) once threshold reached."""
    sent = sent or set()
    remaining = subscription.expires_at - now
    thresholds = (7 * 86400, 3 * 86400)
    due = [day for day in thresholds if day not in sent and 0 < remaining <= day]
    if remaining <= 0 and 0 not in sent:
        due.append(0)
    return tuple(due)

def cancel_at_period_end(subscription: Subscription) -> Subscription:
    if subscription.status == SubscriptionStatus.EXPIRED:
        return subscription
    return Subscription(subscription.tier, SubscriptionStatus.CANCEL_AT_PERIOD_END,
                        subscription.expires_at, subscription.subscription_id)

def apply_confirmed_renewal(subscription: Subscription | None, *, tier: str,
                            period_seconds: int, now: int, payment_confirmed: bool,
                            payment_event_id: str, processed_event_ids: set[str] | None = None
                            ) -> tuple[Subscription, set[str]]:
    """Extend only after trusted payment confirmation; event IDs make retries idempotent."""
    if not payment_confirmed:
        raise PermissionError("renewal requires confirmed payment")
    if tier not in {"pro", "pro_plus"} or period_seconds <= 0 or not payment_event_id:
        raise ValueError("invalid renewal parameters")
    processed = set(processed_event_ids or ())
    if payment_event_id in processed:
        if subscription is None:
            raise ValueError("cannot replay renewal without its subscription record")
        return subscription, processed
    base = max(now, subscription.expires_at) if subscription else now
    renewed = Subscription(tier, SubscriptionStatus.ACTIVE, base + period_seconds,
                           subscription.subscription_id if subscription else "")
    processed.add(payment_event_id)
    return renewed, processed
''',
"tests/test_license_server_stage44_subscriptions.py": r'''
import pytest
from license_server.subscriptions import (
    Subscription, SubscriptionStatus, effective_status, feature_tier,
    notifications_due, cancel_at_period_end, apply_confirmed_renewal,
)
DAY = 86400

def test_expiry_falls_back_to_free_without_touching_subscription_data():
    sub = Subscription("pro_plus", SubscriptionStatus.ACTIVE, 1000)
    assert feature_tier(sub, 999) == "pro_plus"
    assert feature_tier(sub, 1000) == "free"
    assert sub.tier == "pro_plus" and sub.expires_at == 1000

def test_reminders_are_threshold_based_and_deduplicated_by_caller_state():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 10 * DAY)
    assert notifications_due(sub, 7 * DAY) == (7 * DAY, 3 * DAY)
    assert notifications_due(sub, 7 * DAY, {7 * DAY}) == (3 * DAY,)
    assert notifications_due(sub, 10 * DAY) == (0,)
    assert notifications_due(sub, 10 * DAY, {0}) == ()

def test_cancel_keeps_paid_access_until_expiry():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 100)
    cancelled = cancel_at_period_end(sub)
    assert cancelled.status == SubscriptionStatus.CANCEL_AT_PERIOD_END
    assert feature_tier(cancelled, 99) == "pro"
    assert feature_tier(cancelled, 100) == "free"

def test_renewal_requires_payment_confirmation_and_is_idempotent():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 200)
    with pytest.raises(PermissionError):
        apply_confirmed_renewal(sub, tier="pro", period_seconds=100, now=150,
                                payment_confirmed=False, payment_event_id="evt-1")
    renewed, events = apply_confirmed_renewal(
        sub, tier="pro_plus", period_seconds=100, now=150,
        payment_confirmed=True, payment_event_id="evt-1")
    assert renewed.tier == "pro_plus" and renewed.expires_at == 300
    replay, same_events = apply_confirmed_renewal(
        renewed, tier="pro_plus", period_seconds=100, now=250,
        payment_confirmed=True, payment_event_id="evt-1", processed_event_ids=events)
    assert replay == renewed and same_events == events

def test_renewal_after_expiry_starts_from_current_time():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 100)
    renewed, _ = apply_confirmed_renewal(sub, tier="pro", period_seconds=50, now=150,
                                         payment_confirmed=True, payment_event_id="evt-2")
    assert renewed.expires_at == 200 and effective_status(renewed, 150) == SubscriptionStatus.ACTIVE
''',
"STAGE44_LICENSE_LIFECYCLE_RU.md": """# Stage 44 — License Lifecycle & Subscription Management

## Реализованное доменное ядро
- При now >= expires_at платный уровень становится free; запись лицензии и локальные данные не удаляются.
- Напоминания с порогами 7 дней, 3 дня и в дату окончания. Доставка и отметка отправки требуют внешнего планировщика.
- Отмена подписки в конце оплаченного периода сохраняет доступ до expires_at.
- Продление допускается только после доверенного подтверждения оплаты. Идентификатор события обеспечивает идемпотентность повторного webhook.
- После истечения периода продление начинает новый срок с момента подтверждённой оплаты; до истечения — добавляет срок к текущему expiry.
- Офлайн grace не продлевает оплаченный срок; 72-часовой механизм Stage 39 относится только к временной недоступности сервера.

## Границы этапа
Это проверяемое доменное ядро. Для полноценного коммерческого цикла ещё необходимы провайдер платежей и проверка подписи webhook, постоянное хранение subscription/event ledger в БД, API/личный кабинет, email/in-app доставка напоминаний и привязка UI клиента к ответу сервера. До их внедрения нельзя обещать автоматическое списание или автоматическое продление реальных подписок.
"""
}
for rel, content in files.items():
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding="utf-8") == content.lstrip():
            continue
        raise SystemExit(f"Stage 44 target already exists with different content: {rel}")
    path.write_text(content.lstrip(), encoding="utf-8")
print("Stage 44 subscription lifecycle module, tests and documentation generated.")
