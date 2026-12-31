from app.models import AccountTier, JobStatus


def test_account_tiers():
    assert AccountTier.FREE.value == "free"
    assert AccountTier.PREMIUM.value == "premium"


def test_job_statuses():
    assert {status.value for status in JobStatus} == {
        "queued", "running", "succeeded", "failed", "cancelled"
    }
