"""Bold's public OAuth client for Home Assistant, so no credentials are needed."""

from typing import Final, override

from homeassistant.core import HomeAssistant
from homeassistant.helpers.config_entry_oauth2_flow import (
    MY_AUTH_CALLBACK_PATH,
    LocalOAuth2ImplementationWithPkce,
)

from .boldsmartlock import OAUTH2_AUTHORIZE, OAUTH2_TOKEN
from .const import DOMAIN

# Bold made this client for the integration. It's public, so it has no secret
# and uses PKCE instead.
CLIENT_ID: Final = "HomeAssistantLocal"
# Stored in config entries as their auth implementation, so it must not change.
# It's named like application credentials are before slugifying, so it can't
# clash with one: theirs are "bold", or "bold_" and the client ID.
AUTH_IMPLEMENTATION: Final = f"{DOMAIN}.{CLIENT_ID}"


class BoldImplementation(LocalOAuth2ImplementationWithPkce):
    """Sign in to Bold with its public client for Home Assistant."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the implementation."""
        super().__init__(
            hass, AUTH_IMPLEMENTATION, CLIENT_ID, OAUTH2_AUTHORIZE, OAUTH2_TOKEN
        )

    @property
    @override
    def redirect_uri(self) -> str:
        """Return the only redirect URI Bold allows for this client.

        The integration depends on My Home Assistant, whose page it leads to.
        """
        return MY_AUTH_CALLBACK_PATH
