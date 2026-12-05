import json
from pathlib import Path
from .models import ProgramRequirement

VALID_STATES = frozenset('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split())

def load_version_table() -> dict:
    return json.loads(Path(__file__).with_name('version_table.json').read_text(encoding='utf-8'))

def parse_version_tuple(text: str) -> tuple[int, int]:
    parts = text.removeprefix('v').removeprefix('.').split('.')
    def component(digits: str) -> int:
        value = 0
        for start in range(0, len(digits), 9):
            chunk = digits[start:start + 9]
            value = value * (10 ** len(chunk)) + int(chunk)
        return value
    return (component(parts[0]), component(parts[1]) if len(parts) > 1 else 0)

def build_lookup(table: dict | None = None) -> dict:
    from .parsers import parse_program
    result = {}
    for year, groups in (table or load_version_table())['years'].items():
        for group in groups:
            for state in group['states']:
                for kind in ('single', 'manufactured', 'multifamily'):
                    requirements = []
                    for text in group[kind]:
                        parsed = parse_program(text)
                        if parsed is None:
                            raise ValueError(f'Invalid table entry: {text}')
                        requirements.append(ProgramRequirement(parsed.family, parsed.region, parsed.version))
                    result[(int(year), state, kind)] = requirements
    return result
