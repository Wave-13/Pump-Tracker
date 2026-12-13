#!/usr/bin/env python3
"""Pump.fun quality-project scanner (v3, solidified 2026-12-13).

Wave Tracker discovers. Rules only, no LLM. A launch beeps only if it
shows a real project surface AND survives a traction check:

  Surface (at birth):
  - Telegram community chat (not a bot link)
  - Dedicated X profile (not a single-tweet link) and/or a website
  - A real metadata description (what they are building), counted
  - Website loads; Discord invite presence recorded (absence = build fit)

  Traction (watched live for a few minutes after the sweep):
  - Buys and unique buyers on the bonding curve
  - Market cap in SOL, last seen
  Dead-on-arrival launches never reach Telegram.

  Memory (state.json, committed back by the workflow):
  - Creators seen before are serial deployers: skipped.
  - Projects (by socials) seen before are not beeped twice.

Read-only: no trading, no wallet, no keys.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests
from websockets.asyncio.client import connect

PUMPPORTAL_WS = "wss://pumpportal.fun/api/data"
DISCORD_RE = re.compile(r"discord\.gg/|discord\.com/invite", re.I)
UA = {"User-Agent": "pump-lead-tracker/3.0"}

# Quality gates. Tune here, nowhere else.
MIN_DESCRIPTION_CHARS = 40      # a real "what we are building"
MIN_BUYS = 5                    # buys during the watch window
MIN_UNIQUE_BUYERS = 4
MIN_MCAP_SOL = 30.0             # ~bonding-curve traction floor
MIN_QUALITY_SCORE = 5


def is_profile_x(url):
    """True if the X link is a project profile, not a single tweet/status."""
    if not url:
        return False
    url = url.strip().rstrip("/")
    if "/status/" in url:
        return False
    return bool(re.match(r"^https?://(x\.com|twitter\.com)/[A-Za-z0-9_]+$",
                         url, re.I))


def is_community_telegram(url):
    """True if the Telegram link looks like a community group, not a bot."""
    if not url:
        return False
    handle = url.strip().rstrip("/").rsplit("/", 1)[-1]
    return not handle.lower().endswith("bot")


GATEWAYS = [
    "https://gateway.pinata.cloud/ipfs/",
    "https://ipfs.io/ipfs/",
    "https://dweb.link/ipfs/",
    "https://w3s.link/ipfs/",
]


def fetch_metadata(uri):
    if not uri:
        return {}
    m = re.search(r"/ipfs/([A-Za-z0-9]+)", uri) or re.search(r"ipfs://([A-Za-z0-9]+)", uri)
    if m:
        cid = m.group(1)
        for gw in GATEWAYS:
            try:
                data = requests.get(gw + cid, headers=UA, timeout=8).json()
                if isinstance(data, dict):
                    return data
            except Exception:
                continue
        return {}
    try:
        data = requests.get(uri, headers=UA, timeout=8).json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def pick(d, keys):
    for k in keys:
        v = d.get(k)
        if v:
            return v
    return None


def load_state(path):
    if os.path.exists(path):
        try:
            with open(path) as f:
                state = json.load(f)
            state.setdefault("creators", {})
            state.setdefault("projects", {})
            return state
        except Exception:
            pass
    return {"creators": {}, "projects": {}}


def save_state(path, state):
    # Keep memory bounded: last 2000 creators / projects.
    for key in ("creators", "projects"):
        items = sorted(state[key].items(), key=lambda kv: kv[1])
        state[key] = dict(items[-2000:])
    with open(path, "w") as f:
        json.dump(state, f, indent=1)


def social_keys(lead):
    return {s.strip().lower().rstrip("/")
            for s in (lead.get("telegram"), lead.get("website"),
                      lead.get("twitter")) if s}


def enrich(event):
    """Surface check for one launch. Returns candidate dict or None."""
    mint = event.get("mint")
    meta = fetch_metadata(event.get("uri"))
    twitter = pick(event, ["twitter"]) or pick(meta, ["twitter", "x"])
    telegram = pick(event, ["telegram"]) or pick(meta, ["telegram"])
    website = pick(event, ["website"]) or pick(meta, ["website"])
    description = (pick(meta, ["description"]) or "").strip()

    dedicated_x = is_profile_x(twitter)
    community_chat = bool(telegram and is_community_telegram(telegram))
    if not community_chat:
        return None
    if not (dedicated_x or website):
        return None

    discord_status = "unknown"
    website_loads = False
    if website:
        try:
            resp = requests.get(website, headers=UA, timeout=6)
            website_loads = resp.status_code < 400 and len(resp.text) > 200
            discord_status = "found" if DISCORD_RE.search(resp.text) else "not_found"
        except Exception:
            discord_status = "unknown"

    return {
        "name": event.get("name"),
        "symbol": event.get("symbol"),
        "mint": mint,
        "pump_link": f"https://pump.fun/coin/{mint}" if mint else None,
        "creator": event.get("traderPublicKey") or event.get("creator"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "twitter": twitter if dedicated_x else None,
        "telegram": telegram,
        "website": website,
        "website_loads": website_loads,
        "discord_status": discord_status,
        "description": description[:280],
        "has_description": len(description) >= MIN_DESCRIPTION_CHARS,
        "initial_buy_sol": event.get("solAmount"),
        "market_cap_sol": event.get("marketCapSol"),
    }


def quality_score(lead):
    """Transparent points. Every point is a fact a human can check."""
    score, reasons = 0, []
    if lead.get("telegram"):
        score += 1
        reasons.append("Telegram community chat")
    if lead.get("twitter"):
        score += 1
        reasons.append("dedicated X profile")
    if lead.get("website") and lead.get("website_loads"):
        score += 1
        reasons.append("website loads")
    if lead.get("has_description"):
        score += 1
        reasons.append("real description of what they are building")
    if lead.get("discord_status") == "not_found" and lead.get("website"):
        score += 1
        reasons.append("no Discord on site: Discord build fit")
    buys = lead.get("buys") or 0
    buyers = lead.get("unique_buyers") or 0
    mcap = lead.get("market_cap_sol") or 0
    if buys >= MIN_BUYS:
        score += 1
        reasons.append(f"{buys} buys in watch window")
    if buyers >= MIN_UNIQUE_BUYERS:
        score += 1
        reasons.append(f"{buyers} unique buyers")
    if mcap >= MIN_MCAP_SOL:
        score += 1
        reasons.append(f"market cap {mcap:.0f} SOL")
    return score, reasons


def passes_traction(lead):
    """Survival gate. Unknown traction (watch failed) does not pass
    silently: it needs a strong surface instead."""
    if lead.get("traction_unknown"):
        return lead.get("quality_score", 0) >= MIN_QUALITY_SCORE + 1
    buys = lead.get("buys") or 0
    buyers = lead.get("unique_buyers") or 0
    mcap = lead.get("market_cap_sol") or 0
    return (buys >= MIN_BUYS or buyers >= MIN_UNIQUE_BUYERS
            or mcap >= MIN_MCAP_SOL)


async def collect(seconds, max_tokens):
    events = []
    deadline = time.time() + seconds
    async with connect(PUMPPORTAL_WS, max_size=10 * 1024 * 1024,
                       open_timeout=30) as ws:
        await ws.send(json.dumps({"method": "subscribeNewToken"}))
        while time.time() < deadline and len(events) < max_tokens:
            timeout = max(0.1, deadline - time.time())
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
            except asyncio.TimeoutError:
                break
            try:
                data = json.loads(msg)
            except Exception:
                continue
            if data.get("mint"):
                events.append(data)
    return events


async def watch_trades(mints, seconds):
    """Count buys / unique buyers / last mcap per mint, live."""
    stats = {m: {"buys": 0, "sells": 0, "buyers": set(), "mcap": None}
             for m in mints}
    if not mints or seconds <= 0:
        return stats
    deadline = time.time() + seconds
    async with connect(PUMPPORTAL_WS, max_size=10 * 1024 * 1024,
                       open_timeout=30) as ws:
        await ws.send(json.dumps({"method": "subscribeTokenTrade",
                                  "keys": mints}))
        while time.time() < deadline:
            timeout = max(0.1, deadline - time.time())
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
            except asyncio.TimeoutError:
                break
            try:
                data = json.loads(msg)
            except Exception:
                continue
            mint = data.get("mint")
            if mint not in stats:
                continue
            tx = (data.get("txType") or "").lower()
            if tx == "buy":
                stats[mint]["buys"] += 1
                buyer = data.get("traderPublicKey")
                if buyer:
                    stats[mint]["buyers"].add(buyer)
            elif tx == "sell":
                stats[mint]["sells"] += 1
            if data.get("marketCapSol") is not None:
                stats[mint]["mcap"] = data["marketCapSol"]
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=300,
                    help="listen window for new launches")
    ap.add_argument("--watch", type=int, default=180,
                    help="traction watch window for candidates")
    ap.add_argument("--max", type=int, default=300)
    ap.add_argument("--out", default="leads.json")
    ap.add_argument("--state", default="state.json")
    args = ap.parse_args()

    state = load_state(args.state)
    now = datetime.now(timezone.utc).isoformat()

    print(f"Listening for new pump.fun launches ({args.seconds}s, max {args.max})...",
          flush=True)
    events = asyncio.run(collect(args.seconds, args.max))
    print(f"Caught {len(events)} launches. Enriching...", flush=True)

    candidates, skipped = [], {"surface": 0, "serial_creator": 0,
                               "seen_project": 0, "duplicate": 0}
    seen_now = set()
    fresh = []
    for ev in events:
        creator = ev.get("traderPublicKey") or ev.get("creator")
        if creator and creator in state["creators"]:
            skipped["serial_creator"] += 1
        else:
            fresh.append(ev)
    # Metadata fetches are the slow part; run them in parallel so a
    # busy-hour sweep finishes inside the hour.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=16) as pool:
        enriched = list(pool.map(enrich, fresh))
    for lead in enriched:
        if lead is None:
            skipped["surface"] += 1
            continue
        keys = social_keys(lead)
        if keys & seen_now:
            skipped["duplicate"] += 1
            continue
        if keys & set(state["projects"]):
            skipped["seen_project"] += 1
            continue
        seen_now |= keys
        candidates.append(lead)

    print(f"{len(candidates)} candidates. Watching traction "
          f"({args.watch}s)...", flush=True)
    try:
        stats = asyncio.run(watch_trades(
            [c["mint"] for c in candidates if c.get("mint")], args.watch))
    except Exception as exc:
        print(f"Traction watch failed ({exc}); marking unknown.", flush=True)
        stats = None

    leads = []
    for lead in candidates:
        if stats is None:
            lead["traction_unknown"] = True
        else:
            s = stats.get(lead["mint"], {})
            lead["buys"] = s.get("buys", 0)
            lead["sells"] = s.get("sells", 0)
            lead["unique_buyers"] = len(s.get("buyers", set()))
            if s.get("mcap") is not None:
                lead["market_cap_sol"] = s["mcap"]
        score, reasons = quality_score(lead)
        lead["quality_score"] = score
        lead["reasons"] = reasons
        if score >= MIN_QUALITY_SCORE and passes_traction(lead):
            leads.append(lead)

    # Remember every candidate creator/project, beeped or not: a second
    # launch from the same hands is a farm, not a fresh team.
    for lead in candidates:
        if lead.get("creator"):
            state["creators"][lead["creator"]] = now
        for key in social_keys(lead):
            state["projects"][key] = now
    save_state(args.state, state)

    with open(args.out, "w") as f:
        json.dump({"run_at": now, "caught": len(events),
                   "candidates": len(candidates), "skipped": skipped,
                   "leads": leads}, f, indent=2)

    print(f"\n{len(leads)} quality leads "
          f"({len(candidates)} candidates, skipped {skipped}). "
          f"Saved to {args.out}\n")
    for lead in leads:
        print(f"{lead['name']} (${lead['symbol']}) score {lead['quality_score']}")
        print(f"  pump: {lead['pump_link']}")
        print(f"  buys {lead.get('buys')} buyers {lead.get('unique_buyers')} "
              f"mcap {lead.get('market_cap_sol')} SOL")
        for r in lead["reasons"]:
            print(f"  -> {r}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
