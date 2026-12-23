"""A wallet signer the operator holds, outside the model and outside every tool argument.

A signer has an address, a chain, and signs a message or EIP-712 typed data. Keel uses one signer for three things:
signing in as a wallet (:mod:`keel.wallet_session`), paying an x402 challenge (:mod:`keel.x402_payer`) and approving
a venue agent (``keel_accounts_connect``).

Two implementations:

* :class:`LocalKeySigner` holds a private key read from ``KEEL_WALLET_KEY``, or from the file that
  ``KEEL_WALLET_KEY_FILE`` (or ``wallet_key_file`` in ``~/.keel/config.yaml``) names. It needs ``eth-account``.
* :class:`CallbackSigner` calls functions a host supplies (AgentKit, an Eliza wallet, a hardware wallet), so the key
  never enters this process. It needs nothing installed.

The key never appears in a log, an exception, a ``repr``, ``argv`` or a file Keel writes. A hosted server never has a
signer: :func:`load_signer` answers ``None`` there whatever the environment holds.

Quick Start:
    >>> from keel.signer import load_signer, signer_capabilities, use_signer, CallbackSigner
    >>> signer = load_signer()                      # None when no wallet is configured
    >>> signer_capabilities(signer)                 # {"sign_in": True, "pay_x402": True, "sign_typed_data": True}
    >>> use_signer(CallbackSigner(address="0x…", chain_id=8453, sign_message=f, sign_typed_data=g))
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, Protocol, runtime_checkable
from urllib.parse import urlsplit

from keel.errors import KeelError


if TYPE_CHECKING:
    from keel.config import KeelConfig

__all__ = [
    "BASE_CHAIN_ID",
    "BASE_SEPOLIA_CHAIN_ID",
    "CallbackSigner",
    "LocalKeySigner",
    "Signer",
    "SignerError",
    "caip10",
    "checksum_address",
    "known_settlement_chain",
    "load_signer",
    "mask_address",
    "settlement_chain_id",
    "signer_capabilities",
    "signer_configured",
    "use_signer",
]

WALLET_KEY_ENV = "KEEL_WALLET_KEY"
WALLET_KEY_FILE_ENV = "KEEL_WALLET_KEY_FILE"
WALLET_CHAIN_ENV = "KEEL_WALLET_CHAIN_ID"

BASE_CHAIN_ID = 8453
BASE_SEPOLIA_CHAIN_ID = 84532

#: The two ways to get ``eth-account``: the SDK's extra, or the package itself.
INSTALL_HINT = "Install it with `pip install 'keel-trade[wallet]'` or `pip install eth-account`."

#: The order of secp256k1: a private key is 1 to this less one. eth-account's pure Python backend accepts 0.
_CURVE_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_KEY = re.compile(r"(?:0x)?[0-9a-fA-F]{64}")
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
_SIGNATURE = re.compile(r"0x(?:[0-9a-fA-F]{2})+")


class SignerError(KeelError):
    """The configured wallet cannot do what was asked. Never carries a key or a signature."""

    error_code = "wallet_signer_unavailable"
    exit_code = 4


@runtime_checkable
class Signer(Protocol):
    """What Keel needs from a wallet. Signatures are ``0x``-prefixed hex."""

    @property
    def address(self) -> str: ...

    @property
    def chain_id(self) -> int: ...

    def sign_message(self, message: bytes | str) -> str:
        """An EIP-191 personal signature over ``message``."""
        ...

    def sign_typed_data(self, typed_data: dict[str, Any]) -> str:
        """An EIP-712 signature over ``{types, primaryType, domain, message}``."""
        ...


# ── addresses ────────────────────────────────────────────────────────────────


def _checked_address(address: object) -> str:
    if not isinstance(address, str) or not _ADDRESS.fullmatch(address):
        raise SignerError(
            "The wallet address is not an EVM address.",
            suggestion="Use an EVM wallet address: 0x followed by 40 hex characters.",
        )
    return address


def mask_address(address: str) -> str:
    """``0x1234…abcd``: enough to recognise a wallet, for status and log lines."""
    return f"{address[:6]}…{address[-4:]}"


def caip10(signer: Signer) -> str:
    """The wallet's identity at Keel: ``eip155:<chain>:<lower-case address>``."""
    return f"eip155:{signer.chain_id}:{signer.address.lower()}"


def checksum_address(address: str) -> str:
    """``address`` in the EIP-55 casing an EIP-4361 message is signed over."""
    _checked_address(address)
    try:
        from eth_utils import to_checksum_address
    except ImportError:
        body = address[2:]
        if body.lower() != body and body.upper() != body:
            return address  # already mixed case: the host supplied the checksummed form
        raise SignerError(
            "This wallet address is not in its checksummed form.",
            suggestion="Give the address in its mixed-case checksummed form, or install eth-account. "
            + INSTALL_HINT,
        ) from None
    return to_checksum_address(address)


# ── signers ──────────────────────────────────────────────────────────────────


