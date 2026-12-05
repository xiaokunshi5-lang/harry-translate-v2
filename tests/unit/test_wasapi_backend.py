"""WASAPI native-rate conversion, callback contract, and recovery tests."""

from __future__ import annotations

import array
import math
import threading
import time
import types
import unittest
from typing import Any
from unittest.mock import patch

from app.audio import backend, wasapi
from app.audio.device_probe import probe_system_audio
from app.audio.wasapi_probe import _mono_samples, _tone_pcm, goertzel_power


def device_info(
    index: int,
    name: str,
    *,
    channels: int = 2,
    rate: float = 48_000.0,
    loopback: bool = False,
    outputs: int = 0,
) -> dict[str, Any]:
    return {
        "index": index,
        "name": name,
        "hostApi": 2,
        "maxInputChannels": channels,
        "maxOutputChannels": outputs,
        "defaultSampleRate": rate,
        "isLoopbackDevice": loopback,
    }


class FakeStream:
    def __init__(self, kwargs: dict[str, Any]) -> None:
        self.kwargs = kwargs
        self.active = True
        self.closed = False
        self.stopped = False
        self.read_calls: list[int] = []

    def is_active(self) -> bool:
        return self.active

    def start_stream(self) -> None:
        self.active = True

    def stop_stream(self) -> None:
        self.active = False
        self.stopped = True

    def close(self) -> None:
        self.closed = True
        self.active = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        self.read_calls.append(int(frames))
        channels = int(self.kwargs["channels"])
        return b"\x00\x00" * (int(frames) * channels)

    def emit(self, raw_pcm: bytes, frame_count: int) -> tuple[None, int] | None:
        callback = self.kwargs.get("stream_callback")
        if callback is None:
            return None
        return callback(raw_pcm, frame_count, None, 0)


class FakeAudio:
    def __init__(
        self,
        devices: dict[int, dict[str, Any]],
        *,
        default_input: int = 20,
        default_loopback: int = 22,
        default_output: int = 16,
        cached_default_loopback: int | None = None,
    ) -> None:
        self.devices = devices
        self.default_input = default_input
        self.default_loopback = default_loopback
        self.default_output = default_output
        # Simulate PortAudio's PaHostApiInfo.defaultOutputDevice cache: the
        # host API keeps reporting the endpoint that was default at init.
        self.cached_default_loopback = cached_default_loopback
        self.open_calls: list[dict[str, Any]] = []
        self.streams: list[FakeStream] = []
        self.terminated = 0
        self.fail_open_times = 0

    def get_device_info_generator_by_host_api(self, **_kwargs: Any):
        return iter(list(self.devices.values()))

    def get_device_info_by_index(self, index: int) -> dict[str, Any]:
        return self.devices[index]

    def get_default_wasapi_device(self, *, d_out: bool = False, d_in: bool = False):
        if d_out:
            return self.devices[self.default_output]
        return self.devices[self.default_input]

    def get_default_wasapi_loopback(self) -> dict[str, Any]:
        index = (
            self.default_loopback
            if self.cached_default_loopback is None
            else self.cached_default_loopback
        )
        return self.devices[index]

    def get_host_api_info_by_type(self, _host_api_type: int) -> dict[str, int]:
        return {"index": 2}

    def get_device_count(self) -> int:
        return len(self.devices)

    def open(self, **kwargs: Any) -> FakeStream:
        self.open_calls.append(kwargs)
        if self.fail_open_times > 0:
            self.fail_open_times -= 1
            raise OSError("Invalid device")
        stream = FakeStream(kwargs)
        self.streams.append(stream)
        return stream

    def terminate(self) -> None:
        self.terminated += 1


def make_module(audio: FakeAudio) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        PyAudio=lambda: audio,
        paInt16=8,
        paContinue=0,
        paAbort=2,
        paWASAPI=13,
    )


