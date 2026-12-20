"""Credential lookup. Values are never written to SQLite, logs, or API responses."""
from __future__ import annotations

import os

try:  # keyring talks to the macOS Keychain when available.
    import keyring
    from keyring.errors import KeyringError
except Exception:  # pragma: no cover - exercised only on systems without keyring
    keyring = None  # type: ignore[assignment]

    class KeyringError(Exception):
        pass


SERVICE_NAME = "MinecraftBuilderAI"
ENV_KEYS = {
    "freebuff": "FREEBUFF_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "openai_compatible": "MCB_OPENAI_API_KEY",
}


class SecretStore:
    """Resolve API keys from the environment first, then the OS keychain."""

    def __init__(self, service: str = SERVICE_NAME, env: dict[str, str] | None = None, keychain=None):
        self.service = service
        self.env = os.environ if env is None else env
        self._keychain = keychain if keychain is not None else keyring
        self._memory: dict[str, str] = {}

    def get(self, provider: str) -> str | None:
        env_key = ENV_KEYS.get(provider)
        if env_key and self.env.get(env_key):
            return self.env[env_key]
        if provider in self._memory:
            return self._memory[provider]
        if self._keychain is None:
            return None
        try:
            value = self._keychain.get_password(self.service, provider)
            return value or None
        except Exception:
            return None

    def set(self, provider: str, value: str) -> bool:
        """Store a key in the OS keychain. Returns False when no keychain is usable."""
        value = value.strip()
        if not value:
            return self.delete(provider)
        self._memory[provider] = value
        if self._keychain is None:
            return False
        try:
            self._keychain.set_password(self.service, provider, value)
            return True
        except Exception:
            return False

    def delete(self, provider: str) -> bool:
        self._memory.pop(provider, None)
        if self._keychain is None:
            return True
        try:
            self._keychain.delete_password(self.service, provider)
            return True
        except Exception:
            return True

    def status(self, provider: str) -> dict[str, bool]:
        env_key = ENV_KEYS.get(provider)
        in_env = bool(env_key and self.env.get(env_key))
        in_keychain = False
        if self._keychain is not None:
            try:
                in_keychain = bool(self._keychain.get_password(self.service, provider))
            except Exception:
                in_keychain = False
        return {"configured": bool(in_env or in_keychain or provider in self._memory), "from_env": in_env, "from_keychain": in_keychain}
