import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(ROOT))
DATABASE_DIR = (
    os.path.join(ROOT, "database")
    if os.path.isdir(os.path.join(ROOT, "database"))
    else os.path.join(REPO_ROOT, "database")
)
PROJECT = DATABASE_DIR
