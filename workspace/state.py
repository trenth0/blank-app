"""Workspace session state (UI-independent, testable).

Holds the analyst inputs and the cached backend objects, and enforces the invalidation
rules:

* economic inputs (forecast, path settings, grid) changed -> the economic path context and
  every result are invalidated (the next run regenerates paths); previous results stay
  visible only labelled STALE;
* financing-only changes keep the SAME verified path context (no regeneration) and mark
  previous results STALE until re-run;
* the result identity also binds the input mode, each document's SHA-256, the reviewed
  provision records, the applied mapping, any manual overrides made after mapping, the
  forecast confirmation and the acceptance of derived timing terms (WS-R01): a new upload,
  a corrected term or a changed approval can never coexist with a result marked current.
"""
import copy

from credit_engine.timing.identity import fingerprint

from . import cov_engine, covenants as cv, deals, forecast as fc, service, simulation as sim


class DocumentError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('documents cannot be applied:\n  - ' + '\n  - '.join(self.problems))


def _flat(deal):
    out = {}
    for f in deal['facilities']:
        for k, v in f.items():
            out[f'facility {f["id"]} / {k}'] = v
    for k, v in deal['structure'].items():
        out[f'structure / {k}'] = v
    for k, v in deal['timing'].items():
        out[f'timing / {k}'] = v
    return out


def deal_overrides(mapped, current):
    """Fields that differ between the deal as mapped from the documents and the deal now
    (manual edits after mapping), as readable rows."""
    a, b = _flat(mapped), _flat(current)
    return [dict(field=k, mapped=a.get(k), current=b.get(k)) for k in sorted(set(a) | set(b))
            if a.get(k, '(absent)') != b.get(k, '(absent)')]


