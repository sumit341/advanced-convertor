import csv
import zipfile
from pathlib import Path

import pytest
from app.services.media_excel import (
    ExcelConversionAdapter,
    ExcelConversionError,
)
from openpyxl import Workbook, load_workbook


@pytest.fixture
def adapter() -> ExcelConversionAdapter:
    return ExcelConversionAdapter()


def write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerows(rows)


def test_csv_to_xlsx_preserves_leading_zeros_and_text(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "source.csv"
    destination = tmp_path / "result.xlsx"
    write_csv(
        source,
        [
            ["ID", "Name", "FormulaLike"],
            ["00123", "Sumit", "=1+1"],
            ["00007", "Example", "+SUM(A1:A2)"],
        ],
    )

    result = adapter.convert_csv_to_xlsx(source, destination)

    assert result.rows_processed == 3
    workbook = load_workbook(destination, data_only=False)
    try:
        sheet = workbook.active
        assert sheet["A2"].value == "00123"
        assert sheet["A2"].data_type != "n"
        assert sheet["C2"].value == "=1+1"
        assert sheet["C2"].data_type != "f"
        assert sheet["A3"].value == "00007"
        assert sheet["C3"].data_type != "f"
    finally:
        workbook.close()


def test_xlsx_to_csv_round_trip_and_formula_protection(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "source.xlsx"
    destination = tmp_path / "result.csv"

    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "ID"
    sheet["B1"] = "Value"
    sheet["C1"] = "Formula"
    sheet["A2"] = "00123"
    sheet["B2"] = "normal text"
    sheet["C2"] = "=1+1"
    workbook.save(source)
    workbook.close()

    result = adapter.convert_xlsx_to_csv(source, destination)

    assert result.rows_processed == 2
    with destination.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))

    assert rows[1][0] == "00123"
    assert rows[1][1] == "normal text"
    assert rows[1][2] == "'=1+1"


