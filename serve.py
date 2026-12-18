"""
serve.py

Starts an app version on a chosen dataset, without changing the app's files:

    python serve.py --port 8001                                   # this folder, data-v2
    python serve.py --app-dir C:\\path\\to\\thesis-v02 --port 8002 --env-file .env

Steps: put --app-dir first on the import path, load --env-file (existing
environment variables win, as with the app's own load_dotenv), import that
version's sap_mock, replace its data with the dataset (dataset.apply), then
import main (so llm_handler builds its tool enums from the new data), add a
read-only GET /dataset route that reports which dataset is loaded, and run
uvicorn. eval_runner.py checks GET /dataset before a run.

Never use port 8000 (reserved for the user's own server).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build_app(app_dir: Path, data_path: Path, env_file: Path | None = None):
    sys.path.insert(0, str(app_dir))
    if str(HERE) not in sys.path:
        sys.path.append(str(HERE))            # for dataset.py when app_dir is elsewhere
    if env_file:
        from dotenv import load_dotenv
        load_dotenv(env_file)                 # does not override existing variables
    import dataset
    import sap_mock
    if Path(sap_mock.__file__).resolve().parent != app_dir.resolve():
        raise RuntimeError(f"sap_mock was imported from {sap_mock.__file__}, not {app_dir}")
    data = dataset.load(data_path)
    dataset.apply(sap_mock, data)
    import main
    info = {**dataset.describe(data), "app_dir": str(app_dir.resolve())}

    @main.app.get("/dataset", include_in_schema=False)
    def loaded_dataset():
        return info

    return main.app, info


def main() -> None:
    p = argparse.ArgumentParser(description="Run an app version on a synthetic dataset.")
    p.add_argument("--app-dir", type=Path, default=HERE)
    p.add_argument("--data", type=Path, default=HERE / "data" / "sap_data_v2.json")
    p.add_argument("--env-file", type=Path, help="e.g. the Thesis .env, or .env.groq")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    args = p.parse_args()
    if args.port == 8000:
        sys.exit("Port 8000 is reserved for your own server; use 8001 or higher.")
    app_dir, data = args.app_dir.resolve(), args.data.resolve()   # resolve before chdir
    env_file = args.env_file.resolve() if args.env_file else None
    os.chdir(app_dir)
    app, info = build_app(app_dir, data, env_file)
    print(f"Serving {info['app_dir']} with {info['dataset']} ({info['sha256'][:12]}) "
          f"on http://{args.host}:{args.port}")
    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
