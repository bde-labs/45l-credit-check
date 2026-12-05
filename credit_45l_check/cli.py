import argparse
import json
import sys
from pathlib import Path
from .models import InputFormatError
from .parsers import decode_input_bytes, parse_homes_csv, parse_totals_json
from .checker import check_worksheet

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputFormatError(message)

class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise InputFormatError('duplicate --totals')
        setattr(namespace, self.dest, values)

def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog='credit_45l_check', allow_abbrev=False)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--totals', action=Once)
    parser.add_argument('homes')
    try:
        args = parser.parse_args(argv)
        homes = parse_homes_csv(decode_input_bytes(Path(args.homes).read_bytes()))
        totals = parse_totals_json(decode_input_bytes(Path(args.totals).read_bytes())) if args.totals is not None else None
        result = check_worksheet(homes, totals, args.homes, args.totals)
    except (InputFormatError, OSError) as exc:
        print(f'error: {str(exc).splitlines()[0]}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result.to_dict()))
    else:
        for finding in result.findings:
            print(finding.format_text())
        print(result.format_summary_line())
    return int(result.errors > 0)
