"""In-memory WASAPI hardware probe for the 16 kHz capture vertical slice.

Examples::

    python -m app.audio.wasapi_probe --loopback-tone
    python -m app.audio.wasapi_probe --mic-status
    python -m app.audio.wasapi_probe --loopback-tone --mic-status --json

The probe never writes captured audio to disk.  It plays a short synthetic
tone through the default WASAPI output and measures the default loopback
stream, then reports whether a physical microphone can be opened and read.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import threading
import time
from typing import Any

from app.audio.wasapi import VIRTUAL_INPUT_KEYWORDS


def _load_module() -> Any:
    import pyaudiowpatch as pyaudio

    return pyaudio


def _device_dict(info: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": int(info.get("index", -1)),
        "name": str(info.get("name", "")),
        "host_api": int(info.get("hostApi", -1)),
        "max_input_channels": int(info.get("maxInputChannels") or 0),
        "max_output_channels": int(info.get("maxOutputChannels") or 0),
        "default_sample_rate": float(info.get("defaultSampleRate") or 0.0),
        "is_loopback": bool(info.get("isLoopbackDevice")),
    }


def enumerate_wasapi_devices(module: Any | None = None) -> dict[str, Any]:
    module = module or _load_module()
    audio = module.PyAudio()
    try:
        host_apis = [
            {
                "index": int(info["index"]),
                "name": str(info["name"]),
                "device_count": int(info["deviceCount"]),
                "default_input_device": int(info["defaultInputDevice"]),
                "default_output_device": int(info["defaultOutputDevice"]),
            }
            for info in audio.get_host_api_info_generator()
        ]
        devices = [
            _device_dict(info)
            for info in audio.get_device_info_generator_by_host_api(
                host_api_type=getattr(module, "paWASAPI", 13)
            )
        ]
        loopback = _device_dict(audio.get_default_wasapi_loopback())
        default_input = _device_dict(audio.get_default_wasapi_device(d_in=True))
        default_output = _device_dict(audio.get_default_wasapi_device(d_out=True))
        return {
            "ok": True,
            "host_apis": host_apis,
            "devices": devices,
            "default_loopback": loopback,
            "default_input": default_input,
            "default_output": default_output,
        }
    finally:
        audio.terminate()


def _mono_samples(raw_pcm: bytes, channels: int) -> list[float]:
    channels = max(1, int(channels))
    sample_count = len(raw_pcm) // 2
    values = struct.unpack("<" + "h" * sample_count, raw_pcm[: sample_count * 2])
    frame_count = len(values) // channels
    return [
        sum(values[index * channels : (index + 1) * channels]) / channels
        for index in range(frame_count)
    ]


def _rms(samples: list[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(value * value for value in samples) / len(samples))


def goertzel_power(samples: list[float], frequency: float, sample_rate: int) -> float:
    if not samples or sample_rate <= 0:
        return 0.0
    omega = 2.0 * math.pi * frequency / sample_rate
    coefficient = 2.0 * math.cos(omega)
    s0 = s1 = s2 = 0.0
    for value in samples:
        s0 = value + coefficient * s1 - s2
        s2, s1 = s1, s0
    return s1 * s1 + s2 * s2 - coefficient * s1 * s2


def _tone_pcm(
    frequency: float,
    sample_rate: int,
    channels: int,
    seconds: float,
    amplitude: float,
) -> bytes:
    total_frames = max(1, int(sample_rate * seconds))
    fade_frames = max(1, int(sample_rate * 0.02))
    frames = bytearray()
    for index in range(total_frames):
        gain = amplitude
        if index < fade_frames:
            gain *= index / fade_frames
        elif index > total_frames - fade_frames:
            gain *= max(0.0, (total_frames - index) / fade_frames)
        value = int(32767 * gain * math.sin(2.0 * math.pi * frequency * index / sample_rate))
        for _ in range(channels):
            frames += struct.pack("<h", value)
    return bytes(frames)


def run_loopback_tone(
    module: Any | None = None,
    *,
    seconds: float = 0.6,
    frequency: float = 440.0,
    amplitude: float = 0.08,
) -> dict[str, Any]:
    module = module or _load_module()
    audio = module.PyAudio()
    captured = bytearray()
    captured_lock = threading.Lock()
    output_errors: list[str] = []
    input_stream = None
    output_stream = None
    try:
        loopback = audio.get_default_wasapi_loopback()
        output = audio.get_default_wasapi_device(d_out=True)
        native_rate = int(round(float(loopback["defaultSampleRate"])))
        channels = int(loopback["maxInputChannels"])
        out_channels = int(output["maxOutputChannels"])
        block = max(1, int(round(native_rate * 0.05)))

        def on_audio(in_data: bytes, _frames: int, _time: Any, _status: int) -> tuple[None, int]:
            with captured_lock:
                captured.extend(in_data)
            return (None, module.paContinue)

        input_stream = audio.open(
            format=module.paInt16,
            channels=channels,
            rate=native_rate,
            input=True,
            input_device_index=int(loopback["index"]),
            frames_per_buffer=block,
            stream_callback=on_audio,
        )
        output_stream = audio.open(
            format=module.paInt16,
            channels=out_channels,
            rate=native_rate,
            output=True,
            output_device_index=int(output["index"]),
            frames_per_buffer=block,
        )

        tone = _tone_pcm(frequency, native_rate, out_channels, seconds, amplitude)

        def play() -> None:
            try:
                step = block * out_channels * 2
                for offset in range(0, len(tone), step):
                    output_stream.write(tone[offset : offset + step])
            except Exception as error:  # pragma: no cover - hardware path
                output_errors.append(repr(error))

        input_stream.start_stream()
        player = threading.Thread(target=play, daemon=True)
        player.start()
        player.join(timeout=seconds + 2.0)
        time.sleep(0.15)
        input_stream.stop_stream()
        input_stream.close()
        input_stream = None
        output_stream.stop_stream()
        output_stream.close()
        output_stream = None

        with captured_lock:
            raw = bytes(captured)
        samples = _mono_samples(raw, channels)
        rms = _rms(samples)
        power = goertzel_power(samples, frequency, native_rate)
        lower = goertzel_power(samples, frequency - 10.0, native_rate)
        upper = goertzel_power(samples, frequency + 10.0, native_rate)
        neighbour = max(lower, upper, 1.0)
        ratio = power / neighbour
        detected = bool(rms > 200.0 and ratio > 5.0)
        return {
            "ok": detected,
            "kind": "loopback_tone",
            "loopback": _device_dict(loopback),
            "output": _device_dict(output),
            "native_rate": native_rate,
            "native_channels": channels,
            "output_channels": out_channels,
            "captured_bytes": len(raw),
            "captured_frames": len(samples),
            "captured_seconds": round(len(samples) / native_rate, 3) if native_rate else 0.0,
            "rms": round(rms, 2),
            "tone_power": power,
            "neighbour_power": neighbour,
            "tone_power_ratio": round(ratio, 2),
            "tone_detected": detected,
            "output_errors": output_errors,
        }
    except Exception as error:
        return {
            "ok": False,
            "kind": "loopback_tone",
            "error": repr(error),
            "output_errors": output_errors,
        }
    finally:
        for stream in (input_stream, output_stream):
            if stream is not None:
                try:
                    stream.stop_stream()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
        audio.terminate()


def _is_virtual_input(name: str) -> bool:
    normalized = name.casefold()
    return any(keyword in normalized for keyword in VIRTUAL_INPUT_KEYWORDS)


def run_mic_status(
    module: Any | None = None,
    *,
    device_index: int | None = None,
    blocks: int = 4,
) -> dict[str, Any]:
    module = module or _load_module()
    audio = module.PyAudio()
    stream = None
    try:
        devices = [
            info
            for info in audio.get_device_info_generator_by_host_api(
                host_api_type=getattr(module, "paWASAPI", 13)
            )
            if int(info.get("maxInputChannels") or 0) > 0
            and not bool(info.get("isLoopbackDevice"))
        ]
        if device_index is not None:
            chosen = audio.get_device_info_by_index(int(device_index))
        else:
            default = audio.get_default_wasapi_device(d_in=True)
            physical = [info for info in devices if not _is_virtual_input(str(info["name"]))]
            chosen = physical[0] if physical else default
        native_rate = int(round(float(chosen["defaultSampleRate"])))
        channels = int(chosen["maxInputChannels"])
        block = max(1, int(round(native_rate * 0.05)))
        stream = audio.open(
            format=module.paInt16,
            channels=channels,
            rate=native_rate,
            input=True,
            input_device_index=int(chosen["index"]),
            frames_per_buffer=block,
        )
        if not stream.is_active():
            stream.start_stream()
        chunks: list[bytes] = []
        for _ in range(max(1, int(blocks))):
            try:
                chunks.append(
                    stream.read(block, exception_on_overflow=False)
                )
            except TypeError:
                chunks.append(stream.read(block))
        raw = b"".join(chunks)
        samples = _mono_samples(raw, channels)
        return {
            "ok": True,
            "kind": "mic_status",
            "device": _device_dict(chosen),
            "native_rate": native_rate,
            "native_channels": channels,
            "blocks": max(1, int(blocks)),
            "read_bytes": len(raw),
            "read_frames": len(samples),
            "rms": round(_rms(samples), 2),
            "persisted": False,
        }
    except Exception as error:
        return {
            "ok": False,
            "kind": "mic_status",
            "error": repr(error),
            "persisted": False,
        }
    finally:
        if stream is not None:
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        audio.terminate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loopback-tone", action="store_true", help="play a tone and measure loopback")
    parser.add_argument("--mic-status", action="store_true", help="open/read a physical microphone")
    parser.add_argument("--mic-index", type=int, default=None, help="explicit WASAPI input device index")
    parser.add_argument("--seconds", type=float, default=0.6, help="tone duration in seconds")
    parser.add_argument("--json", action="store_true", help="print one JSON document (default)")
    args = parser.parse_args(argv)

    run_loopback = args.loopback_tone or not args.mic_status
    result: dict[str, Any] = {"ok": True, "probe": "wasapi"}
    try:
        module = _load_module()
    except Exception as error:
        result.update({"ok": False, "error": repr(error)})
        print(json.dumps(result, ensure_ascii=False))
        return 2

    try:
        result["devices"] = enumerate_wasapi_devices(module)
    except Exception as error:
        result["devices"] = {"ok": False, "error": repr(error)}

    if run_loopback:
        tone = run_loopback_tone(module, seconds=args.seconds)
        result["loopback_tone"] = tone
        if not tone.get("ok"):
            result["ok"] = False
    if args.mic_status:
        mic = run_mic_status(module, device_index=args.mic_index)
        result["mic_status"] = mic
        if not mic.get("ok"):
            result["ok"] = False

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