def test_csv_delimiter_detection_supports_semicolon(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "source.csv"
    destination = tmp_path / "result.xlsx"
    source.write_text("ID;Name\n00123;Sumit\n", encoding="utf-8")

    adapter.convert_csv_to_xlsx(source, destination)

    workbook = load_workbook(destination, data_only=False)
    try:
        sheet = workbook.active
        assert sheet["A2"].value == "00123"
        assert sheet["B2"].value == "Sumit"
    finally:
        workbook.close()


def test_xlsx_to_csv_rejects_multiple_sheets(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "multi.xlsx"
    destination = tmp_path / "result.csv"

    workbook = Workbook()
    workbook.active.title = "First"
    workbook.create_sheet("Second")
    workbook.save(source)
    workbook.close()

    with pytest.raises(ExcelConversionError, match="single-sheet"):
        adapter.convert_xlsx_to_csv(source, destination)

    assert not destination.exists()


def test_validate_xlsx_rejects_non_zip_file(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "invalid.xlsx"
    source.write_bytes(b"this is not an XLSX archive")

    with pytest.raises(ExcelConversionError, match="valid XLSX ZIP"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_zip_path_traversal(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "traversal.xlsx"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("../outside.txt", "unsafe")

    with pytest.raises(ExcelConversionError, match="unsafe ZIP member path"):
        adapter.validate_xlsx(source)


def test_csv_to_xlsx_never_overwrites_destination(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "source.csv"
    destination = tmp_path / "existing.xlsx"
    write_csv(source, [["ID"], ["00123"]])
    destination.write_bytes(b"preserve-existing-content")

    with pytest.raises(ExcelConversionError, match="already exists"):
        adapter.convert_csv_to_xlsx(source, destination)

    assert destination.read_bytes() == b"preserve-existing-content"


def test_xlsx_to_csv_never_overwrites_destination(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "source.xlsx"
    destination = tmp_path / "existing.csv"

    workbook = Workbook()
    workbook.active["A1"] = "hello"
    workbook.save(source)
    workbook.close()

    destination.write_bytes(b"preserve-existing-content")

    with pytest.raises(ExcelConversionError, match="already exists"):
        adapter.convert_xlsx_to_csv(source, destination)

    assert destination.read_bytes() == b"preserve-existing-content"


def test_csv_to_xlsx_rejects_invalid_utf8(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "invalid.csv"
    destination = tmp_path / "result.xlsx"
    source.write_bytes(b"ID,Name\n1,\xff")

    with pytest.raises(ExcelConversionError, match="CSV to XLSX conversion failed"):
        adapter.convert_csv_to_xlsx(source, destination)

    assert not destination.exists()


def test_csv_to_xlsx_rejects_empty_file(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "empty.csv"
    destination = tmp_path / "result.xlsx"
    source.write_bytes(b"")

    with pytest.raises(ExcelConversionError, match="empty"):
        adapter.convert_csv_to_xlsx(source, destination)

    assert not destination.exists()


def test_validate_xlsx_rejects_windows_drive_path(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "drive_path.xlsx"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("C:/outside.txt", "unsafe")

    with pytest.raises(ExcelConversionError, match="unsafe ZIP member path"):
        adapter.validate_xlsx(source)


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+SUM(A1:A2)",
        "-1+2",
        "@SUM(A1:A2)",
        " =1+1",
        "\t=1+1",
        "\r=1+1",
        "\n=1+1",
        "\tplain text",
    ],
)
def test_safe_csv_value_neutralizes_formula_prefixes_and_controls(
    value: str,
) -> None:
    result = ExcelConversionAdapter._safe_csv_value(value, "s")
    assert result == "'" + value


def test_safe_csv_value_preserves_ordinary_text() -> None:
    assert (
        ExcelConversionAdapter._safe_csv_value("ordinary text", "s")
        == "ordinary text"
    )


def test_validate_xlsx_rejects_duplicate_members(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "duplicate.xlsx"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")

    with pytest.raises(ExcelConversionError, match="duplicate ZIP member"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_encrypted_member(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "encrypted.xlsx"

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")

    data = bytearray(source.read_bytes())
    local_header = data.find(b"PK\x03\x04")
    central_header = data.find(b"PK\x01\x02")

    assert local_header >= 0
    assert central_header >= 0

    # Set the encrypted flag in both local and central ZIP headers.
    data[local_header + 6] |= 0x01
    data[central_header + 8] |= 0x01
    source.write_bytes(data)

    with pytest.raises(ExcelConversionError, match="Encrypted XLSX"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_corrupt_crc(
    adapter: ExcelConversionAdapter, tmp_path: Path
) -> None:
    source = tmp_path / "corrupt_crc.xlsx"

    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "A" * 100)

    with zipfile.ZipFile(source, "r") as archive:
        member = archive.getinfo("xl/workbook.xml")
        payload_offset = (
            member.header_offset
            + 30
            + len(member.filename.encode("utf-8"))
            + len(member.extra)
        )

    data = bytearray(source.read_bytes())
    data[payload_offset] ^= 0x01
    source.write_bytes(data)

    with pytest.raises(ExcelConversionError, match="CRC validation failed"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_excessive_member_count(
    adapter: ExcelConversionAdapter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "too_many_members.xlsx"
    monkeypatch.setattr(ExcelConversionAdapter, "MAX_XLSX_MEMBERS", 2)

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("extra.txt", "extra")

    with pytest.raises(ExcelConversionError, match="too many ZIP members"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_excessive_uncompressed_size(
    adapter: ExcelConversionAdapter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "too_large_uncompressed.xlsx"
    monkeypatch.setattr(
        ExcelConversionAdapter, "MAX_XLSX_UNCOMPRESSED", 5
    )

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")

    with pytest.raises(ExcelConversionError, match="uncompressed size"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_excessive_compression_ratio(
    adapter: ExcelConversionAdapter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "high_compression.xlsx"
    monkeypatch.setattr(ExcelConversionAdapter, "MAX_COMPRESSION_RATIO", 2)

    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "A" * 10_000)

    with pytest.raises(ExcelConversionError, match="compression ratio"):
        adapter.validate_xlsx(source)


def test_validate_xlsx_rejects_excessive_file_size(
    adapter: ExcelConversionAdapter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "too_large.xlsx"
    monkeypatch.setattr(ExcelConversionAdapter, "MAX_XLSX_SIZE", 10)

    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")

    with pytest.raises(ExcelConversionError, match="25 MiB"):
        adapter.validate_xlsx(source)
