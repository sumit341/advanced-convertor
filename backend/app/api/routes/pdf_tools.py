"""Standalone PDF tools API endpoints."""

import shutil
import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.config import settings
from app.services.media_pdf_merge import (
    MAX_MERGE_FILES,
    MAX_MERGE_PAGES,
    PDFMergeAdapter,
    PDFMergeError,
)
from app.services.media_pdf_split import (
    MAX_SPLIT_PAGES,
    MAX_SPLIT_RANGES,
    PDFSplitAdapter,
    PDFSplitError,
)

router = APIRouter(prefix="/pdf-tools", tags=["PDF Tools"])

CHUNK_SIZE = 1024 * 1024


async def _save_pdf_upload(upload: UploadFile, destination: Path) -> int:
    """Stream one PDF upload to a private temporary file."""

    filename = (upload.filename or "").replace("\\", "/")

    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=422,
            detail="Input file must use the PDF extension.",
        )

    total = 0

    with destination.open("xb") as output:
        while True:
            chunk = await upload.read(CHUNK_SIZE)

            if not chunk:
                break

            total += len(chunk)

            if total > settings.max_upload_size_bytes:
                raise HTTPException(
                    status_code=413,
                    detail="PDF input exceeds the upload size limit.",
                )

            output.write(chunk)

    if total == 0:
        raise HTTPException(
            status_code=422,
            detail="Empty PDF files are not accepted.",
        )

    return total


def _file_response(
    path: Path,
    filename: str,
    media_type: str,
    temporary_directory: Path,
    headers: dict[str, str],
) -> FileResponse:
    """Return a download and clean its private workspace afterwards."""

    return FileResponse(
        path=path,
        media_type=media_type,
        filename=filename,
        headers=headers,
        background=BackgroundTask(
            shutil.rmtree,
            str(temporary_directory),
            ignore_errors=True,
        ),
    )


def _split_adapter() -> PDFSplitAdapter:
    return PDFSplitAdapter(
        max_pages=MAX_SPLIT_PAGES,
        max_input_bytes=settings.max_upload_size_bytes,
        max_ranges=MAX_SPLIT_RANGES,
    )


def _parse_page_numbers(value: str) -> list[int]:
    """Parse comma-separated 1-based page numbers."""

    try:
        parts = [part.strip() for part in value.split(",")]
        if not parts or any(
            not part or not part.isascii() or not part.isdecimal() for part in parts
        ):
            raise ValueError
        numbers = [int(part) for part in parts]
    except (AttributeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Pages must be comma-separated positive integers, e.g. 1,2,5.",
        ) from exc

    if len(numbers) > MAX_SPLIT_PAGES:
        raise HTTPException(
            status_code=422,
            detail=f"At most {MAX_SPLIT_PAGES} pages can be selected.",
        )

    if len(set(numbers)) != len(numbers):
        raise HTTPException(
            status_code=422,
            detail="Duplicate page numbers are not allowed.",
        )

    return numbers


def _parse_page_ranges(value: str) -> list[tuple[int, int]]:
    """Parse comma-separated inclusive ranges such as 1-3,5-7."""

    try:
        parts = [part.strip() for part in value.split(",")]
        if not parts or any(not part for part in parts):
            raise ValueError

        ranges: list[tuple[int, int]] = []

        for part in parts:
            bounds = part.split("-")
            if len(bounds) != 2 or any(
                not bound.strip().isascii() or not bound.strip().isdecimal()
                for bound in bounds
            ):
                raise ValueError

            ranges.append((int(bounds[0]), int(bounds[1])))

    except (AttributeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Ranges must use comma-separated start-end values, e.g. 1-3,5-7.",
        ) from exc

    if len(ranges) > MAX_SPLIT_RANGES:
        raise HTTPException(
            status_code=422,
            detail=f"At most {MAX_SPLIT_RANGES} page ranges are allowed.",
        )

    return ranges


