"""R11 AC-R11-01: system-audio probes degrade instead of crashing."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.audio import backend as audio_backend
from app.audio.device_probe import SystemAudioProbe, probe_system_audio
from app.main import create_app
from tests.unit.test_bootstrap_config import PLACEHOLDER, asgi_request


def json_request(application, path, method="GET", payload=None):
    response = asyncio.run(asgi_request(application, path, method=method, payload=payload))
    return response, json.loads(response.body)


def make_probe(
    status: str,
    loopback_available: bool,
    platform: str = "darwin",
) -> SystemAudioProbe:
    return SystemAudioProbe(
        backend="sounddevice",
        loopback_available=loopback_available,
        loopback_devices=[{"index": 2, "name": "BlackHole 2ch"}] if loopback_available else [],
        input_devices=[{"index": 0, "name": "MacBook Pro Microphone"}],
        status=status,
        hint="install blackhole" if not loopback_available else "",
        platform=platform,
    )


class SystemAudioProbeTests(unittest.TestCase):
    def test_probe_result_has_required_contract_fields(self) -> None:
        probe = make_probe("loopback_missing", False)
        self.assertEqual(probe.status, "loopback_missing")
        self.assertFalse(probe.loopback_available)
        self.assertEqual(probe.input_devices[0]["name"], "MacBook Pro Microphone")
        self.assertEqual(probe.platform, "darwin")

    def test_api_device_discovery_exposes_platform_without_500(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / ".env.example").write_text(
                f"DASHSCOPE_API_KEY={PLACEHOLDER}\nWORKSPACE_ID=\n"
            )
            app = create_app(root, enable_audio_capture=False)
            probe = make_probe("loopback_missing", False, platform="win32")
            with patch("app.main.probe_system_audio", return_value=probe):
                response = asyncio.run(asgi_request(app, "/api/audio/devices"))
            self.assertEqual(response.status, 200, response.body.decode())
            payload = json.loads(response.body)
            self.assertEqual(payload["platform"], "win32")
            self.assertEqual(payload["backend"], "sounddevice")
            self.assertEqual(payload["status"], "loopback_missing")

    def test_api_selects_microphone_when_loopback_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / ".env.example").write_text(
                f"DASHSCOPE_API_KEY={PLACEHOLDER}\nWORKSPACE_ID=\n"
            )
            app = create_app(root, enable_audio_capture=False)
            probe = make_probe("loopback_missing", False)
            with patch("app.main.probe_system_audio", return_value=probe):
                response, payload = json_request(
                    app,
                    "/api/audio/input",
                    method="POST",
                    payload={"mode": "both"},
                )
            self.assertEqual(response.status, 200)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["status"], "loopback_missing")
            self.assertTrue(payload["system_audio_idle"])
            self.assertEqual(payload["settings"]["audio_input"], "microphone")

    def test_api_accepts_available_loopback_for_both(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / ".env.example").write_text(
                f"DASHSCOPE_API_KEY={PLACEHOLDER}\nWORKSPACE_ID=\n"
            )
            app = create_app(root, enable_audio_capture=False)
            probe = make_probe("available", True)
            with patch("app.main.probe_system_audio", return_value=probe):
                response, payload = json_request(
                    app,
                    "/api/audio/input",
                    method="POST",
                    payload={"mode": "both"},
                )
            self.assertEqual(response.status, 200)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["status"], "available")
            self.assertEqual(payload["settings"]["audio_input"], "both")

    def test_windows_missing_loopback_hint_names_supported_virtual_devices(self) -> None:
        class EmptyBackend:
            name = "sounddevice"

            @staticmethod
            def list_input_devices() -> list[object]:
                return []

        with (
            patch("app.audio.device_probe.create_audio_backend", return_value=EmptyBackend()),
            patch.object(sys, "platform", "win32"),
        ):
            probe = probe_system_audio()

        self.assertEqual(probe.status, "loopback_missing")
        self.assertEqual(probe.platform, "win32")
        self.assertIn("Stereo Mix", probe.hint)
        self.assertIn("立体声混音", probe.hint)
        self.assertIn("VB-Audio", probe.hint)
        self.assertIn("CABLE Output", probe.hint)

    def test_macos_missing_loopback_hint_remains_blackhole_guidance(self) -> None:
        class EmptyBackend:
            name = "sounddevice"

            @staticmethod
            def list_input_devices() -> list[object]:
                return []

        with (
            patch("app.audio.device_probe.create_audio_backend", return_value=EmptyBackend()),
            patch.object(sys, "platform", "darwin"),
        ):
            probe = probe_system_audio()

        self.assertEqual(probe.status, "loopback_missing")
        self.assertEqual(probe.platform, "darwin")
        self.assertIn("BlackHole 2ch", probe.hint)
        self.assertNotIn("Stereo Mix", probe.hint)

    def test_windows_loopback_keywords_cover_common_virtual_devices(self) -> None:
        names = (
            "Stereo Mix (Realtek)",
            "立体声混音 (Realtek)",
            "CABLE Output (VB-Audio Virtual Cable)",
            "VoiceMeeter Input",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(audio_backend.is_loopback_device_name(name))
        self.assertFalse(audio_backend.is_loopback_device_name("Microphone Array (Realtek)"))
        self.assertFalse(
            audio_backend.is_loopback_device_name("Microphone Array (Windows WASAPI)")
        )

    def test_windows_device_list_prefers_wasapi_and_removes_named_duplicates(self) -> None:
        class FakeSoundDevice:
            @staticmethod
            def query_hostapis() -> list[dict[str, str]]:
                return [{"name": "MME"}, {"name": "Windows WASAPI"}]

            @staticmethod
            def query_devices() -> list[dict[str, object]]:
                return [
                    {
                        "name": "Microphone Array (Realtek)",
                        "hostapi": 0,
                        "max_input_channels": 2,
                        "default_samplerate": 48_000,
                    },
                    {
                        "name": "Microphone Array (Realtek)",
                        "hostapi": 1,
                        "max_input_channels": 2,
                        "default_samplerate": 48_000,
                    },
                    {
                        "name": "Stereo Mix (Realtek)",
                        "hostapi": 0,
                        "max_input_channels": 2,
                        "default_samplerate": 48_000,
                    },
                    {
                        "name": "CABLE Output (VB-Audio Virtual Cable)",
                        "hostapi": 1,
                        "max_input_channels": 2,
                        "default_samplerate": 48_000,
                    },
                    {
                        "name": "Speakers (Realtek)",
                        "hostapi": 1,
                        "max_input_channels": 0,
                        "default_samplerate": 48_000,
                    },
                ]

        candidate = audio_backend.SoundDeviceBackend()
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(candidate, "_load_module", return_value=FakeSoundDevice()),
        ):
            devices = candidate.list_input_devices()

        self.assertEqual([device.index for device in devices], [1, 2, 3])
        self.assertEqual(devices[0].name, "Microphone Array (Realtek)")
        self.assertTrue(devices[1].is_loopback)
        self.assertTrue(devices[2].is_loopback)

    def test_non_windows_device_list_preserves_all_inputs(self) -> None:
        class FakeSoundDevice:
            @staticmethod
            def query_hostapis() -> list[dict[str, str]]:
                raise AssertionError("query_hostapis must only run on Windows")

            @staticmethod
            def query_devices() -> list[dict[str, object]]:
                return [
                    {
                        "name": "MacBook Pro Microphone",
                        "hostapi": 0,
                        "max_input_channels": 1,
                        "default_samplerate": 48_000,
                    },
                    {
                        "name": "MacBook Pro Microphone",
                        "hostapi": 1,
                        "max_input_channels": 1,
                        "default_samplerate": 48_000,
                    },
                ]

        candidate = audio_backend.SoundDeviceBackend()
        with (
            patch.object(sys, "platform", "darwin"),
            patch.object(candidate, "_load_module", return_value=FakeSoundDevice()),
        ):
            devices = candidate.list_input_devices()

        self.assertEqual([device.index for device in devices], [0, 1])


if __name__ == "__main__":
    unittest.main()