def _checked_signature(value: object) -> str:
    if isinstance(value, str) and _SIGNATURE.fullmatch(value):
        return value
    raise SignerError(
        "The wallet did not return a signature.",
        suggestion="A signing callback returns the signature as 0x-prefixed hex.",
    )


def _checked_chain(chain_id: object) -> int:
    if isinstance(chain_id, bool) or not isinstance(chain_id, int) or chain_id <= 0:
        raise SignerError(
            "The wallet's chain id is not a positive whole number.",
            suggestion="Use 8453 for Base or 84532 for Base Sepolia.",
        )
    return chain_id


def _valid_key(key: object) -> bool:
    return (
        isinstance(key, str)
        and _KEY.fullmatch(key.strip()) is not None
        and 0 < int(key.strip(), 16) < _CURVE_ORDER
    )


class LocalKeySigner:
    """A signer holding a private key in this process. Its ``repr`` shows a masked address and nothing else."""

    __slots__ = ("_account", "_chain_id")

    def __init__(self, private_key: str, *, chain_id: int) -> None:
        self._chain_id = _checked_chain(chain_id)
        # Checked here so no library ever puts a malformed key into its own exception text.
        if not _valid_key(private_key):
            raise SignerError(
                "The wallet key is not a valid private key.",
                suggestion="Use a 32-byte hex private key, with or without the 0x prefix.",
            )
        try:
            from eth_account import Account
        except ImportError:
            raise SignerError(
                "Signing with a local wallet key needs the eth-account package.",
                error_code="wallet_support_not_installed",
                suggestion=INSTALL_HINT,
            ) from None
        try:
            self._account = Account.from_key(private_key.strip())
        except Exception:  # noqa: BLE001 - the library's text can carry the key
            raise SignerError(
                "The wallet key is not a valid private key.",
                suggestion="Use a 32-byte hex private key, with or without the 0x prefix.",
            ) from None

    @property
    def address(self) -> str:
        return self._account.address

    @property
    def chain_id(self) -> int:
        return self._chain_id

    def sign_message(self, message: bytes | str) -> str:
        from eth_account.messages import encode_defunct

        signable = (
            encode_defunct(text=message)
            if isinstance(message, str)
            else encode_defunct(primitive=message)
        )
        return "0x" + bytes(self._account.sign_message(signable).signature).hex()

    def sign_typed_data(self, typed_data: dict[str, Any]) -> str:
        from eth_account.messages import encode_typed_data

        signable = encode_typed_data(full_message=typed_data)
        return "0x" + bytes(self._account.sign_message(signable).signature).hex()

    def __repr__(self) -> str:
        return f"LocalKeySigner(address={mask_address(self.address)!r}, chain_id={self._chain_id})"

    def __reduce__(self) -> NoReturn:
        raise TypeError("A wallet signer cannot be copied or serialized.")


class CallbackSigner:
    """A signer whose key a host holds. Leave a callable out when the wallet cannot do it.

    ``pay_x402`` is for a wallet that pays an x402 challenge itself: it receives the challenge and the chosen offer
    (``{"challenge": …, "accepted": …}``) and returns the ``PAYMENT-SIGNATURE`` value. Without it, paying uses
    ``sign_typed_data``.
    """

    __slots__ = ("_address", "_chain_id", "_message", "_pay", "_typed")

    def __init__(
        self,
        *,
        address: str,
        chain_id: int,
        sign_message: Callable[[bytes | str], str] | None = None,
        sign_typed_data: Callable[[dict[str, Any]], str] | None = None,
        pay_x402: Callable[[dict[str, Any]], str] | None = None,
    ) -> None:
        self._address = _checked_address(address)
        self._chain_id = _checked_chain(chain_id)
        self._message = sign_message
        self._typed = sign_typed_data
        self._pay = pay_x402

    @property
    def address(self) -> str:
        return self._address

    @property
    def chain_id(self) -> int:
        return self._chain_id

    @property
    def capabilities(self) -> dict[str, bool]:
        return {
            "sign_in": self._message is not None,
            "pay_x402": self._pay is not None or self._typed is not None,
            "sign_typed_data": self._typed is not None,
        }

    @property
    def pays_itself(self) -> bool:
        """Whether the host pays challenges with its own ``pay_x402``."""
        return self._pay is not None

    def sign_message(self, message: bytes | str) -> str:
        if self._message is None:
            raise SignerError(
                "This wallet cannot sign messages, so it cannot sign in to Keel.",
                suggestion="Configure a wallet that signs messages, or sign in with `keel auth login`.",
            )
        return _checked_signature(self._message(message))

    def sign_typed_data(self, typed_data: dict[str, Any]) -> str:
        if self._typed is None:
            raise SignerError(
                "This wallet cannot sign typed data.",
                suggestion="Configure a wallet that signs EIP-712 typed data.",
            )
        return _checked_signature(self._typed(typed_data))

    def pay_x402(self, request: dict[str, Any]) -> str:
        if self._pay is None:
            raise SignerError("This wallet has no payment function of its own.")
        value = self._pay(request)
        if not isinstance(value, str) or not value:
            raise SignerError("The wallet did not return a payment.")
        return value

    def __repr__(self) -> str:
        return f"CallbackSigner(address={mask_address(self._address)!r}, chain_id={self._chain_id})"


