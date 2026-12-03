from __future__ import annotations

import ast
import ctypes
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app import platform_io
from app.config_store import ConfigStore
from app.engines.registry import EngineRegistry
from app.glossary import GlossaryStore
from app.transcript_exporter import SessionPersistenceManager

ROOT = Path(__file__).resolve().parents[2]
BOM = b"\xef\xbb\xbf"


class WindowsAtomicPersistenceTests(unittest.TestCase):
    def test_affected_modules_have_no_top_level_native_lock_import(self) -> None:
        for relative in (
            "app/transcript_exporter.py",
            "app/config_store.py",
            "app/glossary/store.py",
            "app/engines/registry.py",
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            tree = ast.parse(source)
            top_level_imports: set[str] = set()
            for node in tree.body:
                if isinstance(node, ast.Import):
                    top_level_imports.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top_level_imports.add(node.module)
            with self.subTest(path=relative):
                self.assertNotIn("fcntl", top_level_imports)
                self.assertNotIn("msvcrt", top_level_imports)

    def test_config_atomic_write_retries_transient_replace_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / ".env.example").write_text(
                "DASHSCOPE_API_KEY=\n",
                encoding="utf-8",
            )
            store = ConfigStore(root)
            real_replace = os.replace
            attempts = 0
            sleep_calls: list[float] = []

            def flaky_replace(src: str | Path, dst: str | Path) -> None:
                nonlocal attempts
                attempts += 1
                if attempts <= 2:
                    raise PermissionError("simulated WinError 32 sharing violation")
                real_replace(src, dst)

            with (
                mock.patch.object(platform_io.os, "replace", side_effect=flaky_replace),
                mock.patch.object(
                    platform_io.time,
                    "sleep",
                    side_effect=sleep_calls.append,
                ),
            ):
                saved = store.save_settings({"target_lang": "fr"})

            self.assertEqual(saved["target_lang"], "fr")
            self.assertEqual(sleep_calls, [0.02, 0.04])
            self.assertEqual(list((root / "config").glob("*.tmp")), [])
            self.assertEqual(
                json.loads(
                    (root / "config" / "user_settings.json").read_text(encoding="utf-8")
                )["target_lang"],
                "fr",
            )

    def test_utf8_bom_is_handled_by_config_glossary_catalog_and_exporter(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            (root / "glossary_bank").mkdir()
            api_key = "sk-bom-valid"
            (root / ".env").write_bytes(
                BOM
                + f"DASHSCOPE_API_KEY={api_key}\nWORKSPACE_ID=ws-bom\n".encode("utf-8")
            )
            (root / "config" / "user_settings.json").write_bytes(
                BOM + json.dumps({"target_lang": "en"}).encode("utf-8")
            )
            (root / "config" / "glossary.json").write_bytes(
                BOM
                + json.dumps(
                    {
                        "asr_fixes": {},
                        "terms_zh_to_en": {"词表测试": "GlossaryBOM"},
                        "terms_en_to_zh": {},
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
            )
            (root / "config" / "provider_catalog.json").write_bytes(
                BOM
                + json.dumps(
                    {
                        "providers": {
                            "qwen": {
                                "model": "qwen-test",
                                "source_languages": ["en"],
                                "target_languages": ["zh"],
                            }
                        }
                    }
                ).encode("utf-8")
            )

            config = ConfigStore(root)
            self.assertEqual(config.get_api_key(), api_key)
            self.assertEqual(config.load_settings()["target_lang"], "en")

            registry = EngineRegistry(root / "config" / "provider_catalog.json")
            self.assertIn("qwen", registry.get_catalog()["providers"])

            glossary = GlossaryStore(root)
            try:
                phrases = glossary.get_corpus_phrases(source_lang="zh", target_lang="en")
                self.assertEqual(phrases.get("词表测试"), "GlossaryBOM")
            finally:
                glossary.stop_background_load()

            exporter = SessionPersistenceManager(root)
            session_path = root / "exports" / "session_bom_test_01.json"
            session_path.write_bytes(
                BOM
                + json.dumps(
                    {
                        "id": "bom_test_01",
                        "clientSavedAt": 1000,
                        "entries": [
                            {
                                "window_id": "main",
                                "sent_id": 1,
                                "source": "hello",
                                "target": "你好",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
            )
            loaded = exporter.load("bom_test_01")
            self.assertEqual(loaded["clientSavedAt"], 1000)
            self.assertEqual(loaded["entries"][0]["target"], "你好")

    def test_chmod_helper_keeps_posix_mode_and_skips_windows(self) -> None:
        path = Path("/tmp/harry-mode-test")
        with (
            mock.patch.object(platform_io.sys, "platform", "win32"),
            mock.patch.object(platform_io.os, "chmod") as chmod,
        ):
            platform_io.chmod_if_posix(path, 0o600)
            chmod.assert_not_called()

        with (
            mock.patch.object(platform_io.sys, "platform", "darwin"),
            mock.patch.object(platform_io.os, "chmod") as chmod,
        ):
            platform_io.chmod_if_posix(path, 0o600)
            chmod.assert_called_once_with(path, 0o600)

    def test_windows_pid_check_declares_handle_types_without_truncation(self) -> None:
        from ctypes import wintypes

        handle_value = 0x123456789ABCDEF0
        observed: dict[str, int] = {}

        def scalar_value(value: object) -> int:
            return int(getattr(value, "value", value))

        def open_process(access: int, inherit: bool, pid: int) -> int:
            observed["access"] = scalar_value(access)
            observed["inherit"] = scalar_value(inherit)
            observed["pid"] = scalar_value(pid)
            return handle_value

        def get_exit_code_process(handle: int, exit_code_ptr: object) -> int:
            observed["exit_handle"] = int(handle)
            exit_code = ctypes.cast(
                exit_code_ptr,
                ctypes.POINTER(wintypes.DWORD),
            )
            exit_code.contents.value = platform_io._STILL_ACTIVE
            return 1

        def close_handle(handle: int) -> int:
            observed["close_handle"] = int(handle)
            return 1

        kernel32 = SimpleNamespace(
            OpenProcess=open_process,
            GetExitCodeProcess=get_exit_code_process,
            CloseHandle=close_handle,
            GetLastError=lambda: 0,
        )
        fake_windll = SimpleNamespace(kernel32=kernel32)
        with (
            mock.patch.object(platform_io.sys, "platform", "win32"),
            mock.patch.object(
                platform_io.ctypes,
                "windll",
                fake_windll,
                create=True,
            ),
        ):
            self.assertTrue(platform_io.is_pid_alive(4242))

        self.assertEqual(observed["access"], platform_io._PROCESS_QUERY_LIMITED_INFORMATION)
        self.assertEqual(observed["inherit"], 0)
        self.assertEqual(observed["pid"], 4242)
        self.assertEqual(observed["exit_handle"], handle_value)
        self.assertEqual(observed["close_handle"], handle_value)
        self.assertEqual(open_process.restype, wintypes.HANDLE)
        self.assertEqual(
            open_process.argtypes,
            [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
        )
        self.assertEqual(get_exit_code_process.restype, wintypes.BOOL)
        self.assertEqual(
            get_exit_code_process.argtypes,
            [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)],
        )
        self.assertEqual(close_handle.restype, wintypes.BOOL)
        self.assertEqual(close_handle.argtypes, [wintypes.HANDLE])


if __name__ == "__main__":
    unittest.main()
