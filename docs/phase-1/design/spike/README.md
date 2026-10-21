# City design spike (M8a)

Prototype that rendered the images in `../`. Not product code: plain three.js, no tests,
not part of the build. The city view itself is built in M8b under `web/src/`.

Reproduce:

```sh
# 1. Demo topology with an active fault (from backend/)
PYTHONPATH=. uv run python ../docs/phase-1/design/spike/export_demo.py <dir>/demo.json database-outage
# 2. Next to city.html/city.js/demo.json, link three.js from web/node_modules
ln -s "$(readlink -f web/node_modules/three)" <dir>/three
# 3. Serve <dir> and open city.html?style=neon|diorama|holo|mono (&focus=incident)
python3 -m http.server -d <dir> 8765
```

Rendered headless with Chromium and SwiftShader (software WebGL) at 1600×1000.
