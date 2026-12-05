"""Offline tests for PulseAudio/PipeWire output monitor and application-only (Chrome) capture."""

from __future__ import annotations

import io
import json
import threading
import time
from types import SimpleNamespace

import pytest

from captioner.audio import (
    AudioDeviceError,
    BoundedAudioQueue,
    create_audio_capture,
    list_all_audio_sources,
    resolve_input_device,
    select_supported_sample_rate,
)
from captioner.pulse_audio import (
    list_pulse_app_streams,
    list_pulse_monitors,
    match_app_streams,
)


_FAKE_SINKS = [
    {
        "index": 50,
        "name": "alsa_output.pci-0000_00_1f.3.analog-stereo",
        "description": "Built-in Audio Analog Stereo",
        "monitor_source": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
        "sample_spec": {"format": "s16le", "rate": 48000, "channels": 2},
        "properties": {"device.description": "Built-in Audio Analog Stereo"},
    }
]

_FAKE_SINK_INPUTS = [
    {
        "index": 47,
        "properties": {
            "application.name": "Google Chrome",
            "application.process.binary": "chrome",
            "media.name": "Meet - Webinar Room",
        },
    },
    {
        "index": 52,
        "properties": {
            "application.name": "Spotify",
            "application.process.binary": "spotify",
            "media.name": "Playback",
        },
    },
]


def _make_pactl_runner(sinks=None, sink_inputs=None):
    sinks_data = _FAKE_SINKS if sinks is None else sinks
    inputs_data = _FAKE_SINK_INPUTS if sink_inputs is None else sink_inputs

    def run_cmd(cmd, **_kwargs):
        if "sinks" in cmd:
            return SimpleNamespace(returncode=0, stdout=json.dumps(sinks_data), stderr="")
        if "sink-inputs" in cmd:
            return SimpleNamespace(returncode=0, stdout=json.dumps(inputs_data), stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unknown")

    return run_cmd


class _DummySD:
    def query_devices(self):
        return [{"index": 0, "name": "Built-in Mic", "max_input_channels": 2, "default_samplerate": 48000.0, "hostapi": 0}]

    def query_hostapis(self):
        return [{"name": "ALSA"}]


def test_list_pulse_monitors_streams_and_all_sources() -> None:
    runner = _make_pactl_runner()
    monitors = list_pulse_monitors(run_cmd=runner)
    assert monitors[0].spec == "monitor:@DEFAULT_MONITOR@"
    assert monitors[1].monitor_source == "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"

    streams = list_pulse_app_streams(run_cmd=runner)
    assert len(streams) == 2
    chrome_matches = match_app_streams(streams, "chrome")
    assert [m.index for m in chrome_matches] == [47]

    all_sources = list_all_audio_sources(sd_module=_DummySD(), pulse_run_cmd=runner)
    specs = [s.cli_id for s in all_sources]
    assert "0" in specs
    assert "monitor:@DEFAULT_MONITOR@" in specs
    assert "monitor:alsa_output.pci-0000_00_1f.3.analog-stereo.monitor" in specs
    assert "app:chrome" in specs
    assert "stream:47" in specs


def test_resolve_monitor_and_app_specs_and_errors() -> None:
    runner = _make_pactl_runner()

    mon = resolve_input_device("monitor:@DEFAULT_MONITOR@", pulse_run_cmd=runner)
    assert mon.backend == "pulse"
    assert mon.pulse_kind == "monitor"
    assert select_supported_sample_rate(mon) == 16000

    app_dev = resolve_input_device("app:chrome", pulse_run_cmd=runner)
    assert app_dev.backend == "pulse"
    assert app_dev.pulse_kind == "app"
    assert app_dev.pulse_target == "chrome"

    stream_dev = resolve_input_device("stream:47", pulse_run_cmd=runner)
    assert stream_dev.pulse_kind == "stream"
    assert stream_dev.pulse_target == "47"

    with pytest.raises(AudioDeviceError, match="not found"):
        resolve_input_device("monitor:nonexistent_sink.monitor", pulse_run_cmd=runner)

    with pytest.raises(AudioDeviceError, match="not active"):
        resolve_input_device("stream:999", pulse_run_cmd=runner)

    with pytest.raises(AudioDeviceError, match="cannot be empty"):
        resolve_input_device("app:", pulse_run_cmd=runner)


def test_pulse_audio_capture_for_chrome_app_and_monitor() -> None:
    runner = _make_pactl_runner()
    app_dev = resolve_input_device("app:chrome", pulse_run_cmd=runner)
    pcm_block = b"\x10\x00" * 480  # 30ms @ 16kHz mono s16le = 960 bytes
    seen_cmds: list[list[str]] = []
    levels: list[tuple[float, float]] = []

    class FakeProc:
        def __init__(self, cmd, **_kwargs) -> None:
            seen_cmds.append(cmd)
            self.stdout = io.BytesIO(pcm_block * 2)

        def terminate(self) -> None:
            pass

        def wait(self, timeout=None) -> int:
            del timeout
            return 0

        def kill(self) -> None:
            pass

    capture = create_audio_capture(
        app_dev,
        16000,
        block_ms=30,
        on_level=lambda rms, peak: levels.append((rms, peak)),
        pulse_popen=FakeProc,
        pulse_run_cmd=runner,
    )
    capture.start()
    try:
        deadline = time.monotonic() + 2.0
        while capture.queue.queued_blocks < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert capture.queue.pop(timeout=0.5) == pcm_block
        assert capture.queue.pop(timeout=0.5) == pcm_block
        assert len(levels) >= 2
    finally:
        capture.stop()

    assert seen_cmds[0][:5] == ["parec", "--raw", "--format=s16le", "--channels=1", "--rate=16000"]
    assert "--monitor-stream=47" in seen_cmds[0]

    # Monitor device passes --device=<monitor>.
    mon_dev = resolve_input_device("monitor:@DEFAULT_MONITOR@", pulse_run_cmd=runner)
    seen_mon_cmds: list[list[str]] = []

    class FakeMonProc(FakeProc):
        def __init__(self, cmd, **_kwargs) -> None:
            seen_mon_cmds.append(cmd)
            self.stdout = io.BytesIO(pcm_block)

    mon_cap = create_audio_capture(mon_dev, 16000, block_ms=30, pulse_popen=FakeMonProc, pulse_run_cmd=runner)
    mon_cap.start()
    try:
        assert mon_cap.queue.pop(timeout=1.0) == pcm_block
    finally:
        mon_cap.stop()
    assert "--device=@DEFAULT_MONITOR@" in seen_mon_cmds[0]
