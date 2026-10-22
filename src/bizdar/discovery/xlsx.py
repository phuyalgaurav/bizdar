"""Read stored cells from a bounded XLSX package without rendering or evaluation.

No member is extracted to disk. Relationships, hyperlinks, connection/query
parts, macros and formulas are never executed/refreshed. Only one visible data
worksheet is supported; ambiguous workbooks and formula cells are deferred.
"""

import io
import math
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAX_EXPANDED = 32 << 20
MAX_PART = 16 << 20


class WorkbookError(ValueError):
    pass


class _Tree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.elements = self.events = 0
        self.text_sizes = []

    def _event(self):
        self.events += 1
        if self.events > 2_000_000:
            raise WorkbookError("xml_event_limit")

    def start(self, name, attrs):
        self._event()
        self.depth += 1
        self.elements += 1
        if self.depth > 32 or self.elements > 600_000 or len(attrs) > 100:
            raise WorkbookError("xml_complexity_limit")
        self.text_sizes.append(0)
        return super().start(name, attrs)

    def end(self, name):
        self._event()
        result = super().end(name)
        self.depth -= 1
        self.text_sizes.pop()
        return result

    def data(self, value):
        self._event()
        if self.text_sizes:
            self.text_sizes[-1] += len(value)
            if self.text_sizes[-1] > 4096:
                raise WorkbookError("xml_text_limit")
        return super().data(value)

    def doctype(self, name, pubid, system):
        raise WorkbookError("doctype_unsupported")

    def pi(self, target, value):
        raise WorkbookError("processing_instruction_unsupported")


def _xml(data):
    try:
        return ET.fromstring(data, parser=ET.XMLParser(target=_Tree()))
    except ET.ParseError as error:
        raise WorkbookError("malformed_xml") from error


def _tag(local):
    return "{" + MAIN + "}" + local


def _text(element):
    if element is None:
        return ""
    parts = []
    for child in element:
        if child.tag == _tag("t"):
            parts.append(child.text or "")
        elif child.tag == _tag("r"):
            parts.extend(t.text or "" for t in child.findall(_tag("t")))
        else:
            raise WorkbookError("unsupported_rich_text")
    text = "".join(parts)
    if len(text) > 4096:
        raise WorkbookError("cell_text_limit")
    return text


def _target(base, value):
    if not value or any(c in value for c in ("\\", ":", "?", "#", "%", "\x00")):
        raise WorkbookError("unsafe_part_relationship")
    target = posixpath.normpath(posixpath.join(posixpath.dirname(base), value))
    if target.startswith("/"):
        target = target[1:]
    if target == ".." or target.startswith("../"):
        raise WorkbookError("escaping_part_relationship")
    return target


def workbook_rows(data):
    """Yield complete worksheet data rows; common preview limits apply again."""
    try:
        yield from _workbook_rows(data)
    except (
        zipfile.BadZipFile,
        KeyError,
        OSError,
        OverflowError,
        ValueError,
        RuntimeError,
        zlib.error,
        EOFError,
    ) as error:
        if isinstance(error, WorkbookError):
            raise
        raise WorkbookError("malformed_or_incomplete_package") from error


