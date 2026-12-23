"""Tests for the FFmpeg WAV-to-MP3 adapter."""

import shutil
import wave
from pathlib import Path

import pytest
from app.services.media_ffmpeg import (
    FFmpegAudioAdapter,
    FFmpegConversionError,
)


def create_wav(path):
    """Create a valid one-second mono PCM WAV sample."""

    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44100)
        audio.writeframes(b"\x00\x00" * 44100)


@pytest.fixture
def adapter():
    """Return an adapter when FFmpeg and FFprobe are available."""

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe are required for integration tests.")

    return FFmpegAudioAdapter(timeout_seconds=30)


def test_real_wav_to_mp3_conversion(adapter, tmp_path):
    source = tmp_path / "sample.wav"
    output = tmp_path / "sample.mp3"
    create_wav(source)

    result = adapter.convert_wav_to_mp3(source, output)

    assert output.is_file()
    assert output.stat().st_size > 0
    assert result.output_codec == "mp3"
    assert result.input_size_bytes == source.stat().st_size
    assert result.output_size_bytes == output.stat().st_size
    assert not list(tmp_path.glob('.*.tmp.mp3'))


def test_rejects_invalid_wav_content(adapter, tmp_path):
    source = tmp_path / "fake.wav"
    output = tmp_path / "fake.mp3"
    source.write_bytes(b"This is not a WAV file.")

    with pytest.raises(FFmpegConversionError):
        adapter.convert_wav_to_mp3(source, output)

    assert not output.exists()
    assert not list(tmp_path.glob('.*.tmp.mp3'))

def test_rejects_wrong_output_extension(adapter, tmp_path):
    source = tmp_path / "sample.wav"
    output = tmp_path / "sample.invalid"
    create_wav(source)

    with pytest.raises(FFmpegConversionError, match="MP3 extension"):
        adapter.convert_wav_to_mp3(source, output)

    assert not output.exists()
def test_does_not_overwrite_existing_output(adapter, tmp_path):
    source = tmp_path / "sample.wav"
    output = tmp_path / "sample.mp3"
    create_wav(source)
    output.write_bytes(b"existing user data")

    with pytest.raises(FFmpegConversionError, match="already exists"):
        adapter.convert_wav_to_mp3(source, output)

    assert output.read_bytes() == b"existing user data"
    assert not list(tmp_path.glob('.*.tmp.mp3'))


def test_rejects_missing_input(adapter, tmp_path):
    with pytest.raises(FFmpegConversionError, match="Invalid input"):
        adapter.convert_wav_to_mp3(
            tmp_path / "missing.wav",
            tmp_path / "output.mp3",
        )


def test_rejects_missing_engine(monkeypatch):
    import app.services.media_ffmpeg as media_module

    monkeypatch.setattr(media_module.shutil, "which", lambda _: None)

    with pytest.raises(FFmpegConversionError, match="must both be installed"):
        FFmpegAudioAdapter()





def test_ffprobe_timeout_is_reported(monkeypatch):
    import subprocess

    import app.services.media_ffmpeg as media_module

    adapter = FFmpegAudioAdapter(
        ffmpeg_path="ffmpeg",
        ffprobe_path="ffprobe",
        timeout_seconds=1,
    )

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="ffprobe", timeout=1)

    monkeypatch.setattr(media_module.subprocess, "run", timeout)

    with pytest.raises(FFmpegConversionError, match="inspection timed out"):
        adapter._probe(Path("sample.wav"))


def test_ffmpeg_timeout_cleans_temporary_output(monkeypatch, tmp_path):
    import subprocess

    import app.services.media_ffmpeg as media_module

    source = tmp_path / "sample.wav"
    output = tmp_path / "sample.mp3"
    source.write_bytes(b"test wav placeholder")

    adapter = FFmpegAudioAdapter(
        ffmpeg_path="ffmpeg",
        ffprobe_path="ffprobe",
        timeout_seconds=1,
        threads=2,
    )

    monkeypatch.setattr(
        adapter,
        "_probe",
        lambda path: {
            "format": {"format_name": "wav"},
            "streams": [{"codec_type": "audio", "codec_name": "pcm_s16le"}],
        },
    )

    captured_command = []

    def timeout(command, **kwargs):
        captured_command.extend(command)
        raise subprocess.TimeoutExpired(cmd=command, timeout=1)

    monkeypatch.setattr(media_module.subprocess, "run", timeout)

    with pytest.raises(FFmpegConversionError, match="conversion timed out"):
        adapter.convert_wav_to_mp3(source, output)

    assert "-threads" in captured_command
    assert captured_command[captured_command.index("-threads") + 1] == "2"
    assert not output.exists()
    assert not list(tmp_path.glob(".*.tmp.mp3"))


def test_rejects_out_of_range_resource_limits():
    with pytest.raises(ValueError, match="Timeout must be between"):
        FFmpegAudioAdapter(
            ffmpeg_path="ffmpeg",
            ffprobe_path="ffprobe",
            timeout_seconds=601,
        )

    with pytest.raises(ValueError, match="FFmpeg threads"):
        FFmpegAudioAdapter(
            ffmpeg_path="ffmpeg",
            ffprobe_path="ffprobe",
            threads=9,
        )
