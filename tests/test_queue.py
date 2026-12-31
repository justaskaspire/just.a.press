from app.models import AccountTier, User
from app.queue import PRIORITY_FREE, PRIORITY_PREMIUM


def test_free_and_premium_priority_values_are_ordered():
    assert PRIORITY_PREMIUM < PRIORITY_FREE


def test_default_user_tier_is_free():
    user = User(telegram_id=123456789)
    assert user.tier in (None, AccountTier.FREE)


def test_account_daily_limits():
    from app.accounts import FREE_DAILY_LIMIT, PREMIUM_DAILY_LIMIT, daily_limit

    assert FREE_DAILY_LIMIT == 5
    assert PREMIUM_DAILY_LIMIT == 50
    assert daily_limit(AccountTier.FREE) == 5
    assert daily_limit(AccountTier.PREMIUM) == 50
