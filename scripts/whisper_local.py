#!/usr/bin/env python3
"""Local whisper.cpp discovery shared by song_manifest.py (lyric matching) and transcribe.py (catalogue dialogue).

Resolution, read at call time (never at import):
  model      --model, else FILM_EDITOR_WHISPER_MODEL, else <data home>/models/ggml-large-v3-turbo.bin
  VAD model  --vad-model, else FILM_EDITOR_WHISPER_VAD_MODEL, else <data home>/models/ggml-silero-v5.1.2.bin (optional)
  binary     --whisper-cli, else FILM_EDITOR_WHISPER_CLI, else whisper-cli on PATH
The data home is FILM_EDITOR_HOME, else ~/.splice87 (splice_home.py). Models are downloaded by the director, never
by a script; audio never leaves the machine.

  whisper_local.py           print the resolved paths and whether they exist (JSON)
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from splice_home import data_home  # noqa: E402

DEFAULT_MODEL = "models/ggml-large-v3-turbo.bin"   # relative to the data home
DEFAULT_VAD_MODEL = "models/ggml-silero-v5.1.2.bin"
CLI_HINT = "install whisper.cpp (brew install whisper-cpp), or set FILM_EDITOR_WHISPER_CLI"


def models_dir():
    return data_home() / "models"


def model_path(explicit=None):
    return Path(os.path.expanduser(explicit or os.environ.get("FILM_EDITOR_WHISPER_MODEL")
                                   or str(data_home() / DEFAULT_MODEL)))


def vad_model_path(explicit=None):
    return Path(os.path.expanduser(explicit or os.environ.get("FILM_EDITOR_WHISPER_VAD_MODEL")
                                   or str(data_home() / DEFAULT_VAD_MODEL)))


def cli(explicit=None):
    return explicit or os.environ.get("FILM_EDITOR_WHISPER_CLI") or "whisper-cli"


def cli_found(binary):
    return bool(shutil.which(binary)) or Path(binary).is_file()


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    m, v, c = model_path(), vad_model_path(), cli()
    print(json.dumps({"model": str(m), "model_exists": m.is_file(), "vad_model": str(v), "vad_exists": v.is_file(),
                      "whisper_cli": c, "whisper_cli_found": cli_found(c)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
