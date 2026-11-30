"""Quick DSN brute-force for Unipile API key."""
import requests, itertools

API_KEY = "M+9zxsA6.app_01m8ny2fmdfvkv32x7hkj8d564.UlH8k06lGBGXjHejGd/c67z1zVzW+mkJ5y6+xbsTQnU="
HEADERS = {"X-API-KEY": API_KEY, "accept": "application/json"}

# Try many DSN combos: api1-api10 × common ports
subdomains = [f"api{i}" for i in range(1, 15)]
ports = [13111, 13211, 13311, 13411, 13511, 13611, 13711, 13811, 13911, 14011, 14111, 14211, 14311]

# Also try portless
for sub in subdomains:
    url = f"https://{sub}.unipile.com/api/v1/accounts"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            print(f"✅ FOUND: https://{sub}.unipile.com -> {resp.text[:200]}")
            exit(0)
        elif resp.status_code != 404:
            print(f"  {sub}.unipile.com -> HTTP {resp.status_code}")
    except:
        pass

for sub, port in itertools.product(subdomains, ports):
    url = f"https://{sub}.unipile.com:{port}/api/v1/accounts"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            print(f"✅ FOUND: https://{sub}.unipile.com:{port} -> {resp.text[:200]}")
            exit(0)
        elif resp.status_code == 401:
            print(f"  🔑 {sub}:{port} -> 401 (wrong key for this DSN)")
        elif resp.status_code == 503:
            print(f"  ⚠️  {sub}:{port} -> 503 (service exists but unavailable)")
    except requests.exceptions.ConnectionError:
        pass
    except requests.exceptions.Timeout:
        pass
    except Exception as e:
        pass

print("\n❌ Could not find a DSN that accepts your API key.")
print("   Please get your DSN from: https://dashboard.unipile.com")
