"""Audio device discovery, format validation, level metering, and bounded capture queue."""

from __future__ import annotations

import array
import collections
import math
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, TextIO

import sounddevice as sd

from captioner.pulse_audio import (
    PulseAudioCapture,
    PulseAudioError,
    is_pulse_device_spec,
    list_pulse_app_streams,
    list_pulse_monitors,
    validate_pulse_spec,
)


class AudioDeviceError(Exception):
    """Raised when an audio input device is missing, ambiguous, or incompatible."""


@dataclass(frozen=True)
class AudioDeviceInfo:
    """Normalized metadata for a sounddevice input or PulseAudio/PipeWire monitor/app source."""

    index: int
    name: str
    max_input_channels: int
    default_samplerate: float
    hostapi_name: str = ""
    backend: str = "sounddevice"
    source_spec: str | None = None
    pulse_kind: str = ""
    pulse_target: str = ""

    @property
    def cli_id(self) -> str:
        return self.source_spec if self.source_spec else str(self.index)


def _get_sd(sd_module: Any | None) -> Any:
    return sd if sd_module is None else sd_module


def list_input_devices(sd_module: Any | None = None) -> list[AudioDeviceInfo]:
    """Return all available audio devices with at least one input channel."""
    lib = _get_sd(sd_module)
    raw_devices = lib.query_devices()
    try:
        hostapis = lib.query_hostapis()
    except Exception:
        hostapis = []

    devices: list[AudioDeviceInfo] = []
    for idx, dev in enumerate(raw_devices):
        max_in = int(dev.get("max_input_channels", 0))
        if max_in <= 0:
            continue
        hostapi_idx = dev.get("hostapi")
        hostapi_name = ""
        if isinstance(hostapi_idx, int) and 0 <= hostapi_idx < len(hostapis):
            hostapi_name = str(hostapis[hostapi_idx].get("name", ""))
        devices.append(
            AudioDeviceInfo(
                index=int(dev.get("index", idx)),
                name=str(dev.get("name", f"Device {idx}")),
                max_input_channels=max_in,
                default_samplerate=float(dev.get("default_samplerate", 0.0)),
                hostapi_name=hostapi_name,
            )
        )
    return devices


def list_all_audio_sources(
    sd_module: Any | None = None,
    *,
    pulse_run_cmd: Callable[..., Any] | None = None,
) -> list[AudioDeviceInfo]:
    """Return hardware inputs plus PulseAudio/PipeWire output monitors and application sources."""
    sources = list_input_devices(sd_module=sd_module)

    monitors = list_pulse_monitors(run_cmd=pulse_run_cmd)
    for mon in monitors:
        sources.append(
            AudioDeviceInfo(
                index=-1,
                name=mon.description,
                max_input_channels=1,
                default_samplerate=float(mon.default_samplerate),
                hostapi_name="Output Monitor",
                backend="pulse",
                source_spec=mon.spec,
                pulse_kind="monitor",
                pulse_target=mon.monitor_source,
            )
        )

    streams = list_pulse_app_streams(run_cmd=pulse_run_cmd)
    seen_app_specs: set[str] = set()
    for st in streams:
        app_spec = st.app_spec
        if app_spec not in seen_app_specs:
            seen_app_specs.add(app_spec)
            sources.append(
                AudioDeviceInfo(
                    index=-1,
                    name=f"App Only: {st.app_name} (active)",
                    max_input_channels=1,
                    default_samplerate=16000.0,
                    hostapi_name="App Audio",
                    backend="pulse",
                    source_spec=app_spec,
                    pulse_kind="app",
                    pulse_target=st.binary or st.app_name,
                )
            )
        stream_label = f"Stream #{st.index}: {st.app_name}"
        if st.media_name:
            stream_label += f" — {st.media_name}"
        sources.append(
            AudioDeviceInfo(
                index=-1,
                name=stream_label,
                max_input_channels=1,
                default_samplerate=16000.0,
                hostapi_name="App Stream",
                backend="pulse",
                source_spec=st.stream_spec,
                pulse_kind="stream",
                pulse_target=str(st.index),
            )
        )

    # Always provide a ready-to-pick Google Chrome / Meet preset when PulseAudio monitors are available.
    if monitors and not any(s.lower() in ("app:chrome", "app:google-chrome", "app:google chrome") for s in seen_app_specs):
        sources.append(
            AudioDeviceInfo(
                index=-1,
                name="App Only: Google Chrome / Meet (waits for audio)",
                max_input_channels=1,
                default_samplerate=16000.0,
                hostapi_name="App Audio",
                backend="pulse",
                source_spec="app:chrome",
                pulse_kind="app",
                pulse_target="chrome",
            )
        )

    return sources


