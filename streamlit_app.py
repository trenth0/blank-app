"""Credit Structuring Workspace (analyst workspace V0.1, System B).

    pip install .[dashboard]
    streamlit run streamlit_app.py

The quantitative backend (credit_engine) never imports this app and works without it.
"""
from workspace.ui.app import main

main()
