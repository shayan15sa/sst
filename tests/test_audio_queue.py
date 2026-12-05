"""Offline tests for audio device resolution, PCM level metering, and bounded queue."""

from __future__ import annotations

import array
import threading

import pytest

from captioner.audio import (
    AudioDeviceError,
    BoundedAudioQueue,
    compute_pcm16_levels,
    list_input_devices,
    resolve_input_device,
    select_supported_sample_rate,
)


class FakeSoundDevice:
    def __init__(self, devices, supported_rates_by_id=None) -> None:
        self._devices = devices
        self._supported = supported_rates_by_id or {}

    def query_devices(self):
        return self._devices

    def query_hostapis(self):
        return [{"name": "ALSA"}]

    def check_input_settings(self, *, device, channels, dtype, samplerate):
        assert channels == 1
        assert dtype == "int16"
        allowed = self._supported.get(device)
        if allowed is not None and samplerate not in allowed:
            raise ValueError(f"Unsupported rate {samplerate}")


def _sample_devices():
    return [
        {"index": 0, "name": "HDMI Output", "max_input_channels": 0, "default_samplerate": 48000.0, "hostapi": 0},
        {"index": 1, "name": "USB Mix Loopback", "max_input_channels": 2, "default_samplerate": 48000.0, "hostapi": 0},
        {"index": 2, "name": "USB Headset Mic", "max_input_channels": 1, "default_samplerate": 16000.0, "hostapi": 0},
        {"index": 3, "name": "Webinar Virtual Mix", "max_input_channels": 2, "default_samplerate": 48000.0, "hostapi": 0},
    ]


def test_list_and_resolve_devices_and_errors() -> None:
    sd_fake = FakeSoundDevice(_sample_devices())
    inputs = list_input_devices(sd_fake)
    assert [d.index for d in inputs] == [1, 2, 3]

    dev = resolve_input_device("3", sd_fake)
    assert dev.name == "Webinar Virtual Mix"

    dev_by_name = resolve_input_device("Headset", sd_fake)
    assert dev_by_name.index == 2

    with pytest.raises(AudioDeviceError, match="0 input channels"):
        resolve_input_device(0, sd_fake)

    with pytest.raises(AudioDeviceError, match="does not exist"):
        resolve_input_device(99, sd_fake)

    with pytest.raises(AudioDeviceError, match="Ambiguous audio device name 'USB'"):
        resolve_input_device("USB", sd_fake)

    with pytest.raises(AudioDeviceError, match="not found"):
        resolve_input_device("Nonexistent Mic", sd_fake)


def test_select_supported_sample_rate() -> None:
    sd_fake = FakeSoundDevice(_sample_devices(), supported_rates_by_id={3: {48000}})
    dev = resolve_input_device(3, sd_fake)
    assert select_supported_sample_rate(dev, sd_module=sd_fake) == 48000

    with pytest.raises(AudioDeviceError, match="16000 Hz"):
        select_supported_sample_rate(dev, preferred_rate=16000, sd_module=sd_fake)


def test_bounded_audio_queue_drops_oldest_and_counts() -> None:
    q = BoundedAudioQueue(max_blocks=3)
    assert q.push(b"b1") is True
    assert q.push(b"b2") is True
    assert q.push(b"b3") is True
    assert q.push(b"b4") is False  # Drops b1.
    assert q.push(b"b5") is False  # Drops b2.

    assert q.dropped_blocks == 2
    assert q.queued_blocks == 3
    assert q.pop(timeout=0.05) == b"b3"
    assert q.pop(timeout=0.05) == b"b4"
    assert q.pop(timeout=0.05) == b"b5"
    assert q.pop(timeout=0.01) is None


def test_bounded_audio_queue_thread_safety() -> None:
    q = BoundedAudioQueue(max_blocks=8)
    received: list[bytes] = []

    def producer() -> None:
        for i in range(100):
            q.push(f"{i:04d}".encode())

    def consumer() -> None:
        while len(received) + q.dropped_blocks < 100:
            item = q.pop(timeout=0.02)
            if item is not None:
                received.append(item)
            elif not prod.is_alive() and q.queued_blocks == 0:
                break

    prod = threading.Thread(target=producer)
    cons = threading.Thread(target=consumer)
    prod.start()
    cons.start()
    prod.join(timeout=2.0)
    cons.join(timeout=2.0)
    assert len(received) + q.dropped_blocks == 100


def test_compute_pcm16_levels() -> None:
    silence = b"\x00\x00" * 160
    rms_s, peak_s = compute_pcm16_levels(silence)
    assert rms_s == -96.0
    assert peak_s == -96.0

    half_scale = array.array("h", [16384, -16384] * 80).tobytes()
    rms_h, peak_h = compute_pcm16_levels(half_scale)
    assert -7.0 < rms_h < -5.5
    assert -7.0 < peak_h < -5.5
