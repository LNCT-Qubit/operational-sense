import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(ROOT))
_LOCAL_DB = os.path.join(ROOT, "database")
CANONICAL_DB = os.path.join(REPO_ROOT, "database")
PROJECT = _LOCAL_DB if os.path.isdir(_LOCAL_DB) else CANONICAL_DB


def find_working_bash():
    """Return path to a usable bash binary, or None when bash (or Windows WSL) is unavailable."""
    bash = shutil.which("bash")
    if not bash:
        return None
    try:
        r = subprocess.run([bash, "-c", "true"], capture_output=True, text=True, timeout=5)
        return bash if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def db_path(*parts):
    """Resolve a database asset path against the canonical repository database layout."""
    direct = os.path.join(PROJECT, *parts)
    if os.path.exists(direct):
        return direct
    if len(parts) == 2 and parts[0] == "seed_data":
        cand = os.path.join(PROJECT, "seeds", parts[1])
        if os.path.exists(cand):
            return cand
    if parts == ("migrations", "008_embedding_metadata.sql"):
        cand = os.path.join(PROJECT, "migrations", "014_embedding_metadata.sql")
        if os.path.exists(cand):
            return cand
    if len(parts) == 1 and (parts[0].startswith("Operational_Sense_Step4_") or parts[0] == "step4_01_import_sources.sql"):
        cand = os.path.join(PROJECT, "scripts", parts[0])
        if os.path.exists(cand):
            return cand
    return direct
