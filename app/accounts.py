from datetime import date, datetime, timezone
from sqlalchemy import or_
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import AccountTier, DailyUsage, Job, JobStatus, Subscription, User

FREE_DAILY_LIMIT = 5
PREMIUM_DAILY_LIMIT = 50


def daily_limit(tier: AccountTier) -> int:
    return PREMIUM_DAILY_LIMIT if tier == AccountTier.PREMIUM else FREE_DAILY_LIMIT


async def register_or_update_user(session: AsyncSession, telegram_id: int, username: str | None, first_name: str | None) -> User:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if user is None:
        user = User(telegram_id=telegram_id, username=username, first_name=first_name, last_active_at=now)
        session.add(user)
        await session.flush()
    else:
        user.username = username
        user.first_name = first_name
        user.last_active_at = now
    await refresh_expired_premium(session, user)
    await session.flush()
    return user


async def refresh_expired_premium(session: AsyncSession, user: User) -> bool:
    now = datetime.now(timezone.utc)
    result = await session.execute(
        select(Subscription).where(
            Subscription.user_id == user.id,
            Subscription.status == "active",
            Subscription.expires_at.is_not(None),
            Subscription.expires_at <= now,
        )
    )
    expired = result.scalars().all()
    if not expired:
        return False
    for subscription in expired:
        subscription.status = "expired"
    active_result = await session.execute(
        select(Subscription.id).where(
            Subscription.user_id == user.id,
            Subscription.status == "active",
            or_(Subscription.expires_at.is_(None), Subscription.expires_at > now),
        ).limit(1)
    )
    if active_result.scalar_one_or_none() is None:
        user.tier = AccountTier.FREE
    return True


async def get_daily_usage(session: AsyncSession, user_id: int, usage_date: date | None = None) -> int:
    result = await session.execute(
        select(DailyUsage.jobs_started).where(
            DailyUsage.user_id == user_id,
            DailyUsage.usage_date == (usage_date or datetime.now(timezone.utc).date()),
        )
    )
    return result.scalar_one_or_none() or 0


async def reserve_daily_job(session: AsyncSession, user: User, usage_date: date | None = None) -> tuple[bool, int, int]:
    day = usage_date or datetime.now(timezone.utc).date()
    limit = daily_limit(user.tier)
    statement = (
        insert(DailyUsage)
        .values(user_id=user.id, usage_date=day, jobs_started=1)
        .on_conflict_do_update(
            index_elements=[DailyUsage.user_id, DailyUsage.usage_date],
            set_={"jobs_started": DailyUsage.jobs_started + 1},
            where=DailyUsage.jobs_started < limit,
        )
        .returning(DailyUsage.jobs_started)
    )
    result = await session.execute(statement)
    used = result.scalar_one_or_none()
    if used is None:
        current = await get_daily_usage(session, user.id, day)
        return False, current, limit
    return True, used, limit


async def get_job_counts(session: AsyncSession, user_id: int) -> dict[str, int]:
    result = await session.execute(
        select(Job.status, func.count(Job.id)).where(Job.user_id == user_id).group_by(Job.status)
    )
    counts = {status.value: count for status, count in result.all()}
    return {
        "total": sum(counts.values()),
        "completed": counts.get(JobStatus.SUCCEEDED.value, 0),
        "failed": counts.get(JobStatus.FAILED.value, 0),
    }


async def set_account_active(session: AsyncSession, telegram_id: int, active: bool) -> bool:
    result = await session.execute(
        update(User).where(User.telegram_id == telegram_id).values(is_active=active)
    )
    return bool(result.rowcount)
