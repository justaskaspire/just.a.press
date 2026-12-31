from app.models import AccountTier, Base, JobStatus, User


def test_account_tiers():
    assert AccountTier.FREE.value == "free"
    assert AccountTier.PREMIUM.value == "premium"


def test_job_statuses():
    assert {status.value for status in JobStatus} == {
        "queued", "running", "succeeded", "failed", "cancelled"
    }


def test_database_tables_are_registered():
    assert {"users", "subscriptions", "jobs", "daily_usage"}.issubset(Base.metadata.tables)


def test_user_account_fields_exist():
    assert {"is_active", "last_active_at"}.issubset(User.__table__.columns.keys())
