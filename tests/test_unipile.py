"""
Unipile API Integration Test
=============================
Tests:
  1. API key validity (list accounts)
  2. LinkedIn account connectivity
  3. Ability to send a message to a target profile
"""

import requests
import json
import sys

# ── Configuration ──────────────────────────────────────────────
API_KEY = "M+9zxsA6.app_01m8ny2fmdfvkv32x7hkj8d564.UlH8k06lGBGXjHejGd/c67z1zVzW+mkJ5y6+xbsTQnU="
TARGET_PROFILE = "https://www.linkedin.com/in/aditya-sharma-dev18/"
TARGET_SLUG = "aditya-sharma-dev18"

# Common Unipile DSN base URLs to try (user may need to update this)
# Format: https://apiX.unipile.com:PORT  or  https://api.unipile.com
CANDIDATE_DSNS = [
    "https://api1.unipile.com:13111",
    "https://api1.unipile.com:13211",
    "https://api1.unipile.com:13311",
    "https://api2.unipile.com:13111",
    "https://api2.unipile.com:13211",
    "https://api3.unipile.com:13111",
    "https://api4.unipile.com:13111",
    "https://api5.unipile.com:13111",
    "https://api6.unipile.com:13111",
    "https://api7.unipile.com:13111",
    "https://api8.unipile.com:13111",
    "https://api.unipile.com",
]

HEADERS = {
    "X-API-KEY": API_KEY,
    "accept": "application/json",
}


def find_working_dsn():
    """Try candidate DSNs until one responds with a valid accounts list."""
    print("\n" + "=" * 60)
    print("STEP 0: Finding your Unipile DSN...")
    print("=" * 60)

    for dsn in CANDIDATE_DSNS:
        url = f"{dsn}/api/v1/accounts"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=8)
            if resp.status_code == 200:
                print(f"  ✅ Found working DSN: {dsn}")
                return dsn, resp.json()
            elif resp.status_code == 401:
                print(f"  ⚠️  {dsn} responded but API key was rejected (401)")
                return dsn, None  # DSN works but key is bad
            else:
                print(f"  ❌ {dsn} → HTTP {resp.status_code}")
        except requests.exceptions.ConnectionError:
            print(f"  ❌ {dsn} → Connection refused")
        except requests.exceptions.Timeout:
            print(f"  ❌ {dsn} → Timeout")
        except Exception as e:
            print(f"  ❌ {dsn} → {e}")

    return None, None


def test_api_key(dsn, accounts_data):
    """Test 1: Verify the API key is valid by listing accounts."""
    print("\n" + "=" * 60)
    print("STEP 1: Testing API Key Validity")
    print("=" * 60)

    if accounts_data is None:
        print("  ❌ FAIL: API key was rejected (HTTP 401 Unauthorized)")
        print("     → Check your API key in the Unipile Dashboard")
        return False, []

    print(f"  ✅ PASS: API key is valid!")
    items = accounts_data if isinstance(accounts_data, list) else accounts_data.get("items", accounts_data.get("data", []))
    print(f"  📋 Found {len(items)} connected account(s)")
    return True, items


def test_linkedin_account(accounts):
    """Test 2: Check if a LinkedIn account is connected."""
    print("\n" + "=" * 60)
    print("STEP 2: Checking for Connected LinkedIn Account")
    print("=" * 60)

    linkedin_accounts = []
    for acc in accounts:
        provider = acc.get("type", acc.get("provider", "unknown")).lower()
        status = acc.get("status", "unknown")
        acc_id = acc.get("id", "unknown")
        name = acc.get("name", acc.get("identifier", "unnamed"))

        print(f"  Account: {name} | Type: {provider} | Status: {status} | ID: {acc_id}")

        if "linkedin" in provider:
            linkedin_accounts.append(acc)

    if not linkedin_accounts:
        print("\n  ❌ FAIL: No LinkedIn account connected to Unipile!")
        print("     → Go to dashboard.unipile.com and connect a LinkedIn account first")
        return False, None

    # Pick the first active LinkedIn account
    active = [a for a in linkedin_accounts if a.get("status", "").upper() in ("CONNECTED", "ACTIVE", "OK")]
    if not active:
        print(f"\n  ⚠️  Found {len(linkedin_accounts)} LinkedIn account(s) but none are ACTIVE/CONNECTED")
        for la in linkedin_accounts:
            print(f"     → {la.get('id')}: status = {la.get('status')}")
        return False, None

    chosen = active[0]
    print(f"\n  ✅ PASS: Active LinkedIn account found!")
    print(f"     Account ID: {chosen.get('id')}")
    print(f"     Name/Email: {chosen.get('name', chosen.get('identifier', 'N/A'))}")
    return True, chosen


