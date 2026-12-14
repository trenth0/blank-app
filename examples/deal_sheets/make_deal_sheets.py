"""Generate the two SYNTHETIC deal sheets used by the workspace demonstration.

    python examples/deal_sheets/make_deal_sheets.py

Fictional borrower and terms (synthetic data only; not a real transaction). Outputs:
  deal_sheet_A.pdf  (text-readable PDF, baseline)       deal_sheet_A.txt (same text)
  deal_sheet_B.docx (DOCX, alternative)                 deal_sheet_B.xlsx (term grid)
Generation needs reportlab, python-docx and openpyxl (development tools); reading the
documents in the workspace needs only the dashboard extra (pypdf, python-docx, openpyxl).
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
TITLE = 'SYNTHETIC TERM SHEET - FICTIONAL, FOR DEMONSTRATION ONLY - NOT A REAL TRANSACTION'


def sheet(label, rev, tl1, tl2, general):
    return dict(title=TITLE, heading=f'Deal Sheet {label}', preamble=[
        ('Borrower', 'Illustrative Software Co. (synthetic data)'),
        ('Closing Date', '1 January 2027'),
        ('Currency', 'US dollars; amounts in millions')], sections=[
        ('1. Revolving Credit Facility (facility id: revolver)', rev),
        ('2. First Lien Term Loan (facility id: first_lien_tl)', tl1),
        ('3. Second Lien Term Loan (facility id: second_lien_tl)', tl2),
        ('4. General Terms', general)])


REV_A = [('Facility Type', 'Revolving credit facility'),
         ('Commitment', 'USD 25.0 million'),
         ('Drawn at Closing', 'USD 0.0 million'),
         ('Interest Rate', 'Term SOFR + 4.00% per annum, payable in cash'),
         ('Reference Rate Floor', '0.00%'),
         ('Commitment Fee', '0.375% per annum on the undrawn commitment'),
         ('Maturity', '5 years after the Closing Date'),
         ('Repayment Priority', '1'),
         ('Recovery Ranking', '1 (super senior)'),
         ('Interest Periods', 'quarterly (3 months)'),
         ('Rate Reset', 'quarterly (3 months), set in advance'),
         ('Day Count', 'Actual/360'),
         ('Excess Cash Flow Sweep Eligible', 'Yes'),
         ('Renewal at Maturity', 'renews for 5 years; commitment USD 25.0 million; margin '
                                 '4.25%; commitment fee 0.375%'),
         ('Fund Participation', '0% (not held)'),
         ('Fund Participation in Replacement Facility', '0%')]
TL1_A = [('Facility Type', 'Term loan'),
         ('Principal Amount', 'USD 200.0 million, fully funded at the Closing Date'),
         ('Interest Rate', 'Term SOFR + 4.50% per annum, payable in cash'),
         ('Reference Rate Floor', '0.50%'),
         ('PIK Interest', 'None'),
         ('Amortization', '1.00% of original principal per annum, in equal quarterly '
                          'instalments'),
         ('Maturity', '6 years after the Closing Date'),
         ('Repayment Priority', '2'),
         ('Recovery Ranking', '1 (first lien, pari passu with the revolver)'),
         ('Interest Periods', 'quarterly (3 months)'),
         ('Rate Reset', 'quarterly (3 months), set in advance'),
         ('Day Count', 'Actual/360'),
         ('Excess Cash Flow Sweep Eligible', 'Yes'),
         ('Fund Participation', '10% of the facility'),
         ('Fund Participation in Replacement Facility', '0%'),
         ('Collateral', 'first-priority security over substantially all assets')]
TL2_A = [('Facility Type', 'Term loan'),
         ('Principal Amount', 'USD 50.0 million, fully funded at the Closing Date'),
         ('Interest Rate', 'Term SOFR + 6.50% per annum, payable in cash'),
         ('Reference Rate Floor', '0.50%'),
         ('PIK Interest', '2.00% per annum, capitalised on each interest payment date'),
         ('Amortization', 'None'),
         ('Maturity', '7 years after the Closing Date'),
         ('Repayment Priority', '3'),
         ('Recovery Ranking', '2 (second lien)'),
         ('Interest Periods', 'quarterly (3 months)'),
         ('Rate Reset', 'quarterly (3 months), set in advance'),
         ('Day Count', 'Actual/360'),
         ('Excess Cash Flow Sweep Eligible', 'No'),
         ('Fund Participation', '0% (not held)'),
         ('Fund Participation in Replacement Facility', '0%'),
         ('Collateral', 'second-priority security over substantially all assets')]
GEN_A = [('Excess Cash Flow Sweep', '50% of excess cash flow'),
         ('Sweep Measurement', 'annual (12 months), paid 90 days after the fiscal year end'),
         ('Revolver Repayment from Excess Cash', 'Yes'),
         ('Maturity Funding', 'refinancing first'),
         ('Financial Reporting', 'quarterly (3 months) financial statements delivered within '
                                 '45 days of quarter end'),
         ('Financial Covenant', 'Maximum Total Net Leverage Ratio of 5.50x, tested quarterly'),
         ('Equity Cure', 'up to 2 cures over the life of the facilities, not consecutive'),
         ('Revolver Draw Condition', 'no new revolver draws while Total Net Leverage exceeds '
                                     '6.00x')]

REV_B = [(k, {'Commitment': 'USD 40.0 million',
              'Renewal at Maturity': 'renews for 5 years; commitment USD 40.0 million; margin '
                                     '4.25%; commitment fee 0.375%',
              'Commitment Fee': '0.375% - 0.50% per annum on the undrawn commitment, '
                                'depending on utilisation'}.get(k, v)) for k, v in REV_A]
TL1_B = [(k, {'Amortization': '2.50% of original principal per annum, in equal quarterly '
                              'instalments'}.get(k, v)) for k, v in TL1_A]
TL2_B = [(k, {'Interest Rate': 'Term SOFR + 8.50% per annum, payable in cash'}.get(k, v))
         for k, v in TL2_A]
GEN_B = [(k, {'Financial Covenant': 'Maximum Total Net Leverage Ratio of 6.00x, tested '
                                    'quarterly'}.get(k, v)) for k, v in GEN_A]

SHEETS = {'A': sheet('A - Baseline financing proposal', REV_A, TL1_A, TL2_A, GEN_A),
          'B': sheet('B - Alternative financing proposal', REV_B, TL1_B, TL2_B, GEN_B)}


def as_text(s):
    out = [s['title'], s['heading'], '']
    out += [f'{k}: {v}' for k, v in s['preamble']]
    for title, rows in s['sections']:
        out += ['', title] + [f'{k}: {v}' for k, v in rows]
    return '\n'.join(out) + '\n'


def write_pdf(s, path):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(s['heading'])
    y = 750
    for line in as_text(s).splitlines():
        if y < 60:
            c.showPage()
            y = 750
        c.setFont('Helvetica-Bold' if line.startswith(('Deal Sheet', 'SYNTHETIC')) or
                  line[:2] in ('1.', '2.', '3.', '4.') else 'Helvetica', 8.5)
        c.drawString(50, y, line)
        y -= 12
    c.save()


def write_docx(s, path):
    import docx
    d = docx.Document()
    d.add_paragraph(s['title'])
    d.add_heading(s['heading'], level=1)
    for k, v in s['preamble']:
        d.add_paragraph(f'{k}: {v}')
    for title, rows in s['sections']:
        d.add_heading(title, level=2)
        for k, v in rows:
            d.add_paragraph(f'{k}: {v}')
    d.save(str(path))


def write_xlsx(s, path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Term Sheet'
    ws.append([s['title']])
    ws.append([s['heading']])
    for k, v in s['preamble']:
        ws.append([k, v])
    for title, rows in s['sections']:
        ws.append([title])
        for k, v in rows:
            ws.append([k, v])
    wb.save(str(path))


def main():
    (HERE / 'deal_sheet_A.txt').write_text(as_text(SHEETS['A']))
    write_pdf(SHEETS['A'], HERE / 'deal_sheet_A.pdf')
    write_docx(SHEETS['B'], HERE / 'deal_sheet_B.docx')
    write_xlsx(SHEETS['B'], HERE / 'deal_sheet_B.xlsx')
    print('written:', ', '.join(sorted(p.name for p in HERE.glob('deal_sheet_*'))))


if __name__ == '__main__':
    main()
