"""Bounded sample-level mixing for the Windows dual-source capture path.

Both WASAPI streams are already converted to 16 kHz mono signed 16-bit PCM
and sliced into 50 ms frames by :class:`app.audio.wasapi.WasapiBackend`.
This mixer keeps one bounded backlog per source and emits a single mixed frame
only when both sources have a complete frame.  A source that stalls for
``solo_after_chunks`` frames is zero-filled so the healthy source keeps
flowing; excess backlog is dropped oldest-first and counted.
"""

from __future__ import annotations

import array
import threading
from dataclasses import dataclass
from typing import Any

from app.audio.pipeline import CHUNK_BYTES

MIX_SOURCES = ("microphone", "system")
DEFAULT_MAX_BACKLOG_CHUNKS = 6
DEFAULT_SOLO_AFTER_CHUNKS = 2

try:
    import audioop as _audioop
except ImportError:  # pragma: no cover - Python 3.13 fallback
    try:
        import audioop_lts as _audioop  # type: ignore[import-not-found,no-redef]
    except ImportError:
        _audioop = None  # type: ignore[assignment]


def _clamp_sample(value: int) -> int:
    return max(-32768, min(32767, value))


def mix_pcm16_mono(first: bytes, second: bytes) -> bytes:
    """Saturating sample-wise sum of two equal-length 16-bit mono frames."""

    if len(first) != len(second):
        raise ValueError("frames must have equal byte length")
    if not first:
        return b""
    if _audioop is not None:
        return bytes(_audioop.add(first, second, 2))
    left = array.array("h")
    left.frombytes(first)
    right = array.array("h")
    right.frombytes(second)
    mixed = array.array(
        "h",
        (_clamp_sample(a + b) for a, b in zip(left, right, strict=False)),
    )
    return mixed.tobytes()


@dataclass(frozen=True, slots=True)
class MixerStats:
    """Loss counters exposed to diagnostics and tests."""

    mixed_frames: int
    dropped_microphone_frames: int
    dropped_system_frames: int
    solo_microphone_frames: int
    solo_system_frames: int

    @property
    def dropped_frames(self) -> int:
        return self.dropped_microphone_frames + self.dropped_system_frames

    def as_dict(self) -> dict[str, int]:
        return {
            "mixed_frames": self.mixed_frames,
            "dropped_frames": self.dropped_frames,
            "dropped_microphone_frames": self.dropped_microphone_frames,
            "dropped_system_frames": self.dropped_system_frames,
            "solo_microphone_frames": self.solo_microphone_frames,
            "solo_system_frames": self.solo_system_frames,
        }


class PcmMixer:
    """Bounded, thread-safe mixer for two 16 kHz mono PCM sources."""

    def __init__(
        self,
        *,
        chunk_bytes: int = CHUNK_BYTES,
        max_backlog_chunks: int = DEFAULT_MAX_BACKLOG_CHUNKS,
        solo_after_chunks: int = DEFAULT_SOLO_AFTER_CHUNKS,
    ) -> None:
        if chunk_bytes <= 0 or chunk_bytes % 2:
            raise ValueError("chunk_bytes must be a positive even number")
        if max_backlog_chunks <= 0:
            raise ValueError("max_backlog_chunks must be positive")
        if solo_after_chunks <= 0:
            raise ValueError("solo_after_chunks must be positive")
        if solo_after_chunks > max_backlog_chunks:
            raise ValueError("solo_after_chunks cannot exceed max_backlog_chunks")
        self.chunk_bytes = int(chunk_bytes)
        self.max_backlog_chunks = int(max_backlog_chunks)
        self.solo_after_chunks = int(solo_after_chunks)
        self._buffers: dict[str, bytearray] = {
            source: bytearray() for source in MIX_SOURCES
        }
        self._lock = threading.Lock()
        self._mixed_frames = 0
        self._dropped = {source: 0 for source in MIX_SOURCES}
        self._solo = {source: 0 for source in MIX_SOURCES}

    @property
    def backlog_bytes(self) -> dict[str, int]:
        with self._lock:
            return {source: len(buffer) for source, buffer in self._buffers.items()}

    def stats(self) -> MixerStats:
        with self._lock:
            return MixerStats(
                mixed_frames=self._mixed_frames,
                dropped_microphone_frames=self._dropped["microphone"],
                dropped_system_frames=self._dropped["system"],
                solo_microphone_frames=self._solo["microphone"],
                solo_system_frames=self._solo["system"],
            )

    def reset(self) -> None:
        with self._lock:
            for buffer in self._buffers.values():
                buffer.clear()
            self._mixed_frames = 0
            for source in MIX_SOURCES:
                self._dropped[source] = 0
                self._solo[source] = 0

    def push(self, source: str, pcm: bytes | bytearray | memoryview) -> list[bytes]:
        """Append one source chunk and return every frame that became mixable."""

        if source not in self._buffers:
            raise ValueError(f"unknown mix source: {source!r}")
        data = bytes(pcm)
        with self._lock:
            buffer = self._buffers[source]
            if data:
                buffer.extend(data)
            if len(buffer) % 2:
                del buffer[-1]
            self._trim_locked(source)
            return self._drain_locked()

    def _trim_locked(self, source: str) -> None:
        buffer = self._buffers[source]
        limit = self.max_backlog_chunks * self.chunk_bytes
        while len(buffer) > limit:
            del buffer[: self.chunk_bytes]
            self._dropped[source] += 1

    def _pop_chunk_locked(self, source: str) -> bytes:
        buffer = self._buffers[source]
        chunk = bytes(buffer[: self.chunk_bytes])
        del buffer[: self.chunk_bytes]
        return chunk

    def _drain_locked(self) -> list[bytes]:
        frames: list[bytes] = []
        microphone = self._buffers["microphone"]
        system = self._buffers["system"]
        while True:
            if len(microphone) >= self.chunk_bytes and len(system) >= self.chunk_bytes:
                mic_chunk = self._pop_chunk_locked("microphone")
                system_chunk = self._pop_chunk_locked("system")
                frames.append(mix_pcm16_mono(mic_chunk, system_chunk))
                self._mixed_frames += 1
                continue
            solo_source: str | None = None
            if (
                len(microphone) >= self.solo_after_chunks * self.chunk_bytes
                and len(system) < self.chunk_bytes
            ):
                solo_source = "microphone"
            elif (
                len(system) >= self.solo_after_chunks * self.chunk_bytes
                and len(microphone) < self.chunk_bytes
            ):
                solo_source = "system"
            if solo_source is None:
                break
            chunk = self._pop_chunk_locked(solo_source)
            frames.append(mix_pcm16_mono(chunk, b"\x00" * self.chunk_bytes))
            self._solo[solo_source] += 1
        return frames

    def snapshot(self) -> dict[str, Any]:
        """Small JSON-safe view for health and diagnostics payloads."""

        return {
            "chunk_bytes": self.chunk_bytes,
            "max_backlog_chunks": self.max_backlog_chunks,
            "solo_after_chunks": self.solo_after_chunks,
            "backlog_bytes": self.backlog_bytes,
            **self.stats().as_dict(),
        }
