from app.models import AccountTier, JobStatus


def test_account_tiers():
    assert AccountTier.FREE.value == "free"
    assert AccountTier.PREMIUM.value == "premium"


def test_job_statuses():
    assert {status.value for status in JobStatus} == {
        "queued", "running", "succeeded", "failed", "cancelled"
    }


def test_database_tables_are_registered():
    from app.models import Base

    assert {"users", "subscriptions", "jobs"}.issubset(Base.metadata.tables)