def base_devices() -> dict[int, dict[str, Any]]:
    return {
        16: device_info(16, "Speaker (Realtek)", channels=0, outputs=2),
        18: device_info(18, "麦克风 (WO Mic Device)", channels=1),
        20: device_info(20, "阵列麦克风 (AMD Audio Device)", channels=2),
        22: device_info(22, "Speaker (Realtek) [Loopback]", loopback=True),
    }


class WasapiBackendTests(unittest.TestCase):
    def make_backend(self, audio: FakeAudio) -> wasapi.WasapiBackend:
        return wasapi.WasapiBackend(module=make_module(audio))

    def test_device_listing_marks_loopback_and_native_contract(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        devices = candidate.list_input_devices()

        self.assertEqual([device.index for device in devices], [18, 20, 22])
        self.assertFalse(devices[0].is_loopback)
        self.assertTrue(devices[-1].is_loopback)
        self.assertEqual(devices[-1].max_input_channels, 2)
        self.assertEqual(devices[-1].default_samplerate, 48_000.0)
        self.assertEqual(candidate.default_loopback_device().index, 22)
        self.assertEqual(candidate.preferred_input_device().index, 20)
        candidate.close()

    def test_select_input_device_honors_name_index_and_missing_selector(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        devices = candidate.list_input_devices()
        fallback = candidate.preferred_input_device()

        self.assertEqual(
            wasapi.select_input_device(
                devices,
                "麦克风 (WO Mic Device)",
                fallback=fallback,
            ).index,
            18,
        )
        self.assertEqual(wasapi.select_input_device(devices, "20", fallback=fallback).index, 20)
        self.assertEqual(wasapi.select_input_device(devices, "  ", fallback=fallback).index, 20)
        with self.assertRaises(backend.AudioDeviceError):
            wasapi.select_input_device(devices, "Missing Mic", fallback=fallback)
        candidate.close()

    def test_default_output_change_rebuilds_even_when_old_stream_stays_active(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        old_stream = audio.streams[-1]
        self.assertTrue(old_stream.active)
        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=None,
            create=True,
        ):
            self.assertFalse(candidate._default_loopback_changed())
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        audio.devices[23] = device_info(
            23,
            "Headphones (USB) [Loopback]",
            loopback=True,
        )
        audio.default_loopback = 23
        self.assertTrue(old_stream.active)
        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=None,
            create=True,
        ):
            self.assertTrue(candidate._default_loopback_changed())
            self.assertEqual(candidate.default_output_change_count, 1)
            self.assertTrue(candidate._recover_until_ready())

        self.assertTrue(old_stream.closed)
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 23)
        self.assertTrue(candidate.is_active())
        candidate.close()

    def test_native_default_change_rebuilds_when_cached_api_stays_stale(self) -> None:
        """The host API cache keeps the old default; Core Audio sees the move."""

        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        old_stream = audio.streams[-1]
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        audio.devices[23] = device_info(
            23,
            "Headphones (USB) [Loopback]",
            loopback=True,
        )
        audio.default_loopback = 23
        self.assertEqual(audio.get_default_wasapi_loopback()["index"], 22)

        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=wasapi.NativeRenderEndpoint("", "Headphones (USB)"),
            create=True,
        ):
            self.assertTrue(candidate._default_loopback_changed())
            self.assertEqual(candidate.default_output_change_count, 1)
            self.assertTrue(candidate._recover_until_ready())

        self.assertTrue(old_stream.closed)
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 23)
        self.assertTrue(candidate.is_active())
        candidate.close()

    def test_native_default_change_to_unenumerated_endpoint_does_not_thrash(self) -> None:
        """A hot-plugged endpoint needs a coordinated re-init, not a rebuild loop."""

        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        opens = len(audio.open_calls)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()
        self.assertEqual(audio.get_default_wasapi_loopback()["index"], 22)

        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=wasapi.NativeRenderEndpoint("", "Headset Earphone (New USB)"),
            create=True,
        ):
            self.assertFalse(candidate._default_loopback_changed())
            self.assertFalse(candidate._default_loopback_changed())

        self.assertEqual(candidate.default_output_change_count, 0)
        self.assertEqual(len(audio.open_calls), opens)
        self.assertEqual(
            getattr(candidate.last_error, "code", None),
            "audio_device_reenumeration_required",
        )
        candidate.close()

    def test_reenumeration_callback_fires_once_per_native_name(self) -> None:
        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        calls: list[wasapi.WasapiBackend] = []
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            on_reenumeration_required=calls.append,
        )
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=wasapi.NativeRenderEndpoint("", "Headset Earphone (New USB)"),
            create=True,
        ):
            self.assertFalse(candidate._default_loopback_changed())
            self.assertFalse(candidate._default_loopback_changed())

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0], candidate)
        candidate.close()

    def test_reenumeration_signal_survives_successful_audio_callbacks(self) -> None:
        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=wasapi.NativeRenderEndpoint("", "Headset Earphone (New USB)"),
            create=True,
        ):
            self.assertFalse(candidate._default_loopback_changed())

        self.assertIsNotNone(candidate.last_error)
        self.assertIsNotNone(candidate.reenumeration_error)
        raw = array.array("h", [0] * (2_400 * 2)).tobytes()
        self.assertEqual(candidate._on_audio(raw, 2_400, None, 0), (None, 0))
        self.assertIsNone(candidate.last_error)
        self.assertIsNotNone(candidate.reenumeration_error)
        self.assertEqual(
            candidate.reenumeration_error.code,
            "audio_device_reenumeration_required",
        )
        candidate.close()

    def test_open_uses_native_rate_and_emits_exact_50ms_frames(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        frames: list[bytes] = []
        candidate.open_stream(device=22, callback=frames.append)

        opened = audio.open_calls[-1]
        self.assertEqual(opened["rate"], 48_000)
        self.assertEqual(opened["channels"], 2)
        self.assertEqual(opened["input_device_index"], 22)
        self.assertEqual(opened["frames_per_buffer"], 2_400)
        self.assertEqual(opened["stream_callback"], candidate._on_audio)

        raw = array.array("h", [1000] * (2_400 * 2)).tobytes()
        stream = audio.streams[-1]
        self.assertEqual(stream.emit(raw, 2_400), (None, 0))
        self.assertEqual(len(frames), 1)
        self.assertEqual(len(frames[0]), 1_600)
        self.assertEqual(len(frames[0]) // 2, 800)

        candidate.close()
        self.assertTrue(stream.closed)
        self.assertEqual(audio.terminated, 1)

    def test_44100_native_rate_still_emits_exact_50ms_frames(self) -> None:
        devices = base_devices()
        devices[22] = device_info(22, "Speaker [Loopback]", rate=44_100.0, loopback=True)
        audio = FakeAudio(devices)
        candidate = self.make_backend(audio)
        frames: list[bytes] = []
        candidate.open_stream(device=22, callback=frames.append)

        self.assertEqual(audio.open_calls[-1]["rate"], 44_100)
        raw = array.array("h", [500] * (2_205 * 2)).tobytes()
        audio.streams[-1].emit(raw, 2_205)
        self.assertEqual(len(frames), 1)
        self.assertEqual(len(frames[0]), 1_600)

        candidate.close()

    def test_rebuild_re_enumerates_closes_old_stream_and_opens_new_index(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        old_stream = audio.streams[-1]

        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[22]
        audio.devices[23] = device_info(
            23,
            "Speaker (Realtek) [Loopback]",
            loopback=True,
        )
        audio.default_loopback = 23
        old_stream.active = False

        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=None,
            create=True,
        ):
            self.assertTrue(candidate._recover_until_ready())
        self.assertEqual(candidate.rebuild_count, 1)
        self.assertTrue(old_stream.closed)
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 23)
        self.assertTrue(candidate.is_active())

        candidate.close()

    def test_loopback_reopen_failure_signals_reenumeration_after_three_attempts(self) -> None:
        """A wedged loopback reopen must reset shared PortAudio, not spin forever."""

        audio = FakeAudio(base_devices())
        calls: list[tuple[wasapi.WasapiBackend, int]] = []
        signaled = threading.Event()
        name = audio.devices[22]["name"].removesuffix(" [Loopback]")
        endpoint = wasapi.NativeRenderEndpoint("speaker-a", name)

        def on_reenumeration(backend: wasapi.WasapiBackend) -> None:
            calls.append((backend, len(audio.open_calls)))
            signaled.set()

        # AudioRuntime maps this loopback callback to its "system" refresh source.
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            on_reenumeration_required=on_reenumeration,
        )
        self.addCleanup(candidate.close)
        with patch.object(
            wasapi,
            "_native_default_render_endpoint",
            return_value=endpoint,
        ):
            candidate.open_stream(device=22, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        opens_before = len(audio.open_calls)
        audio.fail_open_times = 10**6
        recovery = threading.Thread(target=candidate._recover_until_ready, daemon=True)
        try:
            with (
                patch.object(
                    wasapi,
                    "_native_default_render_endpoint",
                    return_value=endpoint,
                ),
                patch.object(wasapi, "RECOVERY_BACKOFF_MIN_SECONDS", 0.01),
                patch.object(wasapi, "RECOVERY_BACKOFF_MAX_SECONDS", 0.01),
                patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01),
            ):
                recovery.start()
                self.assertTrue(
                    signaled.wait(1.5),
                    "loopback reopen never requested re-enumeration",
                )
                recovery.join(timeout=1.0)
        finally:
            candidate._stop_event.set()
            recovery.join(timeout=1.0)

        self.assertFalse(recovery.is_alive())
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][0], candidate)
        self.assertTrue(calls[0][0].is_loopback)
        self.assertEqual(calls[0][1] - opens_before, 3)
        self.assertIsNotNone(candidate.reenumeration_error)
        self.assertEqual(
            candidate.reenumeration_error.code,
            "audio_device_reenumeration_required",
        )

    def test_watchdog_inactive_stream_signals_new_native_default_once(self) -> None:
        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        calls: list[wasapi.WasapiBackend] = []
        signaled = threading.Event()

        def on_reenumeration(backend: wasapi.WasapiBackend) -> None:
            calls.append(backend)
            signaled.set()

        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            on_reenumeration_required=on_reenumeration,
        )
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        old_stream = audio.streams[-1]

        # The old endpoint disappeared; the cached host API still reports it.
        del audio.devices[22]
        old_stream.active = False

        with (
            patch.object(
                wasapi,
                "_native_default_render_endpoint",
                return_value=wasapi.NativeRenderEndpoint("", "Headset Earphone (New USB)"),
            ),
            patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01),
        ):
            self.assertTrue(signaled.wait(2.0))
            time.sleep(0.4)

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0], candidate)
        self.assertIsNotNone(candidate.reenumeration_error)
        self.assertEqual(
            candidate.reenumeration_error.code,
            "audio_device_reenumeration_required",
        )
        candidate.close()

    def test_watchdog_distinguishes_same_named_render_endpoints(self) -> None:
        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        calls: list[wasapi.WasapiBackend] = []
        candidate = wasapi.WasapiBackend(
            module=make_module(audio), on_reenumeration_required=calls.append,
        )
        self.addCleanup(candidate.close)
        name = audio.devices[22]["name"].removesuffix(" [Loopback]")
        old_endpoint = wasapi.NativeRenderEndpoint("original-id", name)
        new_endpoint = wasapi.NativeRenderEndpoint("new-id", name)
        with patch.object(wasapi, "_native_default_render_endpoint", return_value=old_endpoint):
            candidate.open_stream(device=22)
            self.assertFalse(candidate._default_loopback_changed())
            self.assertIsNone(candidate.reenumeration_error)
        with patch.object(wasapi, "_native_default_render_endpoint", return_value=new_endpoint):
            self.assertFalse(candidate._default_loopback_changed())
            self.assertFalse(candidate._default_loopback_changed())
        self.assertEqual(calls, [candidate])
        self.assertEqual(candidate.reenumeration_error.code, "audio_device_reenumeration_required")
        self.assertEqual(len(audio.open_calls), 1)

    def test_recovery_native_signal_wait_honors_close(self) -> None:
        audio = FakeAudio(base_devices(), cached_default_loopback=22)
        signaled = threading.Event()
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            on_reenumeration_required=lambda _backend: signaled.set(),
        )
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[22]
        audio.streams[-1].active = False
        thread = threading.Thread(target=candidate._recover_until_ready)
        with (
            patch.object(
                wasapi,
                "_native_default_render_endpoint",
                return_value=wasapi.NativeRenderEndpoint("", "Headset Earphone (New USB)"),
            ),
            patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 10.0),
        ):
            thread.start()
            self.assertTrue(signaled.wait(1.0))
            candidate.close()
            thread.join(timeout=1.0)
            self.assertFalse(thread.is_alive())

    def test_strict_mic_cache_record_open_failure_signals_refresh(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        calls: list[wasapi.WasapiBackend] = []
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="Studio Mic",
            strict_device=True,
            on_reenumeration_required=calls.append,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        # PortAudio still lists the original mic, but every open now fails.
        audio.fail_open_times = 10**6
        with (
            patch.object(wasapi, "RECOVERY_BACKOFF_MIN_SECONDS", 0.01),
            patch.object(wasapi, "RECOVERY_BACKOFF_MAX_SECONDS", 0.01),
            patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01),
            patch.object(wasapi, "INPUT_REENUMERATION_COOLDOWN_SECONDS", 0.0),
        ):
            self.assertFalse(candidate._recover_until_ready())

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0], candidate)
        self.assertIsNotNone(candidate.input_reenumeration_error)
        self.assertIn("连续重建失败", candidate.input_reenumeration_error.message)
        self.assertEqual(candidate.last_error.code, "invalid_audio_device")

        audio.fail_open_times = 0
        with (
            patch.object(wasapi, "RECOVERY_BACKOFF_MIN_SECONDS", 0.01),
            patch.object(wasapi, "RECOVERY_BACKOFF_MAX_SECONDS", 0.01),
            patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01),
        ):
            self.assertTrue(candidate._recover_until_ready())
        self.assertIsNone(candidate.input_reenumeration_error)
        candidate.close()

    def test_strict_mic_stale_cache_signals_reenumeration_once(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        calls: list[wasapi.WasapiBackend] = []
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="Studio Mic",
            strict_device=True,
            on_reenumeration_required=calls.append,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[21]
        with patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01):
            self.assertFalse(candidate._recover_until_ready())
            self.assertFalse(candidate._recover_until_ready())

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0], candidate)
        self.assertIsNotNone(candidate.input_reenumeration_error)
        self.assertEqual(
            candidate.input_reenumeration_error.code,
            "input_device_missing",
        )

        audio.devices[25] = device_info(25, "Studio Mic", channels=1)
        with patch.object(wasapi, "DEVICE_CHECK_INTERVAL_SECONDS", 0.01):
            self.assertTrue(candidate._recover_until_ready())
        self.assertIsNone(candidate.input_reenumeration_error)
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 25)
        candidate.close()

    def test_strict_microphone_recovery_does_not_fall_back_when_device_missing(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="Studio Mic",
            strict_device=True,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[21]
        with self.assertRaises(backend.AudioDeviceError) as raised:
            candidate._rebuild_once()
        self.assertEqual(raised.exception.code, "input_device_missing")
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 21)

        audio.devices[25] = device_info(25, "Studio Mic", channels=1)
        self.assertTrue(candidate._rebuild_once())
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 25)
        candidate.close()

    def test_strict_numeric_selector_recovers_renumbered_device_by_original_name(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="21",
            strict_device=True,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[21]
        audio.devices[25] = device_info(25, "Studio Mic", channels=1)
        self.assertTrue(candidate._rebuild_once())
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 25)
        candidate.close()

    def test_default_microphone_recovery_keeps_existing_fallback(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=18, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[18]
        self.assertTrue(candidate._rebuild_once())
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 20)
        candidate.close()

    def test_strict_numeric_recovery_ignores_other_device_at_old_index(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="21",
            strict_device=True,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        audio.devices[21] = device_info(21, "Other Mic", channels=1)
        opens_before = len(audio.open_calls)
        with self.assertRaises(backend.AudioDeviceError) as raised:
            candidate._rebuild_once()
        self.assertEqual(raised.exception.code, "input_device_missing")
        self.assertEqual(len(audio.open_calls), opens_before)
        self.assertEqual(candidate.device_name, "Studio Mic")

        audio.devices[25] = device_info(25, "Studio Mic", channels=1)
        self.assertTrue(candidate._rebuild_once())
        self.assertEqual(audio.open_calls[-1]["input_device_index"], 25)
        candidate.close()

    def test_strict_recovery_reports_ambiguous_exact_name(self) -> None:
        devices = base_devices()
        devices[21] = device_info(21, "Studio Mic", channels=1)
        audio = FakeAudio(devices)
        candidate = wasapi.WasapiBackend(
            module=make_module(audio),
            device_selector="21",
            strict_device=True,
        )
        candidate.open_stream(device=21, callback=lambda _pcm: None)
        candidate._stop_event.set()
        if candidate._watchdog is not None:
            candidate._watchdog.join(timeout=1.0)
        candidate._watchdog = None
        candidate._stop_event.clear()

        del audio.devices[21]
        audio.devices[25] = device_info(25, "Studio Mic", channels=1)
        audio.devices[26] = device_info(26, "Studio Mic", channels=1)
        opens_before = len(audio.open_calls)
        with self.assertRaises(backend.AudioDeviceError) as raised:
            candidate._rebuild_once()
        self.assertEqual(raised.exception.code, "input_device_missing")
        self.assertIn("同名", raised.exception.message)
        self.assertEqual(len(audio.open_calls), opens_before)
        candidate.close()

    def test_close_is_user_stop_and_disables_rebuild(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        stream = audio.streams[-1]
        candidate.close()

        self.assertTrue(candidate._closed)
        self.assertTrue(candidate._stop_event.is_set())
        self.assertFalse(candidate._rebuild_once())
        stream.active = False
        opens = len(audio.open_calls)
        time.sleep(0.4)
        self.assertEqual(len(audio.open_calls), opens)
        candidate.close()

    def test_blocking_read_returns_exact_requested_frames(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22)

        first = candidate.read(800)
        second = candidate.read(10)
        self.assertEqual(len(first), 1_600)
        self.assertEqual(len(second), 20)
        self.assertTrue(audio.streams[-1].read_calls)
        candidate.close()

    def test_callback_stream_rejects_blocking_read(self) -> None:
        audio = FakeAudio(base_devices())
        candidate = self.make_backend(audio)
        candidate.open_stream(device=22, callback=lambda _pcm: None)
        with self.assertRaises(Exception) as raised:
            candidate.read(800)
        self.assertEqual(getattr(raised.exception, "code", None), "wasapi_callback_mode")
        candidate.close()

    def test_probe_closes_backend_after_listing(self) -> None:
        class FakeProbeBackend:
            name = "wasapi"
            closed = False

            @staticmethod
            def list_input_devices() -> list[backend.AudioDeviceInfo]:
                return [
                    backend.AudioDeviceInfo(22, "Speaker [Loopback]", 2, 48_000.0, True)
                ]

            def close(self) -> None:
                self.closed = True

        fake = FakeProbeBackend()
        with patch("app.audio.device_probe.create_audio_backend", return_value=fake):
            result = probe_system_audio()
        self.assertTrue(result.loopback_available)
        self.assertTrue(fake.closed)

    def test_shared_audio_refcount_keeps_second_stream_alive(self) -> None:
        wasapi._reset_shared_audio_for_tests()
        audio = FakeAudio(base_devices())
        calls = {"count": 0}

        def make_audio() -> FakeAudio:
            calls["count"] += 1
            return audio

        module = types.SimpleNamespace(
            PyAudio=make_audio,
            paInt16=8,
            paContinue=0,
            paAbort=2,
            paWASAPI=13,
        )
        first = wasapi.WasapiBackend(module=module, shared_audio=True)
        second = wasapi.WasapiBackend(module=module, shared_audio=True)
        try:
            first._ensure_audio()
            second._ensure_audio()
            self.assertEqual(calls["count"], 1)
            first.close()
            self.assertEqual(audio.terminated, 0)
            second.close()
            self.assertEqual(audio.terminated, 1)
        finally:
            wasapi._reset_shared_audio_for_tests()


    def test_shared_audio_recreated_after_last_backend_closes(self) -> None:
        wasapi._reset_shared_audio_for_tests()
        first_audio = FakeAudio(base_devices())
        second_audio = FakeAudio(base_devices())
        created: list[FakeAudio] = []

        def make_audio() -> FakeAudio:
            audio = first_audio if not created else second_audio
            created.append(audio)
            return audio

        module = types.SimpleNamespace(
            PyAudio=make_audio,
            paInt16=8,
            paContinue=0,
            paAbort=2,
            paWASAPI=13,
        )
        first = wasapi.WasapiBackend(module=module, shared_audio=True)
        second = wasapi.WasapiBackend(module=module, shared_audio=True)
        try:
            first._ensure_audio()
            second._ensure_audio()
            self.assertEqual(len(created), 1)
            first.close()
            second.close()
            self.assertEqual(first_audio.terminated, 1)

            third = wasapi.WasapiBackend(module=module, shared_audio=True)
            third._ensure_audio()
            self.assertEqual(len(created), 2)
            self.assertIs(third._audio, second_audio)
            third.close()
        finally:
            wasapi._reset_shared_audio_for_tests()


class WasapiFactoryTests(unittest.TestCase):
    def test_availability_uses_pyaudio_type_without_opening_hardware(self) -> None:
        class PatchedPyAudio:
            def __init__(self) -> None:
                raise AssertionError("capability checks should not instantiate PyAudio")

            def get_default_wasapi_loopback(self) -> None:
                pass

            def get_loopback_device_info_generator(self) -> None:
                pass

        module = types.SimpleNamespace(PyAudio=PatchedPyAudio)
        self.assertTrue(wasapi.WasapiBackend(module=module).is_available())
        self.assertFalse(wasapi.WasapiBackend(module=types.SimpleNamespace(PyAudio=object)).is_available())

    def test_auto_factory_prefers_wasapi_on_windows(self) -> None:
        with (
            patch.object(backend, "IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend") as wasapi_class,
        ):
            wasapi_class.return_value.is_available.return_value = True
            selected = backend.create_audio_backend("auto")
        self.assertIs(selected, wasapi_class.return_value)

    def test_explicit_wasapi_on_non_windows_is_structured(self) -> None:
        with patch.object(backend, "IS_WINDOWS", False):
            with self.assertRaises(backend.AudioDeviceError) as raised:
                backend.create_audio_backend("wasapi")
        self.assertEqual(raised.exception.code, "wasapi_unavailable")
        self.assertIn("Windows", raised.exception.message)


class WasapiProbeMathTests(unittest.TestCase):
    def test_goertzel_detects_440_hz_tone(self) -> None:
        rate = 16_000
        samples = [
            math.sin(2.0 * math.pi * 440.0 * index / rate)
            for index in range(rate // 5)
        ]
        power = goertzel_power(samples, 440.0, rate)
        lower = goertzel_power(samples, 430.0, rate)
        upper = goertzel_power(samples, 450.0, rate)
        self.assertGreater(power, max(lower, upper) * 5.0)

    def test_synthetic_tone_has_native_stereo_layout(self) -> None:
        raw = _tone_pcm(440.0, 48_000, 2, 0.05, 0.08)
        self.assertEqual(len(raw), 2_400 * 2 * 2)
        mono = _mono_samples(raw, 2)
        self.assertEqual(len(mono), 2_400)
        self.assertGreater(max(abs(value) for value in mono), 1_000)


if __name__ == "__main__":
    unittest.main()