class WorkspaceSession:
    def __init__(self):
        self.load_synthetic_example()

    # ---------------------------------------------------------------- inputs
    def load_synthetic_example(self):
        self.forecast = fc.synthetic_example()
        self.deal_a = deals.synthetic_deal_a()
        b = deals.copy_deal(self.deal_a)
        b['facilities'][0]['commitment'] = 40.0          # illustrative alternative
        b['facilities'][2]['cash_spread'] = 0.085
        b['source'] = 'synthetic_example'
        self.deal_b = b
        self.settings = sim.default_settings()
        self.conventions = deals.synthetic_conventions()
        self.resolutions = {}
        self.acknowledgements = dict(unexecuted_covenants=False, dependencies=False,
                                     unexecuted_provisions=False)
        self._reset_documents()
        self.paths = None
        self.run = None
        self.attribution = None
        self.input_mode = 'synthetic_example'
        self.cov = cv.CovenantWorkspace()          # the financing example has no covenants
        self.cov_excluded = False
        self.engine = cov_engine.CovEngine()
        self.reset_covenant_results()
        self.mark_loaded()

    def reset_covenant_results(self):
        self.cov_attribution = None
        self.cov_verified = None
        self.cov_run = None
        self.cov_blocked = []
        self.cov_error = None

    def load_covenant_example(self):
        """Synthetic Covenant Comparison example: ONE financing structure shared by A and B
        (identical economics, so the outcome sets coincide) with two different, fully stated
        covenant packages. Labelled synthetic; the notice assumption is visibly synthetic."""
        self.load_synthetic_example()
        self.deal_b = deals.copy_deal(self.deal_a)          # identical financing economics
        self.deal_b['source'] = 'synthetic_example'
        self.mark_loaded()
        cv.load_synthetic_covenants(self.cov)
        self.settings = sim.default_settings()

    def _reset_documents_keep_approvals(self):
        """Clear every document attribute but keep the approvals already set."""
        fcf, ta = self.forecast_confirmation, self.timing_acceptance
        self._reset_documents()
        self.forecast_confirmation, self.timing_acceptance = fcf, ta

    def _reset_documents(self):
        self.documents = {}            # 'A' / 'B' -> extraction record (D4/D5)
        self.document_objects = {}     # 'A' / 'B' -> Document (session only; never exported)
        self.applied = {}
        self.run_error = None      # last FAILED execution attempt: dict(message, key)              # 'A' / 'B' -> identity of the applied mapping
        self.rejected_ack = {}         # 'A' / 'B' -> who reviewed rejected live items
        self.timing_acceptance = {}    # 'A' / 'B' -> dict(by, digest)
        self.forecast_confirmation = None   # dict(by, digest)

    def new_blank_deal(self, horizon_years=5, closing_date='2027-01-01'):
        """Start a different deal: everything empty, nothing filled from the example."""
        self.forecast = fc.blank_forecast(horizon_years, closing_date)
        self.deal_a = dict(deal_id='deal_a', name='Deal A - baseline', source='manual',
                           facilities=[], structure={k: None for k, _, _ in deals.STRUCTURE_FIELDS},
                           timing={k: None for k, _, _ in deals.TIMING_FIELDS},
                           information_only=[], dependency_resolutions={})
        self.deal_b = deals.copy_deal(self.deal_a)
        self.conventions = {}
        self.resolutions = {}
        self.acknowledgements = dict(unexecuted_covenants=False, dependencies=False,
                                     unexecuted_provisions=False)
        self._reset_documents()
        self.paths = self.run = self.attribution = None
        self.input_mode = 'manual'
        self.cov = cv.CovenantWorkspace()          # no synthetic covenant or notice carries over
        self.cov_excluded = False
        self.reset_covenant_results()
        self.mark_loaded()

    # ---------------------------------------------------------------- facility controls
    def deal(self, side):
        return self.deal_a if side == 'A' else self.deal_b

    def add_facility(self, side, fid, ftype):
        return deals.add_facility(self.deal(side), fid, ftype)

    def remove_facility(self, side, fid):
        deals.remove_facility(self.deal(side), fid)

    def duplicate_facility(self, side, fid, new_id=None):
        return deals.duplicate_facility(self.deal(side), fid, new_id)

    def mark_loaded(self):
        """Remember the deals as loaded (example, blank, imported, mapped) for Reset."""
        self.loaded = dict(A=copy.deepcopy(self.deal_a), B=copy.deepcopy(self.deal_b))

    def reset_deal(self, side):
        """Return one deal to the state it was loaded or mapped in (a document-mapped deal
        returns to its mapping). Nothing else is touched."""
        ap = self.applied.get(side)
        src = ap['mapped_deal'] if (self.input_mode == 'document' and ap) else \
            (getattr(self, 'loaded', {}) or {}).get(side)
        if src is None:
            raise deals.DealError(['there is no loaded version to reset to'])
        setattr(self, 'deal_a' if side == 'A' else 'deal_b', copy.deepcopy(src))

    def copy_a_to_b(self):
        """Copy Deal A's executable terms into Deal B. In document mode Deal B keeps its OWN
        document-derived omitted provisions (coverage stays tied to Deal B's mapped document;
        the copied terms show up as labelled manual overrides of the mapping)."""
        own = self.deal_b.get('information_only')
        new = deals.copy_deal(self.deal_a)
        if self.input_mode == 'document' and 'B' in self.applied:
            new['information_only'] = copy.deepcopy(own or [])
        self.deal_b = new

    def detach_documents(self):
        """Explicit transition from a document-derived analysis to a manual one: drops both
        document records, the applied mappings and every approval that depended on them, so
        no stale document provenance can describe a manual structure."""
        self._reset_documents()
        self.timing_acceptance = {}
        self.forecast_confirmation = None
        self.conventions = {}
        self.resolutions = {}
        self.acknowledgements.update(unexecuted_provisions=False, dependencies=False,
                                     unexecuted_covenants=False)
        self.input_mode = 'manual'
        self._covenant_sources_changed()
        self.drop_synthetic_covenants()

    def _covenant_sources_changed(self):
        """A document was replaced or detached: covenants citing a different source lose their
        confirmation and their provenance is marked as no longer matching (CV11 W6)."""
        from . import cov_doc
        for side in cv.SIDES:
            cov_doc.source_changed(self, side)

    def drop_synthetic_covenants(self):
        """Leaving the synthetic example: its covenants and notice assumptions are removed.
        A real or manual analysis never inherits synthetic assumptions (WS-CV2)."""
        if self.cov.example or any(p['source'] == 'synthetic_example'
                                   for p in self.cov.packages.values()):
            self.cov = cv.CovenantWorkspace()
            self.reset_covenant_results()

    def import_structured(self, which, new_deal):
        """Replace one deal by an imported structured deal. From a document analysis this
        is a full, explicit transition to manual (see detach_documents)."""
        if self.input_mode != 'manual':
            self.detach_documents()
        setattr(self, 'deal_a' if which == 'A' else 'deal_b', new_deal)
        self.input_mode = 'manual'
        self.drop_synthetic_covenants()
        self.mark_loaded()

    # ---------------------------------------------------------------- approvals
    def forecast_digest(self):
        return fingerprint(self.forecast)

    def confirm_forecast(self, who):
        """The analyst states that THIS forecast (borrower, closing date and every number)
        is the borrower-specific shared forecast for the analysis. Any later change to the
        forecast silently withdraws the confirmation."""
        if not isinstance(who, str) or not who.strip():
            raise DocumentError(['an analyst name is required to confirm the forecast'])
        self.forecast_confirmation = dict(by=who.strip(), digest=self.forecast_digest())

    def forecast_is_confirmed(self):
        c = self.forecast_confirmation
        return bool(c) and c['digest'] == self.forecast_digest()

    def effective_acks(self):
        a = dict(self.acknowledgements)
        a['forecast_confirmed'] = self.forecast_is_confirmed()
        return a

    def timing_terms(self, side):
        d = self.deal_a if side == 'A' else self.deal_b
        return deals.derived_timing_terms(d, self.forecast['closing_date'])

    def accept_timing(self, side, who):
        """Explicit acceptance of the derived dated-timing assumptions of one deal."""
        if not isinstance(who, str) or not who.strip():
            raise DocumentError(['an analyst name is required to accept the timing terms'])
        d = self.deal_a if side == 'A' else self.deal_b
        self.timing_acceptance[side] = dict(
            by=who.strip(), digest=deals.timing_digest(d, self.forecast['closing_date']))

    def timing_is_accepted(self, side):
        if self.input_mode == 'synthetic_example':
            return True               # labelled synthetic demonstration terms
        c = self.timing_acceptance.get(side)
        d = self.deal_a if side == 'A' else self.deal_b
        return bool(c) and c['digest'] == deals.timing_digest(d, self.forecast['closing_date'])

    # ---------------------------------------------------------------- document status
    def document_status(self, side):
        """(code, text): none | error | unresolved | unapplied | changed | applied."""
        from .extraction import mapping
        rec = self.documents.get(side)
        if not rec:
            return 'none', f'no deal sheet {side} has been read'
        if rec['error']:
            return 'error', f'deal sheet {side}: extraction failed ({rec["error"]})'
        if rec['rejected'] and not self.rejected_ack.get(side):
            return 'error', (f'deal sheet {side}: {len(rec["rejected"])} proposed item(s) were '
                             'rejected by validation; review and acknowledge them first')
        un = mapping.unresolved(rec['provisions'])
        if un:
            return 'unresolved', (f'deal sheet {side}: {len(un)} duplicate or conflicting '
                                  'source(s) need an explicit choice')
        ap = self.applied.get(side)
        if not ap:
            return 'unapplied', f'deal sheet {side}: reviewed terms are not applied yet'
        if ap['document_sha256'] != rec['document_meta']['sha256']:
            return 'changed', f'deal sheet {side}: the document was replaced after mapping'
        if ap['provisions_digest'] != mapping.provisions_digest(rec['provisions']):
            return 'changed', (f'deal sheet {side}: reviewed terms changed after they were '
                               'applied: apply them again')
        return 'applied', f'mapped from {rec["document_meta"]["name"]}'

    def uninterpreted(self, side):
        """Document lines containing numbers that the parser did not interpret."""
        import re
        rec = self.documents.get(side) or {}
        return sum(1 for u in rec.get('unrecognized', [])
                   if u.get('has_digit', bool(re.search(r'\d', u.get('text') or ''))))

    def overrides(self, side):
        ap = self.applied.get(side)
        if not ap:
            return []
        d = self.deal_a if side == 'A' else self.deal_b
        return deal_overrides(ap['mapped_deal'], d)

    def binding(self):
        """Everything that ties a result to its documents and approvals."""
        from .extraction import mapping
        out = dict(input_mode=self.input_mode, forecast_confirmed=self.forecast_is_confirmed(),
                   documents={}, timing={s: self.timing_is_accepted(s) for s in 'AB'},
                   timing_digest={s: (self.timing_acceptance.get(s) or {}).get('digest')
                                  for s in 'AB'})
        for side in ('A', 'B'):
            rec = self.documents.get(side)
            if not rec:
                continue
            ap = self.applied.get(side) or {}
            out['documents'][side] = dict(
                sha256=rec['document_meta']['sha256'], name=rec['document_meta']['name'],
                method=rec['method'], status=self.document_status(side)[0],
                reviewed_digest=mapping.provisions_digest(rec['provisions']),
                applied_digest=ap.get('provisions_digest'),
                mapped_deal_digest=ap.get('mapped_deal_digest'),
                overrides=self.overrides(side), rejected_ack=bool(self.rejected_ack.get(side)))
        return out

    # ---------------------------------------------------------------- covenants
    def covenant_check(self, side, prepared=None):
        """Validation and readiness of one covenant package (bound to the dated contract when
        the financing is prepared)."""
        deal = self.deal_a if side == 'A' else self.deal_b
        contract = None
        if prepared is not None:
            contract = prepared.dc_a if side == 'A' else prepared.dc_b
        return cv.check(self.cov, side, deal, contract, self.input_mode)

    # ---------------------------------------------------------------- identities
    def economic_key(self):
        try:
            return sim.economic_key(self.forecast, self.settings)
        except (fc.ForecastError, ValueError):
            return None

    def current_key(self):
        return service.inputs_key(self.forecast, self.deal_a, self.deal_b, self.settings,
                                  self.conventions, self.resolutions, self.effective_acks(),
                                  binding=self.binding())

    def result_status(self):
        """'none' | 'current' | 'stale (reason)'."""
        if self.run is None:
            return 'none', ''
        if self.run.key == self.current_key():
            return 'current', ''
        ek = self.economic_key()
        if ek != self.run.paths.key:
            return 'stale', ('economic inputs or simulation settings changed since this run: '
                             'the economic paths and every result are invalidated')
        if self.run.binding != self.binding():
            return 'stale', ('the documents, their reviewed terms or an approval changed since '
                             'this run: the results no longer match the inputs')
        return 'stale', 'financing terms, conventions or recovery settings changed since this run'

    # ---------------------------------------------------------------- backend
    def path_context(self, progress=None):
        """The verified path context; regenerated only when economic inputs change."""
        ek = sim.economic_key(self.forecast, self.settings)
        self.engine.note('paths', self.paths is not None and self.paths.key == ek)
        if self.paths is None or self.paths.key != ek:
            self.engine.calls['path_generation'] += 1
            if progress:
                progress(0.02, 'Generating verified economic paths (annual + intra-year)')
            self.paths = sim.PathContext(self.forecast, self.settings)
        return self.paths

    def context(self):
        from .extraction import mapping
        checks = []
        if self.input_mode == 'document':
            if 'A' in self.documents and 'B' in self.documents:
                checks = mapping.compatibility(
                    mapping.live(self.documents['A']['provisions']),
                    mapping.live(self.documents['B']['provisions']), self.forecast)
        omitted = {s: copy.deepcopy((self.applied[s]['mapped_deal'].get('information_only')
                                     or []))
                   for s in 'AB' if self.input_mode == 'document' and s in self.applied}
        return dict(input_mode=self.input_mode, document_checks=checks, omitted_by_side=omitted,
                    document_status={s: self.document_status(s) for s in 'AB'},
                    overrides={s: len(self.overrides(s)) for s in 'AB'},
                    uninterpreted={s: self.uninterpreted(s) for s in 'AB'},
                    timing_accepted={s: self.timing_is_accepted(s) for s in 'AB'})

    def prepare(self):
        sim.validate(self.settings)
        pc = self.path_context()
        return service.Prepared(self.forecast, self.deal_a, self.deal_b, self.conventions,
                                self.resolutions, self.effective_acks(), pc, self.context())

    # ---------------------------------------------------------------- documents (D4/D5)
    def ingest(self, side, name, data, extractor, authorization=None):
        """Read a document and propose provisions with `extractor` (offline or live,
        labelled). Replaces any previous extraction for that side AND withdraws everything
        that depended on it: the applied mapping, the deal built from it, approvals."""
        from .extraction.documents import read_document
        doc = read_document(name, data)
        rec = dict(side=side, document_meta=doc.meta(), method=extractor.method,
                   provider=extractor.name, provisions=[], rejected=[], error=None,
                   mapping_report=None)
        if doc.status != 'error' and doc.segments:
            try:
                res = extractor.extract(doc, authorization)
                rec.update(provisions=res['provisions'], rejected=res['rejected'],
                           omitted=res.get('omitted', []),
                           unrecognized=res.get('unrecognized', []))
            except Exception as e:                  # no silent fallback: record the failure
                rec['error'] = f'{type(e).__name__}: {e}'
        else:
            rec['error'] = '; '.join(doc.messages) or 'no readable text'
        self.documents[side] = rec
        self.document_objects[side] = doc
        self._covenant_sources_changed()
        self.applied.pop(side, None)
        self.rejected_ack.pop(side, None)
        self.timing_acceptance.pop(side, None)
        self.acknowledgements['unexecuted_provisions'] = False   # new document: ack again
        self.resolutions = {}
        if self.input_mode == 'document':      # the old executable deal must not survive
            blank = dict(deal_id='deal_a' if side == 'A' else 'deal_b',
                         name='Deal A - baseline' if side == 'A' else 'Deal B - alternative',
                         source=f'awaiting mapping of the replacement document {name}',
                         facilities=[], structure={k: None for k, _, _ in deals.STRUCTURE_FIELDS},
                         timing={k: None for k, _, _ in deals.TIMING_FIELDS},
                         information_only=[], dependency_resolutions={})
            setattr(self, 'deal_a' if side == 'A' else 'deal_b', blank)
        return rec

    def acknowledge_rejected(self, side, who):
        """The analyst has reviewed the items the validation REJECTED for this document;
        they are not used (never repaired)."""
        if not isinstance(who, str) or not who.strip():
            raise DocumentError(['an analyst name is required'])
        self.rejected_ack[side] = who.strip()

    def apply_documents(self):
        """Map CONFIRMED provisions of BOTH documents into Deal A and Deal B
        (deterministic) and record the identity of what was applied. Refused unless both
        documents were read without error, no rejected item is unreviewed and no duplicate
        or conflicting source is unresolved. Unconfirmed items stay missing. Conventions,
        timing terms and the forecast must be accepted again explicitly."""
        from .extraction import mapping
        problems = []
        for side in 'AB':
            code, text = self.document_status(side)
            if code in ('none', 'error', 'unresolved'):
                problems.append(text)
            elif left := mapping.unconfirmed_optional(self.documents[side]['provisions']):
                problems.append(f'deal sheet {side}: confirm, correct or supply ' + ', '.join(
                    f'{x["field"]} ({x["source"]})' for x in left) + ' first')
        if problems:
            raise DocumentError(problems)
        out = {}
        for side, attr, did, name in (('A', 'deal_a', 'deal_a', 'Deal A - baseline'),
                                      ('B', 'deal_b', 'deal_b', 'Deal B - alternative')):
            rec = self.documents[side]
            deal, report = mapping.to_deal(rec['provisions'], did, name,
                                           f'document: {rec["document_meta"]["name"]} '
                                           f'({rec["method"]})')
            rec['mapping_report'] = report
            setattr(self, attr, deal)
            self.applied[side] = dict(
                document_sha256=rec['document_meta']['sha256'],
                provisions_digest=mapping.provisions_digest(rec['provisions']),
                mapped_deal=copy.deepcopy(deal),
                mapped_deal_digest=fingerprint(deals.identity_view(deal)))
            out[side] = report
        self.input_mode = 'document'
        self.drop_synthetic_covenants()
        self.conventions = {}
        self.resolutions = {}
        self.timing_acceptance = {}
        self.forecast_confirmation = None
        self.acknowledgements['unexecuted_provisions'] = False
        self.acknowledgements['dependencies'] = False
        self.acknowledgements['unexecuted_covenants'] = False
        return out

    def execute(self, progress=None):
        """Run the analysis (financial and, when packages exist, covenant stages). A second
        run cannot start while one is executing (no duplicate execution)."""
        if getattr(self, '_running', False):
            raise RuntimeError('an analysis is already running in this session')
        self._running = True
        try:
            return self._execute(progress)
        finally:
            self._running = False

    def _execute(self, progress=None):
        sim.validate(self.settings)
        pc = self.path_context(progress)
        prepared = service.Prepared(self.forecast, self.deal_a, self.deal_b, self.conventions,
                                    self.resolutions, self.effective_acks(), pc, self.context())
        if not prepared.ready:
            return prepared, None
        key = self.current_key()
        fin_current = self.run is not None and self.run.key == key
        rs = service.recovery_settings(self.forecast, self.settings)
        rs_fp = service.validate_recovery_settings(rs)['fingerprint']
        cov_run, osets, self.cov_blocked, self.cov_error = None, {}, [], None
        # the previous covenant run (and its measurement populations) is released before the new
        # one is built, so a repeated-seed or two-contract change never holds old and new
        # populations together beyond the bounded caches
        self.cov_run = None
        if not self.cov_excluded:
            try:
                cov_run, osets = cov_engine.run_covenants(
                    self.engine, self, prepared, pc, rs, rs_fp, key, self.settings['workers'],
                    progress=(lambda name, detail='': progress(
                        cov_engine.PHASES.index(name) / (len(cov_engine.PHASES) - 1),
                        f'{name} (step {cov_engine.PHASES.index(name) + 1} of '
                        f'{len(cov_engine.PHASES)})' + (f' - {detail}' if detail else '')))
                    if progress else None)
            except cov_engine.EngineRefusal as e:
                self.cov_blocked = e.reasons
            except cov_engine.CovenantIntegrityError as e:
                self.cov_error = str(e)
        if not fin_current:
            for side, dc in (('A', prepared.dc_a), ('B', prepared.dc_b)):
                if side not in osets:        # financial-only side (or no covenants at all)
                    osets[side] = self.engine.outcome_set(dc, pc, rs, rs_fp,
                                                          self.settings['workers'],
                                                          f'Deal {side}')
            self.run = service.run_pair(prepared, pc, self.forecast, self.settings, key,
                                        progress, inputs=self.snapshot(),
                                        binding=self.binding(),
                                        documents=self.document_state(),
                                        outcome_sets=osets)
            self.attribution = None
        elif osets:                    # financial results reused: the outcomes must be identical
            for side, os_ in osets.items():
                have = self.run.os_a if side == 'A' else self.run.os_b
                if have.fingerprint != os_.fingerprint:
                    raise RuntimeError(f'the covenant stage and the financial run disagree on '
                                       f'the outcome set of Deal {side}')
        self.cov_run = cov_run
        self.run_error = None
        return prepared, self.run

    def cov_result_status(self):
        """'none' | 'current' | 'stale' for the covenant results (separate from the financial
        results: a covenant-only edit leaves a current financial run current)."""
        if self.cov_run is None:
            return 'none', ''
        if self.result_status()[0] != 'current':
            return 'stale', 'the financial analysis they were observed on is no longer current'
        if self.cov_excluded:
            return 'stale', 'covenant analysis is excluded from the current settings'
        sides = [x for x in cv.SIDES if self.cov.has_covenants(x)]
        if sorted(sides) != sorted(self.cov_run.sides):
            return 'stale', 'the set of covenant packages changed since this run'
        from . import cov_doc
        why = (cov_engine.approval_problems(self.cov, sides, self.input_mode)
               + cov_doc.source_problems(self, sides))
        if why:
            return 'stale', '; '.join(why)
        if self.cov_run.key != cov_engine.covenant_key(self.current_key(), self.cov, sides,
                                                       self.input_mode):
            return 'stale', ('covenant terms, notice inputs, conventions, approvals or source '
                             'provenance changed since this run')
        return 'current', ''

    def coverage_report(self, side):
        """(report content, stale) for clause-level execution coverage: the report of the
        covenant run when there is one (stale when that result is no longer current)."""
        r = self.cov_run
        if r is None or side not in r.sides:
            return None, False
        return r.sides[side]['report'].content, self.cov_result_status()[0] != 'current'

    def document_state(self):
        """Reviewed document records and the applied mapping (no raw document bytes or
        text; rejected live items keep their reasons only)."""
        out = {}
        for side, rec in self.documents.items():
            out[side] = copy.deepcopy(dict(
                document=rec['document_meta'], method=rec['method'], provider=rec['provider'],
                provisions=rec['provisions'], error=rec['error'],
                rejected=[dict(index=r.get('index'), reasons=r.get('reasons'))
                          for r in rec['rejected']],
                omitted=rec.get('omitted', []), unrecognized=rec.get('unrecognized', []),
                mapping_report=rec.get('mapping_report'), applied=self.applied.get(side),
                rejected_ack=self.rejected_ack.get(side)))
        return out

    def snapshot(self):
        """Every analyst input that a result depends on (immutable copy)."""
        return copy.deepcopy(dict(
            forecast=self.forecast, deal_a=self.deal_a, deal_b=self.deal_b,
            settings=self.settings, conventions=self.conventions,
            resolutions=self.resolutions, acknowledgements=self.acknowledgements,
            forecast_confirmation=self.forecast_confirmation,
            timing_acceptance=self.timing_acceptance))
