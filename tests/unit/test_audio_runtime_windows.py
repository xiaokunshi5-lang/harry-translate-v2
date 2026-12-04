"""AudioRuntime source selection, mixing, and Mac/WASAPI ownership tests."""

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


MIC = AudioDeviceInfo(20, "阵列麦克风", 2, 48_000.0, False)
STUDIO_MIC = AudioDeviceInfo(21, "Studio Mic", 1, 48_000.0, False)
LOOPBACK = AudioDeviceInfo(22, "Speaker [Loopback]", 2, 48_000.0, True)


class FakeWasapiBackend:
    instances: list["FakeWasapiBackend"] = []
    fail_loopback = False
    fail_microphone = False
    fail_all = False

    def __init__(self) -> None:
        self.device: int | None = None
        self.callback = None
        self.closed = False
        self._device_name = ""
        self._is_loopback = False
        FakeWasapiBackend.instances.append(self)

    @property
    def device_index(self) -> int | None:
        return self.device

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def is_loopback(self) -> bool:
        return self._is_loopback

    @staticmethod
    def list_input_devices() -> list[AudioDeviceInfo]:
        return [MIC, STUDIO_MIC, LOOPBACK]

    @staticmethod
    def default_input_device() -> AudioDeviceInfo:
        return MIC

    @staticmethod
    def preferred_input_device() -> AudioDeviceInfo:
        return MIC

    @staticmethod
    def default_loopback_device() -> AudioDeviceInfo:
        return LOOPBACK

    def open_stream(self, device=None, callback=None, **_kwargs) -> None:
        if FakeWasapiBackend.fail_all:
            raise RuntimeError("no audio device")
        if device == LOOPBACK.index and FakeWasapiBackend.fail_loopback:
            raise RuntimeError("loopback disappeared")
        if device in {MIC.index, STUDIO_MIC.index} and FakeWasapiBackend.fail_microphone:
            raise RuntimeError("microphone disappeared")
        self.device = device
        self.callback = callback
        device_info = next(item for item in (MIC, STUDIO_MIC, LOOPBACK) if item.index == device)
        self._device_name = device_info.name
        self._is_loopback = device_info.is_loopback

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

    def start_runtime(self, manager: FakeManager, settings: dict | None = None):
        runtime = AudioRuntime(
            manager,  # type: ignore[arg-type]
            settings_provider=(lambda: settings) if settings is not None else None,
        )
        with (
            patch("app.main.IS_WINDOWS", True),
            patch("app.audio.wasapi.WasapiBackend", FakeWasapiBackend),
        ):
            self.assertTrue(runtime.start())
        return runtime

    def test_both_mode_mixes_microphone_and_system_into_one_frame_per_channel(self) -> None:
        manager = FakeManager("both")
        runtime = self.start_runtime(manager)

        self.assertEqual(len(FakeWasapiBackend.instances), 2)
        microphone = next(item for item in FakeWasapiBackend.instances if item.device == 20)
        system = next(item for item in FakeWasapiBackend.instances if item.device == 22)
        self.assertIsNotNone(runtime.mixer)

        manager.frames.clear()
        quiet = b"\x90\x01" * 800
        microphone.callback(b"\x00\x00" * 800)
        self.assertEqual(manager.frames, [])
        system.callback(quiet)
        self.assertEqual(len(manager.frames), 3)
        self.assertTrue(all(len(frame) == 1_600 for _channel, frame in manager.frames))
        self.assertTrue(all(frame == quiet for _channel, frame in manager.frames))
        self.assertEqual(runtime.mixer.stats().mixed_frames, 1)

        manager.frames.clear()
        microphone.callback(quiet)
        system.callback(b"\x00\x00" * 800)
        mixed = [frame for _channel, frame in manager.frames]
        self.assertEqual(len(mixed), 3)
        self.assertTrue(all(frame == mixed[0] for frame in mixed))
        self.assertNotEqual(mixed[0], quiet)
        self.assertEqual(runtime.mixer.stats().mixed_frames, 2)

        runtime.stop()
        self.assertFalse(runtime.is_running)
        self.assertIsNone(runtime.mixer)
        self.assertTrue(microphone.closed)
        self.assertTrue(system.closed)

    def test_system_mode_opens_only_loopback(self) -> None:
        manager = FakeManager("system")
        runtime = self.start_runtime(manager)
        self.assertEqual(len(FakeWasapiBackend.instances), 1)
        self.assertEqual(FakeWasapiBackend.instances[0].device, 22)
        self.assertIsNone(runtime.mixer)
        runtime.stop()

    def test_microphone_mode_opens_only_physical_input(self) -> None:
        manager = FakeManager("microphone")
        runtime = self.start_runtime(manager)
        self.assertEqual(len(FakeWasapiBackend.instances), 1)
        self.assertEqual(FakeWasapiBackend.instances[0].device, 20)
        self.assertIsNone(runtime.mixer)
        runtime.stop()

    def test_input_device_setting_selects_configured_microphone(self) -> None:
        manager = FakeManager("both")
        runtime = self.start_runtime(manager, {"input_device": "Studio Mic"})
        microphone = next(item for item in FakeWasapiBackend.instances if item.device == 21)
        self.assertEqual(microphone.device_name, "Studio Mic")
        self.assertEqual(
            next(item for item in FakeWasapiBackend.instances if item.device == 22).device,
            22,
        )
        self.assertIsNone(runtime.last_microphone_error)
        runtime.stop()

    def test_missing_input_device_surfaces_error_and_keeps_system_audio(self) -> None:
        manager = FakeManager("both")
        runtime = self.start_runtime(manager, {"input_device": "Missing Mic"})

        self.assertTrue(runtime.is_running)
        self.assertIsNotNone(runtime.last_microphone_error)
        self.assertEqual(runtime.last_microphone_error.code, "input_device_missing")
        self.assertIsNone(runtime.last_system_error)
        self.assertIsNone(runtime.mixer)
        self.assertEqual([item.device for item in runtime.backends], [22])
        warnings = runtime.audio_warnings()
        self.assertEqual(warnings[0]["source"], "microphone")
        self.assertEqual(warnings[0]["code"], "input_device_missing")
        self.assertEqual(
            runtime.diagnostics()["last_microphone_error"]["code"],
            "input_device_missing",
        )
        runtime.stop()

    def test_both_mode_degrades_to_microphone_when_loopback_fails(self) -> None:
        FakeWasapiBackend.fail_loopback = True
        manager = FakeManager("both")
        runtime = self.start_runtime(manager)

        self.assertTrue(runtime.is_running)
        self.assertIsNotNone(runtime.last_system_error)
        self.assertIsNone(runtime.mixer)
        self.assertEqual(len(runtime.backends), 1)
        self.assertEqual(runtime.backends[0].device, 20)
        failed = next(item for item in FakeWasapiBackend.instances if item.device is None)
        self.assertTrue(failed.closed)
        runtime.stop()

    def test_both_mode_degrades_to_system_when_microphone_fails(self) -> None:
        FakeWasapiBackend.fail_microphone = True
        manager = FakeManager("both")
        runtime = self.start_runtime(manager)

        self.assertTrue(runtime.is_running)
        self.assertIsNotNone(runtime.last_microphone_error)
        self.assertIsNone(runtime.last_system_error)
        self.assertIsNone(runtime.mixer)
        self.assertEqual(runtime.audio_warnings()[0]["source"], "microphone")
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
        self.assertIsNone(runtime.mixer)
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
        self.assertIsNone(runtime.mixer)
        runtime.stop()
        self.assertTrue(mac_backend.closed)


if __name__ == "__main__":
    unittest.main()
