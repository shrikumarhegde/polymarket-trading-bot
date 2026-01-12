import os
import json
from py_clob_client.client import ClobClient
from dotenv import load_dotenv

# Load Private Key from .env
load_dotenv()
PK = os.getenv("POLYGON_PRIVATE_KEY")

if not PK:
    print("❌ Error: POLYGON_PRIVATE_KEY not found in .env")
    exit(1)

def generate():
    print("🔐 Connecting to Polymarket to generate API Keys...")
    
    # Initialize Client with Private Key (L1 Auth)
    host = "https://clob.polymarket.com"
    client = ClobClient(host, key=PK, chain_id=137)

    try:
        # Request new API Keys
        resp = client.create_api_key()
        
        # Parse Response
        if 'apiKey' in resp:
            creds = resp
        elif 'creds' in resp:
            creds = resp['creds']
        else:
            # Fallback for different versions
            creds = resp
            
        print("\n✅ API KEYS GENERATED SUCCESSFULLY!")
        print("="*60)
        print(f"POLYMARKET_API_KEY={creds['apiKey']}")
        print(f"POLYMARKET_API_SECRET={creds['secret']}")
        print(f"POLYMARKET_API_PASSPHRASE={creds['passphrase']}")
        print("="*60)
        print("\n👉 COPY the lines above and paste them into your .env file.")
        
    except Exception as e:
        print(f"\n❌ Failed to generate keys: {e}")
        print("Tip: Ensure your Private Key has some MATIC for gas (though creating keys is usually off-chain signature).")

if __name__ == "__main__":
    generate()
