"""AASC Tranche I: workspace-side state and services (UI independent).

Holds the forecast ledger, the probability-anchor ledger and the current import preview for the
analyst forecast workspace. Everything here is a PREVIEW layer: it never changes the
production workspace forecast, financing, simulation or any credit metric (the single read of
the production forecast is the explicit, read-only reconciliation and the deterministic
operating projection of one scenario, both labelled).
"""
import copy
import hashlib
import json

from credit_engine.aasc import (AascError, AnchorLedger, ForecastLedger, calibration_table,
                                examples, fingerprint, preview, propose_for_snapshot)
from credit_engine.aasc import dependence as D
from credit_engine.aasc import joint as J
from credit_engine.aasc import scenarios, template, workbook
from credit_engine.aasc.schema import period_labels, point_key
from credit_engine.aasc.drivers import DRIVERS

from . import deals
from . import forecast as fc

PACKAGE_FORMAT = 'AASC-WORKSPACE-PACKAGE-5'
PACKAGE_FORMAT_V4 = 'AASC-WORKSPACE-PACKAGE-4'
PACKAGE_FORMAT_V3 = 'AASC-WORKSPACE-PACKAGE-3'
PACKAGE_FORMAT_V2 = 'AASC-WORKSPACE-PACKAGE-2'
MAX_SAVED_EVALUATIONS = 6    # contractual evaluation records saved in a package (each holds all paths)
# AASC-VA-R03: a package must be restorable through the app's own uploader. Streamlit's
# server.maxUploadSize (.streamlit/config.toml, 20) is in megabytes of 1024 x 1024 bytes; the
# package as serialised by package_text() may not exceed it. Nothing is truncated: a save that
# would exceed it is refused with the sizes and the alternatives; a larger limit needs a separate,
# measured proposal (memory, replay time) and owner approval.
UPLOAD_LIMIT_BYTES = 20 * 1024 * 1024


def package_text(doc):
    """The exact serialisation of a workspace package used for download and size checks."""
    return json.dumps(doc, indent=1)


def _mib(n):
    return f'{n / 2 ** 20:.2f} MiB ({n:,} bytes)'
MAX_KEPT_RUNS = 4             # joint runs kept in memory (paths are regenerable from records)
BINDING_KEYS = ('kind', 'filename', 'file_sha256', 'mapping', 'deal_id', 'target_version',
                'target_fingerprint', 'target_deal', 'points', 'problems', 'warnings', 'status',
                'merge_problems', 'deal_problems')
PREVIEW_ONLY = ('Preview only: nothing in the analyst forecast or calibration preview feeds the '
                'production simulation, PD, LGD, EAD, expected loss, lender IRR or covenant '
                'results.')


