"""Reproducible local benchmark runner: starts uvicorn, runs Locust headless, collects real metrics, and stops cleanly."""

import csv
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
VENV_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
if not VENV_PYTHON.exists():
    VENV_PYTHON = Path(sys.executable)


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        tmp = Path(tmpdir)
        db_path = tmp / "bench.db"
        csv_prefix = tmp / "locust_bench"

        env = os.environ.copy()
        for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(proxy_var, None)
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
        env["ASYNC_QUEUE_MODE"] = "inline"
        env["LLM_PROVIDER"] = "deterministic"
        env["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "100000"
        env["LOG_LEVEL"] = "WARNING"

        server = subprocess.Popen(
            [str(VENV_PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8019"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            base_url = "http://127.0.0.1:8019"
            probe_client = httpx.Client(trust_env=False, timeout=1.0)
            for _ in range(60):
                try:
                    r = probe_client.get(f"{base_url}/ready")
                    if r.status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(1.0)
            else:
                raise RuntimeError("Uvicorn benchmark server failed to become ready within 60s.")

            locust_exe = BACKEND_DIR / ".venv" / "Scripts" / "locust.exe"
            locust_cmd = [
                str(locust_exe) if locust_exe.exists() else "locust",
                "-f",
                str(ROOT_DIR / "benchmarks" / "locustfile.py"),
                "--headless",
                "-u",
                "12",
                "-r",
                "4",
                "-t",
                "20s",
                "--host",
                base_url,
                "--csv",
                str(csv_prefix),
                "--only-summary",
            ]
            subprocess.run(locust_cmd, check=True, env=env)

            # Fetch internal pipeline & agent telemetry
            api_client = httpx.Client(trust_env=False, timeout=5.0)
            login_res = api_client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "admin@trustlayer.ai", "password": "TrustLayerAdmin!2026"},
            ).json()
            headers = {"Authorization": f"Bearer {login_res['access_token']}"}
            health = api_client.get(f"{base_url}/api/v1/agents/status", headers=headers).json()
            dash = api_client.get(f"{base_url}/api/v1/dashboard/summary", headers=headers).json()

            stats_file = Path(f"{csv_prefix}_stats.csv")
            print("\n=== LOCUST HTTP BENCHMARK STATS ===")
            with stats_file.open("r", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    print(
                        f"{row['Name']:32s} | Reqs={row['Request Count']:>5s} | Fail={row['Failure Count']:>3s} | "
                        f"RPS={row['Requests/s']:>6s} | Avg={row['Average Response Time']:>6s}ms | "
                        f"P50={row['50%']:>5s}ms | P95={row['95%']:>5s}ms | P99={row['99%']:>5s}ms"
                    )

            print("\n=== INTERNAL PIPELINE TELEMETRY ===")
            print(f"Total conversations processed: {dash['total_calls']}")
            print(f"Pipeline avg_latency_ms={health['avg_latency_ms']}ms | p95_latency_ms={health['p95_latency_ms']}ms")
            for ag in health["agents"]:
                print(
                    f"  {ag['agent_name']:32s}: runs={ag['total_executions']} avg={ag['avg_duration_ms']}ms "
                    f"p95={ag['p95_duration_ms']}ms success={ag['success_rate_pct']}%"
                )
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
