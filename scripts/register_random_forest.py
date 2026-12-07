from pathlib import Path
import os

import hopsworks
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "artifacts" / "random_forest_weather.joblib"

load_dotenv(ROOT / ".env")

project_name = (os.getenv("HOPSWORKS_PROJECT_NAME") or "").strip()
api_key = (os.getenv("HOPSWORKS_API_KEY") or "").strip()

if not project_name or not api_key:
    raise RuntimeError("Set HOPSWORKS_PROJECT_NAME and HOPSWORKS_API_KEY in .env")
if not MODEL_PATH.is_file():
    raise FileNotFoundError(f"Random Forest artifact not found: {MODEL_PATH}")

project = hopsworks.login(
    project=project_name,
    api_key_value=api_key,
    engine="python",
)
registry = project.get_model_registry()

model = registry.sklearn.create_model(
    name="karachi_random_forest_weather",
    description=(
        "Random Forest candidate used by the frozen Karachi weather and rain "
        "routing. See reports/model_selection.md for selected horizons and metrics."
    ),
)
model.save(str(MODEL_PATH), keep_original_files=True)

print(f"Registered karachi_random_forest_weather from {MODEL_PATH.name}")