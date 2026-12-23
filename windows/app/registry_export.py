"""Export filtered correspondence to a native Excel workbook."""

import csv
from datetime import date, datetime, time
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile, TemporaryFile
from xml.dom.minidom import parseString
from zipfile import ZIP_DEFLATED, ZipFile

from core import MSK
from original_mail import remove_mobile_mail_footers, sender_identity
from review_set import REVISION_SEPARATOR


_DATE = 'dd.mm.yyyy'
_DATE_TIME = 'dd.mm.yyyy hh:mm'
REGISTRY_COLUMNS = (
    ('date', 'Дата МСК', 143, 22, _DATE_TIME),
    ('direction', 'Направление', 104, 17, None),
    ('project', 'Объект', 92, 17, None),
    ('outgoing_number', 'Исх. №', 108, 17, None),
    ('original_date', 'Дата оригинала', 123, 19, _DATE),
    ('organization', 'От кого', 186, 30, None),
    ('review_sets', 'Комплект РД', 198, 34, None),
    ('subject', 'Тема', 247, 49, None),
    ('summary', 'Суть', 262, 57, None),
)
# The desktop model and CSV use REGISTRY_COLUMNS. Excel has its own layout
# so dates, codes and revisions can be filtered independently.
_XLSX_COLUMNS = (
    ('date', 'Дата', 17),
    ('time', 'Время', 14),
    ('party', 'От кого / кому', 33),
    ('outgoing_number', 'Исх. №', 22),
    ('code', 'Шифр РД', 34),
    ('revision', 'Ревизия', 16),
    ('project', 'Объект', 17),
    ('subject', 'Тема', 49),
    ('direction', 'Направление', 19),
    ('original_date', 'Дата оригинала', 23),
    ('summary', 'Суть', 57),
)
_INVALID_XML_CHARACTERS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_EXCEL_TEXT_LIMIT = 32767
_SPREADSHEET_NAMESPACE = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def _excel_text(value):
    text = _INVALID_XML_CHARACTERS.sub('\ufffd', str(value))
    # Excel's limit counts UTF-16 units. Keep the end marker outside surrogate pairs.
    encoded = text.encode('utf-16-le')
    if len(encoded) > 2 * _EXCEL_TEXT_LIMIT:
        return encoded[:2 * (_EXCEL_TEXT_LIMIT - 1)].decode('utf-16-le', errors='ignore') + '…'
    return text


def _excel_date(value, *, timestamp):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value) if timestamp and len(value) > 10 else date.fromisoformat(value)
        if isinstance(parsed, datetime) and parsed.tzinfo is not None:
            parsed = parsed.astimezone(MSK).replace(tzinfo=None)
    except (OverflowError, TypeError, ValueError):
        return value
    return parsed if parsed.year >= 1900 else value


def registry_value(record, field):
    if field == 'organization':
        return sender_identity(record)
    value = record.get(field) or ''
    if field == 'review_sets' and isinstance(value, (list, tuple)):
        return ', '.join(value)
    if field == 'summary':
        return remove_mobile_mail_footers(value)
    return value


def _csv_text(value):
    value = str(value)
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


def write_registry_csv(path, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream, delimiter=';')
        writer.writerow([label for _, label, _, _, _ in REGISTRY_COLUMNS])
        for record in rows:
            writer.writerow([_csv_text(registry_value(record, field))
                             for field, _, _, _, _ in REGISTRY_COLUMNS])


def _excel_styles(xml):
    # Excel needs explicit flags to apply these styles to the cell formats.
    with parseString(xml) as document:
        formats = document.getElementsByTagNameNS(_SPREADSHEET_NAMESPACE, 'cellXfs')[0]
        for style in formats.getElementsByTagNameNS(_SPREADSHEET_NAMESPACE, 'xf'):
            for identifier, flag in (('numFmtId', 'applyNumberFormat'),
                                     ('fillId', 'applyFill'), ('fontId', 'applyFont')):
                if style.getAttribute(identifier) not in ('', '0'):
                    style.setAttribute(flag, '1')
        return document.toxml(encoding='utf-8')


def _copy_with_excel_styles(source, output):
    with ZipFile(source) as original, ZipFile(output, 'w', compression=ZIP_DEFLATED) as corrected:
        for name in original.namelist():
            if name == 'xl/styles.xml':
                corrected.writestr(name, _excel_styles(original.read(name)))
            else:
                with original.open(name) as package_part, corrected.open(name, 'w') as output_part:
                    copyfileobj(package_part, output_part)


