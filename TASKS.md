# Development checkpoint

## Completed in starter
- Deterministic annual forecast, debt, interest, liquidity and recovery proxy.
- Three synthetic scenarios, basic tests and a manual cloud workflow.

## Next tasks, in order
- [ ] Validate inputs and add edge-case tests.
- [ ] Add annual assumption paths, PIK, debt facility terms and fees.
- [ ] Add simulation with seeded draws and configurable correlations.
- [ ] Report simulated PD, EAD and LGD by default path; mean loss across all paths.
- [ ] Add run metadata, assumptions and repeatable result archives.
- [ ] Add a simple analyst interface only after calculations are validated.

## Session checkpoint format
- Last completed task:
- Tests run and result:
- Files changed:
- Known limitations:
- Next task:

## Checkpoint: 2026-12-12 (repository setup)
- Last completed task: Imported starter files from credit-workflow-starter.zip; no model logic changed.
- Tests run and result: `python -m unittest -v` - 3 passed (Python 3.13). `python model.py` produced base, downside and severe CSVs plus summary.json.
- Files changed: Added starter files; replaced the Streamlit template README with the project README; added starter ignore rules to .gitignore.
- Known limitations: As listed in README.md. Streamlit template files (streamlit_app.py, pyproject.toml, uv.lock, .devcontainer/, .github/dependabot.yml, .github/CODEOWNERS) remain from the original repository and are unused by the model.
- Next task: Validate inputs and add edge-case tests.

Commit verified work after each small milestone. Do not save credentials in Git. No external AI calls or paid jobs without explicit approval.
