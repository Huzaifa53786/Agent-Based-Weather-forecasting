from pathlib import Path
import os

import hopsworks
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_DIR = ROOT / "artifacts"

load_dotenv(ROOT / ".env")

project_name = (os.getenv("HOPSWORKS_PROJECT_NAME") or "").strip()
api_key = (os.getenv("HOPSWORKS_API_KEY") or "").strip()

if not project_name or not api_key:
    raise RuntimeError("Set HOPSWORKS_PROJECT_NAME and HOPSWORKS_API_KEY in .env")

models = [
    (
        "karachi_sarimax_t2m",
        ARTIFACT_DIR / "sarimax_t2m.pkl",
        0.465,
        "SARIMAX T2M state for forecast hours 1-23; state extended through 2026-12-03.",
    ),
    (
        "karachi_sarimax_rh2m",
        ARTIFACT_DIR / "sarimax_rh2m.pkl",
        4.583,
        "SARIMAX RH2M state for forecast hours 1-23; state extended through 2026-12-03.",
    ),
]

project = hopsworks.login(
    project=project_name,
    api_key_value=api_key,
    engine="python",
)
registry = project.get_model_registry()

for name, model_path, test_mae, description in models:
    if not model_path.is_file():
        raise FileNotFoundError(f"Model artifact not found: {model_path}")

    registered_model = registry.python.create_model(
        name=name,
        metrics={"pooled_test_mae": test_mae},
        description=description,
    )
    registered_model.save(str(model_path))
    print(f"Registered {name} from {model_path.name}")