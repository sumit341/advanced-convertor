from pathlib import Path

config_path = Path("backend/app/config.py")
media_path = Path("backend/app/services/media_ffmpeg.py")
test_path = Path("backend/tests/test_media_ffmpeg.py")

config = config_path.read_text(encoding="utf-8")
media = media_path.read_text(encoding="utf-8")
tests = test_path.read_text(encoding="utf-8")

config_anchor = '''    upload_chunk_size_bytes: int = Field(
        default=1024 * 1024,
        gt=0,
        le=16 * 1024 * 1024,
    )
'''

config_replacement = config_anchor + '''    ffmpeg_timeout_seconds: int = Field(
        default=120,
        ge=1,
        le=600,
    )
    ffmpeg_threads: int = Field(
        default=2,
        ge=1,
        le=8,
    )
'''

if "ffmpeg_timeout_seconds:" not in config:
    if config.count(config_anchor) != 1:
        raise SystemExit("Config anchor mismatch. No changes applied.")
    config = config.replace(config_anchor, config_replacement)

upload_anchor = '''    max_upload_size_bytes: int = Field(
        default=100 * 1024 * 1024,
        gt=0,
    )
'''
upload_replacement = '''    max_upload_size_bytes: int = Field(
        default=100 * 1024 * 1024,
        gt=0,
        le=1024 * 1024 * 1024,
    )
'''

if "le=1024 * 1024 * 1024" not in config:
    if config.count(upload_anchor) != 1:
        raise SystemExit("Upload limit anchor mismatch. No changes applied.")
    config = config.replace(upload_anchor, upload_replacement)

if "from app.config import settings" not in media:
    media = media.replace(
        "from pathlib import Path\n",
        "from pathlib import Path\n\nfrom app.config import settings\n",
        1,
    )

old_signature = '''        timeout_seconds: int = 120,
    ) -> None:
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        self.ffprobe_path = ffprobe_path or shutil.which("ffprobe")
        self.timeout_seconds = timeout_seconds
'''

new_signature = '''        timeout_seconds: int | None = None,
        threads: int | None = None,
    ) -> None:
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        self.ffprobe_path = ffprobe_path or shutil.which("ffprobe")
        self.timeout_seconds = (
            settings.ffmpeg_timeout_seconds
            if timeout_seconds is None
            else timeout_seconds
        )
        self.threads = settings.ffmpeg_threads if threads is None else threads
'''

if old_signature in media:
    media = media.replace(old_signature, new_signature, 1)
elif "self.threads = settings.ffmpeg_threads" not in media:
    raise SystemExit("FFmpeg constructor mismatch. No changes applied.")

old_validation = '''        if timeout_seconds <= 0:
            raise ValueError("Timeout must be greater than zero.")
'''
new_validation = '''        if not 1 <= self.timeout_seconds <= 600:
            raise ValueError("Timeout must be between 1 and 600 seconds.")

        if not 1 <= self.threads <= 8:
            raise ValueError("FFmpeg threads must be between 1 and 8.")
'''

if old_validation in media:
    media = media.replace(old_validation, new_validation, 1)
elif "FFmpeg threads must be between 1 and 8." not in media:
    raise SystemExit("Timeout validation mismatch. No changes applied.")

ffmpeg_anchor = '''                "-codec:a", "libmp3lame",
                "-q:a", "2",
                str(temporary),
'''
ffmpeg_replacement = '''                "-codec:a", "libmp3lame",
                "-q:a", "2",
                "-threads", str(self.threads),
                str(temporary),
'''

if '"-threads", str(self.threads)' not in media:
    if media.count(ffmpeg_anchor) != 1:
        raise SystemExit("FFmpeg command anchor mismatch. No changes applied.")
    media = media.replace(ffmpeg_anchor, ffmpeg_replacement, 1)

if "test_ffprobe_timeout_is_reported" not in tests:
    tests += '''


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
'''

# Add Path import required by the new probe timeout test.
if "from pathlib import Path" not in tests:
    tests = tests.replace(
        "import shutil\n",
        "import shutil\nfrom pathlib import Path\n",
        1,
    )

config_path.write_text(config, encoding="utf-8")
media_path.write_text(media, encoding="utf-8")
test_path.write_text(tests, encoding="utf-8")

print("Step 9E patch applied to 3 files.")
