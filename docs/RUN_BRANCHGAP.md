# Run BranchGap locally

BranchGap is a local analyst workspace for location studies and property verification in Sri Lanka.

## Install and start

Use Python 3.12 or later with pip. Open a terminal in the repository root, where `README.md` and `scripts/` are located.

On a fresh checkout, install the pinned dependencies:

```sh
python3 -m pip install --target .dependencies -r requirements.lock
```

Start the application:

```sh
./scripts/start.sh
```

Open [the BranchGap dashboard](http://127.0.0.1:8000) and enter the analyst access key printed in the terminal. Keep the terminal open while you use the dashboard. Press `Ctrl+C` in that terminal to stop the server. The startup script generates a new key on each restart unless `BRANCHGAP_TOKEN` is set.

## Troubleshoot the preview

If your IDE shows an old portfolio page or another site, open [the dashboard with a fresh URL](http://127.0.0.1:8000/?branchgap=dashboard) in a regular browser tab. If the old page persists, reload with `Ctrl+Shift+R` or open the link in a private window.

To verify the server is responding, open [the API health endpoint](http://127.0.0.1:8000/api/v1/health). A running instance returns JSON with `"status": "ok"`.

If port 8000 is already in use by another application, start BranchGap on a different port:

```sh
PORT=8001 ./scripts/start.sh
```

Then open [BranchGap on port 8001](http://127.0.0.1:8001).

See the [project README](../README.md) for the first analyst workflow and configuration details.
