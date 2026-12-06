# The reference AIM

The smallest service that meets the AIM interface of COMPAT.md section
8: it serves a manifest, answers cost queries, returns results, and
reports what it used.  The old project never provided one.  One file,
standard library only.

    python3 aim/reference_aim.py 4000

| Endpoint                | Method | Cost (units of 10^-6 HyPC) | Notes                         |
|-------------------------|--------|----------------------------|-------------------------------|
| `/manifest.json`        | GET    | —                          | the manifest                  |
| `/add`                  | POST   | 2                          | `{"a": 2, "b": 3}` → `{"sum": 5}` |
| `/echo`                 | POST   | 1 per byte of body         | returns the body              |
| `/time`                 | GET    | 0                          | `is_public`: no signature     |
| `/whoami`               | GET    | 1                          | what the AIM sees of the caller |
| `/secret`               | GET    | 0                          | `private_endpoint`: admin listener only |
| `/passive_receipts`     | GET    | 0                          | for the `passive_receipts` label |

A cost query is a request with a `cost_only` header; the reply is
`{"costs": [{"currency": "HyPC", "min", "max", "estimated_cost"}]}`.
A call replies with the result and a `costs` header,
`[{"currency": "HyPC", "used": n}]`.

The node forwards none of the client's headers but `tx-sender`,
`hypc_user`, `hypc_is_private` and `aim-header-*` (COMPAT.md 8.4), and
sends every POST as `application/octet-stream`; `/echo` decides for
itself whether the body is JSON.

To try it without a node:

    curl -s http://127.0.0.1:4000/manifest.json
    curl -s -H 'cost_only: 1' -d '{"a":2,"b":3}' http://127.0.0.1:4000/add
    curl -si -d '{"a":2,"b":3}' http://127.0.0.1:4000/add

`aim/Dockerfile` builds it as a container with the labels the node reads.
