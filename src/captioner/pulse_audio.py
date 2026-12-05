"""PulseAudio / PipeWire-Pulse output monitor and per-application (e.g. Chrome) audio capture."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable


logger = logging.getLogger(__name__)


class PulseAudioError(Exception):
    """Raised when PulseAudio/PipeWire discovery or capture fails."""


@dataclass(frozen=True)
class PulseMonitorInfo:
    """An output sink monitor source (speakers/headphones loopback)."""

    spec: str
    description: str
    sink_name: str
    monitor_source: str
    default_samplerate: int = 48000


@dataclass(frozen=True)
class PulseAppStreamInfo:
    """An active playback stream (sink-input) belonging to a desktop application."""

    index: int
    app_name: str
    binary: str
    media_name: str

    @property
    def stream_spec(self) -> str:
        return f"stream:{self.index}"

    @property
    def app_spec(self) -> str:
        key = self.binary or self.app_name
        return f"app:{key}"


def pulse_tools_available() -> bool:
    """Return True if both `pactl` and `parec` are present on PATH."""
    return bool(shutil.which("pactl") and shutil.which("parec"))


def _run_pactl_json(args: list[str], run_cmd: Callable[..., Any] | None = None) -> Any:
    runner = run_cmd or subprocess.run
    proc = runner(
        ["pactl", "-f", "json", *args],
        capture_output=True,
        text=True,
        timeout=3.0,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise PulseAudioError(f"pactl {' '.join(args)} failed: {err or f'exit {proc.returncode}'}")
    try:
        return json.loads(proc.stdout or "[]")
    except ValueError as exc:
        raise PulseAudioError(f"Invalid JSON from pactl {' '.join(args)}: {exc}") from exc


def list_pulse_monitors(run_cmd: Callable[..., Any] | None = None) -> list[PulseMonitorInfo]:
    """List output monitors (speakers/headphones) available via PulseAudio / PipeWire-Pulse."""
    if not pulse_tools_available() and run_cmd is None:
        return []
    try:
        sinks = _run_pactl_json(["list", "sinks"], run_cmd=run_cmd)
    except Exception:
        return []

    monitors: list[PulseMonitorInfo] = [
        PulseMonitorInfo(
            spec="monitor:@DEFAULT_MONITOR@",
            description="Default Output / Speakers (System Audio)",
            sink_name="@DEFAULT_SINK@",
            monitor_source="@DEFAULT_MONITOR@",
            default_samplerate=48000,
        )
    ]
    for sink in sinks:
        if not isinstance(sink, dict):
            continue
        name = str(sink.get("name", "")).strip()
        monitor_src = str(sink.get("monitor_source", "")).strip() or (f"{name}.monitor" if name else "")
        if not monitor_src:
            continue
        props = sink.get("properties") or {}
        desc = str(
            sink.get("description")
            or props.get("device.description")
            or props.get("node.description")
            or name
        ).strip()
        sample_spec = sink.get("sample_spec") or {}
        rate = 48000
        if isinstance(sample_spec, dict) and sample_spec.get("rate"):
            try:
                rate = int(sample_spec["rate"])
            except (TypeError, ValueError):
                rate = 48000
        monitors.append(
            PulseMonitorInfo(
                spec=f"monitor:{monitor_src}",
                description=desc,
                sink_name=name,
                monitor_source=monitor_src,
                default_samplerate=rate,
            )
        )
    return monitors


def list_pulse_app_streams(run_cmd: Callable[..., Any] | None = None) -> list[PulseAppStreamInfo]:
    """List active application playback streams (`sink-inputs`) via `pactl`."""
    if not pulse_tools_available() and run_cmd is None:
        return []
    try:
        inputs = _run_pactl_json(["list", "sink-inputs"], run_cmd=run_cmd)
    except Exception:
        return []

    streams: list[PulseMonitorInfo | PulseAppStreamInfo] = []
    for item in inputs:
        if not isinstance(item, dict):
            continue
        idx_raw = item.get("index")
        if idx_raw is None:
            continue
        try:
            idx = int(idx_raw)
        except (TypeError, ValueError):
            continue
        props = item.get("properties") or {}
        app_name = str(props.get("application.name") or "").strip() or "Unknown App"
        binary = str(props.get("application.process.binary") or "").strip()
        media_name = str(props.get("media.name") or "").strip()
        streams.append(
            PulseAppStreamInfo(
                index=idx,
                app_name=app_name,
                binary=binary,
                media_name=media_name,
            )
        )
    return streams  # type: ignore[return-value]


def match_app_streams(streams: list[PulseAppStreamInfo], query: str) -> list[PulseAppStreamInfo]:
    """Return streams matching an application query (binary, app name, or media name)."""
    needle = query.strip().lower()
    if not needle:
        return []
    exact: list[PulseAppStreamInfo] = []
    partial: list[PulseAppStreamInfo] = []
    for s in streams:
        fields = (s.binary.lower(), s.app_name.lower(), s.media_name.lower())
        if any(f == needle for f in fields if f):
            exact.append(s)
        elif any(needle in f for f in fields if f):
            partial.append(s)
    return exact or partial


def is_pulse_device_spec(device_spec: str | int) -> bool:
    """Return True if device_spec uses a PulseAudio/PipeWire prefix (`monitor:`, `app:`, `stream:`)."""
    if not isinstance(device_spec, str):
        return False
    lowered = device_spec.strip().lower()
    return lowered.startswith(("monitor:", "app:", "stream:"))


def validate_pulse_spec(
    device_spec: str,
    *,
    run_cmd: Callable[..., Any] | None = None,
) -> tuple[str, str, str]:
    """Validate a `monitor:`, `stream:`, or `app:` spec and return (kind, target, display_name)."""
    if run_cmd is None and not pulse_tools_available():
        raise PulseAudioError(
            "PulseAudio/PipeWire CLI tools ('pactl' and 'parec') were not found on PATH."
        )

    spec = device_spec.strip()
    lowered = spec.lower()

    if lowered.startswith("monitor:"):
        target = spec[8:].strip()
        if not target:
            raise PulseAudioError("Monitor device spec cannot be empty (example: 'monitor:@DEFAULT_MONITOR@').")
        monitors = list_pulse_monitors(run_cmd=run_cmd)
        if not monitors:
            raise PulseAudioError(
                "Unable to query PulseAudio/PipeWire sinks. Ensure PipeWire/PulseAudio is running."
            )
        if target == "@DEFAULT_MONITOR@":
            return ("monitor", target, "Default Output / Speakers (System Audio)")
        for m in monitors:
            if m.monitor_source == target or m.sink_name == target:
                return ("monitor", m.monitor_source, f"Output Monitor: {m.description}")
        available = ", ".join(m.spec for m in monitors)
        raise PulseAudioError(f"Output monitor '{target}' not found. Available: {available}")

    if lowered.startswith("stream:"):
        raw_id = spec[7:].strip()
        if not raw_id.isdigit():
            raise PulseAudioError(f"Invalid stream ID '{raw_id}'; expected integer index like 'stream:42'.")
        stream_id = int(raw_id)
        streams = list_pulse_app_streams(run_cmd=run_cmd)
        for s in streams:
            if s.index == stream_id:
                label = f"App Stream #{s.index}: {s.app_name}"
                if s.media_name:
                    label += f" ({s.media_name})"
                return ("stream", str(stream_id), label)
        raise PulseAudioError(
            f"Playback stream #{stream_id} is not active. Run 'devices' while audio is playing or use 'app:<name>'."
        )

    if lowered.startswith("app:"):
        query = spec[4:].strip()
        if not query:
            raise PulseAudioError("Application name cannot be empty (example: 'app:chrome').")
        # Verify PulseAudio/PipeWire daemon responds even if the app hasn't started playing audio yet.
        _run_pactl_json(["list", "sinks"], run_cmd=run_cmd)
        return ("app", query, f"Application Audio: {query}")

    raise PulseAudioError(f"Unsupported PulseAudio source spec: '{device_spec}'")


class PulseAudioCapture:
    """Captures mono s16le PCM from a PulseAudio/PipeWire monitor or application stream via `parec`."""

    def __init__(
        self,
        *,
        kind: str,
        target: str,
        display_name: str,
        queue: Any,
        sample_rate: int = 16000,
        block_ms: int = 30,
        on_level: Callable[[float, float], None] | None = None,
        level_fn: Callable[[bytes], tuple[float, float]] | None = None,
        popen_factory: Callable[..., Any] | None = None,
        run_cmd: Callable[..., Any] | None = None,
    ) -> None:
        self.kind = kind
        self.target = target
        self.display_name = display_name
        self.queue = queue
        self.sample_rate = sample_rate
        self.block_ms = block_ms
        self.blocksize = max(1, int(round(sample_rate * (block_ms / 1000.0))))
        self._block_bytes = self.blocksize * 2  # mono s16le = 2 bytes/sample
        self._on_level = on_level
        self._level_fn = level_fn
        self._popen = popen_factory or subprocess.Popen
        self._run_cmd = run_cmd
        self.driver_overflows: int = 0

        self._stop_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc: Any | None = None
        self._thread: threading.Thread | None = None

    def _build_parec_cmd(self, monitor_or_stream: str, *, is_stream: bool) -> list[str]:
        cmd = [
            "parec",
            "--raw",
            "--format=s16le",
            "--channels=1",
            f"--rate={self.sample_rate}",
            f"--latency-msec={self.block_ms}",
            f"--process-time-msec={self.block_ms}",
        ]
        if is_stream:
            cmd.append(f"--monitor-stream={monitor_or_stream}")
        else:
            cmd.append(f"--device={monitor_or_stream}")
        return cmd

    def _terminate_proc(self) -> None:
        with self._proc_lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=0.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:
            pass

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="pulse-capture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._terminate_proc()
        self.queue.close()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=1.5)

    def _resolve_stream_target(self) -> str | None:
        if self.kind == "monitor":
            return self.target
        if self.kind == "stream":
            return self.target
        # kind == "app": resolve active matching sink-input index.
        try:
            streams = list_pulse_app_streams(run_cmd=self._run_cmd)
        except Exception:
            return None
        matches = match_app_streams(streams, self.target)
        if not matches:
            return None
        return str(matches[0].index)

    def _run_loop(self) -> None:
        waiting_logged = False
        while not self._stop_event.is_set():
            resolved = self._resolve_stream_target()
            if resolved is None:
                if not waiting_logged:
                    logger.info(
                        "Waiting for active '%s' audio playback stream (start meeting/audio in %s)...",
                        self.target,
                        self.target,
                    )
                    waiting_logged = True
                self._stop_event.wait(timeout=0.4)
                continue

            if waiting_logged:
                logger.info("Attached to '%s' playback stream #%s.", self.target, resolved)
            waiting_logged = False

            is_stream = self.kind in ("stream", "app")
            cmd = self._build_parec_cmd(resolved, is_stream=is_stream)
            try:
                proc = self._popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                logger.error("Failed to launch parec: %s", exc)
                return

            with self._proc_lock:
                self._proc = proc

            try:
                stdout = proc.stdout
                while not self._stop_event.is_set() and stdout is not None:
                    chunk = stdout.read(self._block_bytes)
                    if not chunk:
                        break
                    self.queue.push(chunk)
                    if self._on_level is not None and self._level_fn is not None:
                        rms_db, peak_db = self._level_fn(chunk)
                        self._on_level(rms_db, peak_db)
            finally:
                self._terminate_proc()

            if self._stop_event.is_set():
                return
            if self.kind == "app":
                logger.info(
                    "Audio stream #%s for '%s' ended; waiting for next stream...",
                    resolved,
                    self.target,
                )
                self._stop_event.wait(timeout=0.4)
            else:
                logger.warning("Capture stream '%s' ended; retrying in 0.5s.", self.target)
                self._stop_event.wait(timeout=0.5)
