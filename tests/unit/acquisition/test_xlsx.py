import io
import socket
import warnings
import zipfile
from xml.sax.saxutils import escape

import pytest

from bizdar.discovery.preview import PreviewError, decode_document, parse_preview

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"


def package(rows=None, *, sheet_xml=None, extra=None, override=None):
    if rows is None:
        rows = [["business_name", "business_id", "country"], ["Synthetic Ltd", "0009", "CA"]]
    if sheet_xml is None:
        xml_rows = []
        for n, row in enumerate(rows, 1):
            cells = []
            for i, value in enumerate(row):
                col = chr(ord("A") + i)
                if value is None:
                    continue
                if isinstance(value, str):
                    body = '<is><t xml:space="preserve">' + escape(value) + "</t></is>"
                    typ = ' t="inlineStr"'
                else:
                    body, typ = (
                        f"<v>{int(value) if isinstance(value, bool) else value}</v>",
                        ' t="b"' if isinstance(value, bool) else "",
                    )
                cells.append(f'<c r="{col}{n}"{typ}>{body}</c>')
            xml_rows.append(f'<row r="{n}">' + "".join(cells) + "</row>")
        sheet_xml = (
            f'<worksheet xmlns="{MAIN}"><sheetData>'
            + "".join(xml_rows)
            + "</sheetData></worksheet>"
        )
    files = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/></Types>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets>'
            '<sheet name="Synthetic" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{RELS}"><Relationship Id="rId1" '
            f'Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet_xml,
    }
    files.update(extra or {})
    files.update(override or {})
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            # Hash-based sampling needs fixture bytes independent of wall-clock ZIP timestamps.
            archive.writestr(zipfile.ZipInfo(name), body, compress_type=zipfile.ZIP_DEFLATED)
    return result.getvalue()


def test_xlsx_static_rows_preserve_strings_exact_numbers_and_sampling():
    rows = [["Business\nName", "business_id", "country", "optional"]]
    rows += [[f"Synthetic firm {i}", f"{i:06}", "CA", None] for i in range(1000)]
    data = package(rows)
    preview = parse_preview(data, fmt="xlsx", sample_size=20)
    assert preview == parse_preview(data, fmt="xlsx", sample_size=20)
    assert preview.rows_scanned == 1000
    assert preview.text_encoding == "xlsx-xml"
    assert any(row.ordinal > 800 for row in preview.sample)
    assert "Business Name" in preview.sample[0].values
    assert len(preview.sample[0].values["business_id"]) == 6
    assert preview.sample[0].values["optional"] is None
    _, decoded = decode_document(data, fmt="xlsx")
    assert len(decoded) == 1000 and decoded[-1].values["business_id"] == "000999"
    data = package([["number", "flag"], [9007199254740993, True]])
    preview = parse_preview(data, fmt="xlsx")
    assert preview.sample[0].values == {"number": 9007199254740993, "flag": True}


