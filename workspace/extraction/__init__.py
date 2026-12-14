"""Deal-document ingestion and source-grounded term extraction (System B).

documents  read PDF / DOCX / XLSX / pasted text into segments with exact source locations
schema     the extraction record: field states, provenance, support status (strict)
offline    deterministic parser of the supported synthetic deal-sheet format (NOT AI)
provider   provider-independent extraction interface; live LLM adapter (explicit opt-in)
mapping    confirmed provisions -> workspace deal (deterministic, nothing invented)
"""
