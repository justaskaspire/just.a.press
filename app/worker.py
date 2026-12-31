"""Worker lifecycle helpers. FFmpeg handlers arrive in Phase 3."""
from datetime import datetime, timezone
from sqlalchemy import update
from app.database import session_factory
from app.models import Job, JobStatus


async def recover_interrupted_jobs() -> int:
    factory = session_factory()
    async with factory() as session:
        result = await session.execute(update(Job).where(Job.status == JobStatus.RUNNING).values(status=JobStatus.QUEUED, started_at=None))
        await session.commit()
        return result.rowcount or 0


async def mark_job_failed(job_id: int, reason: str) -> None:
    factory = session_factory()
    async with factory() as session:
        await session.execute(update(Job).where(Job.id == job_id).values(status=JobStatus.FAILED, error_message=reason[:4000], finished_at=datetime.now(timezone.utc)))
        await session.commit()
