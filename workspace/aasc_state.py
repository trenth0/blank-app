"""AASC Tranche I: workspace-side state and services (UI independent).

Holds the forecast ledger, the probability-anchor ledger and the current import preview for the
analyst forecast workspace. Everything here is a PREVIEW layer: it never changes the
production workspace forecast, financing, simulation or any credit metric (the single read of
the production forecast is the explicit, read-only reconciliation and the deterministic
operating projection of one scenario, both labelled).
"""
import copy

from credit_engine.aasc import (AascError, AnchorLedger, ForecastLedger, calibration_table,
                                examples, fingerprint, preview, propose_for_snapshot)
from credit_engine.aasc import scenarios, template, workbook
from credit_engine.aasc.drivers import DRIVERS

from . import deals
from . import forecast as fc

PACKAGE_FORMAT = 'AASC-WORKSPACE-PACKAGE-1'
PREVIEW_ONLY = ('Preview only: nothing in the analyst forecast or calibration preview feeds the '
                'production simulation, PD, LGD, EAD, expected loss, lender IRR or covenant '
                'results.')


class AascWorkspace:
    def __init__(self):
        self.ledger = None
        self.anchors = AnchorLedger()
        self.import_preview = None            # transient: last template / workbook preview
        self.mapping_rows = []
        self.workbook = None                  # transient: safely opened workbook
        self.restore_notes = []

    # ---- creation ---------------------------------------------------------------------
    def load_example(self, who):
        self.ledger = ForecastLedger(examples.DEAL_ID)
        self.ledger.import_original(examples.synthetic_points(), who,
                                    'SYNTHETIC software-company example (invented numbers)',
                                    kind='synthetic_example')
        self.anchors = AnchorLedger()
        self.import_preview = None

    def start_blank(self, deal_id, who, periods=5):
        led = ForecastLedger(deal_id)
        led.enter_manual(template.blank_points(deal_id, periods), who,
                         'blank forecast (all values missing)')
        self.ledger, self.anchors, self.import_preview = led, AnchorLedger(), None

    def require_ledger(self):
        if self.ledger is None:
            raise AascError('no analyst forecast yet: load the example, import a file or start '
                            'a blank forecast')
        return self.ledger

    # ---- import -----------------------------------------------------------------------
    def preview_template(self, name, data):
        low = (name or '').lower()
        deal = self.ledger.deal_id if self.ledger else None
        if low.endswith('.csv'):
            res = template.parse_csv(data, name, deal)
        elif low.endswith('.xlsx'):
            try:
                res = template.parse_xlsx(data, name, deal)
            except AascError as e:
                res = dict(points=[], problems=e.problems, warnings=[], status='blocked', rows=0,
                           deal_id=None)
        else:
            res = dict(points=[], problems=['supported template files: .csv and .xlsx'],
                       warnings=[], status='blocked', rows=0, deal_id=None)
        self.import_preview = dict(res, kind='template', filename=name)
        return self.import_preview

    def open_workbook(self, name, data):
        self.workbook = workbook.Workbook(data, name)        # raises AascImportError if refused
        self.import_preview = None
        return self.workbook

    def preview_mapping(self, deal_id):
        if self.workbook is None:
            raise AascError('open a workbook first')
        self.import_preview = dict(workbook.preview_mapping(self.workbook, self.mapping_rows,
                                                            deal_id),
                                   kind='mapping', filename=self.workbook.filename)
        return self.import_preview

    def import_effect(self):
        """What confirming the current preview would do to the working forecast."""
        pv = self.import_preview
        if not pv or not pv['points'] or self.ledger is None:
            return None
        from credit_engine.aasc.schema import point_key
        cur = {point_key(p): p for p in self.ledger.current.points}
        new = changed = same = 0
        for p in pv['points']:
            o = cur.get(point_key(p))
            if o is None:
                new += 1
            elif o['value'] == p['value']:
                same += 1
            else:
                changed += 1
        return dict(new=new, changed=changed, unchanged=same,
                    untouched=len(cur) - changed - same)

    def confirm_import(self, who, acknowledge_warnings, label='', mode='merge'):
        """mode 'merge': the imported values are laid over the working forecast (others stay);
        'replace': the import becomes a new original and the working forecast is only the
        imported values. With no forecast yet the import is always a new original."""
        pv = self.import_preview
        if not pv or pv['status'] != 'ready':
            raise AascError('there is no import preview that is ready to confirm')
        if pv['warnings'] and not acknowledge_warnings:
            raise AascError('the import has warnings that must be acknowledged explicitly')
        deal = pv.get('deal_id') or (self.ledger.deal_id if self.ledger else None)
        if self.ledger is None:                # replace/merge are meaningless without a forecast
            if not deal:
                raise AascError('a deal identifier is required')
            self.ledger = ForecastLedger(deal)
        if deal != self.ledger.deal_id:
            raise AascError(f'the import is for deal "{deal}" but the workspace deal is '
                            f'"{self.ledger.deal_id}"')
        if mode not in ('merge', 'replace'):
            raise AascError('import mode must be merge or replace')
        lab = label or f'import: {pv["filename"]}'
        if mode == 'merge' and self.ledger.versions:
            snap = self.ledger.import_merge(pv['points'], who, lab)
        else:
            snap = self.ledger.import_original(pv['points'], who, lab)
        self.import_preview = None
        return snap

    # ---- calibration ------------------------------------------------------------------
    def values_for(self, driver_id, period, version=None):
        snap = self.require_ledger().snapshot(version)
        vals = {}
        for s in ('bear', 'base', 'bull'):
            p = snap.point(s, driver_id, period)
            vals[s] = None if p is None else p['value']
        return vals

    def preview_for(self, driver_id, period, version=None, percentiles=None):
        """The calibration preview of the CURRENT forecast values with the recorded anchors
        (or the percentiles given), labelled with the forecast version and fingerprint."""
        snap = self.require_ledger().snapshot(version)
        vals = self.values_for(driver_id, period, version)
        rec = self.anchors.get(driver_id, period)
        pct = percentiles or (rec['percentiles'] if rec else None)
        full = all(v is not None for v in vals.values())
        status = self.anchors.status(driver_id, period, vals)
        use = 'approved' if status == 'approved' and percentiles is None else 'proposed'
        return preview(driver_id, vals if full else None, pct, status=use,
                       approved_by=rec['by'] if rec and use == 'approved' else None,
                       forecast_version=snap.version, forecast_fingerprint=snap.fingerprint)

    def propose_defaults(self, who, drivers=None):
        return propose_for_snapshot(self.anchors, self.require_ledger().current, who, drivers)

    def calibration_table(self):
        return calibration_table(self.require_ledger().current, self.anchors)

    # ---- production reads (read-only, labelled) ----------------------------------------
    def reconcile(self, session, scenario, version=None):
        return scenarios.reconcile_operating(self.require_ledger().snapshot(version), scenario,
                                             session.forecast.get('years') or [])

    def deterministic_projection(self, session, scenario, version=None):
        """Run ONE scenario through the existing deterministic operating projection (the
        production forecast rules), without touching the session forecast. Returns
        dict(status, rows|missing|problems)."""
        snap = self.require_ledger().snapshot(version)
        years, missing = scenarios.operating_years(snap, scenario)
        if years is None:
            return dict(status='incomplete', missing=missing)
        f = copy.deepcopy(session.forecast)
        f['years'], f['horizon_years'] = years, len(years)
        try:
            a = fc.build_assumptions(f, deals.financing(session.deal_a))
            return dict(status='ok', rows=fc.operating_table(a),
                        note='deterministic operating projection of this scenario only; '
                             'no simulation, no credit metric')
        except (fc.ForecastError, deals.DealError, ValueError) as e:
            return dict(status='refused', problems=list(getattr(e, 'problems', [str(e)])))

    # ---- persistence ------------------------------------------------------------------
    def to_document(self):
        led = self.require_ledger()
        body = dict(format=PACKAGE_FORMAT, ledger=led.to_document(),
                    anchors=self.anchors.to_document())
        return dict(body, fingerprint=fingerprint(body),
                    note='Forecast versions, approvals and probability anchors (no workbook '
                         'contents beyond cell references and values). Self-consistent file: '
                         'the fingerprint detects accidental changes but does not authenticate '
                         'the author.')

    def restore(self, doc):
        """Atomic: nothing changes unless the whole package is valid."""
        try:
            if not isinstance(doc, dict) or doc.get('format') != PACKAGE_FORMAT:
                raise AascError('not an AASC workspace package')
            body = {k: doc[k] for k in ('format', 'ledger', 'anchors')}
            if fingerprint(body) != doc.get('fingerprint'):
                raise AascError('the package fingerprint does not match its content')
            led = ForecastLedger.from_document(doc['ledger'])
            anc = AnchorLedger.from_document(doc['anchors'])
        except AascError:
            raise
        except (KeyError, TypeError, ValueError) as e:
            raise AascError(f'malformed package: {type(e).__name__}: {e}')
        self.ledger, self.anchors = led, anc
        self.import_preview, self.workbook, self.mapping_rows = None, None, []
        self.restore_notes = ['Restored: the file is self-consistent, not independently '
                              'authenticated. Anchors whose forecast values changed show as stale.']
