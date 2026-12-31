import asyncio
import os
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app import database
from app.accounts import (
    FREE_DAILY_LIMIT,
    PREMIUM_DAILY_LIMIT,
    get_daily_usage,
    get_job_counts,
    refresh_expired_premium,
    register_or_update_user,
    reserve_daily_job,
    set_account_active,
)
from app.models import AccountTier, Base, DailyUsage, Job, JobStatus, Subscription, User


def test_postgres_migrations_and_account_flows(monkeypatch):
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is not configured")

    async def run():
        await database.close_database()
        monkeypatch.setattr(
            database,
            "get_settings",
            lambda: SimpleNamespace(database_url=database_url),
        )
        engine = database.get_engine()

        try:
            # Build a prior-version schema, then remove the two Phase 2 columns.
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.drop_all)
                await connection.run_sync(Base.metadata.create_all)
                await connection.execute(text("ALTER TABLE users DROP COLUMN is_active"))
                await connection.execute(text("ALTER TABLE users DROP COLUMN last_active_at"))

            # The real startup migration must restore missing columns safely.
            await database.initialize_database()
            async with engine.connect() as connection:
                columns = await connection.execute(text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'users'"
                ))
                column_names = {row[0] for row in columns}
                assert {"is_active", "last_active_at"}.issubset(column_names)

            sessions = database.session_factory()
            telegram_id = 987654321012

            async with sessions() as session:
                user = await register_or_update_user(
                    session, telegram_id, "integration_user", "Integration"
                )
                await session.commit()
                user_id = user.id
                assert user.tier == AccountTier.FREE
                assert user.is_active is True
                assert user.last_active_at is not None

            # Concurrent requests must never exceed the five-job free limit.
            free_day = date(2099, 1, 1)

            async def reserve(day):
                async with sessions() as session:
                    user = await session.scalar(
                        select(User).where(User.telegram_id == telegram_id)
                    )
                    accepted, used, limit = await reserve_daily_job(
                        session, user, usage_date=day
                    )
                    await session.commit()
                    return accepted, used, limit

            free_results = await asyncio.gather(
                *(reserve(free_day) for _ in range(12))
            )
            assert sum(result[0] for result in free_results) == FREE_DAILY_LIMIT
            assert all(result[2] == FREE_DAILY_LIMIT for result in free_results)
            assert await get_usage(sessions, user_id, free_day) == FREE_DAILY_LIMIT

            # Premium receives the higher daily limit.
            premium_day = date(2099, 1, 2)
            async with sessions() as session:
                user = await session.scalar(
                    select(User).where(User.telegram_id == telegram_id)
                )
                user.tier = AccountTier.PREMIUM
                await session.commit()

            premium_results = await asyncio.gather(
                *(reserve(premium_day) for _ in range(PREMIUM_DAILY_LIMIT + 5))
            )
            assert sum(result[0] for result in premium_results) == PREMIUM_DAILY_LIMIT
            assert all(result[2] == PREMIUM_DAILY_LIMIT for result in premium_results)
            assert await get_usage(sessions, user_id, premium_day) == PREMIUM_DAILY_LIMIT

            # An expired subscription is marked expired. A non-expiring active
            # subscription keeps Premium active until it is removed.
            now = datetime.now(timezone.utc)
            async with sessions() as session:
                user = await session.scalar(
                    select(User).where(User.telegram_id == telegram_id)
                )
                session.add_all([
                    Subscription(
                        user_id=user.id,
                        status="active",
                        starts_at=now - timedelta(days=30),
                        expires_at=now - timedelta(seconds=1),
                    ),
                    Subscription(
                        user_id=user.id,
                        status="active",
                        starts_at=now - timedelta(days=1),
                        expires_at=None,
                    ),
                ])
                await session.commit()

            async with sessions() as session:
                user = await session.scalar(
                    select(User).where(User.telegram_id == telegram_id)
                )
                changed = await refresh_expired_premium(session, user)
                await session.commit()
                assert changed is True
                assert user.tier == AccountTier.PREMIUM

            async with sessions() as session:
                await session.execute(
                    text(
                        "UPDATE subscriptions SET expires_at = :expired "
                        "WHERE user_id = :user_id AND expires_at IS NULL"
                    ),
                    {
                        "user_id": user_id,
                        "expired": now - timedelta(seconds=1),
                    },
                )
                user = await session.scalar(
                    select(User).where(User.telegram_id == telegram_id)
                )
                changed = await refresh_expired_premium(session, user)
                await session.commit()
                assert changed is True
                assert user.tier == AccountTier.FREE

            # Profile statistics and suspension state use persisted records.
            async with sessions() as session:
                session.add_all([
                    Job(user_id=user_id, kind="compress", status=JobStatus.SUCCEEDED),
                    Job(user_id=user_id, kind="audio", status=JobStatus.FAILED),
                    Job(user_id=user_id, kind="screenshot", status=JobStatus.QUEUED),
                ])
                await session.commit()

            async with sessions() as session:
                counts = await get_job_counts(session, user_id)
                assert counts == {"total": 3, "completed": 1, "failed": 1}

            async with sessions() as session:
                assert await set_account_active(session, telegram_id, False) is True
                await session.commit()

            async with sessions() as session:
                user = await session.scalar(
                    select(User).where(User.telegram_id == telegram_id)
                )
                assert user.is_active is False

        finally:
            await database.close_database()

    asyncio.run(run())


async def get_usage(sessions, user_id: int, usage_date: date) -> int:
    async with sessions() as session:
        return await get_daily_usage(session, user_id, usage_date)
