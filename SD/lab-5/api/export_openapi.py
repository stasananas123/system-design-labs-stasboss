"""Generate openapi.yaml from the source definitions:  python export_openapi.py"""
import sys, yaml
sys.path.insert(0, ".")
from app.main import build_openapi  # noqa: E402

doc = build_openapi()
open("openapi.yaml", "w").write(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
print(f"OpenAPI {doc['openapi']}: {sum(len(v) for v in doc['paths'].values())} operations, "
      f"{len(doc['paths'])} paths, {len(doc['components']['schemas'])} schemas -> openapi.yaml")
