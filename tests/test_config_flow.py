"""Tests for the Bold config flow."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.config_entry_oauth2_flow import MY_AUTH_CALLBACK_PATH
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator
from yarl import URL

from custom_components.bold.boldsmartlock.const import (
    API_URL,
    OAUTH2_AUTHORIZE,
    OAUTH2_TOKEN,
)
from custom_components.bold.const import DOMAIN
from custom_components.bold.oauth import (
    AUTH_IMPLEMENTATION,
    CLIENT_ID as BOLD_CLIENT_ID,
)

from .conftest import ACCOUNT_ID


async def _authorize(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    result: dict,
    account_id: int = ACCOUNT_ID,
    account: dict | None = None,
) -> dict:
    """Complete the OAuth dance and return the final flow result."""
    state = config_entry_oauth2_flow._encode_jwt(  # noqa: SLF001
        hass, {"flow_id": result["flow_id"], "redirect_uri": MY_AUTH_CALLBACK_PATH}
    )
    url = URL(result["url"])
    assert str(url.with_query(None)) == OAUTH2_AUTHORIZE
    assert url.query["client_id"] == BOLD_CLIENT_ID
    assert url.query["redirect_uri"] == MY_AUTH_CALLBACK_PATH
    # Bold rejects scopes a client doesn't support; without one, it grants
    # everything the client (e.g. the Home Assistant Cloud one) allows.
    assert "scope" not in url.query
    assert url.query["state"] == state

    http_client = await hass_client_no_auth()
    response = await http_client.get(f"/auth/external/callback?code=abcd&state={state}")
    assert response.status == 200

    aioclient_mock.post(
        OAUTH2_TOKEN,
        json={
            "access_token": "new-access-token",
            "refresh_token": "new-refresh-token",
            "token_type": "Bearer",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_URL}/v1/account",
        json={
            "id": account_id,
            **(
                {"firstName": "Ada", "lastName": "Lovelace"}
                if account is None
                else account
            ),
        },
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"])


@pytest.mark.usefixtures("current_request_with_host", "mock_setup_entry")
@pytest.mark.parametrize(
    ("account", "title"),
    [
        ({"firstName": "Ada", "lastName": "Lovelace"}, "Ada Lovelace"),
        ({"email": "ada@example.com"}, "ada@example.com"),
        ({}, "Bold"),
    ],
    ids=["name", "email", "neither"],
)
async def test_full_flow(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    account: dict,
    title: str,
) -> None:
    """Test setting up an account, named after its owner."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await _authorize(
        hass, hass_client_no_auth, aioclient_mock, result, account=account
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    # The account is fetched with the new token.
    (account_call,) = [
        call for call in aioclient_mock.mock_calls if "/v1/account" in str(call[1])
    ]
    assert account_call[3] == {"Authorization": "Bearer new-access-token"}
    assert result["result"].unique_id == str(ACCOUNT_ID)
    assert result["data"]["token"]["access_token"] == "new-access-token"
    assert result["data"]["auth_implementation"] == AUTH_IMPLEMENTATION


@pytest.mark.usefixtures("current_request_with_host", "mock_setup_entry")
async def test_built_in_client_uses_pkce(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test Bold's public client signs in with PKCE, and without a secret."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    url = URL(result["url"])
    assert url.query["code_challenge_method"] == "S256"
    challenge = url.query["code_challenge"]

    result = await _authorize(hass, hass_client_no_auth, aioclient_mock, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    (token_call,) = [
        call for call in aioclient_mock.mock_calls if str(call[1]) == OAUTH2_TOKEN
    ]
    data = token_call[2]
    assert data["client_id"] == BOLD_CLIENT_ID
    assert "client_secret" not in data
    assert data["redirect_uri"] == MY_AUTH_CALLBACK_PATH
    assert (
        config_entry_oauth2_flow.LocalOAuth2ImplementationWithPkce.compute_code_challenge(
            data["code_verifier"]
        )
        == challenge
    )


@pytest.mark.usefixtures(
    "current_request_with_host", "setup_credentials", "mock_cloud", "mock_setup_entry"
)
async def test_only_built_in_client(hass: HomeAssistant) -> None:
    """Test other clients, e.g. Home Assistant Cloud's, aren't offered."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert URL(result["url"]).query["client_id"] == BOLD_CLIENT_ID


@pytest.mark.usefixtures("current_request_with_host", "mock_setup_entry")
async def test_already_configured(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test adding the same account twice is aborted."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await _authorize(hass, hass_client_no_auth, aioclient_mock, result)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("current_request_with_host", "mock_setup_entry")
async def test_cannot_fetch_account(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test the flow aborts if the account can't be fetched."""
    aioclient_mock.get(f"{API_URL}/v1/account", status=500)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await _authorize(hass, hass_client_no_auth, aioclient_mock, result)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


@pytest.mark.usefixtures(
    "current_request_with_host", "setup_credentials", "mock_setup_entry"
)
@pytest.mark.parametrize(
    ("account_id", "reason"),
    [(ACCOUNT_ID, "reauth_successful"), (ACCOUNT_ID + 1, "wrong_account")],
)
async def test_reauth(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    account_id: int,
    reason: str,
) -> None:
    """Test reauthentication accepts only the same account.

    Entries set up with other clients, like this one, move to Bold's.
    """
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await _authorize(
        hass, hass_client_no_auth, aioclient_mock, result, account_id
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    expected = "new-access-token" if reason == "reauth_successful" else "access-token"
    assert mock_config_entry.data["token"]["access_token"] == expected
    expected = AUTH_IMPLEMENTATION if reason == "reauth_successful" else DOMAIN
    assert mock_config_entry.data["auth_implementation"] == expected
