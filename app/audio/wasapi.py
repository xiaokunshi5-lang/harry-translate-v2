"""Windows WASAPI capture with native-rate conversion and device recovery.

PyAudioWPatch exposes WASAPI loopback endpoints as input devices.  The backend
opens every endpoint at the device's own ``defaultSampleRate`` and native
channel count, then converts to the existing 16 kHz mono 50 ms pipeline
contract.  Callback streams are supervised while capture is started: a
disappeared endpoint is re-enumerated, the old stream is disconnected, and a
new stream is opened.  ``close()`` is the user stop path and permanently ends
supervision until ``open_stream()`` is called again.
"""

from __future__ import annotations

import array
import importlib
import math
import threading
import time
from typing import Any, Callable

from app.audio.backend import (
    AudioCaptureBackend,
    AudioDataCallback,
    AudioDeviceError,
    AudioDeviceInfo,
    _wrap_backend_error,
    is_loopback_device_name,
)
from app.audio.pipeline import CHUNK_BYTES, CHUNK_SAMPLES, SAMPLE_RATE, downmix_to_mono
from app.audio.wasapi_native import (
    NativeRenderEndpoint,
    native_default_render_endpoint as _native_default_render_endpoint,
    normalize_endpoint_name as _normalize_endpoint_name,
)

WASAPI_HOST_API_TYPE = 13  # PortAudio paWASAPI
RECOVERY_INTERVAL_SECONDS = 0.25
RECOVERY_BACKOFF_MIN_SECONDS = 0.2
RECOVERY_BACKOFF_MAX_SECONDS = 2.0
DEVICE_CHECK_INTERVAL_SECONDS = 1.0
LOOPBACK_REENUMERATION_FAILURE_THRESHOLD = 3
INPUT_REENUMERATION_FAILURE_THRESHOLD = 3
INPUT_REENUMERATION_COOLDOWN_SECONDS = 5.0
VIRTUAL_INPUT_KEYWORDS = (
    "wo mic",
    "uu远程",
    "wireless mic rx",
    "source/sink",
    "virtual",
    "虚拟",
    "stereo mix",
    "立体声混音",
    "wave out",
    "what u hear",
)

try:
    import audioop as _audioop
except ImportError:  # pragma: no cover - Python 3.13 fallback
    try:
        import audioop_lts as _audioop  # type: ignore[import-not-found,no-redef]
    except ImportError:
        _audioop = None  # type: ignore[assignment]


def _even_bytes(data: bytes) -> bytes:
    return data[:-1] if len(data) % 2 else data


def select_input_device(
    devices: list[AudioDeviceInfo],
    selector: Any | None,
    *,
    fallback: AudioDeviceInfo,
) -> AudioDeviceInfo:
    """Resolve a persisted ``input_device`` selector against physical inputs.

    The settings field is historically a device name string, but numeric
    indices are accepted as well.  Exact names win over case-insensitive and
    unique-substring matches.  A configured device that no longer exists raises
    a structured error instead of silently recording from a different mic.
    """

    text = "" if selector is None else str(selector).strip()
    if not text:
        return fallback
    physical = [device for device in devices if not device.is_loopback]
    if not physical:
        raise AudioDeviceError(
            "input_device_missing",
            "未找到可用的 Windows 麦克风",
            "确认 Windows 麦克风已启用后重试。",
        )
    try:
        wanted_index = int(text)
    except ValueError:
        wanted_index = None
    if wanted_index is not None:
        for device in physical:
            if device.index == wanted_index:
                return device
    for device in physical:
        if device.name == text:
            return device
    folded = text.casefold()
    for device in physical:
        if device.name.casefold() == folded:
            return device
    partial = [device for device in physical if folded in device.name.casefold()]
    if len(partial) == 1:
        return partial[0]
    raise AudioDeviceError(
        "input_device_missing",
        f"未找到已配置的麦克风: {text}",
        "在设置页重新选择 Windows 麦克风后重试。",
    )


