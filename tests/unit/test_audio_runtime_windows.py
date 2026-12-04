"""AudioRuntime source selection and Mac/WASAPI stream ownership tests."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.audio.backend import AudioDeviceError, AudioDeviceInfo
from app.main import AudioRuntime


class FakeManager:
    def __init__(self, mode: str = "both") -> None:
        self.audio_source = mode
        self.frames: list[tuple[str, bytes]] = []

    def route_audio_frame(self, channel: str, frame: bytes) -> None:
        self.frames.append((channel, frame))


class FakeWasapiBackend:
    instances: list["FakeWasapiBackend"] = []
    fail_loopback = False
    fail_microphone = False
    fail_all = False

    def __init__(self) -> None:
        self.device: int | None = None
        self.callback = None
        self.closed = False
        FakeWasapiBackend.instances.append(self)

    @staticmethod
    def default_input_device() -> AudioDeviceInfo:
        return AudioDeviceInfo(20, "阵列麦克风", 2, 48_000.0, False)

    @staticmethod
    def preferred_input_device() -> AudioDeviceInfo:
        return AudioDeviceInfo(20, "阵列麦克风", 2, 48_000.0, False)

    @staticmethod
    def default_loopback_device() -> AudioDeviceInfo:
        return AudioDeviceInfo(22, "Speaker [Loopback]", 2, 48_000.0, True)

    def open_stream(self, device=None, callback=None, **_kwargs) -> None:
        if FakeWasapiBackend.fail_all:
            raise RuntimeError("no audio device")
        if device == 22 and FakeWasapiBackend.fail_loopback:
            raise RuntimeError("loopback disappeared")
        if device == 20 and FakeWasapiBackend.fail_microphone:
            raise RuntimeError("microphone disappeared")
        self.device = device
        self.callback = callback

    def close(self) -> None:
        self.closed = True


class FakeMacBackend:
    def __init__(self) -> None:
        self.callback = None
        self.closed = False

    def open_stream(self, callback=None, **_kwargs) -> None:
        self.callback = callback

    def close(self) -> None:
        self.closed = True


class AudioRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeWasapiBackend.instances = []
        FakeWasapiBackend.fail_loopback = False
        FakeWasapiBackend.fail_microphone = False
        FakeWasapiBackend.fail_all = False

    def test_both_mode_opens_two_independent_streams_and_agc_split(self) -> None:
        manager = FakeManager("both")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            self.assertTrue(runtime.start())

        self.assertEqual(len(FakeWasapiBackend.instances), 2)
        microphone = next(item for item in FakeWasapiBackend.instances if item.device == 20)
        system = next(item for item in FakeWasapiBackend.instances if item.device == 22)
        self.assertIsNotNone(microphone.callback)
        self.assertIsNotNone(system.callback)

        manager.frames.clear()
        microphone.callback(b"\x00\x00" * 800)
        system.callback(b"\x00\x00" * 800)
        self.assertEqual(len(manager.frames), 6)
        self.assertTrue(all(len(frame) == 1_600 for _channel, frame in manager.frames))

        manager.frames.clear()
        quiet = b"\x90\x01" * 800
        microphone.callback(quiet)
        system.callback(quiet)
        microphone_frames = manager.frames[:3]
        system_frames = manager.frames[3:]
        self.assertTrue(all(frame == quiet for _channel, frame in system_frames))
        self.assertFalse(all(frame == quiet for _channel, frame in microphone_frames))

        runtime.stop()
        self.assertFalse(runtime.is_running)
        self.assertTrue(microphone.closed)
        self.assertTrue(system.closed)

    def test_system_mode_opens_only_loopback(self) -> None:
        manager = FakeManager("system")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            runtime.start()
        self.assertEqual(len(FakeWasapiBackend.instances), 1)
        self.assertEqual(FakeWasapiBackend.instances[0].device, 22)
        runtime.stop()

    def test_microphone_mode_opens_only_physical_input(self) -> None:
        manager = FakeManager("microphone")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            runtime.start()
        self.assertEqual(len(FakeWasapiBackend.instances), 1)
        self.assertEqual(FakeWasapiBackend.instances[0].device, 20)
        runtime.stop()

    def test_both_mode_degrades_to_microphone_when_loopback_fails(self) -> None:
        FakeWasapiBackend.fail_loopback = True
        manager = FakeManager("both")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            self.assertTrue(runtime.start())

        self.assertTrue(runtime.is_running)
        self.assertIsNotNone(runtime.last_system_error)
        self.assertEqual(len(runtime.backends), 1)
        self.assertEqual(runtime.backends[0].device, 20)
        failed = next(item for item in FakeWasapiBackend.instances if item.device is None)
        self.assertTrue(failed.closed)
        runtime.stop()

    def test_both_mode_degrades_to_system_when_microphone_fails(self) -> None:
        FakeWasapiBackend.fail_microphone = True
        manager = FakeManager("both")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            self.assertTrue(runtime.start())

        self.assertTrue(runtime.is_running)
        self.assertIsNotNone(runtime.last_microphone_error)
        self.assertIsNone(runtime.last_system_error)
        self.assertEqual(len(runtime.backends), 1)
        self.assertEqual(runtime.backends[0].device, 22)
        failed = next(item for item in FakeWasapiBackend.instances if item.device is None)
        self.assertTrue(failed.closed)
        runtime.stop()

    def test_all_stream_failures_raise_structured_error(self) -> None:
        FakeWasapiBackend.fail_all = True
        manager = FakeManager("both")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            with self.assertRaises(AudioDeviceError):
                runtime.start()
        self.assertFalse(runtime.is_running)
        self.assertTrue(all(item.closed for item in FakeWasapiBackend.instances))

    def test_macos_path_keeps_single_default_stream(self) -> None:
        manager = FakeManager("both")
        runtime = AudioRuntime(manager)  # type: ignore[arg-type]
        mac_backend = FakeMacBackend()
        with (
            patch("app.main.IS_WINDOWS", False),
            patch("app.main.create_audio_backend", return_value=mac_backend),
        ):
            self.assertTrue(runtime.start())
        self.assertEqual(mac_backend.callback, runtime._on_audio)
        runtime.stop()
        self.assertTrue(mac_backend.closed)


if __name__ == "__main__":
    unittest.main()
