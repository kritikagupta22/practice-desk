"""Upload official demo fixtures into seeded workspaces via the live REST API."""
import argparse
import mimetypes
import time
from pathlib import Path
import httpx

DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "UBI_SDE_Dense_Demo_Fixtures"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    parser.add_argument("--fixtures-dir", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--email", default="owner.a@practicedesk.example")
    parser.add_argument("--password", default="DemoPass123!")
    args = parser.parse_args()

    with httpx.Client(timeout=60.0) as client:
        client.post(f"{args.api}/system/seed-demo")
        login = client.post(f"{args.api}/auth/login", json={"email": args.email, "password": args.password})
        login.raise_for_status()
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        ws_list = client.get(f"{args.api}/clients", headers=headers).json()
        ws_by_name = {w["name"]: w["id"] for w in ws_list}

        mapping = {
            "01_Juniper_Transit": ws_by_name.get("Juniper Transit"),
            "02_Meridian_Venue_Works": ws_by_name.get("Meridian Venue Works"),
            "03_Cedar_Fulfilment": ws_by_name.get("Cedar Fulfilment"),
        }

        doc_ids = []
        for folder, ws_id in mapping.items():
            if not ws_id:
                continue
            folder_path = args.fixtures_dir / folder
            for file_path in sorted(folder_path.iterdir()):
                if not file_path.is_file():
                    continue
                mime = mimetypes.guess_type(file_path.name)[0] or "application/pdf"
                with open(file_path, "rb") as f:
                    resp = client.post(
                        f"{args.api}/clients/{ws_id}/documents",
                        headers=headers,
                        files=[("files", (file_path.name, f.read(), mime))],
                    )
                resp.raise_for_status()
                res = resp.json()["results"][0]
                doc_ids.append((file_path.name, res["document"]["id"]))
                print(f"Uploaded {folder}/{file_path.name} -> {res['document']['id']} ({res['document']['status']})")

        # Poll until all uploaded docs finish
        pending = set(doc_ids)
        while pending:
            still = set()
            for name, doc_id in pending:
                st = client.get(f"{args.api}/documents/{doc_id}/status", headers=headers).json()["document"]
                if st["status"] in ("READY", "FAILED"):
                    print(f"Finished {name}: {st['status']} ({st['detailed_stage']})")
                else:
                    still.add((name, doc_id))
            pending = still
            if pending:
                time.sleep(1.0)


if __name__ == "__main__":
    main()
