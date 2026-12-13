"""Shared inputs for stochastic path tests."""
import copy
import json

from credit_engine import load_assumptions
from tests.helpers import REPO_ROOT, SHIPPED_ASSUMPTIONS

EXAMPLE_SETTINGS = REPO_ROOT / 'examples' / 'simulation_example.json'


def assumptions():
    return load_assumptions(SHIPPED_ASSUMPTIONS)


def settings(**overrides):
    cfg = json.loads(EXAMPLE_SETTINGS.read_text())
    cfg = copy.deepcopy(cfg)
    cfg.update(overrides)
    return cfg


ZERO_VOL = {'revenue': 0.0, 'ebitda_margin': 0.0, 'reference_rate': 0.0}
INDEPENDENT = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