def resolve_input_device(
    device_spec: str | int,
    sd_module: Any | None = None,
    *,
    pulse_run_cmd: Callable[..., Any] | None = None,
) -> AudioDeviceInfo:
    """Resolve a sounddevice input, output monitor (`monitor:...`), or app (`app:`/`stream:`) source."""
    if is_pulse_device_spec(device_spec):
        try:
            kind, target, display_name = validate_pulse_spec(str(device_spec), run_cmd=pulse_run_cmd)
        except PulseAudioError as exc:
            raise AudioDeviceError(str(exc)) from exc
        host_label = {
            "monitor": "Output Monitor",
            "app": "App Audio",
            "stream": "App Stream",
        }.get(kind, "PulseAudio")
        return AudioDeviceInfo(
            index=-1,
            name=display_name,
            max_input_channels=1,
            default_samplerate=16000.0,
            hostapi_name=host_label,
            backend="pulse",
            source_spec=str(device_spec).strip(),
            pulse_kind=kind,
            pulse_target=target,
        )

    lib = _get_sd(sd_module)
    raw_devices = list(lib.query_devices())
    input_devices = list_input_devices(lib)

    if isinstance(device_spec, int) or (isinstance(device_spec, str) and device_spec.strip().isdigit()):
        target_id = int(device_spec)
        if target_id < 0 or target_id >= len(raw_devices):
            raise AudioDeviceError(
                f"Audio input device ID {target_id} does not exist. Run 'python -m captioner devices' to list inputs."
            )
        raw = raw_devices[target_id]
        if int(raw.get("max_input_channels", 0)) <= 0:
            raise AudioDeviceError(
                f"Audio device {target_id} ({raw.get('name', 'unknown')}) has 0 input channels."
            )
        for dev in input_devices:
            if dev.index == target_id:
                return dev
        raise AudioDeviceError(f"Audio input device ID {target_id} is unavailable.")

    query = str(device_spec).strip()
    if not query:
        raise AudioDeviceError("Audio device name cannot be empty.")

    query_lower = query.lower()
    exact = [d for d in input_devices if d.name.lower() == query_lower]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        matches = ", ".join(f"[{d.index}] {d.name}" for d in exact)
        raise AudioDeviceError(f"Ambiguous audio device name '{query}'; matching inputs: {matches}")

    partial = [d for d in input_devices if query_lower in d.name.lower()]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        matches = ", ".join(f"[{d.index}] {d.name}" for d in partial)
        raise AudioDeviceError(
            f"Ambiguous audio device name '{query}'; matching inputs: {matches}. Specify an ID."
        )

    raise AudioDeviceError(
        f"Audio input device '{query}' not found. Run 'python -m captioner devices' to list inputs."
    )


def select_supported_sample_rate(
    device: AudioDeviceInfo,
    preferred_rate: int | None = None,
    sd_module: Any | None = None,
) -> int:
    """Validate mono int16 capture support and return a supported sample rate."""
    if device.backend == "pulse":
        rate = 16000 if preferred_rate is None else preferred_rate
        if rate <= 0:
            raise AudioDeviceError(f"Invalid sample rate {rate} Hz for '{device.name}'.")
        return rate

    lib = _get_sd(sd_module)

    if preferred_rate is not None:
        if preferred_rate <= 0:
            raise AudioDeviceError(f"Invalid sample rate {preferred_rate} Hz for device [{device.index}] {device.name}.")
        try:
            lib.check_input_settings(
                device=device.index,
                channels=1,
                dtype="int16",
                samplerate=preferred_rate,
            )
            return preferred_rate
        except Exception as exc:
            raise AudioDeviceError(
                f"Device [{device.index}] '{device.name}' does not support mono linear16 at {preferred_rate} Hz ({exc})."
            ) from exc

    candidates: list[int] = []
    for rate in (16000, int(round(device.default_samplerate)), 48000, 44100, 32000, 24000, 8000):
        if rate > 0 and rate not in candidates:
            candidates.append(rate)

    last_exc: Exception | None = None
    for rate in candidates:
        try:
            lib.check_input_settings(
                device=device.index,
                channels=1,
                dtype="int16",
                samplerate=rate,
            )
            return rate
        except Exception as exc:
            last_exc = exc

    raise AudioDeviceError(
        f"Device [{device.index}] '{device.name}' does not support mono int16 PCM at any standard sample rate ({last_exc})."
    )


