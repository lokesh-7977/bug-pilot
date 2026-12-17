import pytest
from bugpilot_core.browser import BudgetExceeded, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget
from bugpilot_core.security import PolicyError, check_url


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "https://example.com",
        "http://localhost.evil.test:3001",
        "http://localhost:3002",
        "http://user:pass@localhost:3001",
        "http://127.0.0.1:3001",
        "data:text/html,secret",
    ],
)
def test_scope_denies_unapproved_targets(url):
    settings = Settings(trusted_local_mode=True, allowed_origins="http://localhost:3001")
    with pytest.raises((PolicyError, ValueError)):
        check_url(url, settings)


def test_local_mode_is_explicit():
    with pytest.raises(PolicyError):
        check_url("http://localhost:3001", Settings(trusted_local_mode=False))


def test_shared_meter_bounds_nested_tools():
    meter = Meter(Budget(max_tools=2))
    meter.tool()
    meter.tool()
    with pytest.raises(BudgetExceeded):
        meter.tool()
    assert meter.tools == 2