def select_exact_input_device(
    devices: list[AudioDeviceInfo],
    name: str,
) -> AudioDeviceInfo:
    """Resolve exactly one physical device by its exact PortAudio name.

    Recovery must keep the device identity that was actually opened.  Matching
    by a numeric index is unsafe after Windows re-enumerates endpoints: the old
    index can belong to a different microphone.  Ambiguous exact names are
    reported instead of guessing.
    """

    text = str(name or "").strip()
    if not text:
        raise AudioDeviceError(
            "input_device_missing",
            "未找到已配置的 Windows 麦克风",
            "在设置页重新选择 Windows 麦克风后重试。",
        )
    exact = [
        device
        for device in devices
        if not device.is_loopback and device.name == text
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise AudioDeviceError(
            "input_device_missing",
            f"存在多个同名 Windows 麦克风: {text}",
            "在设置页重新选择具体的 Windows 麦克风后重试。",
        )
    raise AudioDeviceError(
        "input_device_missing",
        f"未找到已配置的麦克风: {text}",
        "在设置页重新选择 Windows 麦克风后重试。",
    )


class PCM16MonoResampler:
    """Convert interleaved signed 16-bit PCM to 16-bit mono at a target rate."""

    def __init__(
        self,
        source_rate: int,
        source_channels: int,
        target_rate: int = SAMPLE_RATE,
    ) -> None:
        if source_rate <= 0 or target_rate <= 0:
            raise ValueError("sample rates must be positive")
        self.source_rate = int(source_rate)
        self.source_channels = max(1, int(source_channels))
        self.target_rate = int(target_rate)
        self._state: Any | None = None
        self._pending = array.array("h")
        self._next_position = 0.0

    def reset(self) -> None:
        self._state = None
        self._pending = array.array("h")
        self._next_position = 0.0

    def feed(self, raw_pcm: bytes | bytearray | memoryview) -> bytes:
        data = bytes(raw_pcm)
        mono = _even_bytes(downmix_to_mono(data, self.source_channels))
        if not mono:
            return b""
        if self.source_rate == self.target_rate:
            return mono
        if _audioop is not None:
            converted, self._state = _audioop.ratecv(
                mono,
                2,
                1,
                self.source_rate,
                self.target_rate,
                self._state,
            )
            return _even_bytes(bytes(converted))
        return self._linear_resample(mono)

    def _linear_resample(self, mono: bytes) -> bytes:
        samples = array.array("h")
        samples.frombytes(mono)
        data = self._pending + samples if self._pending else samples
        out = array.array("h")
        step = self.source_rate / self.target_rate
        position = self._next_position
        last_index = len(data) - 1
        while position < last_index:
            index = int(position)
            fraction = position - index
            value = data[index] * (1.0 - fraction) + data[index + 1] * fraction
            out.append(max(-32768, min(32767, int(round(value)))))
            position += step
        keep_from = int(position)
        if keep_from >= len(data):
            self._pending = array.array("h")
            self._next_position = position - len(data)
        else:
            self._pending = data[keep_from:]
            self._next_position = position - keep_from
        return out.tobytes()


class _ChunkAssembler:
    """Accumulate converted PCM and emit only complete 50 ms frames."""

    def __init__(self, chunk_bytes: int = CHUNK_BYTES) -> None:
        self._chunk_bytes = int(chunk_bytes)
        self._buffer = bytearray()
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._buffer.clear()

    def feed(self, pcm: bytes | bytearray | memoryview) -> list[bytes]:
        data = bytes(pcm)
        with self._lock:
            if len(data) == self._chunk_bytes and not self._buffer:
                return [data]
            self._buffer.extend(data)
            if len(self._buffer) % 2:
                del self._buffer[-1]
            frames: list[bytes] = []
            while len(self._buffer) >= self._chunk_bytes:
                frames.append(bytes(self._buffer[: self._chunk_bytes]))
                del self._buffer[: self._chunk_bytes]
            return frames


_SHARED_AUDIO_LOCK = threading.Lock()
_SHARED_AUDIO: Any | None = None
_SHARED_AUDIO_REFS = 0


def _acquire_shared_audio(module: Any) -> Any:
    global _SHARED_AUDIO, _SHARED_AUDIO_REFS
    with _SHARED_AUDIO_LOCK:
        if _SHARED_AUDIO is None:
            _SHARED_AUDIO = module.PyAudio()
        _SHARED_AUDIO_REFS += 1
        return _SHARED_AUDIO


def _release_shared_audio() -> None:
    global _SHARED_AUDIO, _SHARED_AUDIO_REFS
    with _SHARED_AUDIO_LOCK:
        if _SHARED_AUDIO_REFS > 0:
            _SHARED_AUDIO_REFS -= 1
        if _SHARED_AUDIO_REFS == 0 and _SHARED_AUDIO is not None:
            audio, _SHARED_AUDIO = _SHARED_AUDIO, None
            try:
                audio.terminate()
            except Exception:
                pass


def _reset_shared_audio_for_tests() -> None:
    """Release the process-wide PyAudio instance in isolated tests."""

    global _SHARED_AUDIO, _SHARED_AUDIO_REFS
    with _SHARED_AUDIO_LOCK:
        audio, _SHARED_AUDIO = _SHARED_AUDIO, None
        _SHARED_AUDIO_REFS = 0
        if audio is not None:
            try:
                audio.terminate()
            except Exception:
                pass


class WasapiBackend(AudioCaptureBackend):
    """PyAudioWPatch-backed WASAPI capture for Windows 10/11 x64."""

    name = "wasapi"

    def __init__(
        self,
        module: Any | None = None,
        *,
        shared_audio: bool | None = None,
        on_reenumeration_required: Callable[["WasapiBackend"], None] | None = None,
        device_selector: Any | None = None,
        strict_device: bool = False,
    ) -> None:
        self._module = module
        self._on_reenumeration_required = on_reenumeration_required
        self._device_selector = device_selector
        self._strict_device = bool(strict_device)
        self._module_injected = module is not None
        self._shared_audio = (
            shared_audio if shared_audio is not None else not self._module_injected
        )
        self._audio: Any | None = None
        self._audio_acquired = False
        self._stream: Any | None = None
        self._stream_lock = threading.RLock()
        self._callback: AudioDataCallback | None = None
        self._converter: PCM16MonoResampler | None = None
        self._assembler: _ChunkAssembler | None = None
        self._read_buffer = bytearray()
        self._device_index: int | None = None
        self._device_name = ""
        self._is_loopback = False
        self._native_rate = SAMPLE_RATE
        self._native_channels = 1
        self._native_blocksize = CHUNK_SAMPLES
        self._target_samplerate = SAMPLE_RATE
        self._target_blocksize = CHUNK_SAMPLES
        self._running = False
        self._closed = True
        self._stop_event = threading.Event()
        self._watchdog: threading.Thread | None = None
        self._last_device_check = 0.0
        self.last_error: AudioDeviceError | None = None
        # ``_on_audio`` clears ``last_error`` on every successful callback, so
        # the re-enumeration degradation needs its own persistent slot.
        self.reenumeration_error: AudioDeviceError | None = None
        self.input_reenumeration_error: AudioDeviceError | None = None
        self.rebuild_count = 0
        self.default_output_change_count = 0
        self._pending_default_loopback_name = ""
        self._pending_reenumeration_name = ""
        self._pending_input_reenumeration_name = ""
        self._native_render_id = ""
        self._strict_recovery_failures = 0
        self._last_input_reenumeration_at = 0.0

    @property
    def device_index(self) -> int | None:
        return self._device_index

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def device_selector(self) -> Any | None:
        return self._device_selector

    @property
    def is_loopback(self) -> bool:
        return self._is_loopback

    def resolve_input_device(self, selector: Any | None) -> AudioDeviceInfo:
        """Return the configured physical microphone or the preferred default."""

        return select_input_device(
            self.list_input_devices(),
            selector,
            fallback=self.preferred_input_device(),
        )

    def _load_module(self) -> Any:
        if self._module is None:
            try:
                self._module = importlib.import_module("pyaudiowpatch")
            except (ImportError, OSError) as error:
                raise _wrap_backend_error(self.name, error) from error
        return self._module

    def is_available(self) -> bool:
        try:
            module = self._load_module()
        except AudioDeviceError:
            return False
        audio_type = getattr(module, "PyAudio", None)
        return all(
            callable(getattr(audio_type, method, None))
            for method in ("get_default_wasapi_loopback", "get_loopback_device_info_generator")
        )

    def _ensure_audio(self) -> Any:
        if self._audio is not None:
            return self._audio
        module = self._load_module()
        try:
            if self._shared_audio:
                self._audio = _acquire_shared_audio(module)
                self._audio_acquired = True
            else:
                self._audio = module.PyAudio()
        except Exception as error:
            raise _wrap_backend_error(self.name, error) from error
        return self._audio

    def _raw_device_info(self, index: int) -> dict[str, Any]:
        audio = self._ensure_audio()
        try:
            info = audio.get_device_info_by_index(int(index))
        except Exception as error:
            raise _wrap_backend_error(self.name, error, device=int(index)) from error
        if not isinstance(info, dict):
            raise AudioDeviceError(
                "invalid_audio_device",
                f"WASAPI 设备 {index} 的信息不可用",
                "重新枚举 Windows 音频设备后重试。",
            )
        return info

    def _to_device_info(self, info: dict[str, Any]) -> AudioDeviceInfo:
        name = str(info.get("name") or "WASAPI device")
        loopback = bool(info.get("isLoopbackDevice")) or is_loopback_device_name(name)
        channels = int(info.get("maxInputChannels") or 0)
        if channels <= 0 and loopback:
            channels = int(info.get("maxOutputChannels") or 0)
        return AudioDeviceInfo(
            index=int(info.get("index", -1)),
            name=name,
            max_input_channels=channels,
            default_samplerate=float(info.get("defaultSampleRate") or SAMPLE_RATE),
            is_loopback=loopback,
        )

    def list_input_devices(self) -> list[AudioDeviceInfo]:
        audio = self._ensure_audio()
        module = self._load_module()
        try:
            host_api_type = int(getattr(module, "paWASAPI", WASAPI_HOST_API_TYPE))
            if hasattr(audio, "get_device_info_generator_by_host_api"):
                raw_devices = list(
                    audio.get_device_info_generator_by_host_api(
                        host_api_type=host_api_type
                    )
                )
            else:
                wasapi_info = audio.get_host_api_info_by_type(host_api_type)
                wasapi_index = int(wasapi_info["index"])
                raw_devices = [
                    audio.get_device_info_by_index(index)
                    for index in range(int(audio.get_device_count()))
                ]
                raw_devices = [
                    info
                    for info in raw_devices
                    if int(info.get("hostApi", -1)) == wasapi_index
                ]
        except Exception as error:
            raise _wrap_backend_error(self.name, error) from error

        devices: list[AudioDeviceInfo] = []
        for info in raw_devices:
            if not isinstance(info, dict):
                continue
            device = self._to_device_info(info)
            if device.max_input_channels <= 0:
                continue
            devices.append(device)
        return devices

    def default_input_device(self) -> AudioDeviceInfo:
        audio = self._ensure_audio()
        try:
            info = audio.get_default_wasapi_device(d_in=True)
        except Exception as error:
            raise _wrap_backend_error(self.name, error) from error
        return self._to_device_info(info)

    def preferred_input_device(self) -> AudioDeviceInfo:
        """Prefer a physical mic and avoid virtual endpoints that may not open."""

        devices = [device for device in self.list_input_devices() if not device.is_loopback]
        if not devices:
            return self.default_input_device()
        try:
            default = self.default_input_device()
        except AudioDeviceError:
            default = None
        if default is not None and default.index in {device.index for device in devices}:
            if not self._is_virtual_input(default.name):
                return default
        for device in devices:
            if not self._is_virtual_input(device.name):
                return device
        if default is not None:
            return default
        return devices[0]

    @staticmethod
    def _is_virtual_input(name: str) -> bool:
        normalized = name.casefold()
        return any(keyword in normalized for keyword in VIRTUAL_INPUT_KEYWORDS)

    def default_loopback_device(self) -> AudioDeviceInfo:
        audio = self._ensure_audio()
        try:
            info = audio.get_default_wasapi_loopback()
        except LookupError as error:
            raise AudioDeviceError(
                "loopback_missing",
                "未找到 WASAPI 回环端点",
                "确认 Windows 默认播放设备已启用后重试。",
            ) from error
        except Exception as error:
            raise _wrap_backend_error(self.name, error) from error
        return self._to_device_info(info)

    def open_stream(
        self,
        samplerate: int = SAMPLE_RATE,
        blocksize: int = CHUNK_SAMPLES,
        channels: int = 1,
        device: int | None = None,
        callback: AudioDataCallback | None = None,
    ) -> None:
        self._target_samplerate = max(1, int(samplerate))
        self._target_blocksize = max(1, int(blocksize))
        self._callback = callback
        self._closed = False
        self._running = True
        self.last_error = None
        self.reenumeration_error = None
        self.input_reenumeration_error = None
        self._pending_default_loopback_name = ""
        self._pending_reenumeration_name = ""
        self._pending_input_reenumeration_name = ""
        self._native_render_id = ""
        self._strict_recovery_failures = 0
        self._last_input_reenumeration_at = 0.0

        with self._stream_lock:
            if device is None:
                info = self._raw_device_info(self.preferred_input_device().index)
            else:
                info = self._raw_device_info(int(device))
            self._open_locked(info)
            if self._is_loopback:
                self._remember_native_render_id()

        if callback is not None:
            self._start_watchdog()

    def _open_locked(self, info: dict[str, Any]) -> None:
        module = self._load_module()
        audio = self._ensure_audio()
        self._close_stream_locked()

        name = str(info.get("name") or "WASAPI device")
        loopback = bool(info.get("isLoopbackDevice")) or is_loopback_device_name(name)
        native_channels = int(info.get("maxInputChannels") or 0)
        if native_channels <= 0 and loopback:
            native_channels = int(info.get("maxOutputChannels") or 0)
        if native_channels <= 0:
            raise AudioDeviceError(
                "invalid_audio_device",
                f"WASAPI 设备没有可用输入声道: {name}",
                "重新选择 Windows 音频设备后重试。",
            )
        native_rate = int(round(float(info.get("defaultSampleRate") or SAMPLE_RATE)))
        if native_rate <= 0:
            native_rate = SAMPLE_RATE
        native_blocksize = max(
            1,
            int(round(self._target_blocksize * native_rate / self._target_samplerate)),
        )

        self._device_index = int(info.get("index", -1))
        self._device_name = name
        self._is_loopback = loopback
        self._last_device_check = time.monotonic()
        self._native_rate = native_rate
        self._native_channels = native_channels
        self._native_blocksize = native_blocksize
        self._converter = PCM16MonoResampler(
            native_rate,
            native_channels,
            self._target_samplerate,
        )
        self._assembler = _ChunkAssembler(CHUNK_BYTES)
        self._read_buffer.clear()

        open_kwargs: dict[str, Any] = {
            "format": module.paInt16,
            "channels": native_channels,
            "rate": native_rate,
            "input": True,
            "input_device_index": self._device_index,
            "frames_per_buffer": native_blocksize,
        }
        if self._callback is not None:
            open_kwargs["stream_callback"] = self._on_audio
        try:
            stream = audio.open(**open_kwargs)
            if not stream.is_active():
                stream.start_stream()
        except Exception as error:
            self._stream = None
            raise _wrap_backend_error(
                self.name,
                error,
                device=self._device_index,
            ) from error
        self._stream = stream
        self.last_error = None

    def _on_audio(
        self,
        in_data: bytes,
        _frame_count: int,
        _time_info: Any,
        _status_flags: int,
    ) -> tuple[None, int]:
        module = self._load_module()
        converter = self._converter
        assembler = self._assembler
        callback = self._callback
        if converter is None or assembler is None or callback is None:
            return (None, module.paContinue)
        try:
            converted = converter.feed(in_data)
            for frame in assembler.feed(converted):
                callback(frame)
            self.last_error = None
            return (None, module.paContinue)
        except Exception as error:
            self.last_error = _wrap_backend_error(
                self.name,
                error,
                device=self._device_index,
            )
            return (None, getattr(module, "paAbort", 2))

    def _start_watchdog(self) -> None:
        self._stop_event.clear()
        if self._watchdog is not None and self._watchdog.is_alive():
            return
        self._watchdog = threading.Thread(
            target=self._watchdog_loop,
            name=f"wasapi-recovery-{self._device_index}",
            daemon=True,
        )
        self._watchdog.start()

    def _watchdog_loop(self) -> None:
        while not self._stop_event.wait(RECOVERY_INTERVAL_SECONDS):
            if not self._running or self._callback is None:
                continue
            stream = self._stream
            if stream is None:
                self._recover_until_ready()
                continue
            try:
                active = bool(stream.is_active())
            except Exception:
                active = False
            if not active:
                self._recover_until_ready()
                continue
            if self._is_loopback:
                now = time.monotonic()
                if now - self._last_device_check >= DEVICE_CHECK_INTERVAL_SECONDS:
                    self._last_device_check = now
                    if self._default_loopback_changed():
                        self._recover_until_ready()

    def _default_loopback_changed(self) -> bool:
        """Return whether the Windows default playback endpoint moved.

        ``PyAudioWPatch.get_default_wasapi_loopback()`` reads PortAudio's
        ``PaHostApiInfo.defaultOutputDevice``, which is captured during
        ``Pa_Initialize()`` and is not refreshed by ``Pa_GetHostApiInfo()``.
        Querying Core Audio directly is therefore the only way to notice a
        default-endpoint switch while the capture streams stay open.
        """

        if not self._is_loopback:
            return False

        endpoint = _native_default_render_endpoint()
        if endpoint:
            if self._signal_same_name_render_switch(endpoint):
                return False
            native_name = endpoint.friendly_name
            current = _normalize_endpoint_name(native_name)
            if current == _normalize_endpoint_name(self._device_name):
                self._clear_reenumeration_state()
                return False
            matched = self._find_cached_loopback_by_name(current)
            if matched is None:
                self._note_reenumeration_required(native_name)
                return False
            if matched.index == self._device_index:
                self._clear_reenumeration_state()
                return False
            self._pending_default_loopback_name = current
            self.default_output_change_count += 1
            self.last_error = AudioDeviceError(
                "audio_device_changed",
                f"Windows 默认播放设备已切换到 {matched.name}",
                "正在重建系统音频回环流。",
            )
            return True

        audio = self._ensure_audio()
        try:
            info = audio.get_default_wasapi_loopback()
            current_index = int(info.get("index", -1))
            current_name = str(info.get("name") or "")
        except Exception as error:
            self.last_error = _wrap_backend_error(self.name, error)
            return True
        if current_index == self._device_index:
            self._clear_reenumeration_state()
            return False
        self._pending_default_loopback_name = _normalize_endpoint_name(current_name)
        self.default_output_change_count += 1
        self.last_error = AudioDeviceError(
            "audio_device_changed",
            f"Windows 默认播放设备已切换到 {current_name or current_index}",
            "正在重建系统音频回环流。",
        )
        return True

    def _find_cached_loopback_by_name(
        self,
        normalized_name: str,
        devices: list[AudioDeviceInfo] | None = None,
    ) -> AudioDeviceInfo | None:
        """Resolve a native endpoint name against PortAudio's cached list."""

        if not normalized_name:
            return None
        if devices is None:
            try:
                devices = self.list_input_devices()
            except AudioDeviceError:
                return None
        for device in devices:
            if not device.is_loopback:
                continue
            if _normalize_endpoint_name(device.name) == normalized_name:
                return device
        return None

    def _remember_native_render_id(self) -> None:
        endpoint = _native_default_render_endpoint()
        if endpoint and (
            _normalize_endpoint_name(endpoint.friendly_name)
            == _normalize_endpoint_name(self._device_name)
        ):
            self._native_render_id = endpoint.endpoint_id

    def _signal_same_name_render_switch(self, endpoint: NativeRenderEndpoint) -> bool:
        if _normalize_endpoint_name(endpoint.friendly_name) != (
            _normalize_endpoint_name(self._device_name)
        ):
            return False
        if not self._native_render_id:
            self._native_render_id = endpoint.endpoint_id
        if endpoint.endpoint_id and endpoint.endpoint_id != self._native_render_id:
            # PyAudioWPatch exposes a display name and an index, but no endpoint ID.
            # Matching the cached name can therefore reopen the wrong output.
            self._note_reenumeration_required(endpoint.friendly_name, endpoint.endpoint_id)
            return True
        return False

    def _note_reenumeration_required(
        self, native_name: str, endpoint_id: str = "", *, detail: str = ""
    ) -> None:
        """Request a coordinated refresh when the cached WASAPI host cannot recover.

        PortAudio rebuilds its device list only in ``Pa_Initialize()``.  A
        hot-plugged endpoint needs a coordinated re-init of the shared PyAudio
        instance with every stream closed, so this backend reports the state
        instead of forcing a rebuild loop against the stale cached list.
        """

        identity = endpoint_id or _normalize_endpoint_name(native_name)
        if identity == self._pending_reenumeration_name:
            return
        self._pending_reenumeration_name = identity
        error = AudioDeviceError(
            "audio_device_reenumeration_required",
            detail or f"Windows 默认播放设备已切换到 {native_name}，但音频库尚未枚举该端点",
            "需要重新初始化 Windows 音频设备列表后重试。",
        )
        self.reenumeration_error = error
        self.last_error = error
        callback = self._on_reenumeration_required
        if callback is not None:
            try:
                callback(self)
            except Exception:
                pass

    def _note_input_reenumeration_required(self, detail: str = "") -> None:
        """Signal a coordinated refresh when an explicit mic cannot be opened."""

        identity = self._device_name.strip()
        if not identity or identity == self._pending_input_reenumeration_name:
            return
        self._pending_input_reenumeration_name = identity
        message = detail or f"显式麦克风尚未被音频库枚举: {identity}"
        error = AudioDeviceError(
            "input_device_missing",
            message,
            "重新连接 Windows 麦克风后重试。",
        )
        self.input_reenumeration_error = error
        callback = self._on_reenumeration_required
        if callback is not None:
            try:
                callback(self)
            except Exception:
                pass

    def _clear_input_reenumeration_state(self) -> None:
        self._pending_input_reenumeration_name = ""
        self.input_reenumeration_error = None
        self._strict_recovery_failures = 0
        if (
            self.last_error is not None
            and self.last_error.code == "input_device_missing"
        ):
            self.last_error = None

    def _input_device_requires_reenumeration(self) -> bool:
        """Return True when the explicit mic is absent from PortAudio's cache."""

        if self._is_loopback or not self._strict_device:
            return False
        try:
            devices = self.list_input_devices()
        except AudioDeviceError:
            return False
        try:
            select_exact_input_device(devices, self._device_name)
        except AudioDeviceError:
            self._note_input_reenumeration_required()
            self._stop_event.wait(DEVICE_CHECK_INTERVAL_SECONDS)
            return True
        return False

    def _clear_reenumeration_state(self) -> None:
        self._pending_reenumeration_name = ""
        self.reenumeration_error = None
        if (
            self.last_error is not None
            and self.last_error.code == "audio_device_reenumeration_required"
        ):
            self.last_error = None

    def _native_default_requires_reenumeration(self) -> bool:
        """Signal a coordinated refresh when recovery is stuck on a stale endpoint.

        ``_watchdog_loop`` only compares Core Audio while the stream is active.
        If the old endpoint disappears, ``_recover_until_ready`` can otherwise
        retry it forever and never observe the new default.
        """

        if not self._is_loopback:
            return False
        endpoint = _native_default_render_endpoint()
        if not endpoint:
            return False
        if self._signal_same_name_render_switch(endpoint):
            self._stop_event.wait(DEVICE_CHECK_INTERVAL_SECONDS)
            return True
        native_name = endpoint.friendly_name
        current = _normalize_endpoint_name(native_name)
        if current == _normalize_endpoint_name(self._device_name):
            self._clear_reenumeration_state()
            return False
        matched = self._find_cached_loopback_by_name(current)
        if matched is None:
            self._note_reenumeration_required(native_name)
            self._stop_event.wait(DEVICE_CHECK_INTERVAL_SECONDS)
            return True
        if matched.index != self._device_index:
            self._pending_default_loopback_name = current
        return False

    def _recover_until_ready(self) -> bool:
        backoff = RECOVERY_BACKOFF_MIN_SECONDS
        loopback_failures = 0
        while not self._stop_event.is_set() and self._running:
            try:
                if self._is_loopback:
                    if self._native_default_requires_reenumeration():
                        return False
                elif self._input_device_requires_reenumeration():
                    return False
            except Exception:
                pass
            try:
                if not self._rebuild_once():
                    return False
                self.rebuild_count += 1
                return True
            except Exception as error:
                self.last_error = (
                    error
                    if isinstance(error, AudioDeviceError)
                    else _wrap_backend_error(self.name, error, device=self._device_index)
                )
                if self._is_loopback and self._on_reenumeration_required is not None:
                    loopback_failures += 1
                    if loopback_failures >= LOOPBACK_REENUMERATION_FAILURE_THRESHOLD:
                        # An endpoint may still be listed even when the shared host
                        # cannot reopen it after a rapid default-device switch.
                        endpoint = _native_default_render_endpoint()
                        name = endpoint.friendly_name if endpoint else self._device_name
                        endpoint_id = endpoint.endpoint_id if endpoint else ""
                        self._note_reenumeration_required(
                            name,
                            endpoint_id,
                            detail=f"Windows 回环设备连续重建失败: {name}; {self.last_error}",
                        )
                        self._stop_event.wait(DEVICE_CHECK_INTERVAL_SECONDS)
                        return False
                elif not self._is_loopback and self._strict_device:
                    self._strict_recovery_failures += 1
                    if (
                        self._strict_recovery_failures
                        >= INPUT_REENUMERATION_FAILURE_THRESHOLD
                        and time.monotonic() - self._last_input_reenumeration_at
                        >= INPUT_REENUMERATION_COOLDOWN_SECONDS
                    ):
                        self._strict_recovery_failures = 0
                        self._last_input_reenumeration_at = time.monotonic()
                        self._note_input_reenumeration_required(
                            "显式麦克风连续重建失败，缓存记录可能已损坏: "
                            f"{self._device_name}; {self.last_error}"
                        )
                        self._stop_event.wait(DEVICE_CHECK_INTERVAL_SECONDS)
                        return False
                if self._stop_event.wait(backoff):
                    return False
                backoff = min(RECOVERY_BACKOFF_MAX_SECONDS, backoff * 2)
        return False

    def _rebuild_once(self) -> bool:
        with self._stream_lock:
            if self._stop_event.is_set() or not self._running or self._closed:
                return False
            self._close_stream_locked()
            info = self._resolve_recovery_device()
            self._open_locked(info)
            if self._is_loopback:
                self._remember_native_render_id()
            elif self._strict_device:
                self._clear_input_reenumeration_state()
        return True

    def _resolve_strict_input_device(
        self,
        devices: list[AudioDeviceInfo],
    ) -> AudioDeviceInfo:
        """Resolve the previously opened microphone without falling back."""

        return select_exact_input_device(devices, self._device_name)

    def _resolve_recovery_device(self) -> dict[str, Any]:
        devices = self.list_input_devices()
        if self._is_loopback and self._pending_default_loopback_name:
            matched = self._find_cached_loopback_by_name(
                self._pending_default_loopback_name,
                devices,
            )
            if matched is not None:
                self._pending_default_loopback_name = ""
                return self._raw_device_info(matched.index)
            self._pending_default_loopback_name = ""
        if not self._is_loopback and self._strict_device:
            device = self._resolve_strict_input_device(devices)
            return self._raw_device_info(device.index)
        candidates = [
            device
            for device in devices
            if device.is_loopback == self._is_loopback
        ]
        if self._is_loopback:
            # Loopback capture is always bound to the current Windows default
            # playback endpoint, so a moved default must win over the old name.
            try:
                return self._raw_device_info(self.default_loopback_device().index)
            except AudioDeviceError:
                pass
        for device in candidates:
            if device.name == self._device_name:
                return self._raw_device_info(device.index)
        try:
            if self._is_loopback:
                return self._raw_device_info(self.default_loopback_device().index)
            return self._raw_device_info(self.preferred_input_device().index)
        except AudioDeviceError:
            pass
        if candidates:
            return self._raw_device_info(candidates[0].index)
        raise AudioDeviceError(
            "audio_device_lost",
            f"WASAPI 设备已失效: {self._device_name}",
            "重新连接音频设备后重试。",
        )

    def _close_stream_locked(self) -> None:
        stream, self._stream = self._stream, None
        self._converter = None
        self._assembler = None
        self._read_buffer.clear()
        if stream is None:
            return
        try:
            stream.stop_stream()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def read(self, frames: int) -> bytes:
        if self._callback is not None:
            raise AudioDeviceError(
                "wasapi_callback_mode",
                "WASAPI 回调流不能阻塞读取",
                "使用 callback 参数消费 50 ms PCM 帧。",
            )
        if self._stream is None:
            raise AudioDeviceError(
                "audio_stream_not_open",
                "音频流尚未打开",
                "先调用 open_stream()，再读取 PCM 数据。",
            )
        target_bytes = max(2, int(frames) * 2)
        attempts = 0
        while len(self._read_buffer) < target_bytes and attempts < 20:
            attempts += 1
            remaining_frames = (target_bytes - len(self._read_buffer)) / 2
            native_frames = math.ceil(
                remaining_frames * self._native_rate / self._target_samplerate
            ) + 1
            native_frames = min(
                max(1, int(native_frames)),
                max(self._native_blocksize, int(self._native_rate * 0.25)),
            )
            try:
                raw = self._stream.read(
                    native_frames,
                    exception_on_overflow=False,
                )
            except TypeError:
                raw = self._stream.read(native_frames)
            except Exception as error:
                self.last_error = _wrap_backend_error(
                    self.name,
                    error,
                    device=self._device_index,
                )
                try:
                    self._rebuild_once()
                except Exception:
                    raise self.last_error from error
                continue
            if not raw:
                break
            converter = self._converter
            if converter is None:
                break
            self._read_buffer.extend(converter.feed(raw))
        data = bytes(self._read_buffer[:target_bytes])
        del self._read_buffer[:target_bytes]
        return data

    def is_active(self) -> bool:
        stream = self._stream
        if stream is None:
            return False
        try:
            return bool(stream.is_active())
        except Exception:
            return False

    def close(self) -> None:
        self._running = False
        self._closed = True
        self._stop_event.set()
        watchdog, self._watchdog = self._watchdog, None
        if watchdog is not None and watchdog is not threading.current_thread():
            watchdog.join(timeout=2.0)
        with self._stream_lock:
            self._close_stream_locked()
            self._callback = None
            self._pending_default_loopback_name = ""
            self._pending_reenumeration_name = ""
            self._native_render_id = ""
        audio, self._audio = self._audio, None
        acquired, self._audio_acquired = self._audio_acquired, False
        if audio is not None:
            if acquired:
                _release_shared_audio()
            else:
                try:
                    audio.terminate()
                except Exception:
                    pass
