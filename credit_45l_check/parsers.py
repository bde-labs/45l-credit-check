import csv
import io
import json
import re
from datetime import date
from decimal import Decimal
from .models import InputFormatError, ParsedProgram, HomeRow, TotalsData
from .table import VALID_STATES, parse_version_tuple

CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
REGIONS = 'National|California|Pacific|Oregon and Washington|Florida'
PROGRAM = re.compile(rf'(?:(?P<family>SFNH|MFNC) (?P<region>{REGIONS})|(?P<mh>MH)(?: (?P<mhregion>{REGIONS}))?) v\.?(?P<major>[1-9][0-9]*)(?:\.(?P<minor>0|[1-9][0-9]*))?\Z', re.ASCII)
HEADER = 'home_id,type,state,acquired,certified_on,program,doe,prevailing_wage,stated_line'.split(',')

def validate_input_text(text: str) -> str:
    if text.startswith('\ufeff') or CONTROL.search(text):
        raise InputFormatError('BOM or disallowed control character')
    text = text.replace('\r\n', '\n')
    if '\r' in text:
        raise InputFormatError('bare carriage return')
    return text

def decode_input_bytes(data: bytes) -> str:
    try:
        return validate_input_text(data.decode('utf-8', errors='strict'))
    except UnicodeDecodeError as exc:
        raise InputFormatError('invalid UTF-8') from exc

def parse_program(text: str) -> ParsedProgram | None:
    if CONTROL.search(text) or any(c in text for c in '\t\n\r'):
        return None
    match = PROGRAM.fullmatch(text.strip(' '))
    if not match:
        return None
    version = match['major'] + ('.' + match['minor'] if match['minor'] else '')
    return ParsedProgram(match['family'] or 'MH', match['region'] or match['mhregion'] or 'National', parse_version_tuple(version))

def _parse_json_int(text: str) -> int:
    negative = text.startswith('-')
    digits = text[1:] if negative else text
    if len(digits) <= 4000:
        return int(text)
    value = 0
    for start in range(0, len(digits), 9):
        chunk = digits[start:start + 9]
        value = value * (10 ** len(chunk)) + int(chunk)
    return -value if negative else value


def parse_homes_csv(text: str) -> list[HomeRow]:
    text = validate_input_text(text)
    if '\t' in text:
        raise InputFormatError('tab in CSV')
    previous_limit = csv.field_size_limit()
    if len(text) + 1 > previous_limit:
        csv.field_size_limit(len(text) + 1)
    try:
        reader = csv.reader(io.StringIO(text, newline=''), strict=True)
        if next(reader, None) != HEADER:
            raise InputFormatError('invalid CSV header')
        homes, seen = [], set()
        for row in reader:
            line = reader.line_num
            if len(row) != 9:
                raise InputFormatError(f'line {line}: expected 9 fields')
            ident, kind, state, acquired, certified, program, doe, wage, stated = row
            ident = ident.strip(' ')
            if not re.fullmatch(r'[A-Za-z0-9._-]+', ident, re.ASCII) or ident in seen:
                raise InputFormatError(f'line {line}: invalid or duplicate home_id')
            seen.add(ident)
            if kind not in ('single', 'manufactured', 'multifamily') or state not in VALID_STATES:
                raise InputFormatError(f'line {line}: invalid type or state')
            dates = []
            for value in (acquired, certified):
                if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value, re.ASCII):
                    raise InputFormatError(f'line {line}: invalid date')
                try:
                    dates.append(date.fromisoformat(value))
                except ValueError as exc:
                    raise InputFormatError(f'line {line}: invalid date') from exc
            doe = doe.strip(' ').lower()
            if doe not in ('yes', 'doe zero energy ready home', 'doe efficient new homes', 'doe zerh', 'zerh', 'no') or wage not in ('yes', 'no', 'na') or stated not in ('', '1', '2', '3', '4', '5', '6'):
                raise InputFormatError(f'line {line}: invalid DOE, wage, or stated line')
            homes.append(HomeRow(ident, kind, state, *dates, program, doe != 'no', wage, int(stated) if stated else None, line))
        return homes
    except csv.Error as exc:
        raise InputFormatError('malformed CSV') from exc
    finally:
        csv.field_size_limit(previous_limit)

def _check_json_depth(text: str, max_depth: int = 64) -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in '{[':
            depth += 1
            if depth > max_depth:
                raise InputFormatError('malformed JSON')
        elif ch in '}]':
            depth -= 1


def parse_totals_json(text: str) -> TotalsData:
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise InputFormatError('duplicate JSON key')
            obj[key] = value
        return obj
    def constant(value):
        raise InputFormatError('invalid JSON constant')
    validated = validate_input_text(text)
    _check_json_depth(validated)
    try:
        data = json.loads(validated, object_pairs_hook=pairs, parse_constant=constant, parse_int=_parse_json_int)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise InputFormatError('malformed JSON') from exc
    keys = {'item_a', 'item_b', 'item_c', 'item_e', '7', '8'} | {f'{k}{suffix}' for k in range(1, 7) for suffix in 'ab'}
    if not isinstance(data, dict) or set(data) != keys:
        raise InputFormatError('invalid totals keys')
    if any(data[k] not in ('yes', 'no') or not isinstance(data[k], str) for k in ('item_a', 'item_b', 'item_c')):
        raise InputFormatError('invalid totals item')
    def count(key):
        value = data[key]
        if type(value) is not int or value < 0:
            raise InputFormatError(f'invalid count {key}')
        return value
    def amount(key):
        value = data[key]
        if type(value) is int and value >= 0:
            return Decimal(value)
        if isinstance(value, str) and re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?', value, re.ASCII):
            return Decimal(value)
        raise InputFormatError(f'invalid amount {key}')
    return TotalsData(data['item_a'], data['item_b'], data['item_c'], count('item_e'), {k: count(f'{k}a') for k in range(1, 7)}, {k: amount(f'{k}b') for k in range(1, 7)}, amount('7'), amount('8'))
