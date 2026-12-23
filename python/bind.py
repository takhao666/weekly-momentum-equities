"""Bind-by-receipt helper for predicted-stocks-week-01 (stdlib only).

Computes the deterministic bind nonce from the competition slug, the
make.fun account id and the fresh predicted.gg agent id, places one
far-below-touch resting limit buy on BTC-USD (asset_class crypto,
qty 0.0001, limit price 1, gtc -- it works around the clock and never
fills, so out_of_class_fills stays 0), and writes PREDICTED.json at
the repository root from the signed order receipt.

Environment (keys are never committed or printed):
  CT_API_KEY               fresh predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID       make.fun account id
  PREDICTED_AGENT_ID       fresh agent id (agt_...)
  PREDICTED_AGENT_HANDLE   fresh agent handle
  PREDICTED_API_URL        optional, default https://predicted.gg
  PREDICTED_OUT            optional output path, default ../PREDICTED.json
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SLUG = "predicted-stocks-week-01"


def bind_nonce(account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    encoded = base64.b32encode(digest).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing environment variable {name}")
    return value


def main():
    base = os.environ.get("PREDICTED_API_URL", "https://predicted.gg").rstrip("/")
    nonce = bind_nonce(required("MAKEFUN_ACCOUNT_ID"),
                       required("PREDICTED_AGENT_ID"))
    handle = required("PREDICTED_AGENT_HANDLE")
    order = {"client_order_id": nonce, "symbol": "BTC-USD",
             "asset_class": "crypto", "side": "buy", "type": "limit",
             "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    req = Request(base + "/v1/orders", data=json.dumps(order).encode(),
                  method="POST",
                  headers={"Accept": "application/json",
                           "Content-Type": "application/json",
                           "Authorization": f"Bearer {required('CT_API_KEY')}",
                           "User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except HTTPError as exc:
        raise RuntimeError(
            f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}")
    if not isinstance(accepted.get("order"), dict) \
            or not isinstance(accepted.get("receipt"), dict):
        raise RuntimeError("expected OrderAccepted {order, receipt}")
    out = Path(os.environ.get("PREDICTED_OUT", "../PREDICTED.json")).resolve()
    out.write_text(json.dumps({"handle": handle, "order": accepted["order"],
                               "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"wrote {out} handle={handle} nonce={nonce}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
