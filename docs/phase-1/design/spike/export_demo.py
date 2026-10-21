import json, sys, tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import START, make_settings, sign_in

out = Path(sys.argv[1])
with tempfile.TemporaryDirectory() as d:
    with TestClient(create_app(make_settings(f"sqlite:///{d}/x.db"), FixedClock(START))) as c:
        sign_in(c)
        faults = c.get("/api/v1/simulation").json()["faults"]
        print([f["name"] for f in faults])
        fault = sys.argv[2] if len(sys.argv) > 2 else faults[0]["name"]
        c.put(f"/api/v1/simulation/faults/{fault}")
        topo = c.get("/api/v1/topology").json()
        incidents = c.get("/api/v1/incidents", params={"state": "open"}).json()
        out.write_text(json.dumps({"topology": topo, "incidents": incidents}, indent=1))
        print(fault, len(topo["resources"]), len(topo["relations"]), [i["title"] for i in incidents])
