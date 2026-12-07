#!/usr/bin/env python3

import argparse
import os
import random
import sys
import time
import uuid
from urllib.parse import urljoin

import requests
import yaml
import validate

API = os.environ.get("LAB_API_URL", "http://api:8000")
VLANS = "/api/v1/vlans"
ACL = "/api/v1/acl/entries"


# 1. Read and validate the desired configuration

def load_intent(filename):
    ok, message = validate.validate(filename)

    if not ok:
        raise ValueError(
            f"YANG validation failed: {filename}\n{message}"
        )

    with open(filename) as f:
        return yaml.safe_load(f)


# 2. API client with safe retries

class Client:

    def __init__(self):
        self.token = None
        self.requests = 0

    def login(self):
        user = os.environ.get("LAB_USERNAME")
        password = os.environ.get("LAB_PASSWORD")

        if not user or not password:
            raise ValueError(
                "Set LAB_USERNAME and LAB_PASSWORD first"
            )

        r = requests.post(
            API + "/api/v1/auth/token",
            json={"username": user, "password": password},
            timeout=5
        )

        r.raise_for_status()
        self.token = r.json()["token"]

        print(f"Logged in as {user}")

    def request(self, method, path, body=None):

        if self.token is None:
            self.login()

        url = urljoin(API + "/", path)

        headers = {}

        # Generate once per logical POST operation.
        # Every retry uses the same key.
        if method == "POST":
            headers["Idempotency-Key"] = str(uuid.uuid4())

        failures = 0

        for attempt in range(1, 61):

            headers["Authorization"] = f"Bearer {self.token}"
            self.requests += 1

            try:
                r = requests.request(
                    method,
                    url,
                    json=body,
                    headers=headers,
                    timeout=5
                )

            except (requests.ConnectionError,
                    requests.Timeout) as e:

                print(f"{method} {path}: no response "
                      f"({type(e).__name__})")

                r = None

            if r is not None:

                if r.status_code == 401:
                    print("Token expired - logging in again")
                    self.login()
                    continue

                if r.status_code == 429:
                    wait = int(r.headers.get("Retry-After", "1"))
                    print(f"429 - waiting {wait}s")
                    time.sleep(wait)
                    continue

                if method == "DELETE" and r.status_code == 404:
                    print(f"DELETE {path}: already absent")
                    return r

                if r.status_code != 503:

                    if not r.ok:
                        raise RuntimeError(
                            f"{method} {path}: "
                            f"{r.status_code} {r.text}"
                        )

                    if r.headers.get("Idempotent-Replayed"):
                        print("Idempotent response replayed")

                    return r

                print(f"503 - service unavailable: {path}")

            failures += 1

            if failures >= 6:
                raise RuntimeError(
                    f"{method} {path}: retry limit reached"
                )

            wait = 2 ** (failures - 1) + random.random()

            if r is not None:
                wait = max(
                    wait,
                    int(r.headers.get("Retry-After", "1"))
                )

            print(f"Retrying in {wait:.2f}s")
            time.sleep(wait)

        raise RuntimeError("Too many request attempts")

    def get_all(self, path):
        items = []

        while path:
            r = self.request("GET", path)
            data = r.json()

            items.extend(data["items"])
            path = data.get("next")

        return items


# 3. Compare ACL contents, ignoring API-generated IDs

def normalise_acl(entry):
    return {
        "action": entry["action"],
        "src": entry["src"],
        "dst": entry["dst"],
        "protocol": entry.get("protocol", "any"),
        "port": entry.get("port"),
        "description": entry.get("description", "")
    }


# 4. Read the current state

def read_current(client):
    return {
        "vlans": client.get_all(VLANS),
        "acl": client.get_all(ACL)
    }


# 5. Build the change plan

def build_plan(intent, current):
    plan = []

    desired_vlans = {
        v["id"]: v["name"] for v in intent["vlans"]
    }

    current_vlans = {
        v["id"]: v["name"] for v in current["vlans"]
        if v["id"] != 1
    }

    for vid, name in sorted(desired_vlans.items()):

        if vid not in current_vlans:
            plan.append((
                "CREATE VLAN",
                "PUT",
                f"{VLANS}/{vid}",
                {"name": name}
            ))

        elif current_vlans[vid] != name:
            plan.append((
                "UPDATE VLAN",
                "PUT",
                f"{VLANS}/{vid}",
                {"name": name}
            ))

    for vid in sorted(current_vlans):

        if vid not in desired_vlans:
            plan.append((
                "DELETE VLAN",
                "DELETE",
                f"{VLANS}/{vid}",
                None
            ))

    remaining = [
        normalise_acl(a) for a in intent["acl"]
    ]

    # Match existing entries by content.
    # Remove unwanted entries and extra duplicates.
    for entry in current["acl"]:

        normalised = normalise_acl(entry)

        if normalised in remaining:
            remaining.remove(normalised)

        else:
            plan.append((
                "DELETE ACL",
                "DELETE",
                f"{ACL}/{entry['id']}",
                None
            ))

    for entry in remaining:
        plan.append((
            "CREATE ACL",
            "POST",
            ACL,
            entry
        ))

    return plan


# 6. Display the plan

def show_plan(plan):
    print("\n=== CHANGE PLAN ===")

    if not plan:
        print("Empty plan - no changes needed")
        return

    for label, method, path, body in plan:
        print(f"{label}: {method} {path}")

        if body is not None:
            print(f"  {body}")

    print(f"Total planned changes: {len(plan)}")


# 7. Apply the plan and verify the result

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("intent")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    intent = load_intent(args.intent)
    print("YANG validation passed")

    client = Client()

    current = read_current(client)
    plan = build_plan(intent, current)

    show_plan(plan)

    if args.dry_run:
        print("Dry-run complete - no writes performed")
        return

    print("\n=== APPLY ===")

    for label, method, path, body in plan:

        r = client.request(method, path, body)

        print(f"{label}: {r.status_code}")

    print("\n=== READ-BACK VERIFICATION ===")

    final = read_current(client)
    remaining = build_plan(intent, final)

    if remaining:
        show_plan(remaining)
        raise RuntimeError("Verification failed")

    print("Verification passed - API matches intent")
    print(f"Total resource requests: {client.requests}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError,
            requests.RequestException, yaml.YAMLError) as e:
        sys.exit(f"ERROR: {e}")