def _save_workbook(workbook, path):
    target = Path(path)
    temporary = None
    try:
        with TemporaryFile(dir=target.parent) as source:
            workbook.save(source)
            source.seek(0)
            with NamedTemporaryFile(prefix='.mailpilot-', suffix='.xlsx', dir=target.parent, delete=False) as output:
                temporary = Path(output.name)
                _copy_with_excel_styles(source, output)
        temporary.replace(target)
    finally:
        workbook.close()
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _excel_row(record):
    stamp = _excel_date(record.get('date'), timestamp=True)
    outgoing = record.get('direction') == 'Исходящее'
    labels = record.get('review_sets') or ()
    if isinstance(labels, str):
        labels = (labels,)
    codes, revisions = [], []
    for label in labels:
        code, _, revision = label.partition(REVISION_SEPARATOR)
        codes.append(code)
        revisions.append(revision)
    # Keep one row per letter. A missing revision must not shift later
    # revisions up to a different drawing. Entirely empty cells stay blank.
    return {
        'time': stamp.time() if isinstance(stamp, datetime) else None,
        'date': stamp.date() if isinstance(stamp, datetime) else stamp,
        'original_date': _excel_date(record.get('original_date'), timestamp=False),
        'party': registry_value(record, 'recipients' if outgoing else 'organization'),
        'code': '\n'.join(codes),
        'revision': '\n'.join(rev or '—' for rev in revisions) if any(revisions) else '',
        **{key: registry_value(record, key)
           for key in ('outgoing_number', 'project', 'direction', 'subject', 'summary')},
    }


def write_registry_xlsx(path, rows):
    """Write one row per letter, with native Moscow dates and times."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Реестр'
    sheet.freeze_panes = 'D2'
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 30

    header_font = Font(name='Calibri', size=11, bold=True, color='FFFFFFFF')
    header_fill = PatternFill('solid', fgColor='FF263B53')
    main_fill = PatternFill('solid', fgColor='FF096A68')
    header_alignment = Alignment(horizontal='left', vertical='center', wrap_text=True, indent=1)
    body_font = Font(name='Calibri', size=11, color='FF213348')
    striped_fill = PatternFill('solid', fgColor='FFF0F5FA')
    body_alignment = Alignment(horizontal='left', vertical='center', wrap_text=True, indent=1)
    detail_alignment = Alignment(horizontal='left', vertical='top', wrap_text=True, indent=1)
    date_alignment = Alignment(horizontal='left', vertical='center', indent=1)

    for column, (_, label, width) in enumerate(_XLSX_COLUMNS, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
        cell = sheet.cell(1, column, label)
        cell.font = header_font
        cell.fill = main_fill if column <= 6 else header_fill
        cell.alignment = header_alignment

    for row_number, record in enumerate(rows, 2):
        values = _excel_row(record)
        lines = 1 + values['code'].count('\n')
        for column, (key, _, width) in enumerate(_XLSX_COLUMNS, 1):
            cell = sheet.cell(row_number, column)
            value = values[key]
            cell.font = body_font
            if row_number % 2 == 0:
                cell.fill = striped_fill
            if isinstance(value, (date, time)):
                cell.value = value
                cell.number_format = 'hh:mm' if isinstance(value, time) else _DATE
                cell.alignment = date_alignment
            else:
                alignment = body_alignment
                if value is not None and value != '':
                    cell.value = _excel_text(value)
                    cell.data_type = 's'
                    if key == 'code':
                        # Prevent a wrapped code from offsetting the next revision.
                        longest = max(map(len, cell.value.split('\n')))
                        dimension = sheet.column_dimensions[cell.column_letter]
                        dimension.width = max(dimension.width, min(255, 4 + longest * 1.4))
                    elif key != 'revision' and ('\n' in cell.value or len(cell.value) > width - 4):
                        # Keep the first lines of a long message visible without
                        # turning a single row into a full page.
                        lines = max(lines, 2)
                        alignment = detail_alignment
                cell.number_format = '@'
                cell.alignment = alignment
        sheet.row_dimensions[row_number].height = min(409, 9 + 16 * lines)

    sheet.auto_filter.ref = f'A1:{get_column_letter(len(_XLSX_COLUMNS))}{sheet.max_row}'
    _save_workbook(workbook, path)
