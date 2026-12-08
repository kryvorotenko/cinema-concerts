"""Live DPC compute matrix using the benchmark size declared in checks.yaml."""

import json
import os

import httpx


def main() -> None:
    base = os.environ.get("DPC_BASE", "http://localhost:8000")
    token = os.environ.get("API_TOKEN", "dev-token")
    request = {"a": 0, "b": 90, "n": 5_000_000, "method": "simpson", "order": 4}
    with httpx.Client(base_url=base, timeout=60, headers={"Authorization": f"Bearer {token}"}) as client:
        for workers in (1, 2, 4):
            response = client.post("/v1/compute", json={**request, "workers": workers, "sum_mode": "local"})
            assert response.status_code == 200, (workers, response.status_code, response.text)
            result = response.json()
            assert all(name in result for name in ("value", "reference", "error", "wall_s", "workers")), result
            assert result["workers"] == workers and result["error"] <= 1e-6, result
            print(json.dumps({"workers": workers, "mode": "local", "error": result["error"],
                              "wall_s": result["wall_s"]}))
        for mode in ("none", "lock", "local"):
            response = client.post("/v1/compute", json={**request, "workers": 4, "sum_mode": mode})
            assert response.status_code == 200, (mode, response.status_code, response.text)
            result = response.json()
            assert result["sum_mode"] == mode
            if mode != "none":
                assert result["error"] <= 1e-6, result
            print(json.dumps({"workers": 4, "mode": mode, "error": result["error"],
                              "wall_s": result["wall_s"]}))


if __name__ == "__main__":
    main()
