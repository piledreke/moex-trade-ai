"""
Connectivity test for all integrated services.
"""
import os
import sys

os.environ["PYTHONIOENCODING"] = "utf-8"
sys.path.insert(0, ".")

import config
import requests

print("=" * 50)
print("  MoexTrade AI — Connectivity Test")
print("=" * 50)

# 1. MOEX ISS
print("\n1. MOEX ISS API...")
try:
    url = (
        f"{config.MOEX_ISS_BASE_URL}/engines/stock/markets/shares/"
        f"boards/TQBR/securities/SBER.json"
    )
    resp = requests.get(
        url, params={"iss.meta": "off", "iss.only": "marketdata"}, timeout=10
    )
    data = resp.json()
    md = data["marketdata"]["data"]
    if md:
        print(f"   [OK] SBER LAST={md[0][1] if len(md[0]) > 1 else 'N/A'}")
    else:
        print("   [WARN] No SBER data (market may be closed)")
except Exception as e:
    print(f"   [FAIL] {e}")

# 2. ArenaGo
print("\n2. ArenaGo API...")
if not config.ARENA_TOKEN:
    print("   [SKIP] ARENA_TOKEN not set")
else:
    try:
        resp = requests.get(
            f"{config.ARENA_BASE_URL}/bots",
            headers={"Authorization": config.ARENA_TOKEN},
            timeout=10,
        )
        bots = resp.json()
        print(f"   Status: {resp.status_code}")
        if isinstance(bots, list):
            print(f"   [OK] Found {len(bots)} bot(s)")
        else:
            print(f"   [WARN] {bots}")
    except Exception as e:
        print(f"   [FAIL] {e}")

# 3. Polza AI
print("\n3. Polza AI...")
if not config.POLZA_API_KEY:
    print("   [SKIP] POLZA_API_KEY not set")
else:
    try:
        resp = requests.post(
            f"{config.POLZA_BASE_URL}/chat/completions",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {config.POLZA_API_KEY}",
            },
            json={
                "model": config.TRADING_MODEL,
                "messages": [{"role": "user", "content": "Reply with just: OK"}],
                "max_tokens": 10,
                "temperature": 0,
            },
            timeout=config.POLZA_TIMEOUT_SEC,
        )
        data = resp.json()
        if "choices" in data:
            print(f"   [OK] {data['choices'][0]['message']['content'][:40]}")
        else:
            print(f"   [WARN] {data}")
    except Exception as e:
        print(f"   [FAIL] {e}")

# 4. Telegram News Parser
print(f"\n4. Telegram News Parser ({config.TELEGRAM_NEWS_BASE_URL})...")
try:
    resp = requests.get(
        f"{config.TELEGRAM_NEWS_BASE_URL.rstrip('/')}/health", timeout=5
    )
    print(f"   Status: {resp.status_code}")
    print(f"   [OK] {resp.json()}")
except Exception as e:
    print(f"   [FAIL] {e}")

# 5. Tech Advisor
print(f"\n5. ALGOPACK Tech Advisor ({config.TECH_ADVISOR_BASE_URL})...")
try:
    resp = requests.get(
        f"{config.TECH_ADVISOR_BASE_URL.rstrip('/')}/health", timeout=5
    )
    print(f"   Status: {resp.status_code}")
    print(f"   [OK] {resp.json()}")
except Exception as e:
    print(f"   [FAIL] {e}")

# 6. MOEX RSS (fallback)
print("\n6. MOEX News RSS (fallback)...")
try:
    import feedparser

    feed = feedparser.parse(config.MOEX_NEWS_RSS_URL)
    print(f"   [OK] {len(feed.entries)} entries")
except Exception as e:
    print(f"   [FAIL] {e}")

print("\n" + "=" * 50)
print("  Test complete!")
print("=" * 50)
