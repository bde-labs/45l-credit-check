import contextlib
import io
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch

from credit_45l_check import (InputFormatError, check_worksheet, decode_input_bytes, load_version_table, parse_homes_csv, parse_program, parse_totals_json)
from credit_45l_check.cli import main
from credit_45l_check.table import VALID_STATES

EXPECTED_VALID = "samples/valid.csv:1 acquisition-window info: Section 45L applies to homes acquired from 2023-01-01 through 2026-06-30 (26 U.S.C. 45L(h), Pub. L. 119-21); IRS Notice 2023-65 still contains stale 'before January 1, 2033' wording.\nsummary: homes=8 lines=1:3,2:1,3:1,4:1,5:1,6:1 total=$21500 errors=0 warnings=0 infos=1\n"
EXPECTED_FAIL = "samples/fail.csv:1 acquisition-window info: Section 45L applies to homes acquired from 2023-01-01 through 2026-06-30 (26 U.S.C. 45L(h), Pub. L. 119-21); IRS Notice 2023-65 still contains stale 'before January 1, 2033' wording.\nsamples/fail.csv:2 acquisition-window error: F-001: acquired 2022-12-31 is before 2023-01-01\nsamples/fail.csv:3 acquisition-window error: F-002: acquired 2026-07-01 is after 2026-06-30 (not applicable to a home acquired after June 30, 2026)\nsamples/fail.csv:4 acquisition-window error: F-003: certified_on 2025-05-02 is after acquired 2025-05-01 (certification must precede acquisition)\nsamples/fail.csv:5 program-version error: F-004: SFNH National v3.1 does not meet TX 2025 single requirement (SFNH National v3.2)\nsamples/fail.csv:6 program-version error: F-005: SFNH California v3.3 does not meet CA 2026 single requirement (SFNH California v3.4)\nsamples/fail.csv:7 program-version error: F-006: SFNH Pacific v3 does not meet HI 2026 single requirement (SFNH Pacific v3.2)\nsamples/fail.csv:8 program-version error: F-007: MH v2 does not meet TX 2026 manufactured requirement (MH v3)\nsamples/fail.csv:9 amount-grid error: F-008: stated_line 2 differs from derived line 1 ($2500)\nsamples/fail.csv:10 amount-grid error: F-009: multifamily home requires prevailing_wage 'yes' or 'no', not 'na'\nsamples/fail-totals.json:1 form-8908-math error: item_c is 'no'; must be 'yes' or cannot claim the credit\nsamples/fail-totals.json:1 form-8908-math error: line 1b stated $19000 differs from 8 x $2500 = $20000\nsamples/fail-totals.json:1 form-8908-math error: line 5a stated count 1 differs from derived CSV count 0\nsamples/fail-totals.json:1 form-8908-math error: line 8 stated $19000 differs from 1b..6b + 7 = $19500\nsamples/fail-totals.json:1 form-8908-math error: Item E stated 7 differs from sum(1a..6a) = 9\nsummary: homes=9 lines=1:8,2:0,3:0,4:0,5:0,6:0 total=$20000 errors=14 warnings=0 infos=1\n"
HEADER = 'home_id,type,state,acquired,certified_on,program,doe,prevailing_wage,stated_line\n'
def row(ident='H', kind='single', state='TX', acquired='2025-03-01', certified='2025-02-01', program='SFNH National v3.2', doe='no', wage='na', stated=''):
    return ','.join((ident, kind, state, acquired, certified, program, doe, wage, stated)) + '\n'
def result(**kwargs):
    return check_worksheet(parse_homes_csv(HEADER + row(**kwargs)))
def codes(r):
    return [f.code for f in r.findings]
def totals():
    return json.loads(Path('samples/valid-totals.json').read_text())

