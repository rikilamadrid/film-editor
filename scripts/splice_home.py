"""Where SPLICE 87 keeps the director's personal data (profiles, preferences, keys, journals, contributions).

Resolution, in order:
  1. FILM_EDITOR_HOME  (the original variable; a stable contract, and what every test sets)
  2. SPLICE87_HOME     (alias under the new name)
  3. ~/.splice87       when it exists, or when ~/.film-editor does not (new installations)
  4. ~/.film-editor    an installation that has not run `install.sh migrate-home` yet keeps working unchanged
After `install.sh migrate-home`, ~/.film-editor is a symlink to ~/.splice87, so absolute paths recorded in older
manifests, journals and project adapters stay valid. Production folders keep their `.film-editor/` metadata folder.
"""
import os
from pathlib import Path

NEW, OLD = ".splice87", ".film-editor"


def default_home(home=None):
    home = Path(home) if home else Path.home()
    new, old = home / NEW, home / OLD
    return new if new.exists() or not old.exists() else old


def data_home():
    for var in ("FILM_EDITOR_HOME", "SPLICE87_HOME"):
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser()
    return default_home()