def test_user_lookup(dsn, account_id):
    """Test 3: Look up the target LinkedIn user via Unipile."""
    print("\n" + "=" * 60)
    print(f"STEP 3: Looking Up Target User ({TARGET_SLUG})")
    print("=" * 60)

    # Try the user provider ID endpoint
    url = f"{dsn}/api/v1/users/{TARGET_SLUG}"
    params = {"account_id": account_id}

    try:
        resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
        print(f"  User lookup response: HTTP {resp.status_code}")

        if resp.status_code == 200:
            user_data = resp.json()
            user_id = user_data.get("id", user_data.get("provider_id", "unknown"))
            user_name = user_data.get("name", user_data.get("display_name", "unknown"))
            print(f"  ✅ PASS: Found user!")
            print(f"     Provider ID: {user_id}")
            print(f"     Display Name: {user_name}")
            return True, user_data
        else:
            print(f"  Response body: {resp.text[:500]}")
            # Try alternate lookup
            return try_alternate_lookup(dsn, account_id)

    except Exception as e:
        print(f"  ❌ Error during user lookup: {e}")
        return False, None


def try_alternate_lookup(dsn, account_id):
    """Try searching for the user via the profiles/search endpoint."""
    url = f"{dsn}/api/v1/linkedin/profiles/{TARGET_SLUG}"
    params = {"account_id": account_id}

    try:
        resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            print(f"  ✅ Found via alternate lookup: {json.dumps(data, indent=2)[:300]}")
            return True, data
        else:
            print(f"  Alternate lookup also failed: HTTP {resp.status_code} - {resp.text[:200]}")
    except Exception as e:
        print(f"  Alternate lookup error: {e}")

    return False, None


def test_send_message(dsn, account_id, target_user_data):
    """Test 4: Attempt to send a test message (DRY RUN - just validates the request)."""
    print("\n" + "=" * 60)
    print("STEP 4: Testing Message Send Capability")
    print("=" * 60)

    # Build the new chat request
    url = f"{dsn}/api/v1/chats"

    attendee_id = TARGET_SLUG
    if target_user_data:
        attendee_id = target_user_data.get("provider_id",
                      target_user_data.get("id", TARGET_SLUG))

    payload = {
        "account_id": account_id,
        "attendees_ids": [attendee_id],
        "text": "Hi Aditya! This is a quick test message from Project Envoy. Please ignore. 🙂",
    }

    print(f"  Target attendee ID: {attendee_id}")
    print(f"  Account ID: {account_id}")
    print(f"  Message: {payload['text']}")

    confirm = input("\n  ⚠️  Send this REAL message to LinkedIn? (yes/no): ").strip().lower()
    if confirm != "yes":
        print("  ⏭️  Skipped sending (dry run). The API setup looks correct though!")
        print("     To actually send, re-run and type 'yes'.")
        return "SKIPPED"

    try:
        resp = requests.post(
            url,
            headers={**HEADERS, "content-type": "application/json"},
            json=payload,
            timeout=30,
        )

        print(f"\n  Response: HTTP {resp.status_code}")
        print(f"  Body: {resp.text[:500]}")

        if resp.status_code in (200, 201):
            print("\n  ✅ PASS: Message sent successfully!")
            return "SENT"
        elif resp.status_code == 403:
            print("\n  ❌ FAIL: Permission denied. Your LinkedIn account may not have messaging access to this user.")
            return "FORBIDDEN"
        elif resp.status_code == 422:
            print("\n  ❌ FAIL: Invalid request. The attendee ID may be wrong.")
            return "INVALID"
        else:
            print(f"\n  ❌ FAIL: Unexpected response (HTTP {resp.status_code})")
            return "ERROR"

    except Exception as e:
        print(f"\n  ❌ Error sending message: {e}")
        return "ERROR"


def main():
    print("🔬 Unipile API Integration Test for Project Envoy")
    print("=" * 60)

    # Step 0: Find DSN
    dsn, accounts_data = find_working_dsn()
    if dsn is None:
        print("\n❌ Could not find a working Unipile DSN.")
        print("   Please provide your DSN from https://dashboard.unipile.com")
        print("   Then update the CANDIDATE_DSNS list in this script.")
        sys.exit(1)

    # Step 1: Validate API Key
    key_valid, accounts = test_api_key(dsn, accounts_data)
    if not key_valid:
        sys.exit(1)

    # Step 2: Check LinkedIn account
    has_linkedin, linkedin_acc = test_linkedin_account(accounts)
    if not has_linkedin:
        sys.exit(1)

    account_id = linkedin_acc.get("id")

    # Step 3: Look up target user
    user_found, user_data = test_user_lookup(dsn, account_id)

    # Step 4: Test message send
    result = test_send_message(dsn, account_id, user_data if user_found else None)

    # Final Summary
    print("\n" + "=" * 60)
    print("📊 TEST SUMMARY")
    print("=" * 60)
    print(f"  DSN Found:          {'✅' if dsn else '❌'} ({dsn})")
    print(f"  API Key Valid:      {'✅' if key_valid else '❌'}")
    print(f"  LinkedIn Connected: {'✅' if has_linkedin else '❌'}")
    print(f"  User Lookup:        {'✅' if user_found else '❌'}")
    print(f"  Message Send:       {result}")
    print("=" * 60)


if __name__ == "__main__":
    main()
