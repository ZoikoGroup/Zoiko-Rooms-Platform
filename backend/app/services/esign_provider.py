"""Provider-neutral e-signature sending (ZR-PARTNER-001 SS9).

Which vendor Zoiko Rooms uses is a business decision, so nothing here is tied
to one. ``settings.esign_provider`` names an adapter; empty means none and no
agreement is ever sent. ``http`` is a generic adapter for any vendor (or a thin
proxy in front of one) that accepts the JSON contract below. ``internal`` needs no
vendor: the provider signs on Zoiko Rooms' own page with evidence recorded (see
agreement_signing.py). A vendor with its
own API plugs in with ``register_esign_provider``.

Sending only *starts* signing. An agreement becomes EXECUTED solely through the
signed callback handled in ``esign_webhook``.

``http`` contract
  POST {ESIGN_API_URL}/envelopes   Authorization: Bearer {ESIGN_API_KEY}
  body  {"signer_email", "reference", "terms_version", "market"}
  reply {"envelope_ref": "<id the vendor will quote in its callback>"}
"""

from __future__ import annotations

import secrets
from typing import Callable, Protocol

import httpx

from app.core.config import settings


class ESignNotConfigured(Exception):
    """No e-sign provider is configured; nothing can be sent for signing."""


class ESignError(Exception):
    """The provider could not start signing (network, auth, bad reply)."""


class ESignProvider(Protocol):
    def send(self, *, signer_email: str, reference: str, terms_version: str, market: str) -> str:
        """Start signing; return the envelope reference the callback will carry."""


class HttpEsignProvider:
    def __init__(self, api_url: str, api_key: str, timeout: float = 10.0) -> None:
        self._url = api_url.rstrip("/")
        self._key = api_key
        self._timeout = timeout

    def send(self, *, signer_email: str, reference: str, terms_version: str, market: str) -> str:
        try:
            res = httpx.post(
                f"{self._url}/envelopes",
                headers={"Authorization": f"Bearer {self._key}"},
                json={"signer_email": signer_email, "reference": reference,
                      "terms_version": terms_version, "market": market},
                timeout=self._timeout,
            )
            res.raise_for_status()
            ref = str(res.json().get("envelope_ref") or "").strip()
        except (httpx.HTTPError, ValueError) as exc:
            raise ESignError("e-sign provider request failed") from exc
        if not ref:
            raise ESignError("e-sign provider returned no envelope reference")
        return ref


class InternalEsignProvider:
    """No outside vendor: the provider signs on Zoiko Rooms' own page
    (services/agreement_signing.py), proving control of the emailed contact."""

    def send(self, *, signer_email: str, reference: str, terms_version: str, market: str) -> str:
        from app.core.mailer import send_email
        from app.services.agreement_signing import INTERNAL_ENVELOPE_PREFIX, signing_link

        try:
            agreement_id = int(reference.removeprefix("agreement-"))
        except ValueError as exc:
            raise ESignError("internal e-sign needs an agreement reference") from exc
        ok = send_email(
            signer_email, "Please review and sign your Zoiko Rooms agreement",
            heading="Your Zoiko Rooms agreement is ready to sign",
            body_lines=[
                "You accepted Zoiko Rooms' terms for introductions to renters. The agreement is ready for you to read and sign.",
                "Use the secure button below. The link is personal to you and expires in 14 days.",
                "Zoiko Rooms does not handle rent or deposits, and no renter details are shared until you have signed and been verified.",
            ],
            cta_label="Review and sign", cta_url=signing_link(agreement_id),
        )
        if not ok:
            raise ESignError("signing email could not be delivered")
        return f"{INTERNAL_ENVELOPE_PREFIX}{agreement_id}-{secrets.token_hex(6)}"


_FACTORIES: dict[str, Callable[[], ESignProvider]] = {
    "http": lambda: HttpEsignProvider(settings.esign_api_url, settings.esign_api_key),
    "internal": lambda: InternalEsignProvider(),
}


def register_esign_provider(name: str, factory: Callable[[], ESignProvider]) -> None:
    _FACTORIES[name.strip().lower()] = factory


def get_esign_provider() -> ESignProvider:
    name = settings.esign_provider.strip().lower()
    if not name or name not in _FACTORIES:
        raise ESignNotConfigured(name or "none")
    if name == "http" and not (settings.esign_api_url.strip() and settings.esign_api_key.strip()):
        raise ESignNotConfigured("http provider needs ESIGN_API_URL and ESIGN_API_KEY")
    return _FACTORIES[name]()
