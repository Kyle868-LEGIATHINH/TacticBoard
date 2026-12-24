"""Versioned realtime transport interface with in-process, polling and Ably backends."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator

from .config import TRANSPORT_CONFIG

PROTOCOL_VERSION = 1


def make_envelope(channel: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "v": PROTOCOL_VERSION,
        "id": secrets.token_hex(8),
        "ts": time.time(),
        "channel": channel,
        "event": event,
        "data": payload,
    }


class RealtimeTransport(ABC):
    """Transport abstraction decoupled from chess rules and persistence."""

    kind: str = "polling"

    @abstractmethod
    def publish(self, channel: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Publish an event to subscribers of channel and return the envelope."""

    @abstractmethod
    def authorize_channel(self, channel: str, client_id: str) -> dict[str, Any]:
        """Return client subscription metadata / short-lived token."""

    def latest(self, channel: str) -> dict[str, Any] | None:
        return None


class PollingTransport(RealtimeTransport):
    """Stateless polling/SSE fallback when persistent sockets or external pub/sub are unavailable."""

    kind = "polling"

    def __init__(self) -> None:
        self._latest: dict[str, dict[str, Any]] = {}

    def publish(self, channel: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = make_envelope(channel, event, payload)
        self._latest[channel] = env
        return env

    def authorize_channel(self, channel: str, client_id: str) -> dict[str, Any]:
        return {
            "transport": "polling",
            "protocol_version": PROTOCOL_VERSION,
            "channel": channel,
            "client_id": client_id,
            "poll_interval_ms": 1500,
        }

    def latest(self, channel: str) -> dict[str, Any] | None:
        return self._latest.get(channel)


class InProcessTransport(PollingTransport):
    """In-process pub/sub for local WebSockets and bounded-duration serverless WebSockets."""

    kind = "websocket"

    def __init__(self) -> None:
        super().__init__()
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def publish(self, channel: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = super().publish(channel, event, payload)
        queues = list(self._subscribers.get(channel, ()))
        for queue in queues:
            try:
                queue.put_nowait(env)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(env)
                except Exception:
                    pass
        return env

    def authorize_channel(self, channel: str, client_id: str) -> dict[str, Any]:
        return {
            "transport": "websocket",
            "protocol_version": PROTOCOL_VERSION,
            "channel": channel,
            "client_id": client_id,
            "max_duration_seconds": int(TRANSPORT_CONFIG["ws_max_duration_seconds"]),
            "fallback": "polling",
        }

    async def subscribe(self, channel: str) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        bucket = self._subscribers.setdefault(channel, set())
        bucket.add(queue)
        try:
            while True:
                item = await queue.get()
                yield item
        finally:
            bucket.discard(queue)
            if not bucket:
                self._subscribers.pop(channel, None)


class AblyTransport(PollingTransport):
    """Hosted pub/sub transport using Ably REST publishing and signed short-lived token requests."""

    kind = "ably"

    def __init__(self, api_key: str, *, ttl_seconds: int = 900) -> None:
        super().__init__()
        if ":" not in api_key:
            raise ValueError("ABLY_API_KEY must be in 'appId.keyId:keySecret' format.")
        self.key_name, self.key_secret = api_key.split(":", 1)
        self.api_key = api_key
        self.ttl_seconds = max(60, min(3600, int(ttl_seconds)))

    def publish(self, channel: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = super().publish(channel, event, payload)
        encoded_channel = urllib.request.quote(channel, safe="")
        url = f"https://rest.ably.io/channels/{encoded_channel}/messages"
        auth = base64.b64encode(self.api_key.encode("utf-8")).decode("ascii")
        body = json.dumps({"name": event, "data": env}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0):
                pass
        except (urllib.error.URLError, TimeoutError):
            # Clients always recover full authoritative state via HTTP GET on reconnect.
            pass
        return env

    def authorize_channel(self, channel: str, client_id: str) -> dict[str, Any]:
        timestamp_ms = int(time.time() * 1000)
        ttl_ms = self.ttl_seconds * 1000
        capability = json.dumps({channel: ["subscribe"]}, separators=(",", ":"))
        nonce = secrets.token_hex(8)
        sign_text = "\n".join(
            [
                self.key_name,
                str(ttl_ms),
                capability,
                str(client_id),
                str(timestamp_ms),
                nonce,
                "",
            ]
        )
        mac = base64.b64encode(
            hmac.new(self.key_secret.encode("utf-8"), sign_text.encode("utf-8"), hashlib.sha256).digest()
        ).decode("ascii")
        return {
            "transport": "ably",
            "protocol_version": PROTOCOL_VERSION,
            "channel": channel,
            "token_request": {
                "keyName": self.key_name,
                "ttl": ttl_ms,
                "timestamp": timestamp_ms,
                "capability": capability,
                "clientId": str(client_id),
                "nonce": nonce,
                "mac": mac,
            },
            "fallback": "polling",
        }


def create_transport(mode: str | None = None) -> RealtimeTransport:
    selected = (mode or str(TRANSPORT_CONFIG["mode"]) or "auto").strip().lower()
    ably_key = str(TRANSPORT_CONFIG.get("ably_api_key") or "").strip()
    if selected == "ably" or (selected == "auto" and ably_key and ":" in ably_key):
        return AblyTransport(ably_key, ttl_seconds=int(TRANSPORT_CONFIG["ably_token_ttl_seconds"]))
    if selected == "polling":
        return PollingTransport()
    return InProcessTransport()


__all__ = [
    "AblyTransport",
    "InProcessTransport",
    "PROTOCOL_VERSION",
    "PollingTransport",
    "RealtimeTransport",
    "create_transport",
    "make_envelope",
]