class Tests(unittest.TestCase):
    def test_table_integrity_all_51_jurisdictions_and_self_parse(self):
        table = load_version_table()
        self.assertEqual(table['source_url'], 'https://www.energystar.gov/about/federal-tax-credits/ss-45l-tax-credit-home-builders')
        self.assertEqual(table['fetched_on'], '2026-11-28')
        self.assertEqual(set(table['years']), {'2023', '2024', '2025', '2026'})
        for groups in table['years'].values():
            states = [s for g in groups for s in g['states']]
            self.assertEqual(len(states), 51)
            self.assertEqual(set(states), VALID_STATES)
            for group in groups:
                for kind in ('single', 'manufactured', 'multifamily'):
                    self.assertTrue(group[kind])
                    self.assertTrue(all(parse_program(p) for p in group[kind]))

    def test_window_boundaries_and_certification(self):
        for day, error in [('2022-12-31', True), ('2023-01-01', False), ('2026-06-30', False), ('2026-07-01', True)]:
            r = result(acquired=day, certified='2022-01-01', program='unknown')
            self.assertEqual(bool(r.errors), error)
            self.assertEqual(codes(r).count('window-notice'), 1)
            self.assertIn('Notice 2023-65', r.findings[0].message)
            self.assertIn('2023-01-01', r.findings[0].message)
            self.assertIn('2026-06-30', r.findings[0].message)
        self.assertIn('certified-after-acquisition', codes(result(certified='2025-03-02')))
        self.assertNotIn('certified-after-acquisition', codes(result(certified='2025-03-01')))
        r = result(acquired='2026-07-01', certified='2026-07-02')
        self.assertEqual(r.errors, 2)
        self.assertIn('not applicable to a home acquired after June 30, 2026', r.findings[1].message)

    def test_program_version_state_year_matrix(self):
        cases = [('TX',2025,'SFNH National v3.1',False),('TX',2025,'SFNH National v3.2',True),('TX',2024,'SFNH National v3.2',True),('CA',2025,'SFNH California v3.3',True),('CA',2026,'SFNH California v3.3',False),('CA',2026,'SFNH California v3.4',True),('HI',2026,'SFNH Pacific v3',False),('HI',2026,'SFNH Pacific v3.2',True),('FL',2024,'SFNH Florida v3.1',True),('FL',2024,'SFNH Florida v.3.1',True),('FL',2024,'SFNH National v3.1',True),('FL',2025,'SFNH Florida v3.1',False),('FL',2025,'SFNH National v3.2',True),('WA',2023,'SFNH Oregon and Washington v3.2',True),('OR',2025,'SFNH Oregon and Washington v3.2',False),('WA',2026,'SFNH National v3.2',True)]
        for state, year, program, valid in cases:
            with self.subTest(state=state, year=year, program=program):
                r = result(state=state, acquired=f'{year}-03-01', certified='2022-01-01', program=program)
                self.assertEqual('program-version-mismatch' not in codes(r), valid)
        for year, program, valid in [(2025,'MH v2',True),(2025,'MH National v2',True),(2026,'MH v2',False),(2026,'MH v3',True)]:
            r=result(kind='manufactured',acquired=f'{year}-03-01',certified='2022-01-01',program=program)
            self.assertEqual('program-version-mismatch' not in codes(r),valid)
        for state in ('OR','WA'):
            for year in (2025,2026):
                for program, valid in (('SFNH Oregon and Washington v3.2', False), ('SFNH National v3.2', True)):
                    r = result(state=state, acquired=f'{year}-03-01', certified='2022-01-01', program=program)
                    self.assertEqual('program-version-mismatch' not in codes(r), valid)
                for program in ('MFNC Oregon and Washington v1.2','MFNC National v1.2'):
                    self.assertEqual(result(kind='multifamily',state=state,acquired=f'{year}-03-01',certified='2022-01-01',program=program,wage='yes').errors,0)

        self.assertEqual(result(kind='multifamily', acquired='2024-03-01', certified='2022-01-01', program='MFNC National v1.1', wage='yes').errors, 0)

    def test_program_parser_fail_closed_allowlist(self):
        for text in ('', 'SFNH v3.2', 'ENERGY STAR 3.2', 'SFNH National v0', 'SFNH National v03.1', 'SFNH National v3.2.1', 'SFNH National 3.2', 'MH v2\n'):
            self.assertIsNone(parse_program(text))
            if '\n' not in text:
                r = result(program=text)
                self.assertEqual(r.errors, 0)
                self.assertEqual([f.severity for f in r.findings if f.code == 'program-unparseable'], ['warn'])
        for program in ('SFNH National v3.3', 'MFNC National v3.2'):
            self.assertIn('program-version-mismatch', codes(result(state='CA',program=program)))
        r=result(acquired='2022-12-31',certified='2022-01-01',program='bad')
        self.assertIn('program-unparseable',codes(r)); self.assertNotIn('program-version-mismatch',codes(r))
        digits = '1' + '0' * 5000
        for version, expected in ((digits + '.1', (10 ** 5000, 1)), ('3.' + digits, (3, 10 ** 5000))):
            program = 'SFNH National v' + version
            self.assertEqual(parse_program(program).version, expected)
            self.assertEqual(result(program=program).errors, 0)
        long_program = 'X' * 140000
        long_res = result(program=long_program)
        self.assertEqual(long_res.errors, 0)
        self.assertEqual([f.severity for f in long_res.findings if f.code == 'program-unparseable'], ['warn'])

    def test_amount_grid_all_six_lines_and_doe_aliases(self):
        for kind, doe, wage, line in [('single','no','na',1),('manufactured','no','no',1),('single','yes','na',2),('single','DOE Zero Energy Ready Home','na',2),('single','DOE Efficient New Homes','na',2),('multifamily','no','yes',3),('multifamily','yes','yes',4),('multifamily','no','no',5),('multifamily','yes','no',6)]:
            r=result(kind=kind,doe=doe,wage=wage,program='bad')
            self.assertEqual(r.derived_counts[line],1)
            self.assertEqual(r.derived_amounts[line], Decimal({1:2500, 2:5000, 3:2500, 4:5000, 5:500, 6:1000}[line]))
        self.assertIn('stated-line-mismatch',codes(result(stated='2')))
        r=result(kind='multifamily',wage='na',stated='2')
        self.assertIn('multifamily-prevailing-wage-missing',codes(r)); self.assertNotIn('stated-line-mismatch',codes(r))
        for kind in ('single','manufactured'):
            self.assertIn('prevailing-wage-ignored',codes(result(kind=kind,wage='yes')))
            self.assertNotIn('prevailing-wage-ignored',codes(result(kind=kind,wage='no')))
            self.assertNotIn('prevailing-wage-ignored',codes(result(kind=kind,wage='na')))
        self.assertNotIn('stated-line-mismatch', codes(result(stated='')))

    def test_worked_70_home_totals_and_math_errors(self):
        specs=[('single','no','na',12),('single','yes','na',3),('multifamily','no','yes',8),('multifamily','yes','yes',2),('multifamily','no','no',40),('multifamily','yes','no',5)]
        rows=[]
        for kind,doe,wage,n in specs:
            for _ in range(n): rows.append(row(ident=f'H{len(rows)}',kind=kind,doe=doe,wage=wage,program='MFNC National v1.1' if kind=='multifamily' else 'SFNH National v3.2'))
        homes=parse_homes_csv(HEADER+''.join(rows))
        d={'item_a':'yes','item_b':'yes','item_c':'yes','item_e':70,'7':'1250','8':'101250'}
        for k,(count,amount) in enumerate(zip([12,3,8,2,40,5],[30000,15000,20000,10000,20000,5000]),1): d[f'{k}a']=count;d[f'{k}b']=str(amount)
        r=check_worksheet(homes,parse_totals_json(json.dumps(d)),'homes','totals')
        self.assertEqual((r.errors,r.infos),(0,2))
        for key,value,code in [('8','101000','line-8-mismatch'),('item_e',69,'item-e-mismatch'),('1a',11,'line-count-mismatch'),('1b','1','line-amount-mismatch'),('item_a','no','item-a-no'),('item_b','no','item-b-no'),('item_c','no','item-c-no')]:
            changed=deepcopy(d);changed[key]=value
            self.assertIn(code,codes(check_worksheet(homes,parse_totals_json(json.dumps(changed)))))
        note = next(f for f in r.findings if f.code == 'part-iii-first-20')
        self.assertIn('Part III lists the first 20 homes', note.message)
        note = next(f for f in check_worksheet(homes[:21], homes_file='homes').findings if f.code == 'part-iii-first-20')
        self.assertEqual((note.file, note.line), ('homes', 1))
        self.assertEqual(check_worksheet(parse_homes_csv(HEADER)).errors,0)

    def test_large_totals_are_exact(self):
        d = totals()
        d['item_e'] = 0
        for k in range(1, 7):
            d[f'{k}a'] = 0
            d[f'{k}b'] = '0'
        d['7'] = d['8'] = '10000000000000000000000000001'
        self.assertEqual(check_worksheet([], parse_totals_json(json.dumps(d))).errors, 0)
        d['1b'] = '0.01'
        d['8'] = '10000000000000000000000000001.01'
        self.assertNotIn('line-8-mismatch', codes(check_worksheet([], parse_totals_json(json.dumps(d)))))
        d['1a'] = 10000000000000000000000001
        d['1b'] = '25000000000000000000000002500'
        self.assertNotIn('line-amount-mismatch', codes(check_worksheet([], parse_totals_json(json.dumps(d)))))
        huge_int = '1' + '0' * 5000
        raw_huge = (
            '{"item_a":"yes","item_b":"yes","item_c":"yes","item_e":0,'
            '"1a":0,"1b":0,"2a":0,"2b":0,"3a":0,"3b":0,"4a":0,"4b":0,"5a":0,"5b":0,"6a":0,"6b":0,'
            f'"7":{huge_int},"8":{huge_int}}}'
        )
        self.assertEqual(check_worksheet([], parse_totals_json(raw_huge)).errors, 0)
        with self.assertRaises(InputFormatError):
            parse_totals_json('{"item_e":' + huge_int)

    def test_input_validation_exit_2_in_memory(self):
        for raw in (b'\xef\xbb\xbfabc',b'\xff',b'a\rb',b'\x00',b'\x07'):
            with self.assertRaises(InputFormatError): decode_input_bytes(raw)
        self.assertEqual(decode_input_bytes(b'a\r\nb'), 'a\nb')
        bad=['', 'wrong\n', HEADER+'a\tb\n', HEADER+'x\n', HEADER+row(ident='bad id'), HEADER+row()+row(), HEADER+row(kind='other'), HEADER+row(state='ZZ'), HEADER+row(state='PR'), HEADER+row(acquired='20250101'), HEADER+row(acquired='2025-W01-1'), HEADER+row(acquired='2025-02-30'), HEADER+row(doe='maybe'), HEADER+row(wage='maybe'), HEADER+row(stated='7'), HEADER+'"bad\n']
        for text in bad:
            with self.subTest(text=text), self.assertRaises(InputFormatError): parse_homes_csv(text)
        for text in ('{', '{"x":NaN}', '{"x":Infinity}', '{"x":1,"x":2}', '[]'):
            with self.assertRaises(InputFormatError): parse_totals_json(text)
        for key,value in [('item_a',True),('item_e',True),('1a',-1),('1b',1.2),('1b',-1),('1b','$100'),('extra',0)]:
            d=totals();d[key]=value
            with self.assertRaises(InputFormatError): parse_totals_json(json.dumps(d))
        d=totals();del d['8']
        with self.assertRaises(InputFormatError): parse_totals_json(json.dumps(d))

    def test_cli_samples_json_and_missing_options(self):
        def run(args):
            stdout, stderr=io.StringIO(),io.StringIO()
            with contextlib.redirect_stdout(stdout),contextlib.redirect_stderr(stderr): rc=main(args)
            return rc,stdout.getvalue(),stderr.getvalue()
        rc,out,err=run(['samples/valid.csv','--totals','samples/valid-totals.json'])
        self.assertEqual(out, EXPECTED_VALID)
        self.assertEqual(rc,0); self.assertEqual(out.splitlines()[-1], 'summary: homes=8 lines=1:3,2:1,3:1,4:1,5:1,6:1 total=$21500 errors=0 warnings=0 infos=1')
        rc,out,_=run(['--json','samples/valid.csv','--totals=samples/valid-totals.json'])
        self.assertEqual(rc,0)
        data = json.loads(out)
        self.assertEqual(set(data), {'homes_file', 'totals_file', 'homes', 'derived_counts', 'derived_amounts', 'derived_total', 'errors', 'warnings', 'infos', 'findings'})
        self.assertEqual((data['homes_file'], data['totals_file'], data['homes']), ('samples/valid.csv', 'samples/valid-totals.json', 8))
        self.assertEqual(data['derived_counts'], {'1': 3, '2': 1, '3': 1, '4': 1, '5': 1, '6': 1})
        self.assertEqual(data['derived_amounts'], {'1': '7500', '2': '5000', '3': '2500', '4': '5000', '5': '500', '6': '1000'})
        self.assertEqual((data['derived_total'], data['errors'], data['warnings'], data['infos']), ('21500', 0, 0, 1))
        self.assertEqual(set(data['findings'][0]), {'file', 'line', 'check', 'severity', 'code', 'message'})
        rc, out, _ = run(['samples/fail.csv','--totals','samples/fail-totals.json'])
        self.assertEqual(rc, 1); self.assertEqual(out, EXPECTED_FAIL)
        for args in ([],['--totals'],['--bogus'],['--js','samples/valid.csv'],['--tot','samples/valid.csv'],['samples/valid.csv','extra'],['missing'],['samples/valid.csv','--totals','a','--totals','b'],['tests/fixtures/bad_date.csv'],['tests/fixtures/unknown_state.csv']):
            rc,out,err=run(args); self.assertEqual(rc,2); self.assertEqual(out,''); self.assertTrue(err)
        p=subprocess.run([sys.executable,'-B','-m','credit_45l_check','samples/valid.csv','--totals','samples/valid-totals.json'],capture_output=True,text=True,check=False,env={'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertEqual(p.returncode,0)
        self.assertEqual(p.stdout, EXPECTED_VALID)
        self.assertEqual(p.stderr, '')
        self.assertEqual(run(['samples/fail.csv'])[0], 1)
        nested = ('[' * 10000 + '0' + ']' * 10000).encode()
        valid = Path('samples/valid.csv').read_bytes()
        with patch.object(Path, 'read_bytes', side_effect=[valid, nested]):
            rc, out, err = run(['--json', 'homes.csv', '--totals', 'totals.json'])
        self.assertEqual((rc, out), (2, ''))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn('malformed JSON', err)

if __name__ == '__main__': unittest.main()
