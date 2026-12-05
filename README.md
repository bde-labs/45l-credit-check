# 45l-credit-check

Check synthetic IRC section 45L home credit CSVs against acquisition windows, ENERGY STAR program versions, and Form 8908 worksheet math.

[![Checks](https://github.com/bde-labs/45l-credit-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/45l-credit-check/actions/workflows/checks.yml) ![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.12+, zero dependencies):

```sh
# Run without installing. Pass a local CSV (and optional totals JSON).
uvx --from git+https://github.com/bde-labs/45l-credit-check 45l-credit-check path/to/homes.csv --totals path/to/totals.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/45l-credit-check
45l-credit-check path/to/homes.csv --totals path/to/totals.json

# Or clone the repository and run the module on the bundled sample
git clone https://github.com/bde-labs/45l-credit-check.git && cd 45l-credit-check
python3 -B -m credit_45l_check samples/valid.csv --totals samples/valid-totals.json
python3 -B -m credit_45l_check --json samples/valid.csv
bash check
```

Example output for `samples/valid.csv --totals samples/valid-totals.json`:

```text
samples/valid.csv:1 acquisition-window info: Section 45L applies to homes acquired from 2023-01-01 through 2026-06-30 (26 U.S.C. 45L(h), Pub. L. 119-21); IRS Notice 2023-65 still contains stale 'before January 1, 2033' wording.
summary: homes=8 lines=1:3,2:1,3:1,4:1,5:1,6:1 total=$21500 errors=0 warnings=0 infos=1
```

## Scope and non-goals

This is an offline engineering demo for synthetic data, not tax advice. It is not a substitute for Form 8908 or a certifier. The credit ended for homes acquired after June 30, 2026. It checks the acquisition window, ENERGY STAR program versions, credit amounts, and selected Form 8908 worksheet arithmetic. It does not establish eligibility or verify certifications.

## Input and exit codes

The CSV header is `home_id,type,state,acquired,certified_on,program,doe,prevailing_wage,stated_line`. Dates use `YYYY-MM-DD`; home types are `single`, `manufactured`, or `multifamily`. State is an uppercase state or DC code. Program names use the family, region and version shown in the bundled table. DOE accepts `yes`, `no`, `DOE Zero Energy Ready Home`, `DOE Efficient New Homes`, `DOE ZERH`, or `ZERH`. Prevailing wage is `yes`, `no`, or `na`. Stated line is blank or 1 through 6. See the samples for the optional totals JSON format. Dollar amounts are nonnegative integers or decimal strings with up to two decimal places.

The bundled version table was fetched on 2026-11-28 from [ENERGY STAR](https://www.energystar.gov/about/federal-tax-credits/ss-45l-tax-credit-home-builders). Refresh it from that page, not from this repository. The checker never accesses the network. Findings are printed as text or JSON; exit status is 0 for no errors, 1 for rule errors, and 2 for invalid input.

## Contributing

Bug reports and synthetic fixtures are welcome. Open an [issue](https://github.com/bde-labs/45l-credit-check/issues) or start a [discussion](https://github.com/bde-labs/45l-credit-check/discussions). Run `bash check` from the repository root to verify all tests offline.
