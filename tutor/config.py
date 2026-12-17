"""Every setting in one place. Each one can be changed with an environment
variable, so nothing personal (paths, keys) has to be written into the code.
"""

import os
from pathlib import Path

# Anchor default paths to the fun-time/ folder so running from any directory works.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Where the program keeps its files.
HOME = Path(os.environ.get("TUTOR_HOME", PROJECT_ROOT / "data"))
DB_PATH = HOME / "tutor.db"
VECTORS_PATH = HOME / "vectors.npy"
VECTOR_INFO_PATH = HOME / "vectors.json"

# Where setup gets the slim dataset. It tries these in order:
#   1. TUTOR_SLIM_FILE, a path to a Parquet file on this machine
#   2. the file build_slim.py writes
#   3. TUTOR_DATASET_REPO, a Hugging Face dataset name to download from
SLIM_FILE = os.environ.get("TUTOR_SLIM_FILE", "")
LOCAL_SLIM_FILE = PROJECT_ROOT / "data/slim/problems.parquet"
DATASET_REPO = os.environ.get("TUTOR_DATASET_REPO", "")
DATASET_FILENAME = "problems.parquet"

# The three settings that select the LLM backend.
LLM_BASE_URL = os.environ.get("TUTOR_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
LLM_API_KEY = os.environ.get("TUTOR_LLM_API_KEY", "")
LLM_MODEL = os.environ.get("TUTOR_LLM_MODEL", "local")

# Long statements and editorials are cut to this many characters before they
# go into a prompt, so the prompt fits in the model's context window.
MAX_STATEMENT_CHARS = 6000
MAX_EDITORIAL_CHARS = 6000

# Stage 4: the model that turns text into vectors.
EMBED_MODEL = os.environ.get("TUTOR_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBED_WORDS = 200  # how many words of the statement to embed

# Stage 5: local HTTP API bridge for the VS Code / VSCodium extension.
API_HOST = os.environ.get("TUTOR_API_HOST", "127.0.0.1")
API_PORT = int(os.environ.get("TUTOR_API_PORT", "8765"))