class BoundedAudioQueue:
    """Thread-safe bounded PCM block queue that drops the oldest block on overflow."""

    def __init__(self, max_blocks: int) -> None:
        if max_blocks < 1:
            raise ValueError("max_blocks must be >= 1")
        self._max_blocks = max_blocks
        self._queue: collections.deque[bytes] = collections.deque()
        self._cond = threading.Condition()
        self._dropped_blocks: int = 0
        self._closed: bool = False

    @property
    def max_blocks(self) -> int:
        return self._max_blocks

    @property
    def dropped_blocks(self) -> int:
        with self._cond:
            return self._dropped_blocks

    @property
    def queued_blocks(self) -> int:
        with self._cond:
            return len(self._queue)

    def push(self, block: bytes) -> bool:
        """Append a PCM block without blocking. Returns False if an older block was dropped."""
        with self._cond:
            if self._closed:
                return False
            dropped = False
            if len(self._queue) >= self._max_blocks:
                self._queue.popleft()
                self._dropped_blocks += 1
                dropped = True
            self._queue.append(block)
            self._cond.notify()
            return not dropped

    def pop(self, timeout: float = 0.1) -> bytes | None:
        """Pop the oldest block, waiting up to `timeout` seconds if empty."""
        with self._cond:
            if not self._queue and not self._closed:
                self._cond.wait(timeout=timeout)
            if not self._queue:
                return None
            return self._queue.popleft()

    def clear(self) -> int:
        """Drop all currently queued blocks (e.g. during an upstream outage)."""
        with self._cond:
            count = len(self._queue)
            self._queue.clear()
            return count

    def close(self) -> None:
        """Wake any waiting consumers and reject further pushes."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()


def compute_pcm16_levels(pcm_bytes: bytes) -> tuple[float, float]:
    """Compute (rms_dbfs, peak_dbfs) for little-endian signed 16-bit mono PCM."""
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return (-96.0, -96.0)

    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable_len])
    if sys.byteorder != "little":
        samples.byteswap()

    sum_sq = 0
    peak = 0
    for sample in samples:
        abs_s = -sample if sample < 0 else sample
        if abs_s > peak:
            peak = abs_s
        sum_sq += sample * sample

    rms = math.sqrt(sum_sq / len(samples))
    rms_db = 20.0 * math.log10(rms / 32768.0) if rms > 0 else -96.0
    peak_db = 20.0 * math.log10(peak / 32768.0) if peak > 0 else -96.0
    return (max(-96.0, rms_db), max(-96.0, peak_db))


def format_level_bar(rms_db: float, peak_db: float, width: int = 24) -> str:
    """Render an ASCII level bar for terminal diagnostics."""
    clamped = max(-60.0, min(0.0, rms_db))
    filled = int(round(((clamped + 60.0) / 60.0) * width))
    bar = "#" * filled + "-" * (width - filled)
    return f"[{bar}] RMS {rms_db:5.1f} dBFS | Peak {peak_db:5.1f} dBFS"


class AudioCapture:
    """Manages a sounddevice RawInputStream feeding a BoundedAudioQueue."""

    def __init__(
        self,
        device: AudioDeviceInfo,
        sample_rate: int,
        block_ms: int = 30,
        max_backlog_ms: int = 500,
        sd_module: Any | None = None,
        on_level: Callable[[float, float], None] | None = None,
    ) -> None:
        self.device = device
        self.sample_rate = sample_rate
        self.block_ms = block_ms
        self.blocksize = max(1, int(round(sample_rate * (block_ms / 1000.0))))
        max_blocks = max(1, int(round(max_backlog_ms / block_ms)))
        self.queue = BoundedAudioQueue(max_blocks=max_blocks)
        self._sd = _get_sd(sd_module)
        self._on_level = on_level
        self._stream: Any | None = None
        self.driver_overflows: int = 0

    def _callback(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        del frames, time_info
        if status and getattr(status, "input_overflow", False):
            self.driver_overflows += 1
        pcm = bytes(indata)
        self.queue.push(pcm)
        if self._on_level is not None:
            rms_db, peak_db = compute_pcm16_levels(pcm)
            self._on_level(rms_db, peak_db)

    def start(self) -> None:
        if self._stream is not None:
            return
        self._stream = self._sd.RawInputStream(
            device=self.device.index,
            samplerate=self.sample_rate,
            blocksize=self.blocksize,
            channels=1,
            dtype="int16",
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        stream = self._stream
        self._stream = None
        self.queue.close()
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()


def create_audio_capture(
    device: AudioDeviceInfo,
    sample_rate: int,
    block_ms: int = 30,
    max_backlog_ms: int = 500,
    sd_module: Any | None = None,
    on_level: Callable[[float, float], None] | None = None,
    pulse_popen: Callable[..., Any] | None = None,
    pulse_run_cmd: Callable[..., Any] | None = None,
) -> AudioCapture | PulseAudioCapture:
    """Construct the appropriate audio capture backend for a resolved AudioDeviceInfo."""
    if device.backend == "pulse":
        max_blocks = max(1, int(round(max_backlog_ms / block_ms)))
        q = BoundedAudioQueue(max_blocks=max_blocks)
        return PulseAudioCapture(
            kind=device.pulse_kind,
            target=device.pulse_target,
            display_name=device.name,
            queue=q,
            sample_rate=sample_rate,
            block_ms=block_ms,
            on_level=on_level,
            level_fn=compute_pcm16_levels,
            popen_factory=pulse_popen,
            run_cmd=pulse_run_cmd,
        )
    return AudioCapture(
        device=device,
        sample_rate=sample_rate,
        block_ms=block_ms,
        max_backlog_ms=max_backlog_ms,
        sd_module=sd_module,
        on_level=on_level,
    )


def run_level_meter(
    device: AudioDeviceInfo,
    sample_rate: int,
    block_ms: int = 30,
    duration: float | None = 10.0,
    sd_module: Any | None = None,
    output: TextIO | None = None,
) -> None:
    """Display a private local input-level meter without sending audio to Deepgram."""
    out = output or sys.stdout
    latest = {"rms": -96.0, "peak": -96.0}
    lock = threading.Lock()

    def on_level(rms_db: float, peak_db: float) -> None:
        with lock:
            latest["rms"] = rms_db
            latest["peak"] = max(latest["peak"] * 0.85 + peak_db * 0.15, peak_db)

    capture = create_audio_capture(
        device=device,
        sample_rate=sample_rate,
        block_ms=block_ms,
        sd_module=sd_module,
        on_level=on_level,
    )

    out.write(
        f"Listening privately on [{device.cli_id}] {device.name} "
        f"({sample_rate} Hz, mono, linear16) -- no audio sent to Deepgram.\n"
    )
    out.flush()

    start_time = time.monotonic()
    capture.start()
    try:
        while True:
            if duration is not None and (time.monotonic() - start_time) >= duration:
                break
            time.sleep(0.1)
            # Drain queue so meter doesn't trigger queue overflow warnings.
            while capture.queue.queued_blocks > 0:
                capture.queue.pop(timeout=0.0)
            with lock:
                rms_db = latest["rms"]
                peak_db = latest["peak"]
                latest["peak"] = -96.0
            bar = format_level_bar(rms_db, peak_db)
            out.write(f"\r{bar}")
            out.flush()
    except KeyboardInterrupt:
        pass
    finally:
        capture.stop()
        out.write("\nLevel check complete.\n")
        out.flush()