@router.post(
    "/merge",
    summary="Merge multiple PDF files",
    response_class=FileResponse,
)
async def merge_pdf_files(
    files: list[UploadFile] = File(...),  # noqa: B008
) -> FileResponse:
    """Merge uploaded PDFs in selection order and return a downloadable PDF."""

    if not 2 <= len(files) <= MAX_MERGE_FILES:
        for upload in files:
            await upload.close()
        raise HTTPException(
            status_code=422,
            detail=f"Select between 2 and {MAX_MERGE_FILES} PDF files.",
        )

    temporary_directory = Path(tempfile.mkdtemp(prefix="advanced-converter-pdf-merge-"))
    response_ready = False
    input_paths: list[Path] = []
    total_bytes = 0

    try:
        for index, upload in enumerate(files):
            filename = upload.filename or ""

            if Path(filename.replace("\\", "/")).suffix.lower() != ".pdf":
                raise HTTPException(
                    status_code=422,
                    detail="Every input file must use the PDF extension.",
                )

            destination = temporary_directory / f"input-{index:02d}.pdf"

            with destination.open("xb") as output:
                while True:
                    chunk = await upload.read(CHUNK_SIZE)

                    if not chunk:
                        break

                    total_bytes += len(chunk)

                    if total_bytes > settings.max_upload_size_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail="Combined PDF input size exceeds the upload limit.",
                        )

                    output.write(chunk)

            if destination.stat().st_size == 0:
                raise HTTPException(
                    status_code=422,
                    detail="Empty PDF files are not accepted.",
                )

            input_paths.append(destination)

        output_path = temporary_directory / "merged.pdf"

        adapter = PDFMergeAdapter(
            max_files=MAX_MERGE_FILES,
            max_pages=MAX_MERGE_PAGES,
            max_total_input_bytes=settings.max_upload_size_bytes,
        )

        result = adapter.merge_pdfs(input_paths, output_path)

        response = FileResponse(
            path=result.output_path,
            media_type=result.media_type,
            filename="merged.pdf",
            headers={
                "X-Merged-Page-Count": str(result.page_count),
                "X-Merged-File-Count": str(result.file_count),
            },
            background=BackgroundTask(
                shutil.rmtree,
                str(temporary_directory),
                ignore_errors=True,
            ),
        )

        response_ready = True
        return response

    except PDFMergeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF merge could not complete due to a storage error.",
        ) from exc

    finally:
        for upload in files:
            await upload.close()

        if not response_ready:
            shutil.rmtree(temporary_directory, ignore_errors=True)


@router.post(
    "/split/extract",
    summary="Extract selected pages from a PDF",
    response_class=FileResponse,
)
async def extract_pdf_pages(
    file: UploadFile = File(...),  # noqa: B008
    pages: str = Form(...),
) -> FileResponse:
    """Extract selected pages, preserving the requested page order."""

    temporary_directory = Path(
        tempfile.mkdtemp(prefix="advanced-converter-pdf-extract-")
    )
    response_ready = False

    try:
        page_numbers = _parse_page_numbers(pages)
        source = temporary_directory / "input.pdf"
        await _save_pdf_upload(file, source)

        result = _split_adapter().extract_pages(
            source,
            page_numbers,
            temporary_directory / "extracted.pdf",
        )

        response = _file_response(
            result.output_path,
            "extracted.pdf",
            result.media_type,
            temporary_directory,
            {"X-Extracted-Page-Count": str(result.page_count)},
        )
        response_ready = True
        return response

    except PDFSplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF extraction could not complete due to a storage error.",
        ) from exc
    finally:
        await file.close()
        if not response_ready:
            shutil.rmtree(temporary_directory, ignore_errors=True)


