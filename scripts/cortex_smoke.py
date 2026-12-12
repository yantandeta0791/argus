"""Run against the local director demo. No third-party packages."""

from urllib.request import Request, urlopen
import json


def review(question, language):
    payload = json.dumps(dict(question=question, language=language)).encode()
    request = Request(
        "http://127.0.0.1:8765/review",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=90) as response:
        assert response.headers["X-Decision-ID"]
        result = json.load(response)
        assert result["release"] == "demo-v1"
        return result["changes"]


if __name__ == "__main__":
    changes = review("Did the promotion earn more?", "en")
    assert changes == review("La promotion a-t-elle rapporté davantage ?", "fr")
    assert changes == dict(
        sales_pct=10,
        profit_cad=-14000,
        margin_bps=-400,
        stockout_pp=4,
        sales_effect_cad=30000,
        rate_effect_cad=-44000,
    )
    print("English and French release checks passed.")
