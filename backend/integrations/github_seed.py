"""Copy the local case history into GitHub Issues (HISTORY_BACKEND=github), using the label convention:
customer:<id>, intent:<intent>, order:<order id>.

    cd backend && python -m integrations.github_seed     # needs GITHUB_TOKEN (Issues: read+write) and GITHUB_REPO

The app itself only needs Issues: *read*. Use a separate, short-lived token with write access for this seed.
"""
import httpx

from app import db
from app.config import settings


def main() -> None:
    if not settings.github_token or not settings.github_repo:
        raise SystemExit("Set GITHUB_TOKEN and GITHUB_REPO (owner/name).")
    db.init_db()
    base = f"https://api.github.com/repos/{settings.github_repo}"
    headers = {"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    with httpx.Client(headers=headers, timeout=10) as h:
        for i in db.rows("SELECT customer_id,intent,order_id,summary,outcome FROM interactions ORDER BY id"):
            labels = [f"customer:{i['customer_id']}", f"intent:{i['intent']}"] + ([f"order:{i['order_id']}"] if i["order_id"] else [])
            r = h.post(f"{base}/issues", json={"title": (i["summary"] or i["intent"])[:200], "labels": labels,
                                               "body": f"Imported from the support agent. Outcome: {i['outcome']}"})
            r.raise_for_status()
            print("created", r.json()["html_url"])


if __name__ == "__main__":
    main()
