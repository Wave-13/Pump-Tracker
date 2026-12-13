#!/usr/bin/env python3
"""Send quality pump leads to Telegram. Silent when there are none.

Each beep carries the numbers a DM opener needs: traction, socials,
and why it passed. Token/chat id from the environment only.
"""
import json
import os

import requests


def format_lead(lead):
    lines = [f"{lead['name']} (${lead['symbol']}) "
             f"score {lead.get('quality_score', '?')}"]
    buys, buyers = lead.get("buys"), lead.get("unique_buyers")
    mcap = lead.get("market_cap_sol")
    if buys is not None:
        lines.append(f"  traction: {buys} buys, {buyers} unique buyers, "
                     f"mcap {mcap:.0f} SOL" if mcap else
                     f"  traction: {buys} buys, {buyers} unique buyers")
    if lead.get("description"):
        lines.append(f"  building: {lead['description'][:160]}")
    for label, key in (("X", "twitter"), ("Telegram", "telegram"),
                       ("Site", "website")):
        if lead.get(key):
            lines.append(f"  {label}: {lead[key]}")
    if lead.get("discord_status") == "not_found" and lead.get("website"):
        lines.append("  Discord: none on site (build fit)")
    lines.append(f"  {lead['pump_link']}")
    return "\n".join(lines)


def main():
    try:
        with open("leads.json") as f:
            data = json.load(f)
    except FileNotFoundError:
        print("No leads.json, nothing to send.")
        return
    leads = data.get("leads", [])
    if not leads:
        print("No quality leads, staying silent.")
        return
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    text = (f"Quality pump projects ({len(leads)}):\n\n"
            + "\n\n".join(format_lead(lead) for lead in leads))
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text[:4096]},
        timeout=30,
    )
    resp.raise_for_status()
    print(f"Sent {len(leads)} lead(s) to Telegram.")


if __name__ == "__main__":
    main()
