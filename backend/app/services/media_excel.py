from __future__ import annotations

import csv
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell


class ExcelConversionError(Exception):
    """Raised when an Excel conversion cannot be completed safely."""


@dataclass(frozen=True)
class ExcelConversionResult:
    source_path: Path
    output_path: Path
    rows_processed: int
    sheets_processed: int = 1

    @property
    def output_size_bytes(self) -> int:
        """Return the size of the completed output file."""
        return self.output_path.stat().st_size


class ExcelConversionAdapter:
    """Safe CSV/XLSX conversion adapter with no-overwrite publication."""

    MAX_XLSX_SIZE = 25 * 1024 * 1024
    MAX_XLSX_MEMBERS = 2_000
    MAX_XLSX_UNCOMPRESSED = 100 * 1024 * 1024
    MAX_COMPRESSION_RATIO = 200
    MAX_CELLS = 1_000_000
    MAX_CELL_LENGTH = 32_767
    MAX_EXCEL_ROWS = 1_048_576
    MAX_EXCEL_COLUMNS = 16_384

    REQUIRED_XLSX_MEMBERS = {
        "[Content_Types].xml",
        "xl/workbook.xml",
    }

    def convert_csv_to_xlsx(
        self, source_path: str | Path, destination_path: str | Path
    ) -> ExcelConversionResult:
        source, destination = self._validate_paths(
            source_path, destination_path, ".csv", ".xlsx"
        )

        if source.stat().st_size == 0:
            raise ExcelConversionError("CSV file is empty.")

        temporary = self._temporary_path(destination, ".xlsx")
        workbook: Workbook | None = None

        try:
            workbook = Workbook(write_only=True)
            sheet = workbook.create_sheet(title="Sheet1")

            rows_processed = 0
            cells_processed = 0

            with source.open("r", encoding="utf-8-sig", newline="") as stream:
                sample = stream.read(8192)
                stream.seek(0)

                delimiter = self._detect_delimiter(sample)
                reader = csv.reader(stream, delimiter=delimiter, strict=True)

                try:
                    for row in reader:
                        rows_processed += 1
                        cells_processed += len(row)

                        if rows_processed > self.MAX_EXCEL_ROWS:
                            raise ExcelConversionError(
                                "CSV exceeds the Excel row limit."
                            )

                        if len(row) > self.MAX_EXCEL_COLUMNS:
                            raise ExcelConversionError(
                                "CSV exceeds the Excel column limit."
                            )

                        if cells_processed > self.MAX_CELLS:
                            raise ExcelConversionError(
                                "CSV exceeds the supported cell limit."
                            )

                        safe_row: list[str] = []
                        for value in row:
                            if len(value) > self.MAX_CELL_LENGTH:
                                raise ExcelConversionError(
                                    "A CSV cell exceeds Excel's 32,767-character limit."
                                )
                            safe_row.append(value)

                        text_cells = []
                        for value in safe_row:
                            cell = WriteOnlyCell(sheet, value=value)
                            cell.data_type = "s"
                            text_cells.append(cell)

                        sheet.append(text_cells)

                except csv.Error as exc:
                    raise ExcelConversionError(
                        f"Invalid CSV structure: {exc}"
                    ) from exc

            workbook.save(temporary)
            workbook.close()
            workbook = None

            self._verify_generated_xlsx(temporary)
            self._publish_without_overwrite(temporary, destination)

            return ExcelConversionResult(
                source_path=source,
                output_path=destination,
                rows_processed=rows_processed,
            )

        except ExcelConversionError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise ExcelConversionError(
                f"CSV to XLSX conversion failed: {exc}"
            ) from exc
        finally:
            if workbook is not None:
                workbook.close()
            temporary.unlink(missing_ok=True)

    def convert_xlsx_to_csv(
        self, source_path: str | Path, destination_path: str | Path
    ) -> ExcelConversionResult:
        source, destination = self._validate_paths(
            source_path, destination_path, ".xlsx", ".csv"
        )

        self.validate_xlsx(source)

        temporary = self._temporary_path(destination, ".csv")
        workbook = None

        try:
            workbook = load_workbook(
                source,
                read_only=True,
                data_only=False,
                keep_links=False,
            )

            if len(workbook.sheetnames) != 1:
                raise ExcelConversionError(
                    "XLSX to CSV supports single-sheet workbooks only. "
                    "Multi-sheet workbooks are not supported."
                )

            sheet = workbook[workbook.sheetnames[0]]
            rows_processed = 0
            cells_processed = 0

            with temporary.open(
                "w", encoding="utf-8-sig", newline=""
            ) as stream:
                writer = csv.writer(stream, lineterminator="\r\n")

                for row in sheet.iter_rows(values_only=False):
                    rows_processed += 1
                    cells_processed += len(row)

                    if rows_processed > self.MAX_EXCEL_ROWS:
                        raise ExcelConversionError(
                            "Workbook exceeds the Excel row limit."
                        )

                    if cells_processed > self.MAX_CELLS:
                        raise ExcelConversionError(
                            "Workbook exceeds the supported cell limit."
                        )

                    values = [
                        self._safe_csv_value(cell.value, cell.data_type)
                        for cell in row
                    ]
                    writer.writerow(values)

            workbook.close()
            workbook = None

            if not temporary.is_file():
                raise ExcelConversionError("CSV output was not created.")

            self._publish_without_overwrite(temporary, destination)

            return ExcelConversionResult(
                source_path=source,
                output_path=destination,
                rows_processed=rows_processed,
            )

        except ExcelConversionError:
            raise
        except (OSError, ValueError, TypeError, zipfile.BadZipFile) as exc:
            raise ExcelConversionError(
                f"XLSX to CSV conversion failed: {exc}"
            ) from exc
        finally:
            if workbook is not None:
                workbook.close()
            temporary.unlink(missing_ok=True)

    def validate_xlsx(self, source_path: str | Path) -> None:
        source = Path(source_path)

        if not source.is_file():
            raise ExcelConversionError("XLSX source file does not exist.")

        if source.suffix.lower() != ".xlsx":
            raise ExcelConversionError("Expected an .xlsx file.")

        size = source.stat().st_size
        if size <= 0:
            raise ExcelConversionError("XLSX file is empty.")

        if size > self.MAX_XLSX_SIZE:
            raise ExcelConversionError(
                "XLSX file exceeds the 25 MiB validation limit."
            )

        try:
            with zipfile.ZipFile(source, "r") as archive:
                members = archive.infolist()

                if len(members) > self.MAX_XLSX_MEMBERS:
                    raise ExcelConversionError(
                        "XLSX contains too many ZIP members."
                    )

                names: set[str] = set()
                total_uncompressed = 0

                for member in members:
                    name = member.filename
                    normalized = name.replace("\\", "/")
                    path = PurePosixPath(normalized)

                    if (
                        path.is_absolute()
                        or ".." in path.parts
                        or normalized.startswith("/")
                        or (len(normalized) >= 2 and normalized[1] == ":")
                        or "\x00" in name
                    ):
                        raise ExcelConversionError(
                            "XLSX contains an unsafe ZIP member path."
                        )

                    if member.flag_bits & 0x1:
                        raise ExcelConversionError(
                            "Encrypted XLSX ZIP members are not supported."
                        )

                    if name in names:
                        raise ExcelConversionError(
                            "XLSX contains duplicate ZIP member names."
                        )

                    names.add(name)
                    total_uncompressed += member.file_size

                    if total_uncompressed > self.MAX_XLSX_UNCOMPRESSED:
                        raise ExcelConversionError(
                            "XLSX uncompressed size exceeds 100 MiB."
                        )

                    if member.file_size > 0:
                        if member.compress_size == 0:
                            raise ExcelConversionError(
                                "XLSX contains an invalid compression entry."
                            )

                        ratio = member.file_size / member.compress_size
                        if ratio > self.MAX_COMPRESSION_RATIO:
                            raise ExcelConversionError(
                                "XLSX compression ratio exceeds the safety limit."
                            )

                missing = self.REQUIRED_XLSX_MEMBERS - names
                if missing:
                    raise ExcelConversionError(
                        "XLSX package is missing required workbook files."
                    )

                corrupt_member = archive.testzip()
                if corrupt_member is not None:
                    raise ExcelConversionError(
                        f"XLSX ZIP CRC validation failed: {corrupt_member}"
                    )

        except zipfile.BadZipFile as exc:
            raise ExcelConversionError(
                "File is not a valid XLSX ZIP package."
            ) from exc

        try:
            workbook = load_workbook(
                source,
                read_only=True,
                data_only=False,
                keep_links=False,
            )
            try:
                if not workbook.sheetnames:
                    raise ExcelConversionError(
                        "XLSX workbook contains no worksheets."
                    )
            finally:
                workbook.close()
        except ExcelConversionError:
            raise
        except Exception as exc:
            raise ExcelConversionError(
                f"XLSX workbook structure is invalid: {exc}"
            ) from exc

    @staticmethod
    def _detect_delimiter(sample: str) -> str:
        if not sample:
            return ","

        try:
            dialect = csv.Sniffer().sniff(
                sample, delimiters=",;\t|"
            )
            return dialect.delimiter
        except csv.Error:
            return ","

    @staticmethod
    def _safe_csv_value(value: Any, data_type: str) -> str:
        if value is None:
            return ""

        if data_type == "f":
            text = str(value)
        elif hasattr(value, "isoformat"):
            text = value.isoformat()
        else:
            text = str(value)

        # Neutralize formula-like values and control characters that can
        # trigger spreadsheet formula execution when the CSV is opened.
        stripped = text.lstrip()
        if (
            text.startswith(("\t", "\r", "\n"))
            or stripped.startswith(("=", "+", "-", "@"))
        ):
            return "'" + text

        return text

    @staticmethod
    def _validate_paths(
        source_path: str | Path,
        destination_path: str | Path,
        source_suffix: str,
        destination_suffix: str,
    ) -> tuple[Path, Path]:
        source = Path(source_path)
        destination = Path(destination_path)

        if not source.is_file():
            raise ExcelConversionError("Source file does not exist.")

        if source.suffix.lower() != source_suffix:
            raise ExcelConversionError(
                f"Expected a {source_suffix} source file."
            )

        if destination.suffix.lower() != destination_suffix:
            raise ExcelConversionError(
                f"Expected a {destination_suffix} destination file."
            )

        try:
            if source.resolve() == destination.resolve():
                raise ExcelConversionError(
                    "Source and destination must be different files."
                )
        except OSError as exc:
            raise ExcelConversionError(
                f"Unable to resolve conversion paths: {exc}"
            ) from exc

        if not destination.parent.is_dir():
            raise ExcelConversionError(
                "Destination directory does not exist."
            )

        if destination.exists():
            raise ExcelConversionError(
                "Destination already exists; overwrite is not allowed."
            )

        return source, destination

    @staticmethod
    def _temporary_path(destination: Path, suffix: str) -> Path:
        descriptor, name = tempfile.mkstemp(
            prefix=".excel-convert-",
            suffix=suffix,
            dir=destination.parent,
        )
        os.close(descriptor)
        return Path(name)

    @staticmethod
    def _publish_without_overwrite(
        temporary: Path, destination: Path
    ) -> None:
        try:
            os.link(temporary, destination)
        except FileExistsError as exc:
            raise ExcelConversionError(
                "Destination already exists; overwrite is not allowed."
            ) from exc
        except OSError as exc:
            raise ExcelConversionError(
                f"Unable to publish conversion output safely: {exc}"
            ) from exc

    def _verify_generated_xlsx(self, path: Path) -> None:
        self.validate_xlsx(path)



