"""python -m devidp                 run the dev identity provider on :9000
python -m devidp token dana       sign in headlessly and print an access token (for curl)"""
import argparse
import os
import sys

import httpx


def main() -> None:
    ap = argparse.ArgumentParser(prog="devidp", description="Development OIDC provider (not for production)")
    sub = ap.add_subparsers(dest="cmd")
    tok = sub.add_parser("token", help="sign in as a test user and print the access token")
    tok.add_argument("username")
    tok.add_argument("--issuer", default=os.getenv("DEVIDP_ISSUER", "http://localhost:9000"))
    tok.add_argument("--password", default=os.getenv("DEVIDP_PASSWORD", "devpass"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    a = ap.parse_args()

    if a.cmd == "token":
        from .login import LoginFailed, login
        try:
            with httpx.Client(timeout=5) as http:
                print(login(http, a.issuer, a.username, a.password)["access_token"])
        except (LoginFailed, httpx.HTTPError) as e:
            sys.exit(f"login failed: {e}")
        return

    import uvicorn
    print("WARNING: development identity provider. Test users and an in-memory key; never expose it.", file=sys.stderr)
    uvicorn.run("devidp.app:app", host=a.host, port=a.port)


if __name__ == "__main__":
    main()
