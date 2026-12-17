"""A small command-line client for the fleet server's API (Step 11b).

This is what a warehouse system (WMS) or a script does: it never talks to robots, only to
the fleet server.

    python3 fleet_client.py status
    python3 fleet_client.py robots
    python3 fleet_client.py mission AP-3
    python3 fleet_client.py putaway IN3 S0042 AP-2      (robot and destination are optional)
    python3 fleet_client.py pick 3                      (a pick task with 3 orders)
    python3 fleet_client.py order "SKU-0042 x2, SKU-0107"
    python3 fleet_client.py tasks
    python3 fleet_client.py cancel M4
    python3 fleet_client.py command L-2 pause
    python3 fleet_client.py watch                       (live events until Ctrl+C)

Set FLEET_URL (default http://localhost:8000) and FLEET_API_KEY if the server uses one.
"""
import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("FLEET_URL", "http://localhost:8000").rstrip("/") + "/fleet/v1"
HEADERS = {"Content-Type": "application/json", **({"X-API-Key": os.environ["FLEET_API_KEY"]}
                                                  if os.environ.get("FLEET_API_KEY") else {})}


def call(method, path, body=None):
    req = urllib.request.Request(URL + path, method=method, headers=HEADERS,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{e.code}: {json.load(e).get('error')}")


def watch():
    req = urllib.request.Request(URL + "/events/stream", headers=HEADERS)
    with urllib.request.urlopen(req) as r:
        for line in r:
            if line.startswith(b"data: "):
                e = json.loads(line[6:])
                rest = {k: v for k, v in e.items() if k not in ("id", "t", "clock", "type")}
                print(f"{e['clock']}  {e['type']:<13} " + "  ".join(f"{k}={v}" for k, v in rest.items()), flush=True)


def main(args):
    if not args or args[0] in ("-h", "--help"):
        return print(__doc__)
    cmd, rest = args[0], args[1:]
    if cmd == "status":
        s = call("GET", "/status")
        print(f"Day {s['day']} {s['clock']} · {s['shift']}{' (break)' if s['on_break'] else ''} · "
              f"{s['busy']}/{s['robots']} robots busy · {s['pick_tasks_done']} pick tasks done")
    elif cmd == "robots":
        for r in call("GET", "/robots")["robots"]:
            t = r["task"]
            print(f"{r['id']:<5} {r['battery']:>5.1f}%  {(r['position']['place'] or r['position']['point'] or ''):<10} "
                  + (f"{t['kind']}: {t['from']} -> {t['to']}" if t else r["status"]))
    elif cmd == "mission":
        m = call("GET", f"/robots/{rest[0]}/mission")
        if not m["mission"]:
            return print(f"{m['robot']}: no mission ({m['status']})")
        print(f"{m['robot']} mission {m['mission']}: {m['task']} {m['source']} -> {m['dest']}")
        for s in m["steps"]:
            print(f"  {s['step']:>2}. {s['action']:<10} {s['place']:<22} {s.get('point') or '':<8} {s['state']}")
    elif cmd in ("putaway", "extract", "wrap", "unwrap"):
        body = {"type": cmd, "source": rest[0], "dest": rest[1] if len(rest) > 1 else None,
                "robot": rest[2] if len(rest) > 2 else None}
        print(call("POST", "/tasks", body))
    elif cmd == "pick":
        print(call("POST", "/tasks", {"type": "pick", "orders": int(rest[0]) if rest else None}))
    elif cmd == "order":
        print(call("POST", "/orders", {"items": rest[0]}))
    elif cmd == "tasks":
        for t in call("GET", "/tasks")["tasks"]:
            src = t.get("source") or ", ".join(t.get("stops", [])[:4])
            print(f"{t['id']:<6} {t['type']:<8} {t['status']:<10} {t['robot'] or '-':<5} {src} -> {t.get('dest') or '-'}")
    elif cmd == "cancel":
        print(call("DELETE", f"/tasks/{rest[0]}"))
    elif cmd == "command":
        print(call("POST", f"/robots/{rest[0]}/commands", {"action": rest[1]}))
    elif cmd == "watch":
        try:
            watch()
        except KeyboardInterrupt:
            pass
    else:
        sys.exit(f"unknown command {cmd}; try --help")


if __name__ == "__main__":
    main(sys.argv[1:])
