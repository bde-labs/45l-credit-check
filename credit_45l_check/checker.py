from datetime import date
from decimal import Decimal, localcontext
from .models import CheckResult, Finding, HomeRow, TotalsData, format_decimal
from .parsers import parse_program
from .table import build_lookup

LINE_RATES = {1: Decimal(2500), 2: Decimal(5000), 3: Decimal(2500), 4: Decimal(5000), 5: Decimal(500), 6: Decimal(1000)}

def format_int(value: int) -> str:
    return format(Decimal(value), '.0f')

def exact_product(count: int, rate: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = len(Decimal(count).as_tuple().digits) + len(rate.as_tuple().digits)
        return count * rate

def exact_sum(values: list[Decimal]) -> Decimal:
    # Include room for fractional digits and the carry from adding all values.
    precision = max(value.adjusted() for value in values) - min(value.as_tuple().exponent for value in values) + len(str(len(values))) + 1
    with localcontext() as context:
        context.prec = max(1, precision)
        return sum(values, Decimal(0))

def derive_line(home: HomeRow) -> int | None:
    if home.type != 'multifamily':
        return 2 if home.doe else 1
    if home.prevailing_wage == 'na':
        return None
    return (4 if home.doe else 3) if home.prevailing_wage == 'yes' else (6 if home.doe else 5)

def check_worksheet(homes: list[HomeRow], totals: TotalsData | None = None, homes_file: str = 'HOMES.csv', totals_file: str | None = None) -> CheckResult:
    findings = []
    counts = {k: 0 for k in LINE_RATES}
    lookup = build_lookup()
    def add(file, line, check, severity, code, message):
        findings.append(Finding(file, line, check, severity, code, message))
    add(homes_file, 1, 'acquisition-window', 'info', 'window-notice', "Section 45L applies to homes acquired from 2023-01-01 through 2026-06-30 (26 U.S.C. 45L(h), Pub. L. 119-21); IRS Notice 2023-65 still contains stale 'before January 1, 2033' wording.")
    for h in homes:
        def emit(check, severity, code, message):
            add(homes_file, h.line, check, severity, code, f'{h.home_id}: {message}')
        if h.acquired > date(2026, 6, 30):
            emit('acquisition-window', 'error', 'acquired-after-cutoff', f'acquired {h.acquired} is after 2026-06-30 (not applicable to a home acquired after June 30, 2026)')
        if h.acquired < date(2023, 1, 1):
            emit('acquisition-window', 'error', 'acquired-before-window', f'acquired {h.acquired} is before 2023-01-01')
        if h.certified_on > h.acquired:
            emit('acquisition-window', 'error', 'certified-after-acquisition', f'certified_on {h.certified_on} is after acquired {h.acquired} (certification must precede acquisition)')
        program = parse_program(h.program)
        if program is None:
            emit('program-version', 'warn', 'program-unparseable', f'cannot parse ENERGY STAR program {h.program!r}')
        elif 2023 <= h.acquired.year <= 2026:
            reqs = lookup[(h.acquired.year, h.state, h.type)]
            if not any(program.family == r.family and program.region == r.region and program.version >= r.min_version for r in reqs):
                alternatives = ' or '.join(r.display() for r in reqs)
                emit('program-version', 'error', 'program-version-mismatch', f'{h.program.strip(" ")} does not meet {h.state} {h.acquired.year} {h.type} requirement ({alternatives})')
        line = derive_line(h)
        if line is None:
            emit('amount-grid', 'error', 'multifamily-prevailing-wage-missing', "multifamily home requires prevailing_wage 'yes' or 'no', not 'na'")
        else:
            counts[line] += 1
            if h.type != 'multifamily' and h.prevailing_wage == 'yes':
                emit('amount-grid', 'warn', 'prevailing-wage-ignored', 'prevailing_wage is ignored for single or manufactured homes')
            if h.stated_line is not None and h.stated_line != line:
                emit('amount-grid', 'error', 'stated-line-mismatch', f'stated_line {h.stated_line} differs from derived line {line} (${format_decimal(LINE_RATES[line])})')
    if totals is not None:
        def math(code, message, severity='error'):
            add(totals_file or 'TOTALS.json', 1, 'form-8908-math', severity, code, message)
        for key in ('item_a', 'item_b', 'item_c'):
            if getattr(totals, key) != 'yes':
                math(key.replace('_', '-') + '-no', f"{key} is 'no'; must be 'yes' or cannot claim the credit")
        for k in LINE_RATES:
            n, amount, rate = totals.counts[k], totals.amounts[k], LINE_RATES[k]
            if n != counts[k]:
                math('line-count-mismatch', f'line {k}a stated count {format_int(n)} differs from derived CSV count {counts[k]}')
            expected = exact_product(n, rate)
            if amount != expected:
                math('line-amount-mismatch', f'line {k}b stated ${format_decimal(amount)} differs from {format_int(n)} x ${format_decimal(rate)} = ${format_decimal(expected)}')
        expected8 = exact_sum([*totals.amounts.values(), totals.line_7])
        if totals.line_8 != expected8:
            math('line-8-mismatch', f'line 8 stated ${format_decimal(totals.line_8)} differs from 1b..6b + 7 = ${format_decimal(expected8)}')
        expected_e = sum(totals.counts.values())
        if totals.item_e != expected_e:
            math('item-e-mismatch', f'Item E stated {format_int(totals.item_e)} differs from sum(1a..6a) = {format_int(expected_e)}')
        n = max(len(homes), expected_e)
        if n > 20:
            math('part-iii-first-20', f'worksheet has {format_int(n)} homes (Part III lists the first 20 homes)', 'info')
    elif len(homes) > 20:
        add(homes_file, 1, 'form-8908-math', 'info', 'part-iii-first-20', f'worksheet has {len(homes)} homes (Part III lists the first 20 homes)')
    amounts = {k: exact_product(counts[k], rate) for k, rate in LINE_RATES.items()}
    return CheckResult(homes_file, totals_file, len(homes), counts, amounts, exact_sum(list(amounts.values())), findings)
