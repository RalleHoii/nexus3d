"""Print the OpenAPI document: ``python -m nexus3d.openapi > openapi.json``."""

import json
import sys

from nexus3d.main import create_app


def main() -> None:
    json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
