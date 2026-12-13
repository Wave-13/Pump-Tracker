#!/usr/bin/env python3
"""Offline tests for scanner v3 gates. No network."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import track


def check(name, cond):
    print("%s %s" % ("PASS" if cond else "FAIL", name))
    return cond


STRONG = {
    "name": "Real Project", "symbol": "REAL", "mint": "abc",
    "pump_link": "https://pump.fun/coin/abc",
    "telegram": "https://t.me/realproject",
    "twitter": "https://x.com/realproject",
    "website": "https://realproject.xyz", "website_loads": True,
    "discord_status": "not_found", "has_description": True,
    "description": "We are building a game with on-chain rewards.",
    "buys": 12, "unique_buyers": 9, "market_cap_sol": 85.0,
}
WEAK = {
    "name": "Copy Meme", "symbol": "COPY", "mint": "def",
    "telegram": "https://t.me/copymeme", "twitter": None,
    "website": None, "website_loads": False,
    "discord_status": "unknown", "has_description": False,
    "description": "", "buys": 1, "unique_buyers": 1,
    "market_cap_sol": 4.0,
}


def main():
    ok = True
    ok &= check("profile X accepted", track.is_profile_x("https://x.com/foo"))
    ok &= check("status X rejected",
                not track.is_profile_x("https://x.com/foo/status/1"))
    ok &= check("bot telegram rejected",
                not track.is_community_telegram("https://t.me/FooBot"))
    ok &= check("group telegram accepted",
                track.is_community_telegram("https://t.me/foogroup"))

    score, reasons = track.quality_score(STRONG)
    ok &= check("strong project scores high", score >= 7)
    ok &= check("strong passes traction", track.passes_traction(STRONG))
    score, _ = track.quality_score(WEAK)
    ok &= check("weak project scores low", score < track.MIN_QUALITY_SCORE)
    ok &= check("weak fails traction", not track.passes_traction(WEAK))

    unknown = dict(STRONG, traction_unknown=True)
    unknown["quality_score"], _ = track.quality_score(unknown)
    ok &= check("unknown traction needs strong surface, strong passes",
                track.passes_traction(unknown))
    unknown_weak = dict(WEAK, traction_unknown=True)
    unknown_weak["quality_score"], _ = track.quality_score(unknown_weak)
    ok &= check("unknown traction, weak surface fails",
                not track.passes_traction(unknown_weak))

    keys = track.social_keys(STRONG)
    ok &= check("social keys collected", len(keys) == 3)

    import send_telegram
    text = send_telegram.format_lead(STRONG)
    ok &= check("beep carries traction numbers",
                "12 buys" in text and "85 SOL" in text)
    ok &= check("beep carries discord fit", "Discord: none" in text)

    print("\n%s" % ("ALL PASS" if ok else "FAILURES ABOVE"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
