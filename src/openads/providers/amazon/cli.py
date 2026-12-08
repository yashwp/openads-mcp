"""`openads-amazon-auth`: one-time Amazon setup, run by a human in a terminal.

    openads-amazon-auth login   consent in the browser, refresh token saved to .env
                                (OPENADS_HOME/.env when OPENADS_HOME is set)
    openads-amazon-auth check   refresh an access token and list profiles in every region

The refresh token is written straight to .env and only shown masked.
"""

import argparse
import asyncio
import secrets
import sys
import webbrowser
from pathlib import Path

import httpx

from openads import paths
from openads.core.errors import OpenAdsError
from openads.core.secrets import mask
from openads.envfile import set_env_value
from openads.providers.amazon.auth import LwaTokenProvider, authorization_url, exchange_code
from openads.providers.amazon.client import AmazonAdsClient
from openads.providers.amazon.endpoints import Region
from openads.providers.amazon.login import parse_redirect
from openads.providers.amazon.settings import ENV_PREFIX, AmazonLoginSettings, AmazonSettings, load

async def login(env_file: Path | None = None) -> None:
    env_file = env_file or paths.env_file()
    settings = load(AmazonLoginSettings)
    state = secrets.token_urlsafe(24)
    url = authorization_url(settings.client_id, settings.redirect_uri, state, settings.region)

    print("1. Opening the Amazon consent page. If it does not open, visit:\n")
    print(f"   {url}\n")
    webbrowser.open(url)
    print("2. Approve access. Amazon redirects to your return URL; the page itself may not load.")
    redirected = input("3. Paste the full URL from the browser address bar here: ")

    code = parse_redirect(redirected, state)
    async with httpx.AsyncClient(timeout=30) as http:
        token = await exchange_code(
            http, settings.client_id, settings.client_secret, code, settings.redirect_uri, settings.region
        )
    paths.ensure_home()
    set_env_value(env_file, f"{ENV_PREFIX}REFRESH_TOKEN", token.get_secret_value())
    paths.restrict(env_file)
    print(f"\nSaved {ENV_PREFIX}REFRESH_TOKEN={mask(token)} to {env_file.resolve()}")
    print("Next: openads-amazon-auth check")


async def check() -> None:
    settings = load(AmazonSettings)
    print(f"client id     {settings.client_id}")
    print(f"client secret {mask(settings.client_secret)}")
    print(f"refresh token {mask(settings.refresh_token)}\n")

    async with httpx.AsyncClient(timeout=30) as http:
        tokens = LwaTokenProvider(
            http, settings.client_id, settings.client_secret, settings.refresh_token, settings.region
        )
        await tokens.access_token()
        print("Access token: OK\n")
        client = AmazonAdsClient(http, settings.client_id, tokens)
        for region in Region:
            try:
                profiles = await client.list_profiles(region)
            except OpenAdsError as exc:
                print(f"[{region.value}] {exc}")
                continue
            print(f"[{region.value}] {len(profiles)} profile(s)")
            for p in profiles:
                info = p.account_info
                print(f"    {p.profile_id:>16}  {p.country_code or '?':2}  {p.currency_code or '?':3}  {info.type or '?':7}  {info.name or ''}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="openads-amazon-auth", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["login", "check"])
    args = parser.parse_args(argv)
    try:
        asyncio.run(login() if args.command == "login" else check())
    except OpenAdsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