def test_xlsx_shared_strings_and_external_connections_never_make_network_calls(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("workbook attempted network access")

    monkeypatch.setattr(socket, "socket", deny)
    sheet = (
        f'<worksheet xmlns="{MAIN}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c></row></sheetData></worksheet>'
    )
    data = package(
        sheet_xml=sheet,
        extra={
            "xl/sharedStrings.xml": (
                f'<sst xmlns="{MAIN}"><si><t>business_name</t></si>'
                "<si><r><t>Synthetic </t></r><r><t>Ltd</t></r></si></sst>"
            ),
            "xl/connections.xml": '<connections url="http://169.254.169.254/private"/>',
            "xl/externalLinks/externalLink1.xml": '<externalBook href="http://127.0.0.1/private"/>',
        },
    )
    assert parse_preview(data, fmt="xlsx").sample[0].values == {"business_name": "Synthetic Ltd"}


@pytest.mark.parametrize(
    "attack",
    [
        "zip_path",
        "macros",
        "embedded",
        "oversized_part",
        "too_many_parts",
        "formula",
        "external_sheet",
        "multiple_sheets",
        "hidden",
        "doctype",
        "malformed_xml",
        "depth",
        "shared_index",
        "duplicate_cell",
        "duplicate_relationship",
        "bad_number",
        "error_cell",
        "extra_column",
        "merged",
        "duplicate_value",
        "missing_workbook",
        "duplicate_header",
        "identical_header",
        "oversized_cell",
        "row_limit",
        "spoofed_namespace",
        "unknown_format",
    ],
)
def test_xlsx_malformed_unsupported_or_excessive_sources_never_yield_partial_rows(attack):
    extra, override = {}, {}
    data = package()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts = {name: archive.read(name).decode() for name in archive.namelist()}
    sheet = parts["xl/worksheets/sheet1.xml"]
    if attack == "zip_path":
        extra["../outside"] = "escape"
    elif attack == "macros":
        extra["xl/vbaProject.bin"] = b"not executed"
    elif attack == "embedded":
        extra["xl/embeddings/oleObject1.bin"] = b"not opened"
    elif attack == "oversized_part":
        extra["bomb.xml"] = "a" * ((16 << 20) + 1)
    elif attack == "too_many_parts":
        extra.update({f"extra/{i}": "x" for i in range(129)})
    elif attack == "formula":
        sheet = sheet.replace("<is><t", "<f>WEBSERVICE(&quot;http://127.0.0.1&quot;)</f><is><t", 1)
    elif attack == "external_sheet":
        override["xl/_rels/workbook.xml.rels"] = parts["xl/_rels/workbook.xml.rels"].replace(
            'Target="worksheets/sheet1.xml"',
            'Target="http://127.0.0.1/private" TargetMode="External"',
        )
    elif attack == "multiple_sheets":
        override["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(
            "</sheets>", '<sheet name="Other" r:id="rId2"/></sheets>'
        )
    elif attack == "hidden":
        override["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(
            'name="Synthetic"', 'name="Synthetic" state="hidden"'
        )
    elif attack == "doctype":
        sheet = '<!DOCTYPE worksheet [<!ENTITY x "expanded">]>' + sheet
    elif attack == "malformed_xml":
        sheet = sheet[:-10]
    elif attack == "depth":
        sheet = sheet.replace("<sheetData>", "<sheetData>" + "<nested>" * 40)
    elif attack == "shared_index":
        sheet = sheet.replace(
            't="inlineStr"><is><t xml:space="preserve">Synthetic Ltd</t></is>', 't="s"><v>99999</v>'
        )
    elif attack == "duplicate_cell":
        sheet = sheet.replace("</row>", '<c r="A1" t="n"><v>9</v></c></row>', 1)
    elif attack == "duplicate_relationship":
        override["xl/_rels/workbook.xml.rels"] = parts["xl/_rels/workbook.xml.rels"].replace(
            "</Relationships>",
            f'<Relationship Id="rId1" Type="{OFFICE}/worksheet" '
            'Target="other.xml"/></Relationships>',
        )
    elif attack == "bad_number":
        sheet = sheet.replace(
            't="inlineStr"><is><t xml:space="preserve">Synthetic Ltd</t></is>', "><v>1e999</v>"
        )
    elif attack == "error_cell":
        sheet = sheet.replace(
            't="inlineStr"><is><t xml:space="preserve">Synthetic Ltd</t></is>', 't="e"><v>#REF!</v>'
        )
    elif attack == "extra_column":
        sheet = sheet.replace("</sheetData>", '<row r="3"><c r="D3"><v>7</v></c></row></sheetData>')
    elif attack == "merged":
        sheet = sheet.replace("</worksheet>", "<mergeCells/></worksheet>")
    elif attack == "duplicate_value":
        sheet = sheet.replace("</c>", "<v>other</v><v>conflict</v></c>", 1)
    elif attack == "missing_workbook":
        override["xl/workbook.xml"] = "<not-a-workbook/>"
    elif attack == "duplicate_header":
        data = package([["Name", "name"], ["Synthetic", "Other"]])
    elif attack == "identical_header":
        data = package([["name", "name"], ["Synthetic", "Other"]])
    elif attack == "oversized_cell":
        data = package([["name"], ["x" * 4097]])
    elif attack == "row_limit":
        sheet = sheet.replace('r="2"', 'r="10002"').replace('r="A2"', 'r="A10002"')
    elif attack == "spoofed_namespace":
        sheet = sheet.replace(MAIN, "https://evil.example/main")
    elif attack == "unknown_format":
        override["[Content_Types].xml"] = "<not-content-types/>"
    if attack not in {"duplicate_header", "identical_header", "oversized_cell"}:
        override["xl/worksheets/sheet1.xml"] = sheet
        data = package(extra=extra, override=override)
    with pytest.raises(PreviewError):
        parse_preview(data, fmt="xlsx")


def test_xlsx_duplicate_zip_members_rejected():
    result = io.BytesIO(package())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(result, "a") as archive:
            archive.writestr("xl/workbook.xml", "<conflict/>")
    with pytest.raises(PreviewError, match="duplicate_package"):
        parse_preview(result.getvalue(), fmt="xlsx")


def test_xlsx_unused_part_crc_is_validated_before_accepting_rows():
    data = package(extra={"ignored.bin": b"unused-payload"})
    # Corrupt the central-directory CRC of an unused part without touching the
    # worksheet. A reader that validates only selected XML would accept it.
    raw = bytearray(data)
    offset = 0
    while True:
        offset = raw.find(b"PK\x01\x02", offset)
        assert offset >= 0
        length = int.from_bytes(raw[offset + 28 : offset + 30], "little")
        if raw[offset + 46 : offset + 46 + length] == b"ignored.bin":
            raw[offset + 16] ^= 1
            break
        offset += 4
    with pytest.raises(PreviewError, match="malformed_or_incomplete_package"):
        parse_preview(bytes(raw), fmt="xlsx")


def test_xlsx_empty_styled_trailing_cells_do_not_expand_table_schema():
    original = package()
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    sheet = sheet.replace("</row>", '<c r="D1" s="1"/></row>', 1)
    sheet = sheet.replace("</sheetData>", '<row r="3"><c r="D3" s="1"/></row></sheetData>')
    preview = parse_preview(package(sheet_xml=sheet), fmt="xlsx")
    assert len(preview.columns) == 3
    assert preview.rows_scanned == 2
    assert preview.sample[-1].values == dict.fromkeys(["business_name", "business_id", "country"])
