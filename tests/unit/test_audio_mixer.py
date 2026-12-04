"""Deterministic bounded mixer tests for the Windows dual-source path."""

from __future__ import annotations

import array
import unittest

from app.audio.mixer import PcmMixer, mix_pcm16_mono


def pcm(*samples: int) -> bytes:
    return array.array("h", samples).tobytes()


def chunk(value: int, samples: int = 2) -> bytes:
    return pcm(*([value] * samples))


class MixMathTests(unittest.TestCase):
    def test_equal_length_frames_sum_sample_wise(self) -> None:
        self.assertEqual(mix_pcm16_mono(pcm(1000, -1000), pcm(500, -500)), pcm(1500, -1500))

    def test_saturation_clamps_to_signed_16_bit(self) -> None:
        self.assertEqual(mix_pcm16_mono(pcm(32000, -32000), pcm(32000, -32000)), pcm(32767, -32768))

    def test_length_mismatch_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            mix_pcm16_mono(pcm(1), pcm(1, 2))


class PcmMixerTests(unittest.TestCase):
    def make_mixer(self) -> PcmMixer:
        return PcmMixer(chunk_bytes=4, max_backlog_chunks=3, solo_after_chunks=2)

    def test_waits_for_peer_before_emitting_a_mixed_frame(self) -> None:
        mixer = self.make_mixer()
        self.assertEqual(mixer.push("microphone", chunk(1000)), [])
        self.assertEqual(mixer.backlog_bytes["microphone"], 4)
        self.assertEqual(mixer.push("system", chunk(500)), [pcm(1500, 1500)])
        self.assertEqual(mixer.stats().mixed_frames, 1)

    def test_pairs_frames_in_arrival_order(self) -> None:
        mixer = self.make_mixer()
        self.assertEqual(mixer.push("microphone", chunk(1)), [])
        self.assertEqual(mixer.push("system", chunk(10)), [pcm(11, 11)])
        self.assertEqual(mixer.push("microphone", chunk(2)), [])
        self.assertEqual(mixer.push("system", chunk(20)), [pcm(22, 22)])
        self.assertEqual(mixer.stats().mixed_frames, 2)

    def test_stalled_peer_is_zero_filled_after_solo_threshold(self) -> None:
        mixer = self.make_mixer()
        self.assertEqual(mixer.push("microphone", chunk(7) + chunk(8)), [pcm(7, 7)])
        self.assertEqual(mixer.stats().solo_microphone_frames, 1)
        self.assertEqual(mixer.backlog_bytes["microphone"], 4)
        self.assertEqual(mixer.push("system", chunk(3)), [pcm(11, 11)])
        self.assertEqual(mixer.stats().mixed_frames, 1)

    def test_backlog_is_bounded_and_loss_is_counted(self) -> None:
        mixer = self.make_mixer()
        burst = b"".join(chunk(value) for value in range(6))
        frames = mixer.push("microphone", burst)
        stats = mixer.stats()
        self.assertEqual(frames, [pcm(3, 3), pcm(4, 4)])
        self.assertEqual(stats.dropped_microphone_frames, 3)
        self.assertEqual(stats.solo_microphone_frames, 2)
        self.assertEqual(stats.dropped_frames, 3)
        self.assertEqual(mixer.backlog_bytes["microphone"], 4)

    def test_reset_clears_buffers_and_counters(self) -> None:
        mixer = self.make_mixer()
        mixer.push("microphone", chunk(1))
        mixer.reset()
        self.assertEqual(mixer.backlog_bytes, {"microphone": 0, "system": 0})
        self.assertEqual(mixer.stats().mixed_frames, 0)
        self.assertEqual(mixer.stats().dropped_frames, 0)

    def test_unknown_source_is_rejected(self) -> None:
        mixer = self.make_mixer()
        with self.assertRaises(ValueError):
            mixer.push("line-in", chunk(1))


if __name__ == "__main__":
    unittest.main()
