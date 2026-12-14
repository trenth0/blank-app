"""Workspace session state (UI-independent, testable).

Holds the analyst inputs and the cached backend objects, and enforces the invalidation
rules:

* economic inputs (forecast, path settings, grid) changed -> the economic path context and
  every result are invalidated (the next run regenerates paths); previous results stay
  visible only labelled STALE;
* financing-only changes keep the SAME verified path context (no regeneration) and mark
  previous results STALE until re-run.
"""
import copy

from . import deals, forecast as fc, service, simulation as sim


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
                                     unexecuted_provisions=False, forecast_confirmed=False)
        self.documents = {}            # 'A' / 'B' -> extraction record (D4/D5)
        self.document_objects = {}     # 'A' / 'B' -> Document (session only; never exported)
        self.paths = None
        self.run = None
        self.attribution = None
        self.input_mode = 'synthetic_example'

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
                                     unexecuted_provisions=False, forecast_confirmed=False)
        self.documents = {}
        self.document_objects = {}
        self.paths = self.run = self.attribution = None
        self.input_mode = 'manual'

    def copy_a_to_b(self):
        self.deal_b = deals.copy_deal(self.deal_a)

    # ---------------------------------------------------------------- identities
    def economic_key(self):
        try:
            return sim.economic_key(self.forecast, self.settings)
        except (fc.ForecastError, ValueError):
            return None

    def current_key(self):
        return service.inputs_key(self.forecast, self.deal_a, self.deal_b, self.settings,
                                  self.conventions, self.resolutions, self.acknowledgements)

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
        return 'stale', 'financing terms, conventions or recovery settings changed since this run'

    # ---------------------------------------------------------------- backend
    def path_context(self, progress=None):
        """The verified path context; regenerated only when economic inputs change."""
        ek = sim.economic_key(self.forecast, self.settings)
        if self.paths is None or self.paths.key != ek:
            if progress:
                progress(0.02, 'Generating verified economic paths (annual + intra-year)')
            self.paths = sim.PathContext(self.forecast, self.settings)
        return self.paths

    def context(self):
        from .extraction import mapping
        checks = []
        if 'A' in self.documents and 'B' in self.documents:
            checks = mapping.compatibility(self.documents['A']['provisions'],
                                           self.documents['B']['provisions'], self.forecast)
        return dict(input_mode=self.input_mode, document_checks=checks)

    def prepare(self):
        sim.validate(self.settings)
        pc = self.path_context()
        return service.Prepared(self.forecast, self.deal_a, self.deal_b, self.conventions,
                                self.resolutions, self.acknowledgements, pc, self.context())

    # ---------------------------------------------------------------- documents (D4/D5)
    def ingest(self, side, name, data, extractor, authorization=None):
        """Read a document and propose provisions with `extractor` (offline or live,
        labelled). Replaces any previous extraction for that side."""
        from .extraction.documents import read_document
        doc = read_document(name, data)
        rec = dict(side=side, document_meta=doc.meta(), method=extractor.method,
                   provider=extractor.name, provisions=[], rejected=[], error=None,
                   mapping_report=None)
        if doc.status != 'error' and doc.segments:
            try:
                res = extractor.extract(doc, authorization)
                rec.update(provisions=res['provisions'], rejected=res['rejected'])
            except Exception as e:                  # no silent fallback: record the failure
                rec['error'] = f'{type(e).__name__}: {e}'
        else:
            rec['error'] = '; '.join(doc.messages) or 'no readable text'
        self.documents[side] = rec
        self.document_objects[side] = doc
        self.acknowledgements['unexecuted_provisions'] = False   # new document: ack again
        return rec

    def apply_documents(self):
        """Map CONFIRMED provisions of both documents into Deal A and Deal B
        (deterministic). Unconfirmed items stay missing. Conventions must be accepted
        again explicitly for document-based deals."""
        from .extraction import mapping
        out = {}
        for side, attr, did, name in (('A', 'deal_a', 'deal_a', 'Deal A - baseline'),
                                      ('B', 'deal_b', 'deal_b', 'Deal B - alternative')):
            rec = self.documents.get(side)
            if not rec:
                continue
            deal, report = mapping.to_deal(rec['provisions'], did, name,
                                           f'document: {rec["document_meta"]["name"]} '
                                           f'({rec["method"]})')
            rec['mapping_report'] = report
            setattr(self, attr, deal)
            out[side] = report
        if out:
            if self.input_mode == 'synthetic_example':
                self.conventions = {}
            self.input_mode = 'document'
            self.resolutions = {}
        return out

    def execute(self, progress=None):
        sim.validate(self.settings)
        pc = self.path_context(progress)
        prepared = service.Prepared(self.forecast, self.deal_a, self.deal_b, self.conventions,
                                    self.resolutions, self.acknowledgements, pc, self.context())
        if not prepared.ready:
            return prepared, None
        self.run = service.run_pair(prepared, pc, self.forecast, self.settings,
                                    self.current_key(), progress)
        self.attribution = None
        return prepared, self.run

    def snapshot(self):
        return copy.deepcopy(dict(forecast=self.forecast, deal_a=self.deal_a, deal_b=self.deal_b,
                                  settings=self.settings, conventions=self.conventions,
                                  resolutions=self.resolutions,
                                  acknowledgements=self.acknowledgements))
