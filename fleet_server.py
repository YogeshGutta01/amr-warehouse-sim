"""The central fleet server (Step 11b).

Runs the fleet (the simulated robots), the manager's dashboard and the fleet API in one
process:

    python3 fleet_server.py                     dashboard + API on http://localhost:8000
    HOST=0.0.0.0 python3 fleet_server.py        reachable from other devices on your network
    FLEET_API_KEY=secret python3 fleet_server.py   the API then needs the header X-API-Key: secret

API: http://localhost:8000/fleet/v1 (see fleet_api.py). Example client: fleet_client.py.
"""
import sys

import dashboard

if __name__ == "__main__":
    print("Fleet server: API at http://localhost:%d/fleet/v1" % dashboard.PORT)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dashboard.main(args[0] if args else dashboard.DEFAULT_LAYOUT, open_browser="--no-browser" not in sys.argv)
