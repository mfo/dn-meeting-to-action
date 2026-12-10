import numpy as np
import soundfile as sf

from meeting_bot import config, live

RATE = config.SAMPLE_RATE


def tone(seconds):
    return (0.3 * np.sin(2 * np.pi * 220 * np.arange(int(seconds * RATE)) / RATE)).astype("float32")


def silence(seconds):
    return np.zeros(int(seconds * RATE), dtype="float32")


class FakeModel:
    def generate(self, clip, **_):
        return type("Result", (), {"text": f"{len(clip) / RATE:.1f}s"})()


def write_segments(directory, samples, seconds=5):
    directory.mkdir(parents=True)
    step = seconds * RATE
    for index in range(0, len(samples), step):
        sf.write(directory / f"{index // step:05d}.wav", samples[index : index + step], RATE, subtype="PCM_16")


def test_an_utterance_across_two_segments_is_emitted_once(tmp_path):
    # speech from 3 s to 7 s straddles the 5 s boundary, then a second one from 9 s to 10 s
    others = np.concatenate((silence(3), tone(4), silence(2), tone(1), silence(5)))
    write_segments(tmp_path / "audio" / "others", others)
    write_segments(tmp_path / "audio" / "me", silence(15))

    lines = []
    live.follow(tmp_path, FakeModel(), running=lambda: False, emit=lines.append)

    assert [line.speaker for line in lines] == ["les autres", "les autres"]
    assert [round(line.start) for line in lines] == [3, 9]
    assert [round(line.end) for line in lines] == [7, 10]


def test_the_open_segment_is_not_read_while_the_capture_runs(tmp_path):
    write_segments(tmp_path / "audio" / "others", np.concatenate((silence(1), tone(2), silence(7))))
    track = live.Track("les autres", tmp_path / "audio" / "others")

    assert track.read_next(capture_over=False) is True
    assert track.read_next(capture_over=False) is False
    assert [round(end) for _, end, _ in track.finished_utterances(capture_over=False)] == [3]
    assert track.read_next(capture_over=True) is True
