"""Explicit local reset. Stop Streamlit first. Never use on real business data."""
import argparse
from pathlib import Path
import database as db

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="Confirm deletion of local demo database")
    args = parser.parse_args()
    if not args.yes:
        parser.error("Pass --yes to delete all demo records. Stop Streamlit first.")
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(db.DB_PATH)+suffix).unlink(missing_ok=True)
    db.initialize()
    print("Demo database reset. No external services were called.")