def _workbook_rows(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        if not 1 <= len(members) <= 128:
            raise WorkbookError("package_member_limit")
        names, expanded = set(), 0
        for member in members:
            name = member.filename
            if (
                name in names
                or len(name) > 250
                or name.startswith("/")
                or any(c in name for c in ("\\", ":", "\x00"))
                or ".." in name.split("/")
                or member.flag_bits & 1
                or member.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
            ):
                raise WorkbookError("unsafe_or_duplicate_package_member")
            if "vbaproject" in name.lower() or "/embeddings/" in name.lower():
                raise WorkbookError("macros_or_embedded_objects_unsupported")
            names.add(name)
            expanded += member.file_size
            if member.file_size > MAX_PART or expanded > MAX_EXPANDED:
                raise WorkbookError("expanded_package_limit")
        # Verify every member's bounded decompression and CRC before exposing
        # any row, including package parts that the cell reader does not use.
        contents = {}
        read_bytes = 0
        for member in members:
            with archive.open(member) as stream:
                content = stream.read(MAX_PART + 1)
            read_bytes += len(content)
            if len(content) > MAX_PART or read_bytes > MAX_EXPANDED:
                raise WorkbookError("expanded_read_limit")
            contents[member.filename] = content

        def read(name):
            return _xml(contents[name])

        types = read("[Content_Types].xml")
        if types.tag != "{http://schemas.openxmlformats.org/package/2006/content-types}Types":
            raise WorkbookError("invalid_content_types_namespace")
        if any(
            any(
                marker in e.get("ContentType", "").lower()
                for marker in ("macroenabled", "vbaproject", "oleobject")
            )
            for e in types
        ):
            raise WorkbookError("macro_workbook_unsupported")
        if not any(
            e.get("PartName") == "/xl/workbook.xml"
            and e.get("ContentType")
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
            for e in types
        ):
            raise WorkbookError("unsupported_workbook_type")
        workbook = read("xl/workbook.xml")
        if workbook.tag != _tag("workbook"):
            raise WorkbookError("unsupported_workbook_namespace")
        sheets = workbook.findall(_tag("sheets") + "/" + _tag("sheet"))
        if len(sheets) != 1 or sheets[0].get("state", "visible") != "visible":
            raise WorkbookError("ambiguous_or_hidden_worksheets")
        sheet_id = sheets[0].get("{" + OFFICE + "}id")
        rels = read("xl/_rels/workbook.xml.rels")
        if not sheet_id or rels.tag != "{" + RELS + "}Relationships":
            raise WorkbookError("invalid_workbook_relationships")
        ids = [e.get("Id") for e in rels]
        if any(not ident for ident in ids) or len(ids) != len(set(ids)):
            raise WorkbookError("duplicate_or_missing_relationship_id")
        targets = [
            rel.get("Target")
            for rel in rels
            if rel.tag == "{" + RELS + "}Relationship"
            and rel.get("Id") == sheet_id
            and rel.get("Type") == OFFICE + "/worksheet"
            and rel.get("TargetMode", "Internal") == "Internal"
        ]
        if len(targets) != 1:
            raise WorkbookError("invalid_worksheet_relationship")
        shared = []
        if "xl/sharedStrings.xml" in names:
            strings = read("xl/sharedStrings.xml")
            if strings.tag != _tag("sst"):
                raise WorkbookError("invalid_shared_strings")
            for item in strings:
                if item.tag != _tag("si") or len(shared) >= 200_000:
                    raise WorkbookError("shared_string_limit_or_shape")
                shared.append(_text(item))
        sheet = read(_target("xl/workbook.xml", targets[0]))
        if sheet.tag != _tag("worksheet"):
            raise WorkbookError("invalid_worksheet_namespace")
        if any(e.tag == _tag("f") for e in sheet.iter()):
            raise WorkbookError("formula_cells_unsupported")
        if sheet.find(_tag("mergeCells")) is not None:
            raise WorkbookError("merged_cells_unsupported")
        table = sheet.find(_tag("sheetData"))
        if table is None:
            raise WorkbookError("missing_sheet_data")
        headers, previous_row, cells = None, 0, 0
        for row_index, row in enumerate(table, start=1):
            if row.tag != _tag("row") or row_index > 10_001:
                raise WorkbookError("worksheet_row_limit_or_shape")
            number = int(row.get("r", str(previous_row + 1)))
            if number <= previous_row or number > 10_001:
                raise WorkbookError("invalid_or_excessive_row_reference")
            previous_row = number
            values, last = {}, -1
            for cell in row:
                match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", cell.get("r", ""))
                if cell.tag != _tag("c") or match is None or int(match[2]) != number:
                    raise WorkbookError("invalid_cell_reference")
                column = 0
                for char in match[1]:
                    column = column * 26 + ord(char) - ord("A") + 1
                column -= 1
                cells += 1
                if column <= last or column >= 100 or cells > 200_000:
                    raise WorkbookError("duplicate_or_excessive_cells")
                last = column
                if (
                    any(e.tag not in {_tag("v"), _tag("is")} for e in cell)
                    or len(cell.findall(_tag("v"))) > 1
                    or len(cell.findall(_tag("is"))) > 1
                ):
                    raise WorkbookError("ambiguous_cell_contents")
                kind, value = cell.get("t", "n"), cell.find(_tag("v"))
                if (
                    kind == "inlineStr"
                    and value is not None
                    or kind != "inlineStr"
                    and cell.find(_tag("is")) is not None
                ):
                    raise WorkbookError("conflicting_cell_representation")
                text = value.text if value is not None and value.text is not None else ""
                if kind == "s":
                    index = int(text)
                    if not 0 <= index < len(shared):
                        raise WorkbookError("invalid_shared_string_reference")
                    value = shared[index]
                elif kind == "inlineStr":
                    value = _text(cell.find(_tag("is")))
                elif kind in {"str", "d"}:
                    value = text
                elif kind == "b":
                    if text not in {"0", "1"}:
                        raise WorkbookError("invalid_boolean_cell")
                    value = text == "1"
                elif kind == "n":
                    if not text:
                        value = None
                    elif re.fullmatch(r"-?[0-9]+", text):
                        value = int(text)
                    else:
                        value = float(text)
                        if not math.isfinite(value):
                            raise WorkbookError("nonfinite_numeric_cell")
                else:
                    raise WorkbookError("error_or_unsupported_cell_type")
                # Excel may retain an empty styled cell beyond the data
                # range. It still consumes the physical cell budget/order, but
                # contributes no value or logical column to the table.
                if value is not None:
                    values[column] = value
            if headers is None:
                if not values:
                    raise WorkbookError("empty_header_row")
                headers = [values.get(i) for i in range(max(values) + 1)]
                if any(not isinstance(name, str) for name in headers):
                    raise WorkbookError("header_is_not_text")
                # Spreadsheet header wrapping is presentation, not a new field.
                headers = [" ".join(name.split()) for name in headers]
                if len(headers) != len(set(headers)):
                    raise WorkbookError("duplicate_header")
                continue
            if any(column >= len(headers) for column in values):
                raise WorkbookError("cells_outside_header")
            yield {name: values.get(i) for i, name in enumerate(headers)}
