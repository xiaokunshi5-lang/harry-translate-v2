"""Read-only Windows Core Audio probes used by the WASAPI recovery path.

PortAudio caches ``PaHostApiInfo.defaultOutputDevice`` during
``Pa_Initialize()``; ``Pa_GetHostApiInfo()`` never refreshes it.  This module
queries the same endpoint role PortAudio uses (``eRender`` + ``eMultimedia``)
without opening a stream, so the watchdog can notice a default-output switch
while capture stays active.
"""

from __future__ import annotations

import ctypes
import os
import threading
import uuid
from typing import Any, NamedTuple

IS_WINDOWS = os.name == "nt"
_LOOPBACK_NAME_SUFFIX = " [loopback]"


def normalize_endpoint_name(name: str) -> str:
    """Normalize a WASAPI endpoint name for cache-independent comparison."""

    text = " ".join(str(name or "").split())
    if text.casefold().endswith(_LOOPBACK_NAME_SUFFIX):
        text = text[: -len(_LOOPBACK_NAME_SUFFIX)]
    return " ".join(text.split()).casefold()


class NativeRenderEndpoint(NamedTuple):
    endpoint_id: str
    friendly_name: str


if IS_WINDOWS:  # pragma: no cover - Windows-only COM interop
    _HRESULT = ctypes.c_long
    _ULONG = ctypes.c_ulong
    _LPVOID = ctypes.c_void_p
    _COINIT_MULTITHREADED = 0x0
    _CLSCTX_ALL = 23
    _STGM_READ = 0
    _E_RENDER = 0
    _E_MULTIMEDIA = 1
    _VT_LPWSTR = 31
    _RPC_E_CHANGED_MODE = 0x80010106

    # IUnknown: 0 QueryInterface, 1 AddRef, 2 Release.
    # IMMDeviceEnumerator: 4 GetDefaultAudioEndpoint.
    # IMMDevice: 4 OpenPropertyStore, 5 GetId.
    # IPropertyStore: 5 GetValue.
    _RELEASE_INDEX = 2
    _GET_DEFAULT_AUDIO_ENDPOINT_INDEX = 4
    _OPEN_PROPERTY_STORE_INDEX = 4
    _GET_ID_INDEX = 5
    _GET_VALUE_INDEX = 5

    _CLSID_MMDEVICE_ENUMERATOR = uuid.UUID(
        "BCDE0395-E52F-467C-8E3D-C4579291692E"
    ).bytes_le
    _IID_IMMDEVICE_ENUMERATOR = uuid.UUID(
        "A95664D2-9614-4F35-A746-DE8DB63617E6"
    ).bytes_le
    _PKEY_DEVICE_FRIENDLY_NAME = (
        uuid.UUID("A45C254E-DF1C-4EFD-8020-67D146A850E0").bytes_le
        + (14).to_bytes(4, "little")
    )

    class _PROPVARIANT_VALUE(ctypes.Union):
        _fields_ = [("pwszVal", ctypes.c_wchar_p), ("_padding", ctypes.c_ubyte * 16)]

    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort),
            ("wReserved1", ctypes.c_ushort),
            ("wReserved2", ctypes.c_ushort),
            ("wReserved3", ctypes.c_ushort),
            ("value", _PROPVARIANT_VALUE),
        ]

    def _com_method(
        pointer: _LPVOID, index: int, restype: type, *argtypes: type
    ) -> Any:
        vtable = ctypes.cast(
            pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return prototype(vtable[index])

    class _DefaultRenderProbe:
        """Read the default render endpoint identity without PortAudio's cache."""

        def __init__(self) -> None:
            self._ole32 = ctypes.WinDLL("ole32", use_last_error=True)
            self._ole32.CoInitializeEx.restype = _HRESULT
            self._ole32.CoInitializeEx.argtypes = [_LPVOID, ctypes.c_ulong]
            self._ole32.CoUninitialize.restype = None
            self._ole32.CoCreateInstance.restype = _HRESULT
            self._ole32.CoCreateInstance.argtypes = [
                ctypes.c_void_p,
                _LPVOID,
                ctypes.c_ulong,
                ctypes.c_void_p,
                ctypes.POINTER(_LPVOID),
            ]
            self._ole32.PropVariantClear.restype = _HRESULT
            self._ole32.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]

            self._ole32.CoTaskMemFree.restype = None
            self._ole32.CoTaskMemFree.argtypes = [_LPVOID]

        def query(self) -> NativeRenderEndpoint | None:
            hr = self._ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
            initialized = hr in (0, 1)
            if not initialized and (hr & 0xFFFFFFFF) != _RPC_E_CHANGED_MODE:
                return None
            enumerator = _LPVOID()
            device = _LPVOID()
            store = _LPVOID()
            clsid = (ctypes.c_ubyte * 16).from_buffer_copy(
                _CLSID_MMDEVICE_ENUMERATOR
            )
            iid = (ctypes.c_ubyte * 16).from_buffer_copy(
                _IID_IMMDEVICE_ENUMERATOR
            )
            pkey = (ctypes.c_ubyte * 20).from_buffer_copy(
                _PKEY_DEVICE_FRIENDLY_NAME
            )
            try:
                hr = self._ole32.CoCreateInstance(
                    ctypes.byref(clsid),
                    None,
                    _CLSCTX_ALL,
                    ctypes.byref(iid),
                    ctypes.byref(enumerator),
                )
                if hr != 0:
                    return None
                get_default = _com_method(
                    enumerator,
                    _GET_DEFAULT_AUDIO_ENDPOINT_INDEX,
                    _HRESULT,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.POINTER(_LPVOID),
                )
                hr = get_default(
                    enumerator, _E_RENDER, _E_MULTIMEDIA, ctypes.byref(device)
                )
                if hr != 0:
                    return None
                endpoint_id = _LPVOID()
                get_id = _com_method(
                    device, _GET_ID_INDEX, _HRESULT, ctypes.POINTER(_LPVOID)
                )
                try:
                    hr = get_id(device, ctypes.byref(endpoint_id))
                    identity = (
                        ctypes.wstring_at(endpoint_id) if hr == 0 and endpoint_id else ""
                    )
                finally:
                    if endpoint_id:
                        self._ole32.CoTaskMemFree(endpoint_id)
                open_store = _com_method(
                    device,
                    _OPEN_PROPERTY_STORE_INDEX,
                    _HRESULT,
                    ctypes.c_ulong,
                    ctypes.POINTER(_LPVOID),
                )
                hr = open_store(device, _STGM_READ, ctypes.byref(store))
                if hr != 0:
                    return None
                get_value = _com_method(
                    store,
                    _GET_VALUE_INDEX,
                    _HRESULT,
                    ctypes.c_void_p,
                    ctypes.POINTER(_PROPVARIANT),
                )
                variant = _PROPVARIANT()
                hr = get_value(store, ctypes.byref(pkey), ctypes.byref(variant))
                if hr != 0:
                    return None
                try:
                    if variant.vt != _VT_LPWSTR or not variant.value.pwszVal:
                        return None
                    name = str(variant.value.pwszVal).strip()
                    return NativeRenderEndpoint(identity, name) if name else None
                finally:
                    self._ole32.PropVariantClear(ctypes.byref(variant))
            finally:
                for pointer in (store, device, enumerator):
                    if pointer:
                        release = _com_method(pointer, _RELEASE_INDEX, _ULONG)
                        release(pointer)
                if initialized:
                    self._ole32.CoUninitialize()

    _DEFAULT_RENDER_PROBE: _DefaultRenderProbe | None = None
    _DEFAULT_RENDER_PROBE_LOCK = threading.Lock()

    def native_default_render_endpoint() -> NativeRenderEndpoint | None:
        """Return the current default Windows render endpoint identity and name."""

        global _DEFAULT_RENDER_PROBE
        with _DEFAULT_RENDER_PROBE_LOCK:
            if _DEFAULT_RENDER_PROBE is None:
                try:
                    _DEFAULT_RENDER_PROBE = _DefaultRenderProbe()
                except Exception:
                    return None
        try:
            return _DEFAULT_RENDER_PROBE.query()
        except Exception:
            return None

else:  # pragma: no cover - non-Windows keeps the cached PyAudio path

    def native_default_render_endpoint() -> NativeRenderEndpoint | None:
        return None


def native_default_render_friendly_name() -> str | None:
    endpoint = native_default_render_endpoint()
    return endpoint.friendly_name if endpoint else None
