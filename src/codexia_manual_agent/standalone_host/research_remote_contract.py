"""Frozen remote identity and required steps for the DW89 research adapter."""
REPO = 'kymuco/adaptive-reservoir'
REPO_ID = 1255721057
ACTOR = 'kymuco'
WORKFLOW='.github/workflows/dw89-short.yml'
STEPS=('Checkout exact infrastructure','Checkout frozen source','Set up pinned Python','Install pinned NumPy','Verify and run bounded entry','Upload evidence')