@router.post(
    "/split/ranges",
    summary="Split a PDF by page ranges",
    response_class=FileResponse,
)
async def split_pdf_ranges(
    file: UploadFile = File(...),  # noqa: B008
    ranges: str = Form(...),
) -> FileResponse:
    """Create one PDF per requested range and return them in a ZIP archive."""

    temporary_directory = Path(
        tempfile.mkdtemp(prefix="advanced-converter-pdf-ranges-")
    )
    response_ready = False

    try:
        page_ranges = _parse_page_ranges(ranges)
        source = temporary_directory / "input.pdf"
        await _save_pdf_upload(file, source)

        output_directory = temporary_directory / "parts"
        output_directory.mkdir()

        result = _split_adapter().split_ranges(
            source,
            page_ranges,
            output_directory,
        )

        archive_path = temporary_directory / "split-ranges.zip"

        with zipfile.ZipFile(
            archive_path,
            mode="x",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for index, output_path in enumerate(result.output_paths, start=1):
                archive.write(output_path, arcname=f"range-{index:03d}.pdf")

        with zipfile.ZipFile(archive_path, "r") as archive:
            if archive.testzip() is not None:
                raise PDFSplitError("Generated ZIP integrity verification failed.")

            expected = [
                f"range-{index:03d}.pdf" for index in range(1, result.file_count + 1)
            ]
            if archive.namelist() != expected:
                raise PDFSplitError("Generated ZIP file-list verification failed.")

        response = _file_response(
            archive_path,
            "split-ranges.zip",
            "application/zip",
            temporary_directory,
            {
                "X-Split-File-Count": str(result.file_count),
                "X-Split-Page-Count": str(sum(result.page_counts)),
            },
        )
        response_ready = True
        return response

    except PDFSplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF range splitting could not complete due to a storage error.",
        ) from exc
    finally:
        await file.close()
        if not response_ready:
            shutil.rmtree(temporary_directory, ignore_errors=True)


@router.post(
    "/split/every-page",
    summary="Split every PDF page into a separate PDF",
    response_class=FileResponse,
)
async def split_pdf_every_page(
    file: UploadFile = File(...),  # noqa: B008
) -> FileResponse:
    """Create one PDF per source page and return a ZIP archive."""

    temporary_directory = Path(
        tempfile.mkdtemp(prefix="advanced-converter-pdf-every-page-")
    )
    response_ready = False

    try:
        source = temporary_directory / "input.pdf"
        await _save_pdf_upload(file, source)

        result = _split_adapter().split_every_page_to_zip(
            source,
            temporary_directory / "split-pages.zip",
        )

        response = _file_response(
            result.output_path,
            "split-pages.zip",
            result.media_type,
            temporary_directory,
            {
                "X-Split-File-Count": str(result.page_count),
                "X-Split-Page-Count": str(result.page_count),
            },
        )
        response_ready = True
        return response

    except PDFSplitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF splitting could not complete due to a storage error.",
        ) from exc
    finally:
        await file.close()
        if not response_ready:
            shutil.rmtree(temporary_directory, ignore_errors=True)

@router.post(
    "/compress",
    summary="Optimize a PDF file",
    response_class=FileResponse,
)
async def compress_pdf_file(
    file: UploadFile = File(...),  # noqa: B008
) -> FileResponse:
    """Optimize a PDF losslessly and return a verified downloadable file."""

    from app.services.media_pdf_compress import (
        MAX_COMPRESS_INPUT_BYTES,
        PDFCompressAdapter,
        PDFCompressError,
    )

    temporary_directory = Path(
        tempfile.mkdtemp(prefix="advanced-converter-pdf-compress-")
    )
    response_ready = False

    try:
        source = temporary_directory / "input.pdf"
        await _save_pdf_upload(file, source)

        adapter = PDFCompressAdapter(
            max_pages=500,
            max_input_bytes=min(
                settings.max_upload_size_bytes,
                MAX_COMPRESS_INPUT_BYTES,
            ),
        )
        result = adapter.compress_pdf(
            source,
            temporary_directory / "compressed.pdf",
        )

        response = _file_response(
            result.output_path,
            "compressed.pdf",
            result.media_type,
            temporary_directory,
            {
                "X-Original-Size-Bytes": str(result.original_size_bytes),
                "X-Output-Size-Bytes": str(result.output_size_bytes),
                "X-Compression-Saved-Bytes": str(result.saved_bytes),
                "X-Compression-Saved-Percent": f"{result.saved_percent:.2f}",
                "X-Compression-Reduced": str(result.reduced).lower(),
                "X-PDF-Page-Count": str(result.page_count),
            },
        )
        response_ready = True
        return response

    except PDFCompressError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF compression could not complete due to a storage error.",
        ) from exc
    finally:
        await file.close()
        if not response_ready:
            shutil.rmtree(temporary_directory, ignore_errors=True)
