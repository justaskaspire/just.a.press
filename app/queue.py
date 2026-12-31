from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import AccountTier, Job, JobStatus, User

PRIORITY_PREMIUM = 10
PRIORITY_FREE = 100


async def enqueue_job(session: AsyncSession, user: User, kind: str, source_file_id: str | None = None, source_name: str | None = None) -> Job:
    priority = PRIORITY_PREMIUM if user.tier == AccountTier.PREMIUM else PRIORITY_FREE
    job = Job(user_id=user.id, kind=kind, priority=priority, source_file_id=source_file_id, source_name=source_name, status=JobStatus.QUEUED)
    session.add(job)
    await session.flush()
    return job


async def get_next_job(session: AsyncSession) -> Job | None:
    statement = select(Job).where(Job.status == JobStatus.QUEUED).order_by(Job.priority.asc(), Job.created_at.asc(), Job.id.asc()).with_for_update(skip_locked=True).limit(1)
    result = await session.execute(statement)
    return result.scalar_one_or_none()
