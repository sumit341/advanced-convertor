"""Secure FFmpeg-backed audio conversion adapter."""

import json
import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.config import settings


class FFmpegConversionError(RuntimeError):
    """Raised when media conversion or media validation fails."""


@dataclass(frozen=True)
class MediaConversionResult:
    """Details about a successfully verified media conversion."""

    output_path: Path
    input_size_bytes: int
    output_size_bytes: int
    output_codec: str


class FFmpegAudioAdapter:
    """Convert validated WAV audio into verified MP3 output."""

    def __init__(
        self,
        ffmpeg_path: str | None = None,
        ffprobe_path: str | None = None,
        timeout_seconds: int | None = None,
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

        if not self.ffmpeg_path or not self.ffprobe_path:
            raise FFmpegConversionError(
                "FFmpeg and FFprobe must both be installed and available."
            )

        if not 1 <= self.timeout_seconds <= 600:
            raise ValueError("Timeout must be between 1 and 600 seconds.")

        if not 1 <= self.threads <= 8:
            raise ValueError("FFmpeg threads must be between 1 and 8.")

    def _probe(self, path: Path) -> dict:
        """Read media metadata using FFprobe."""

        command = [
            self.ffprobe_path,
            "-v", "error",
            "-show_entries", "format=format_name:stream=codec_type,codec_name",
            "-of", "json",
            str(path),
        ]

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise FFmpegConversionError("Media inspection timed out.") from exc
        except OSError as exc:
            raise FFmpegConversionError("Could not execute FFprobe.") from exc

        if result.returncode != 0:
            raise FFmpegConversionError("Media inspection failed.")

        try:
            metadata = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise FFmpegConversionError(
                "FFprobe returned invalid metadata."
            ) from exc

        if not isinstance(metadata, dict):
            raise FFmpegConversionError("Invalid media metadata.")

        return metadata

    @staticmethod
    def _validate_input(path: Path, metadata: dict) -> None:
        """Require a real WAV container with at least one audio stream."""

        if path.suffix.lower() != ".wav":
            raise FFmpegConversionError("Input file must have a WAV extension.")

        format_info = metadata.get("format") or {}
        format_names = str(format_info.get("format_name", "")).split(",")

        streams = metadata.get("streams") or []
        has_audio = any(
            isinstance(stream, dict)
            and stream.get("codec_type") == "audio"
            for stream in streams
        )

        if "wav" not in format_names or not has_audio:
            raise FFmpegConversionError("Input is not a valid WAV audio file.")

    def convert_wav_to_mp3(
        self,
        input_path: str | Path,
        output_path: str | Path,
    ) -> MediaConversionResult:
        """Convert a WAV file and verify the resulting MP3."""

        try:
            source = Path(input_path).resolve(strict=True)
            destination = Path(output_path).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise FFmpegConversionError("Invalid input or output path.") from exc

        if not source.is_file():
            raise FFmpegConversionError("Input must be a regular file.")

        if source == destination:
            raise FFmpegConversionError("Input and output paths must differ.")

        if destination.suffix.lower() != ".mp3":
            raise FFmpegConversionError("Output file must use the MP3 extension.")

        if not destination.parent.is_dir():
            raise FFmpegConversionError("Output directory does not exist.")

        if destination.exists():
            raise FFmpegConversionError("Output file already exists.")

        if source.stat().st_size == 0:
            raise FFmpegConversionError("Input file is empty.")

        input_metadata = self._probe(source)
        self._validate_input(source, input_metadata)

        temporary = destination.with_name(
            f".{destination.stem}.{uuid.uuid4().hex}.tmp.mp3"
        )

        try:
            command = [
                self.ffmpeg_path,
                "-nostdin",
                "-hide_banner",
                "-loglevel", "error",
                "-n",
                "-i", str(source),
                "-map", "0:a:0",
                "-vn",
                "-map_metadata", "-1",
                "-codec:a", "libmp3lame",
                "-q:a", "2",
                "-threads", str(self.threads),
                str(temporary),
            ]

            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise FFmpegConversionError(
                    "Audio conversion timed out."
                ) from exc
            except OSError as exc:
                raise FFmpegConversionError(
                    "Could not execute FFmpeg."
                ) from exc

            if result.returncode != 0:
                raise FFmpegConversionError(
                    "FFmpeg audio conversion failed."
                )

            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise FFmpegConversionError(
                    "FFmpeg produced an empty output."
                )

            output_metadata = self._probe(temporary)
            format_info = output_metadata.get("format") or {}
            format_names = str(format_info.get("format_name", "")).split(",")

            streams = output_metadata.get("streams") or []
            audio_codecs = [
                stream.get("codec_name")
                for stream in streams
                if isinstance(stream, dict)
                and stream.get("codec_type") == "audio"
            ]

            if "mp3" not in format_names or "mp3" not in audio_codecs:
                raise FFmpegConversionError(
                    "Output verification failed: MP3 audio was not detected."
                )

            # Recheck immediately before publication. Never replace user data.
            if destination.exists():
                raise FFmpegConversionError(
                    "Output file already exists."
                )

            # Atomic publication on the same filesystem.
            # A concurrent destination creation must not be overwritten.
            try:
                os.link(temporary, destination)
            except FileExistsError as exc:
                raise FFmpegConversionError(
                    "Output file already exists."
                ) from exc

            temporary.unlink()

            return MediaConversionResult(
                output_path=destination,
                input_size_bytes=source.stat().st_size,
                output_size_bytes=destination.stat().st_size,
                output_codec="mp3",
            )

        finally:
            temporary.unlink(missing_ok=True)
