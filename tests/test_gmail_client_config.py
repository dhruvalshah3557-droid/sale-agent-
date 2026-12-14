"""The Google OAuth client in .env is validated before any network call."""

from types import SimpleNamespace

import pytest

from sellbird.integrations.gmail import GmailProvider, client_config_problem

VALID_ID = "123456789-abc123.apps.googleusercontent.com"
VALID_SECRET = "this-is-a-fake-client-secret-for-tests"


def test_a_real_desktop_client_is_accepted():
    assert client_config_problem(VALID_ID, VALID_SECRET) == ""


def test_missing_values_say_what_to_set():
    assert "GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET" in client_config_problem("", "")
    assert "GMAIL_CLIENT_ID missing" in client_config_problem("", VALID_SECRET)
    assert "GMAIL_CLIENT_SECRET missing" in client_config_problem(VALID_ID, "")


def test_an_email_address_as_the_client_id_is_caught():
    problem = client_config_problem("marketing@colourdiam.com", VALID_SECRET)
    assert "email address" in problem
    assert "marketing@colourdiam.com" not in problem


@pytest.mark.parametrize("client_id", [
    "paste-your-id-here",
    "xxxx.apps.googleusercontent.com",
    "demo-not-a-real-client.apps.googleusercontent.test",
])
def test_a_mistyped_client_id_is_caught(client_id):
    assert "isn't a real Google OAuth client id" in client_config_problem(
        client_id, VALID_SECRET)


def test_a_too_short_client_secret_is_caught():
    problem = client_config_problem(VALID_ID, "1eA2!2r0p")
    assert "too short" in problem
    assert "1eA2" not in problem


@pytest.mark.asyncio
async def test_test_connection_reports_a_bad_client_without_a_network_call():
    env = SimpleNamespace(gmail_client_id="marketing@colourdiam.com",
                          gmail_client_secret="1eA2!2r0p")
    provider = GmailProvider(SimpleNamespace(), env)
    ok, detail = await provider.test_connection()
    assert not ok and "email address" in detail
