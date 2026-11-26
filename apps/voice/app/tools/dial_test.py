"""Supervised M1 spike tool for dialing a single allowlisted volunteer phone.

Refuses any shop not present in data/allowlist.csv, runs the full INV-1 dial guard,
asks for typed confirmation before dialing, prints the Vobiz call UUID, and hangs up
using the Vobiz DELETE endpoint on Ctrl+C or any error.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from ulid import ULID

from app.core.dial_guard import DialCounters, can_dial
from app.services.allowlist import load_allowlist_file
from app.services.logging import configure_logging, mask_phone
from app.settings import Settings
from app.telephony.vobiz_provider import VobizProvider


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Place one supervised test call to an allowlisted volunteer shop."
    )
    parser.add_argument(
        "--shop",
        required=True,
        help="shop_id from data/allowlist.csv (for example: vol-01)",
    )
    parser.add_argument(
        "--from-with-plus",
        action="store_true",
        help="Keep leading '+' on VOBIZ_FROM_NUMBER (default strips '+' per Vobiz docs).",
    )
    return parser.parse_args(argv)


async def _run_dial(shop_id: str, *, from_with_plus: bool) -> int:
    settings = Settings()
    configure_logging(level=settings.log_level, log_format=settings.log_format)

    allowlist = load_allowlist_file(
        settings.allowlist_file,
        allow_non_indian_test_numbers=settings.allow_non_indian_test_numbers,
    )
    if not settings.allowlist_file.exists():
        print(f"REFUSED: allowlist file not found at {settings.allowlist_file}", file=sys.stderr)
        return 1

    shop = allowlist.shops.get(shop_id)
    if shop is None:
        rejected_match = [r for r in allowlist.rejected if r.shop_id == shop_id]
        if rejected_match:
            print(
                f"REFUSED: shop '{shop_id}' rejected by allowlist loader "
                f"(row {rejected_match[0].row}: {rejected_match[0].reason})",
                file=sys.stderr,
            )
        else:
            print(
                f"REFUSED: shop '{shop_id}' is not in {settings.allowlist_file} "
                f"(loaded: {sorted(allowlist.shops.keys())})",
                file=sys.stderr,
            )
        return 1

    now_ist = datetime.now(ZoneInfo(settings.tz_name))
    decision = can_dial(shop, now_ist, DialCounters(), settings)
    if not decision.allowed:
        print(f"REFUSED by dial_guard: {decision.reason}", file=sys.stderr)
        return 1

    if not settings.public_base_url.strip():
        print("REFUSED: PUBLIC_BASE_URL is empty.", file=sys.stderr)
        return 1
    if not settings.app_secret.strip():
        print("REFUSED: APP_SECRET is empty.", file=sys.stderr)
        return 1
    if not settings.has_vobiz_keys:
        print("REFUSED: VOBIZ credentials are incomplete.", file=sys.stderr)
        return 1

    expected_confirm = f"DIAL {shop.shop_id}"
    print("Ready to place ONE supervised live test call:")
    print(f"  Shop:          {shop.shop_id} ({shop.name})")
    print(f"  Destination:   {mask_phone(shop.phone_e164)}")
    print(f"  Consent by:    {shop.consent_by} at {shop.consent_at}")
    print(f"  Callback URL:  {settings.public_base_url.rstrip('/')}/vobiz/answer")
    print(f"  Ring timeout:  {settings.call_ring_timeout_s}s")
    print(f"  Max duration:  {settings.call_max_duration_s}s (hard limit +15s)")
    try:
        typed = input(f"Type '{expected_confirm}' to place the call (anything else aborts): ")
    except (EOFError, KeyboardInterrupt):
        print("\nAborted before dialing.")
        return 1

    if typed.strip() != expected_confirm:
        print("Confirmation did not match. Aborted before dialing.")
        return 1

    provider = VobizProvider(settings, from_strip_plus=not from_with_plus)
    call_id = str(ULID())
    call_uuid: str | None = None

    try:
        call_uuid = await provider.place_call(call_id, shop.phone_e164)
        print(f"Call placed! call_id={call_id} call_uuid={call_uuid}")
        print("Press Ctrl+C at any time to hang up immediately via Vobiz DELETE endpoint.")
        wait_s = settings.call_max_duration_s + 20
        await asyncio.sleep(wait_s)
        return 0
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\nInterrupted; hanging up call...")
        if call_uuid:
            await provider.hangup_call(call_uuid)
            print(f"Hangup sent for call_uuid={call_uuid}")
        return 130
    except Exception as exc:
        print(f"Error during call: {exc}", file=sys.stderr)
        if call_uuid:
            try:
                await provider.hangup_call(call_uuid)
                print(f"Hangup sent for call_uuid={call_uuid}", file=sys.stderr)
            except Exception as hangup_exc:
                print(f"Failed to hang up call_uuid={call_uuid}: {hangup_exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return asyncio.run(_run_dial(args.shop, from_with_plus=args.from_with_plus))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