def signer_capabilities(signer: Signer | None) -> dict[str, bool]:
    """What ``signer`` can do: ``{"sign_in", "pay_x402", "sign_typed_data"}``. All false for no signer."""
    if signer is None:
        return {"sign_in": False, "pay_x402": False, "sign_typed_data": False}
    declared = getattr(signer, "capabilities", None)
    if isinstance(declared, dict):
        return {k: bool(declared.get(k)) for k in ("sign_in", "pay_x402", "sign_typed_data")}
    typed = callable(getattr(signer, "sign_typed_data", None))
    return {
        "sign_in": callable(getattr(signer, "sign_message", None)),
        "pay_x402": typed,
        "sign_typed_data": typed,
    }


# ── configuration ────────────────────────────────────────────────────────────

_HOST_SIGNER: Signer | None = None


def use_signer(signer: Signer | None) -> None:
    """Make ``signer`` this process's wallet (a host that already holds one), or clear it with ``None``.

    It wins over ``KEEL_WALLET_KEY``: the host put it here in code."""
    global _HOST_SIGNER
    _HOST_SIGNER = signer


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _key_file(config: KeelConfig | None) -> str | None:
    return _env(WALLET_KEY_FILE_ENV) or (config.wallet_key_file if config is not None else None)


def signer_configured(config: KeelConfig | None = None) -> bool:
    """Whether a wallet is configured, answered without reading the key."""
    from keel.hosting import is_hosted

    if is_hosted():
        return False
    return _HOST_SIGNER is not None or _env(WALLET_KEY_ENV) is not None or bool(_key_file(config))


def known_settlement_chain(api_url: str) -> int | None:
    """The chain a Keel server at this address settles on, read from the address alone: Base for production, Base
    Sepolia for staging and a local server. None for any other server.

    No setting changes this answer: real money (Base) is paid to the production API only, whatever the environment
    says and whatever a 402 offers."""
    from keel.config import DEFAULT_API_URL

    host = (urlsplit(api_url).hostname or "").lower()
    if host == urlsplit(DEFAULT_API_URL).hostname:
        return BASE_CHAIN_ID
    if host in ("localhost", "127.0.0.1", "::1") or host.split(".")[0] in (
        "staging",
        "staging-api",
    ):
        return BASE_SEPOLIA_CHAIN_ID
    return None


def settlement_chain_id(api_url: str) -> int:
    """The chain this Keel environment settles on: Base in production, Base Sepolia on staging and local servers
    (:func:`known_settlement_chain`).

    ``KEEL_WALLET_CHAIN_ID`` states it for any other server; it is never guessed. For a server whose chain is known
    the setting may repeat it, and one that names another chain is refused."""
    known = known_settlement_chain(api_url)
    stated = _env(WALLET_CHAIN_ENV)
    if stated is not None:
        if not stated.isdigit():
            raise SignerError(
                f"{WALLET_CHAIN_ENV} is not a chain id.",
                suggestion="Use 8453 for Base or 84532 for Base Sepolia.",
            )
        chain = _checked_chain(int(stated))
        if known is not None and chain != known:
            raise SignerError(
                f"{WALLET_CHAIN_ENV} names another chain than this Keel server settles on.",
                suggestion=f"Unset {WALLET_CHAIN_ENV}, or set it to {known}.",
            )
        return chain
    if known is not None:
        return known
    raise SignerError(
        "Keel does not know which chain this server settles on.",
        suggestion=f"Set {WALLET_CHAIN_ENV} to 8453 (Base) or 84532 (Base Sepolia).",
    )


def _read_key_file(name: str) -> str:
    try:
        return Path(name).expanduser().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        raise SignerError(
            "The wallet key file could not be read.",
            suggestion=f"Check that {WALLET_KEY_FILE_ENV} names a readable text file holding only the key.",
        ) from None


def load_signer(config: KeelConfig | None = None) -> Signer | None:
    """The wallet this process signs with, or ``None`` when none is configured.

    One source: the signer a host set with :func:`use_signer`, else ``KEEL_WALLET_KEY``, else the key file. A key and
    a key file set together in the environment is refused rather than one being picked."""
    from keel.hosting import is_hosted

    if is_hosted():
        return None
    if _HOST_SIGNER is not None:
        return _HOST_SIGNER
    if config is None:
        from keel.config import load_config

        config = load_config()
    key = _env(WALLET_KEY_ENV)
    if key is not None and _env(WALLET_KEY_FILE_ENV) is not None:
        raise SignerError(
            f"{WALLET_KEY_ENV} and {WALLET_KEY_FILE_ENV} are both set.",
            suggestion="Keep one of them and unset the other.",
        )
    if key is None:
        name = _key_file(config)
        if name is None:
            return None
        key = _read_key_file(name)
    return LocalKeySigner(key, chain_id=settlement_chain_id(config.api_url))
