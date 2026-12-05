"""Offline tests for Deepgram options, keyterms, reconnect/outage isolation, keepalive, and auth errors."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from deepgram.core.api_error import ApiError
from deepgram.core.events import EventType
from deepgram.listen.v1.types import (
    ListenV1Results,
    ListenV1ResultsChannel,
    ListenV1ResultsChannelAlternativesItem,
    ListenV1ResultsMetadata,
    ListenV1ResultsMetadataModelInfo,
)

from captioner.audio import BoundedAudioQueue
from captioner.config import ConfigError, load_keyterms
from captioner.deepgram_client import (
    DeepgramAuthError,
    DeepgramStreamSession,
    build_listen_options,
    compute_backoff,
)


def _make_dg_result(text: str, *, is_final: bool = True, speech_final: bool = True, start: float = 0.0) -> ListenV1Results:
    return ListenV1Results(
        channel_index=[0, 1],
        duration=0.5,
        start=start,
        is_final=is_final,
        speech_final=speech_final,
        channel=ListenV1ResultsChannel(
            alternatives=[ListenV1ResultsChannelAlternativesItem(transcript=text, confidence=0.99, words=[])]
        ),
        metadata=ListenV1ResultsMetadata(
            request_id="req-1",
            model_uuid="mod-1",
            model_info=ListenV1ResultsMetadataModelInfo(name="nova-3", version="2025-01-01", arch="nova-3"),
        ),
    )


class FakeSocket:
    def __init__(self, script_fn) -> None:
        self._handlers: dict[EventType, list] = {}
        self._script_fn = script_fn
        self.sent_media: list[bytes] = []
        self.keepalives: int = 0
        self.close_streams: int = 0

    def on(self, event_name, callback) -> None:
        self._handlers.setdefault(event_name, []).append(callback)

    def emit(self, event_name, payload=None) -> None:
        for cb in self._handlers.get(event_name, []):
            cb(payload)

    def send_media(self, message: bytes) -> None:
        self.sent_media.append(message)

    def send_keep_alive(self, message=None) -> None:
        del message
        self.keepalives += 1

    def send_close_stream(self, message=None) -> None:
        del message
        self.close_streams += 1

    def start_listening(self) -> None:
        self._script_fn(self)


class FakeConnector:
    def __init__(self, scripts) -> None:
        self._scripts = list(scripts)
        self.calls: list[dict] = []
        self.sockets: list[FakeSocket] = []

    @contextmanager
    def connect(self, **options):
        self.calls.append(options)
        script = self._scripts.pop(0)
        if isinstance(script, Exception):
            raise script
        sock = FakeSocket(script)
        self.sockets.append(sock)
        yield sock


def test_load_keyterms_trims_and_deduplicates(tmp_path: Path) -> None:
    terms_file = tmp_path / "terms.txt"
    terms_file.write_text("  Deepgram \n\nOBS Studio\nDeepgram\n  Nova-3  \n   \nOBS Studio\n", encoding="utf-8")
    assert load_keyterms(terms_file) == ("Deepgram", "OBS Studio", "Nova-3")

    with pytest.raises(ConfigError, match="Keyterms file not found"):
        load_keyterms(tmp_path / "missing.txt")


def test_build_listen_options_and_backoff() -> None:
    opts = build_listen_options(sample_rate=48000, keyterms=("Deepgram", "OBS Studio"))
    assert opts == {
        "model": "nova-3",
        "language": "en",
        "punctuate": True,
        "interim_results": True,
        "endpointing": "300",
        "encoding": "linear16",
        "sample_rate": "48000",
        "channels": "1",
        "keyterm": ["Deepgram", "OBS Studio"],
    }

    opts_no_terms = build_listen_options(sample_rate=16000)
    assert "keyterm" not in opts_no_terms

    d0 = compute_backoff(0, base_seconds=0.5, max_seconds=15.0, rng=lambda: 0.0)
    d1 = compute_backoff(10, base_seconds=0.5, max_seconds=15.0, rng=lambda: 1.0)
    assert d0 == pytest.approx(0.25)
    assert d1 == pytest.approx(15.0)


def test_deepgram_reconnect_resets_session_drops_outage_audio_and_ignores_late_callbacks() -> None:
    q = BoundedAudioQueue(max_blocks=10)
    events = []
    resets: list[int] = []
    fatal_errors: list[Exception] = []
    session_box = {"id": 1}
    first_reset_done = threading.Event()
    second_connected = threading.Event()
    media_received = threading.Event()
    old_sock_holder: list[FakeSocket] = []

    def script_conn1(sock: FakeSocket) -> None:
        old_sock_holder.append(sock)
        sock.emit(EventType.OPEN, None)
        sock.emit(EventType.MESSAGE, _make_dg_result("Before outage", start=0.0))
        # Simulate sudden disconnect.
        sock.emit(EventType.CLOSE, None)

    def script_conn2(sock: FakeSocket) -> None:
        sock.emit(EventType.OPEN, None)
        # Late callback on old socket 1 AFTER session 2 is active must be ignored!
        old_sock_holder[0].emit(EventType.MESSAGE, _make_dg_result("Stale from conn1", start=1.0))
        sock.emit(EventType.MESSAGE, _make_dg_result("After reconnect", start=0.0))
        second_connected.set()
        deadline = time.monotonic() + 2.0
        while sock.close_streams == 0 and time.monotonic() < deadline:
            if len(sock.sent_media) > 0:
                media_received.set()
            time.sleep(0.01)
        sock.emit(EventType.CLOSE, None)

    connector = FakeConnector([script_conn1, script_conn2])

    def on_reset(old_id: int) -> None:
        resets.append(old_id)
        session_box["id"] += 1
        # Push outage audio while disconnected; it must be dropped, not sent to session 2.
        q.push(b"OUTAGE_AUDIO")
        first_reset_done.set()

    mgr = DeepgramStreamSession(
        connector=connector,
        audio_queue=q,
        listen_options=build_listen_options(sample_rate=16000),
        on_event=events.append,
        on_session_reset=on_reset,
        on_fatal_error=fatal_errors.append,
        get_session_id=lambda: session_box["id"],
        keepalive_interval=5.0,
        backoff_base_seconds=0.05,
        backoff_max_seconds=0.08,
    )

    mgr.start()
    try:
        assert first_reset_done.wait(timeout=2.0)
        assert second_connected.wait(timeout=2.0)
        q.push(b"LIVE_AUDIO")
        assert media_received.wait(timeout=2.0)
    finally:
        mgr.stop(timeout=1.0)

    assert not fatal_errors
    assert resets == [1]
    assert b"OUTAGE_AUDIO" not in connector.sockets[1].sent_media
    assert b"LIVE_AUDIO" in connector.sockets[1].sent_media
    texts = [e.text for e in events]
    assert "Before outage" in texts
    assert "After reconnect" in texts
    assert "Stale from conn1" not in texts


def test_deepgram_keepalive_sent_when_audio_pauses() -> None:
    q = BoundedAudioQueue(max_blocks=4)
    keepalive_seen = threading.Event()

    def script_conn(sock: FakeSocket) -> None:
        sock.emit(EventType.OPEN, None)
        deadline = time.monotonic() + 2.0
        while sock.keepalives < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        if sock.keepalives >= 1:
            keepalive_seen.set()
        sock.emit(EventType.CLOSE, None)

    connector = FakeConnector([script_conn])
    mgr = DeepgramStreamSession(
        connector=connector,
        audio_queue=q,
        listen_options=build_listen_options(sample_rate=16000),
        on_event=lambda _: None,
        on_session_reset=lambda _: None,
        on_fatal_error=lambda _: None,
        get_session_id=lambda: 1,
        keepalive_interval=0.05,
        backoff_base_seconds=0.5,
    )
    mgr.start()
    try:
        assert keepalive_seen.wait(timeout=2.0)
    finally:
        mgr.stop(timeout=1.0)


def test_deepgram_auth_failure_reports_immediately_without_retry() -> None:
    q = BoundedAudioQueue(max_blocks=4)
    fatal_event = threading.Event()
    fatal_errors: list[Exception] = []

    err = ApiError(status_code=401, headers={"Authorization": "Token secret_key_value"}, body="Unauthorized")
    connector = FakeConnector([err])

    def on_fatal(exc: Exception) -> None:
        fatal_errors.append(exc)
        fatal_event.set()

    mgr = DeepgramStreamSession(
        connector=connector,
        audio_queue=q,
        listen_options=build_listen_options(sample_rate=16000),
        on_event=lambda _: None,
        on_session_reset=lambda _: None,
        on_fatal_error=on_fatal,
        get_session_id=lambda: 1,
        api_key_for_redaction="secret_key_value",
    )
    mgr.start()
    try:
        assert fatal_event.wait(timeout=2.0)
    finally:
        mgr.stop(timeout=1.0)

    assert len(connector.calls) == 1  # No retries on 401.
    assert isinstance(fatal_errors[0], DeepgramAuthError)
    assert "secret_key_value" not in str(fatal_errors[0])
