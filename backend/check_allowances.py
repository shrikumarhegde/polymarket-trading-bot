import argparse

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import BalanceAllowanceParams, AssetType

from config import Config


def build_client() -> ClobClient:
    client = ClobClient(
        Config.CLOB_API_URL,
        key=Config.POLYGON_PRIVATE_KEY,
        chain_id=137,
        signature_type=Config.POLYMARKET_SIGNATURE_TYPE,
        funder=Config.POLYMARKET_FUNDER,
    )
    if Config.POLYMARKET_API_KEY:
        client.set_api_creds(
            Config.POLYMARKET_API_KEY,
            Config.POLYMARKET_API_SECRET,
            Config.POLYMARKET_API_PASSPHRASE,
        )
    else:
        creds = client.create_or_derive_api_creds()
        client.set_api_creds(creds)
    return client


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Polymarket balance/allowance status.")
    parser.add_argument("--token-id", dest="token_id", default=None, help="Conditional token id to check")
    parser.add_argument("--update", action="store_true", help="Refresh allowance cache")
    args = parser.parse_args()

    client = build_client()

    collateral_params = BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
    if args.update:
        collateral_info = client.update_balance_allowance(collateral_params)
    else:
        collateral_info = client.get_balance_allowance(collateral_params)

    print("COLLATERAL")
    print(f"  balance: {collateral_info.get('balance')}")
    print(f"  allowance: {collateral_info.get('allowance')}")

    if args.token_id:
        conditional_params = BalanceAllowanceParams(
            asset_type=AssetType.CONDITIONAL,
            token_id=args.token_id,
        )
        if args.update:
            conditional_info = client.update_balance_allowance(conditional_params)
        else:
            conditional_info = client.get_balance_allowance(conditional_params)
        print("CONDITIONAL")
        print(f"  token_id: {args.token_id}")
        print(f"  balance: {conditional_info.get('balance')}")
        print(f"  allowance: {conditional_info.get('allowance')}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
