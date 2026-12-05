from dataclasses import dataclass, asdict
from datetime import date
from decimal import Decimal

class InputFormatError(ValueError):
    pass

def format_decimal(value: Decimal) -> str:
    return format(value, '.0f') if value == value.to_integral_value() else format(value, '.2f')

@dataclass(frozen=True)
class ParsedProgram:
    family: str
    region: str
    version: tuple[int, int]

@dataclass(frozen=True)
class ProgramRequirement:
    family: str
    region: str
    min_version: tuple[int, int]

    def display(self) -> str:
        major, minor = self.min_version
        version = str(major) if minor == 0 else f'{major}.{minor}'
        region = '' if self.family == 'MH' and self.region == 'National' else f' {self.region}'
        return f'{self.family}{region} v{version}'

@dataclass(frozen=True)
class HomeRow:
    home_id: str
    type: str
    state: str
    acquired: date
    certified_on: date
    program: str
    doe: bool
    prevailing_wage: str
    stated_line: int | None
    line: int

@dataclass(frozen=True)
class TotalsData:
    item_a: str
    item_b: str
    item_c: str
    item_e: int
    counts: dict[int, int]
    amounts: dict[int, Decimal]
    line_7: Decimal
    line_8: Decimal

@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    check: str
    severity: str
    code: str
    message: str

    def format_text(self) -> str:
        return f'{self.file}:{self.line} {self.check} {self.severity}: {self.message}'

    def to_dict(self) -> dict:
        return asdict(self)

@dataclass(frozen=True)
class CheckResult:
    homes_file: str
    totals_file: str | None
    homes: int
    derived_counts: dict[int, int]
    derived_amounts: dict[int, Decimal]
    derived_total: Decimal
    findings: list[Finding]

    @property
    def errors(self) -> int:
        return sum(f.severity == 'error' for f in self.findings)

    @property
    def warnings(self) -> int:
        return sum(f.severity == 'warn' for f in self.findings)

    @property
    def infos(self) -> int:
        return sum(f.severity == 'info' for f in self.findings)

    def format_summary_line(self) -> str:
        counts = ','.join(f'{k}:{v}' for k, v in self.derived_counts.items())
        return f'summary: homes={self.homes} lines={counts} total=${format_decimal(self.derived_total)} errors={self.errors} warnings={self.warnings} infos={self.infos}'

    def to_dict(self) -> dict:
        return {'homes_file': self.homes_file, 'totals_file': self.totals_file, 'homes': self.homes,
                'derived_counts': {str(k): v for k, v in self.derived_counts.items()},
                'derived_amounts': {str(k): format_decimal(v) for k, v in self.derived_amounts.items()},
                'derived_total': format_decimal(self.derived_total), 'errors': self.errors,
                'warnings': self.warnings, 'infos': self.infos, 'findings': [f.to_dict() for f in self.findings]}
