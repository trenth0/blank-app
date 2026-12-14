"""Headless reproduction of the workspace dual-deal-sheet demonstration (synthetic).

    python examples/workspace_demo.py [--paths 200]

Runs exactly the services the Streamlit workspace uses: read the two synthetic deal sheets
(PDF and DOCX), OFFLINE DETERMINISTIC extraction (not AI), analyst review (bulk
confirmation of unambiguous values, one supplied value for the ambiguous commitment fee,
the maturity-shortfall treatment that the documents do not state), explicit acceptance of
execution conventions, acknowledgement of the unexecuted provisions, then one paired live
backend run, attribution and one path audit. Every number is printed from the backend.
Needs the dashboard extra (document readers).
"""
import argparse
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from workspace import deals, fmt, report, service                        # noqa: E402
from workspace.audit_view import differences                             # noqa: E402
from workspace.extraction import mapping, provider                       # noqa: E402
from workspace.state import WorkspaceSession                             # noqa: E402

SHEETS = REPO / 'examples' / 'deal_sheets'
ANALYST = 'demo analyst'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=200)
    args = ap.parse_args(argv)
    s = WorkspaceSession()                          # shared forecast: synthetic example
    s.settings.update(path_count=args.paths)
    ex = provider.OfflineDeterministicExtractor()
    print('1. Documents (offline deterministic extraction - NOT AI)')
    for side, name in (('A', 'deal_sheet_A.pdf'), ('B', 'deal_sheet_B.docx')):
        rec = s.ingest(side, name, (SHEETS / name).read_bytes(), ex)
        st = {}
        for p in rec['provisions']:
            st[p['state']] = st.get(p['state'], 0) + 1
        print(f'   {side}: {name} {rec["document_meta"]["file_type"]} '
              f'{rec["document_meta"]["segments"]} segments; proposals by state {st}')
    print('2. Analyst review')
    for side in 'AB':
        n = mapping.confirm_unambiguous(s.documents[side]['provisions'], ANALYST)
        print(f'   {side}: {n} unambiguous executable values confirmed as shown')
    fee = next(p for p in s.documents['B']['provisions'] if p['state'] == 'ambiguous')
    print(f'   B: ambiguous {fee["facility"]}.{fee["field"]} at {fee["location"]}: '
          f'"{fee["original_text"]}" -> analyst supplies 0.00375 (stated assumption)')
    mapping.supply(fee, 0.00375, ANALYST, 'utilisation-based grid; lowest tier assumed')
    s.apply_documents()
    for d in (s.deal_a, s.deal_b):
        d['structure']['maturity_shortfall_treatment'] = 'all_or_nothing'   # not in documents
    s.conventions = {c['key']: dict(value=c['value'], accepted_by=ANALYST,
                                    reason='reviewed for the demonstration')
                     for c in deals.convention_catalogue()}
    s.confirm_forecast(ANALYST)             # same borrower and closing date as the documents
    s.accept_timing('A', ANALYST)           # derived maturity dates / payment timing
    s.accept_timing('B', ANALYST)
    s.acknowledgements.update(unexecuted_provisions=True)
    info = sorted({x['provision'] for d in (s.deal_a, s.deal_b) for x in d['information_only']})
    print(f'   not executed (acknowledged, labelled): {", ".join(info)}')
    print('3. Pre-execution checklist')
    p = s.prepare()
    for c in p.checklist:
        print(f'   [{c["status"]}] {c["item"]}')
    print('   Contract differences A -> B:')
    for r in deals.term_differences(p.version_a, p.version_b):
        print(f'     {r["term"]}: {r["deal_a"]} -> {r["deal_b"]}')
    print(f'4. Live paired run ({args.paths} paths, both deals on one verified path set)')
    t0 = time.perf_counter()
    _, run = s.execute()
    print(f'   {time.perf_counter() - t0:.1f} s; status A {run.risk_a["status_counts"]}, '
          f'B {run.risk_b["status_counts"]}')
    for x in report.summary_rows(run):
        print(f'   {x["metric"]:58s} A {fmt.by_unit(x["deal_a"], x["unit"]):>9s}  '
              f'B {fmt.by_unit(x["deal_b"], x["unit"]):>9s}  '
              f'B-A {fmt.by_unit(x["difference"], x["difference_unit"], True):>10s}')
    rec = report.el_reconciliation(run.risk_a)
    print(f'   EL identity (A): {rec["pd"]:.4f} x {rec["conditional_ead"]:.4f} x '
          f'{rec["lgd_exposure_weighted"]:.4f} = {rec["product"]:.4f}; holds {rec["holds"]}')
    print('5. Attribution (accepted dated interface)')
    t0 = time.perf_counter()
    att = service.attribution(run)
    print(f'   status {att["status"]} ({att.get("evaluations")} evaluations, '
          f'{time.perf_counter() - t0:.1f} s)')
    if att['status'] == 'exact_shapley':
        for lvl in ('borrower', 'lender'):
            comps = att[lvl]['shapley']['value']['components']
            print(f'   {lvl} EL change {att[lvl]["total"]["estimate"]:+.4f} = ' + ' + '.join(
                f'{k} {v["estimate"]:+.4f}' for k, v in comps.items()))
    print('6. Path audit')
    cls = service.path_classes(run)
    pid = (cls['avoided_defaults'] or cls['new_defaults'] or cls['common_defaults'] or
           run.os_a.path_ids)[0]
    for line in differences(service.audit(run, pid)):
        print(f'   {line}')
    print(f'Identities: path set {run.paths.identities()["annual_path_set"][:16]}, outcome sets '
          f'A {run.os_a.fingerprint[:16]} B {run.os_b.fingerprint[:16]}')


if __name__ == '__main__':
    main()