class AascWorkspace:
    def __init__(self):
        self.ledger = None
        self.anchors = None                   # an AnchorLedger bound to self.ledger
        self.import_preview = None            # transient: the CURRENT template / workbook preview
        self.preview_note = None              # why the last preview was discarded
        self.mapping_rows = []
        self.workbook = None                  # transient: safely opened workbook
        self.import_deal = None               # the deal identifier currently entered (first import)
        self.sensitivities = {}               # (driver, period) -> unsaved alternative specs
        self.restore_notes = []
        self.dependence = None                # DependenceLedger bound to self.anchors
        self.dep_draft = None                 # UNSAVED dependence working specification
        self.runs = []                        # JointRun objects in memory (most recent last)
        self.run_records = []                 # recorded run metadata (persisted, no paths)
        self.evaluations = []                 # saved contractual EvaluationRecords (Tranche V-A)

    def _set_ledger(self, led):
        self.ledger, self.anchors = led, AnchorLedger(led)
        self.dependence = J.DependenceLedger(self.anchors)
        self.dep_draft, self.runs, self.run_records = None, [], []
        self.evaluations = []
        self.discard_preview()

    # ---- creation ---------------------------------------------------------------------
    def load_example(self, who):
        led = ForecastLedger(examples.DEAL_ID)
        led.import_original(examples.synthetic_points(), who,
                            'SYNTHETIC software-company example (invented numbers)',
                            kind='synthetic_example')
        self._set_ledger(led)

    def start_blank(self, deal_id, who, periods=5):
        led = ForecastLedger(deal_id)
        led.enter_manual(template.blank_points(deal_id, periods), who,
                         'blank forecast (all values missing)')
        self._set_ledger(led)

    def require_ledger(self):
        if self.ledger is None:
            raise AascError('no analyst forecast yet: load the example, import a file or start '
                            'a blank forecast')
        return self.ledger

    # ---- import (AASC-I-R04: every preview is bound to what it was made from) -----------
    def discard_preview(self, reason=None, kind=None):
        """Drop the current preview (only one of ``kind`` when given); nothing can then be
        confirmed until a new preview is made."""
        if self.import_preview is None or (kind and self.import_preview['kind'] != kind):
            return
        if reason:
            self.preview_note = reason
        self.import_preview = None

    def _target(self):
        if self.ledger is None or not self.ledger.versions:
            return None, None
        return self.ledger.current.version, self.ledger.current.fingerprint

    def _bind(self, pv):
        """Attach the binding: file SHA-256, mapping, target deal, working version and the
        exact points and warnings shown. The preview id is derived from all of them."""
        ver, vfp = self._target()
        pv = dict(pv, target_version=ver, target_fingerprint=vfp,
                  target_deal=self.ledger.deal_id if self.ledger else None)
        pv['merge_problems'] = (self.ledger.merge_problems(pv['points'])
                                if self.ledger and pv['points'] else [])
        deal = pv.get('deal_id')
        pv['deal_problems'] = ([f'the file is for deal "{deal}" but the workspace deal is '
                                f'"{self.ledger.deal_id}"']
                               if self.ledger and deal and deal != self.ledger.deal_id else [])
        pv['preview_id'] = fingerprint({k: pv.get(k) for k in BINDING_KEYS})[:20]
        self.import_preview = pv
        self.preview_note = None
        return pv

    def preview_template(self, name, data):
        raw = data.encode('utf-8') if isinstance(data, str) else bytes(data)
        low = (name or '').lower()
        deal = self.ledger.deal_id if self.ledger else None
        self.discard_preview()
        if low.endswith('.csv'):
            res = template.parse_csv(data, name, deal)
        elif low.endswith('.xlsx'):
            try:
                res = template.parse_xlsx(raw, name, deal)
            except AascError as e:
                res = dict(points=[], problems=e.problems, warnings=[], status='blocked', rows=0,
                           deal_id=None)
        else:
            res = dict(points=[], problems=['supported template files: .csv and .xlsx'],
                       warnings=[], status='blocked', rows=0, deal_id=None)
        return self._bind(dict(res, kind='template', filename=name, mapping=None,
                               file_sha256=hashlib.sha256(raw).hexdigest()))

    def open_workbook(self, name, data):
        """Open a workbook safely. The previous workbook and preview are closed FIRST, so a
        refused file never leaves an earlier one available for confirmation."""
        self.workbook = None
        self.discard_preview('a new workbook was opened', kind='mapping')
        self.mapping_rows = []      # mappings never carry over to another workbook (R08)
        self.workbook = workbook.Workbook(data, name)        # raises AascImportError if refused
        return self.workbook

    def close_workbook(self, reason='the workbook was closed'):
        self.workbook = None
        self.discard_preview(reason, kind='mapping')

    def set_import_deal(self, deal_id):
        """The deal identifier currently entered for a first import. A mapping preview made for
        another deal is discarded (AASC-I-R08)."""
        self.import_deal = (deal_id or '').strip()
        pv = self.import_preview
        if pv and pv['kind'] == 'mapping' and pv.get('deal_id') != self.import_deal:
            self.discard_preview('the deal identifier changed after the preview', kind='mapping')

    def add_mapping(self, row):
        self.mapping_rows.append(copy.deepcopy(row))
        self.discard_preview('the mapping changed')

    def remove_last_mapping(self):
        if self.mapping_rows:
            self.mapping_rows.pop()
        self.discard_preview('the mapping changed')

    def preview_mapping(self, deal_id):
        if self.workbook is None:
            raise AascError('open a workbook first')
        labels = period_labels(self.ledger.current.points) if self.ledger and \
            self.ledger.versions else None
        res = workbook.preview_mapping(self.workbook, copy.deepcopy(self.mapping_rows), deal_id,
                                       period_labels=labels)
        return self._bind(dict(res, kind='mapping', filename=self.workbook.filename,
                               mapping=copy.deepcopy(self.mapping_rows), deal_id=deal_id,
                               file_sha256=self.workbook.flags['sha256']))

    def preview_problems(self, preview_id):
        """Why the current preview cannot be confirmed as the one identified (empty = fresh)."""
        pv = self.import_preview
        if pv is None:
            return ['there is no current import preview (it was discarded'
                    + (f': {self.preview_note}' if self.preview_note else '') + '); preview again']
        out = []
        if preview_id != pv['preview_id']:
            out.append('the import preview is stale: the confirmation does not refer to the '
                       'preview currently shown')
        if fingerprint({k: pv.get(k) for k in BINDING_KEYS})[:20] != pv['preview_id']:
            out.append('the import preview is stale: its content changed after it was made')
        ver, vfp = self._target()
        if (ver, vfp) != (pv['target_version'], pv['target_fingerprint']):
            out.append(f'the import preview is stale: it was made for working version '
                       f'{pv["target_version"]}, the working version is now {ver}')
        if pv['kind'] == 'mapping':
            if self.workbook is None or self.workbook.flags['sha256'] != pv['file_sha256']:
                out.append('the import preview is stale: the workbook it read is no longer open')
            if self.mapping_rows != pv['mapping']:
                out.append('the import preview is stale: the mapping changed after the preview')
        return out

    def import_effect(self):
        """What confirming the current preview would do to the working forecast."""
        pv = self.import_preview
        if not pv or not pv['points'] or self.ledger is None or not self.ledger.versions:
            return None
        cur = {point_key(p): p for p in self.ledger.current.points}
        new = changed = same = 0
        for p in pv['points']:
            o = cur.get(point_key(p))
            if o is None:
                new += 1
            elif o == p:
                same += 1
            else:
                changed += 1
        return dict(new=new, changed=changed, unchanged=same,
                    untouched=len(cur) - changed - same, version=self.ledger.current.version)

    def confirm_import(self, who, preview_id, acknowledge_warnings=False, label='', mode='merge',
                       expected_deal=None):
        """Confirm EXACTLY the preview identified by ``preview_id``. mode 'merge': a NEW
        VERSION of the working forecast with the imported points laid over it (everything else
        unchanged); 'replace': a new ORIGINAL holding only the imported values. With no
        forecast yet the import is always a new original. A stale preview is refused.
        ``expected_deal`` is the deal identifier shown to the analyst; it is required for a
        first import (no forecast yet) and must equal the previewed deal (AASC-I-R08)."""
        problems = self.preview_problems(preview_id)
        if problems:
            raise AascError(problems)
        pv = self.import_preview
        target = pv.get('deal_id') or (self.ledger.deal_id if self.ledger else None)
        if self.ledger is None and expected_deal is None:
            raise AascError('a first import must state the deal identifier being confirmed')
        if expected_deal is not None and (expected_deal or '').strip() != target:
            raise AascError(f'the preview is for deal "{target}" but the confirmation names '
                            f'deal "{expected_deal}"; preview again')
        if pv['status'] != 'ready':
            raise AascError(['the import has blocking problems'] + list(pv['problems']))
        if pv['warnings'] and acknowledge_warnings is not True:
            raise AascError(f'the import has {len(pv["warnings"])} warning(s) that must be '
                            'acknowledged explicitly')
        if mode not in ('merge', 'replace'):
            raise AascError('import mode must be merge or replace')
        if pv['deal_problems']:
            raise AascError(pv['deal_problems'])
        deal = pv.get('deal_id') or (self.ledger.deal_id if self.ledger else None)
        lab = label or f'import: {pv["filename"]}'
        if self.ledger is None:
            if not deal:
                raise AascError('a deal identifier is required')
            led = ForecastLedger(deal)
            snap = led.import_original(pv['points'], who, lab)
            self._set_ledger(led)
            return snap
        if mode == 'merge' and self.ledger.versions:
            if pv['merge_problems']:
                raise AascError(['the import cannot be merged into the working forecast:']
                                + pv['merge_problems'])
            snap = self.ledger.import_merge(pv['points'], who, lab)
        else:
            snap = self.ledger.import_original(pv['points'], who, lab)
        self.discard_preview()
        return snap

    # ---- forecast review of displayed values (AASC-I-R06) -------------------------------------
    def approve_displayed(self, rows, who, status='approved', version=None):
        """Review or approve the values DISPLAYED in the forecast table. ``rows`` are table rows
        as shown (bear / base / bull as displayed, including unsaved grid edits) and ``version``
        the version displayed. Refused, with nothing recorded, unless the version is the current
        one and every displayed value equals the saved value: an analyst can never approve a
        number other than the one on screen."""
        led = self.require_ledger()
        cur = led.current
        problems = [] if isinstance(who, str) and who.strip() else ['the analyst name is required']
        if version != cur.version:
            problems.append(f'version {version} is displayed but the current version is '
                            f'{cur.version}; only the current version can be reviewed')
        todo = []
        for r in rows:
            for sc in ('bear', 'base', 'bull'):
                p = cur.point(sc, r['driver_id'], r['period_index'])
                saved = None if p is None else p['value']
                if r.get(sc) != saved:
                    problems.append(f'{sc}/{r["driver_id"]}/period {r["period_index"]}: the '
                                    f'displayed value {r.get(sc)!r} is an unsaved edit (saved '
                                    f'{saved!r}); save or discard it before review or approval')
                elif p is not None and p['status'] == 'present':
                    todo.append((sc, r['driver_id'], r['period_index']))
        if problems:
            raise AascError(problems)
        for k_ in todo:
            led.approve(*k_, who, status, version=cur.version)
        return len(todo)

    # ---- calibration ------------------------------------------------------------------
    def values_for(self, driver_id, period, version=None):
        snap = self.require_ledger().snapshot(version)
        vals = {}
        for s in ('bear', 'base', 'bull'):
            p = snap.point(s, driver_id, period)
            vals[s] = None if p is None or p['status'] != 'present' else p['value']
        return vals

    def preview_for(self, driver_id, period, version=None, percentiles=None, spec=None,
                    thresholds=(), draft=None):
        """Preview of a version's forecast values (default current) with the SAVED
        specification, or with the percentiles / specification given (then labelled as an
        unsaved draft)."""
        snap = self.require_ledger().snapshot(version)
        vals = self.values_for(driver_id, period, snap.version)
        rec = self.anchors.get(driver_id, period, snap.version)
        status = self.anchors.status(driver_id, period, snap.version)
        if draft is None:
            draft = percentiles is not None or spec is not None
        if draft:
            pct, sp, use = percentiles, spec, 'draft'
        else:
            pct = rec['percentiles'] if rec else None
            sp = rec['spec'] if rec else None
            use = 'approved' if status == 'approved' else 'proposed'
        return preview(driver_id, vals, pct, status=use,
                       approved_by=rec['by'] if rec and use == 'approved' else None,
                       forecast_version=snap.version, forecast_fingerprint=snap.fingerprint,
                       spec=sp, thresholds=thresholds)

    def calibration_view(self, driver_id, period, draft_percentiles=None, draft_rationale=None,
                         draft_spec=None, thresholds=(), draft_errors=()):
        """What the calibration page shows (AASC-I-R03, extended to Tranche II
        specifications). The preview ALWAYS uses the percentiles and specification on screen; it
        is shown as the saved record (approved only if that record is approved and still
        applies) only when the screen equals the saved record exactly, otherwise as an UNSAVED
        DRAFT, with the saved record reported separately and unchanged."""
        from credit_engine.aasc import methods as M
        rec = self.anchors.get(driver_id, period)
        saved_status = self.anchors.status(driver_id, period)
        if draft_errors:
            # AASC-II-R04: an on-screen input that could not be parsed is an INVALID DRAFT; no
            # preview is computed from a partially parsed specification and nothing is shown as
            # approved
            snap = self.require_ledger().current
            pv = dict(driver_id=driver_id, method=None, status='invalid_draft',
                      problems=list(draft_errors), production_effect='none',
                      forecast_version=snap.version, forecast_fingerprint=snap.fingerprint)
            return dict(saved=rec, saved_status=saved_status, draft_differs=True,
                        mode='invalid_draft', preview=pv, draft_spec=draft_spec,
                        draft_percentiles=draft_percentiles)
        spec = draft_spec if draft_spec is not None else (rec['spec'] if rec else
                                                          M.default_spec())
        det = spec.get('method') == 'deterministic' if isinstance(spec, dict) else False
        draft = None if (draft_percentiles is None or det) else {
            k: float(v) for k, v in draft_percentiles.items()}
        same_pct = rec is not None and (draft_percentiles is None and not det or
                                        draft == rec['percentiles'])
        same_spec = rec is not None and spec == rec['spec']
        same_why = rec is not None and (draft_rationale is None or
                                        draft_rationale.strip() == rec['rationale'].strip())
        differs = not (same_pct and same_spec and same_why)
        if not differs:
            mode = f'saved_{saved_status}'
            pv = self.preview_for(driver_id, period, thresholds=thresholds)
        elif draft is not None or det or draft_spec is not None:
            mode = 'draft'
            pv = self.preview_for(driver_id, period, percentiles=draft, spec=spec,
                                  thresholds=thresholds, draft=True)
        else:
            mode = 'none'
            pv = self.preview_for(driver_id, period, thresholds=thresholds)
        return dict(saved=rec, saved_status=saved_status, draft_differs=differs and mode ==
                    'draft', mode=mode, preview=pv, draft_spec=spec, draft_percentiles=draft)

    # ---- calibration sensitivity (Tranche II; never recorded, never approved) ---------
    def add_sensitivity(self, driver_id, period, label, percentiles, spec):
        from credit_engine.aasc import methods as M
        probs = [p for p in M.spec_problems(driver_id, spec) if not M.is_refusal(p)]
        if probs:
            raise AascError(probs)
        items = self.sensitivities.setdefault((driver_id, period), [])
        if not isinstance(label, str) or not label.strip() or label in {x['label'] for x in items}:
            raise AascError('each alternative needs a new, non-empty label')
        items.append(dict(label=label.strip(), role='alternative (unsaved, not approved)',
                          percentiles=None if percentiles is None else dict(percentiles),
                          spec=copy.deepcopy(spec)))

    def clear_sensitivities(self, driver_id, period):
        self.sensitivities.pop((driver_id, period), None)

    def comparison(self, driver_id, period, draft_percentiles=None, draft_spec=None):
        """Calibration sensitivity holding the forecast values fixed: the saved record (or the
        draft when nothing is saved) as reference, then the on-screen draft if it differs, then
        the analyst's alternatives. Nothing is recorded, weighted or approved."""
        from credit_engine.aasc import methods as M
        vals = self.values_for(driver_id, period)
        rec = self.anchors.get(driver_id, period)
        st_ = self.anchors.status(driver_id, period)
        alts = []
        draft = None if draft_spec is None else dict(
            label='on-screen draft', role='unsaved draft (not approved)',
            percentiles=draft_percentiles, spec=draft_spec)
        if rec is not None:
            role = f'saved, {st_}'
            if st_ == 'stale':
                role = ('saved specification (stale) re-applied to the CURRENT forecast values: a '
                        'counterfactual, not the approved historical result')
            ref = dict(label='saved record', role=role, percentiles=rec['percentiles'],
                       spec=rec['spec'])
            if draft and (draft['percentiles'] != rec['percentiles'] or
                          draft['spec'] != rec['spec']):
                alts.append(draft)
        elif draft is not None:
            ref = draft
        else:
            return None
        alts += self.sensitivities.get((driver_id, period), [])
        return M.compare(driver_id, vals, ref, alts)

    def propose_defaults(self, who, drivers=None):
        self.require_ledger()
        return propose_for_snapshot(self.anchors, who, drivers)

    def calibration_table(self):
        self.require_ledger()
        return calibration_table(self.anchors)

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

    # ---- joint dependence preview (Tranche III) ----------------------------------------
    def dependence_candidates(self, periods):
        """Every primitive driver with its role and, per selected period, its eligibility
        (so excluded and ineligible drivers can be inspected)."""
        self.require_ledger()
        rows = []
        for d, info in DRIVERS.items():
            role = D.driver_role(d)
            row = dict(driver_id=d, name=info['name'], role=role, eligible_periods=[],
                       reasons=[], deterministic_periods=[])
            if role == 'derived_output':
                row['reasons'].append(D.ROLE_TEXT['derived_output'])
            else:
                for p in periods:
                    e = self.anchors.eligibility(d, p)
                    if e['joint_simulation_eligible']:
                        row['eligible_periods'].append(p)
                        rec = self.anchors.get(d, p)
                        if rec['spec']['method'] == 'deterministic':
                            row['deterministic_periods'].append(p)
                    else:
                        row['reasons'].append(f'period {p}: ' + '; '.join(
                            e['reasons'] or [f'approval status {e["approval"]}']))
            row['eligible'] = row['eligible_periods'] == list(periods) and bool(periods)
            rows.append(row)
        return rows

    def dependence_draft(self, drivers, periods):
        """Start (or restart) the UNSAVED working specification for a selection: the current
        approved / proposed specification's values when it covers the same selection, else an
        identity draft whose independence still needs a rationale."""
        cur = self.dependence.current() if self.dependence else None
        spec = J.build_spec(self.anchors, drivers, periods)
        if cur and cur['spec']['drivers'] == spec['drivers'] and \
                cur['spec']['periods'] == spec['periods'] and \
                cur['spec']['fixed_drivers'] == spec['fixed_drivers']:
            for key in ('matrix', 'relationships', 'independence_rationale', 'persistence'):
                spec[key] = json.loads(json.dumps(cur['spec'][key]))
        self.dep_draft = spec
        return spec

    def dependence_status(self):
        return self.dependence.status()

    def record_dependence(self, spec, who, rationale, status, displayed_fingerprint,
                          acknowledge_singular=False):
        ev = self.dependence.record(spec, who, rationale, status, displayed_fingerprint,
                                    acknowledge_singular=acknowledge_singular)
        self.dep_draft = json.loads(json.dumps(spec))
        return ev

    def joint_run(self, spec, seed, n_paths, kind, label=''):
        """kind 'independence' derives the independence comparison from ``spec`` inside the
        engine (the engine enforces run authority; nothing is pre-transformed here)."""
        run = J.simulate(self.anchors, spec, seed, n_paths, kind, self.dependence, label)
        self.runs = (self.runs + [run])[-MAX_KEPT_RUNS:]
        self.run_records.append(run.record)
        return run

    def verify_recorded_run(self, record):
        """Reproduce a recorded run from its own calibration events (historical runs too) and
        compare the digest; returns (matches, reproduced run). Never makes a run current."""
        return J.verify_run(self.anchors, record, self.dependence)

    def run_status(self, run):
        return J.run_status(run, self.dependence)

    # ---- saved contractual evaluations (Tranche V-A) --------------------------------------
    max_package_bytes = UPLOAD_LIMIT_BYTES

    @staticmethod
    def _evaluation_problems(content, run_records, ledger, dependence, regenerated=None,
                             live_runs=()):
        """Package membership of a saved evaluation (AASC-VA-R02). The record's claims are checked
        against what the package ACTUALLY holds, never against copied identifiers alone:

        1. its source run is a recorded (validated) run of the package and EVERY source-run
           identity field (seed, path count, driver layout, periods, forecast, marginal
           calibrations, dependence specification and approval, event counts, persistence) equals
           that run's record;
        2. its dependence approval identity is the package's dependence history entry and its
           marginal approvals are the run's governing calibrations;
        3. its bound baseline is bound to the package's forecast snapshot of the run's version
           (every operating value and the derived levels; strict policy) and the run's base
           values of the selected drivers equal the baseline;
        4. the run is REGENERATED from its own recorded calibrations, specification, seed and
           path count (joint.verify_run; digest must match), and every recorded path's index, id,
           mapped stochastic inputs and inputs fingerprint equal the regenerated path's, in
           order, with the deterministic and fixed drivers taken from the bound baseline.

        This is package CONSISTENCY, not authorship authentication, and it never makes a record
        current: restored records stay historical. ``regenerated`` caches reproduced runs by run
        id (one regeneration per run); ``live_runs`` are in-memory runs that may be used instead
        when their record equals the recorded run and their integrity holds."""
        from credit_engine.aasc.contractual.baseline import _approval_identity, baseline_problems
        from credit_engine.aasc.contractual.mapping import PathMapper, path_id
        from credit_engine.aasc.contractual.record import SOURCE_RUN_KEYS
        m = content['manifest']
        sr = m['source_run']
        rr = next((r for r in run_records if r['run_id'] == sr['run_id']), None)
        if rr is None:
            return [f'its source run {sr["run_id"]} is not a recorded run of this workspace']
        p = [f'source_run.{k} {sr[k]!r} contradicts the recorded run ({rr[k]!r})'
             for k in SOURCE_RUN_KEYS if sr[k] != rr[k]]
        if m['deal_id'] != ledger.deal_id:
            p.append('it belongs to another deal')
        if m['approvals']['dependence'] != _approval_identity(dependence, rr['approval_seq']):
            p.append('its dependence approval identity is not the approval in this package\'s '
                     'dependence history')
        if m['approvals']['marginals'] != [dict(driver_id=c['driver_id'],
                                                period_index=c['period_index'],
                                                anchor_seq=c['anchor_seq'])
                                           for c in rr['marginal_calibrations']]:
            p.append('its marginal approval identities are not the recorded run\'s governing '
                     'calibrations')
        B = m['baseline']
        try:
            snap = ledger.snapshot(B['forecast_version'])
        except Exception:                            # noqa: BLE001 - reported
            snap = None
        if snap is None:
            p.append(f'its bound forecast version {B["forecast_version"]} is not in this '
                     'workspace')
        else:
            p += ['bound baseline: ' + x for x in baseline_problems(B, snap)]
        if p:
            return p                                 # no regeneration for a contradicted claim
        cache = regenerated if regenerated is not None else {}
        jr = cache.get(rr['run_id'])
        if jr is None:
            jr = next((r for r in live_runs if r.record == rr and
                       not J.integrity_problems(r)), None)
        if jr is None:
            try:
                ok, jr = J.verify_run(dependence.anchors, rr, dependence)
            except AascError as e:
                return [f'its source run could not be regenerated: {e}']
            if not ok:
                return ['the regenerated source run does not reproduce its recorded path digest']
        cache[rr['run_id']] = jr
        for d in jr.drivers + jr.fixed_drivers:
            if DRIVERS[d]['engine_key'] is None:
                continue
            for t in jr.periods:
                if jr.cell(d, t)['values']['base'] != B['operating'][d][t - 1]:
                    return [f'run base of {d} period {t} differs from the bound baseline']
        mapper = PathMapper(jr, B)
        stoch = m['mapping']['stochastic']
        paths = content['paths']
        if len(paths) != jr.n:
            return [f'{len(paths)} recorded paths, the regenerated run has {jr.n}']
        for k, e in enumerate(paths):
            ops = mapper.inputs(k)
            if e['run_path_index'] != k or e['path_id'] != path_id(k) or \
                    e['stochastic_inputs'] != {d: ops[d] for d in stoch} or \
                    e['inputs_fingerprint'] != mapper.path_fingerprint(k):
                return [f'path {path_id(k)}: the recorded mapped inputs differ from the '
                        'regenerated operating path (in path order)']
        if content['validation'].get('mapped_path_set_fingerprint') != \
                mapper.mapped_set_fingerprint():
            return ['the recorded mapped path-set fingerprint differs from the regenerated run']
        return []

    def package_bytes(self, extra=None):
        """Size in bytes of this workspace's package as package_text() serialises it, with the
        evaluation records ``extra`` added (not saved)."""
        return len(package_text(self.to_document(extra or [])).encode('utf-8'))

    def package_size_problems(self):
        n = self.package_bytes()
        if n > self.max_package_bytes:
            return [f'the package is {_mib(n)}, above the upload limit {_mib(self.max_package_bytes)}'
                    ': it could not be restored through the app; remove a saved evaluation']
        return []

    def save_evaluation(self, record):
        """Add a contractual EvaluationRecord to the workspace (saved in the package). Only
        records of this workspace's recorded runs and forecast versions; idempotent by
        evaluation id."""
        from credit_engine.aasc.contractual import EvaluationRecord
        self.require_ledger()
        if not isinstance(record, EvaluationRecord):
            raise AascError('only evaluation records produced by evaluate() or restore_record() '
                            'can be saved')
        if any(r.evaluation_id == record.evaluation_id for r in self.evaluations):
            return record
        if len(self.evaluations) >= MAX_SAVED_EVALUATIONS:
            raise AascError(f'at most {MAX_SAVED_EVALUATIONS} saved evaluations per workspace '
                            '(each holds every path); remove one first')
        p = self._evaluation_problems(record.content, self.run_records, self.ledger,
                                      self.dependence, live_runs=self.runs)
        if p:
            raise AascError('the evaluation cannot be saved in this workspace: ' + '; '.join(p))
        need = self.package_bytes(extra=[record])
        if need > self.max_package_bytes:
            agg = (f' (aggregate with {len(self.evaluations)} saved evaluation(s))'
                   if self.evaluations else '')
            raise AascError(
                f'not saved: the workspace package would be {_mib(need)}{agg}, above the app '
                f'upload limit {_mib(self.max_package_bytes)}, so it could not be restored. '
                f'This record alone is {_mib(len(record.to_json().encode("utf-8")))}. '
                'Alternatives: evaluate with fewer paths, remove a saved evaluation, or keep the '
                'evaluation as its own record download (re-uploading a record is subject to the '
                'same limit). Nothing was truncated or saved.')
        self.evaluations = self.evaluations + [record]
        return record

    def remove_evaluation(self, evaluation_id):
        self.evaluations = [r for r in self.evaluations if r.evaluation_id != evaluation_id]

    # ---- persistence ------------------------------------------------------------------
    def to_document(self, extra_evaluations=()):
        led = self.require_ledger()
        evs = list(self.evaluations) + list(extra_evaluations)
        body = dict(format=PACKAGE_FORMAT, ledger=led.to_document(),
                    anchors=self.anchors.to_document(),
                    dependence=self.dependence.to_document(),
                    joint_runs=[json.loads(json.dumps(r)) for r in self.run_records],
                    contractual_evaluations=[json.loads(r.to_json()) for r in evs])
        return dict(body, fingerprint=fingerprint(body),
                    note='Forecast versions, approvals and probability anchors (no workbook '
                         'contents beyond cell references and values). Self-consistent file: '
                         'the fingerprint detects accidental changes but does not authenticate '
                         'the author.')

    def _restore_evaluations(self, docs, led, runs, dep):
        """Every saved evaluation is restored ONLY through restore_record (structural,
        manifest and provenance validation, then full deterministic replay; identical content
        required) and must belong to this package (its run and forecast version). Any failure
        refuses the whole package."""
        from credit_engine.aasc.contractual import AascCreditError, restore_record
        if not isinstance(docs, list):
            raise AascError('contractual evaluations must be a list')
        if len(docs) > MAX_SAVED_EVALUATIONS:
            raise AascError(f'more than {MAX_SAVED_EVALUATIONS} saved evaluations')
        out, seen, regenerated = [], set(), {}
        for i, d in enumerate(docs):
            try:
                rec = restore_record(json.dumps(d))
            except AascCreditError as exc:
                raise AascError(f'saved evaluation {i + 1} failed restoration (nothing restored): '
                                f'{exc}')
            if rec.evaluation_id in seen:
                raise AascError(f'saved evaluation {i + 1} is a duplicate')
            seen.add(rec.evaluation_id)
            p = self._evaluation_problems(rec.content, runs, led, dep, regenerated)
            if p:
                raise AascError(f'saved evaluation {i + 1} does not belong to this package: '
                                + '; '.join(p))
            out.append(rec)
        return out

    def restore(self, doc):
        """Atomic: nothing changes unless the whole package is valid."""
        notes = []
        try:
            if not isinstance(doc, dict) or doc.get('format') not in (
                    PACKAGE_FORMAT, PACKAGE_FORMAT_V4, PACKAGE_FORMAT_V3, PACKAGE_FORMAT_V2):
                if isinstance(doc, dict) and str(doc.get('format', '')).startswith(
                        'AASC-WORKSPACE-PACKAGE-'):
                    raise AascError(f'unsupported package format {doc["format"]!r} (this version '
                                    f'reads formats 2 to 5; a newer package is refused, never '
                                    'down-converted)')
                raise AascError('not an AASC workspace package')
            size = len(package_text(doc).encode('utf-8'))
            if size > self.max_package_bytes:
                raise AascError(f'the package is {_mib(size)}, above the app upload limit '
                                f'{_mib(self.max_package_bytes)}; it is refused before any '
                                'validation or replay (nothing restored)')
            fmt = doc['format']
            keys = ('format', 'ledger', 'anchors') + (
                ('dependence', 'joint_runs') if fmt in (PACKAGE_FORMAT, PACKAGE_FORMAT_V4)
                else ()) + (('contractual_evaluations',) if fmt == PACKAGE_FORMAT else ())
            body = {k: doc[k] for k in keys}
            if fingerprint(body) != doc.get('fingerprint'):
                raise AascError('the package fingerprint does not match its content')
            led = ForecastLedger.from_document(doc['ledger'])
            anchors = doc['anchors']
            if doc['format'] == PACKAGE_FORMAT_V2:
                anchors = AnchorLedger.upgrade_v2(anchors, led)
                notes.append(f'UPGRADED: this Tranche I package (format 2) was upgraded '
                             f'explicitly: {len(anchors["events"])} anchor event(s) kept in order '
                             'with their approvals and rationales and given the specification '
                             'they had (piecewise normal v1, unbounded). Saving writes format 5.')
            anc = AnchorLedger.from_document(anchors, led)
            if fmt in (PACKAGE_FORMAT, PACKAGE_FORMAT_V4):
                dep = J.DependenceLedger.from_document(doc['dependence'], anc)
                if not isinstance(doc['joint_runs'], list):
                    raise AascError('joint run records must be a list')
                runs = [J.validate_run_record(r, dep) for r in doc['joint_runs']]
            else:
                dep, runs = J.DependenceLedger(anc), []
                notes.append(f'UPGRADED: a format {fmt[-1]} package has no dependence '
                             'specification or joint runs; an empty dependence history was '
                             'created (nothing was inferred). Saving writes format 5.')
            evaluations = []
            if fmt == PACKAGE_FORMAT:
                evaluations = self._restore_evaluations(doc['contractual_evaluations'], led,
                                                        runs, dep)
            else:
                notes.append(f'UPGRADED: a format {fmt[-1]} package has no saved contractual '
                             'evaluations; none were created. Saving writes format 5.')
        except AascError:
            raise
        except (KeyError, TypeError, ValueError) as e:
            raise AascError(f'malformed package: {type(e).__name__}: {e}')
        self.ledger, self.anchors = led, anc
        self.dependence, self.run_records, self.runs, self.dep_draft = dep, runs, [], None
        self.evaluations = evaluations
        if evaluations:
            notes.append(f'{len(evaluations)} saved contractual evaluation(s) restored by full '
                         'deterministic replay; restored evaluations are HISTORICAL (never '
                         'current): re-run the evaluation for a current result.')
        self.discard_preview()
        self.workbook, self.mapping_rows = None, []
        self.sensitivities = {}
        self.restore_notes = notes + ['Restored: the file is self-consistent, not independently '
                                      'authenticated. Anchors whose forecast values changed show '
                                      'as stale.']

