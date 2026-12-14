"""Run against the deployed staging API; never print credentials or tokens."""
import os
from getpass import getpass

import httpx

def main():
    base = os.environ.get("SMOKE_API_URL", "").rstrip("/")
    if base != "https://meter-app.trupabranding.com/api/v1":
        raise SystemExit("Set SMOKE_API_URL to the approved staging API")
    email = os.environ.get("SEED_USER_EMAIL") or input("Email: ")
    password = getpass("Password: ")
    origin = "https://meter-web.trupabranding.com"
    with httpx.Client(base_url=base, timeout=30, headers={"Origin": origin}) as client:
        def expect(response, code):
            if response.status_code != code:
                raise SystemExit(f"{response.request.method} {response.request.url.path}: expected {code}, got {response.status_code}")
            return response
        expect(client.options("/auth/login", headers={
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization,cache-control,pragma,expires",
        }), 200)
        preflight = client.options("/auth/login", headers={"Access-Control-Request-Method": "POST"})
        if preflight.headers.get("access-control-allow-origin") != origin:
            raise SystemExit("CORS origin mismatch")
        expect(client.post("/auth/login", json={"email": email, "password": password + "!invalid"}), 401)
        tokens = expect(client.post("/auth/login", json={"email": email, "password": password}), 200).json()["data"]
        def bearer(token):
            return {"Authorization": "Bearer " + token}
        try:
            user = expect(client.get("/auth/me", headers=bearer(tokens["access_token"])), 200).json()["data"]
            if user["email"] != email or user["role"] != "admin" or user["status"] != "active":
                raise SystemExit("Unexpected authenticated user or role")
            old_refresh = tokens["refresh_token"]
            tokens = expect(client.post("/auth/refresh", json={"refresh_token": old_refresh}), 200).json()["data"]
            expect(client.post("/auth/refresh", json={"refresh_token": old_refresh}), 401)
            expect(client.get("/auth/me", headers=bearer(tokens["access_token"])), 200)
        finally:
            expect(client.post("/auth/logout", headers=bearer(tokens["access_token"])), 200)
        expect(client.get("/auth/me", headers=bearer(tokens["access_token"])), 401)
        expect(client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}), 401)
    print("PASS: CORS, invalid password, login, identity, refresh rotation, logout and revocation")

if __name__ == "__main__":
    main()
