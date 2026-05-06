import time, json
from .flash_scanner import FlashArbScanner

USDC  = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
WETH  = "0x4200000000000000000000000000000000000006"
cbETH = "0x2Ae3F1Ec7F1F5012CFEab0185bfc7aa3cf0DEc22"
DAI   = "0x50c5725949A6F0c72E6C4a641F24049A917DB0Cb"

AMT_USDC = 2_000_000_000            # 2000 USDC
AMT_WETH = 500_000_000_000_000_000  # 0.5 ETH

class AngelOfDeath:
    def __init__(self, config):
        with open("abi.json") as f:
            abi = json.load(f)
        self.scanner = FlashArbScanner(
            config['rpc_url'],
            config['private_key'],
            config['contract_address'],
            abi,
            config.get('telegram', {}).get('bot_token'),
            config.get('telegram', {}).get('chat_id')
        )
        self.pairs = [
            (USDC,  WETH,  AMT_USDC),
            (USDC,  cbETH, AMT_USDC),
            (USDC,  DAI,   AMT_USDC),
            (WETH,  USDC,  AMT_WETH),
            (WETH,  cbETH, AMT_WETH),
            (cbETH, WETH,  AMT_WETH),
        ]

    def run(self):
        print(f"Scanner cross-DEX v4 — {len(self.pairs)} paires actives")
        if self.scanner.telegram:
            self.scanner.telegram.send(
                f"OpenMythos v4 demarre\n"
                f"Pools verifies avec liquidite reelle\n"
                f"Seuil: $0.50 net minimum\n"
                f"Paires: {len(self.pairs)}"
            )
        while True:
            for pair in self.pairs:
                try:
                    self.scanner.execute_if_profitable(*pair)
                except Exception as e:
                    print(f"[LOOP] {e}")
                time.sleep(1)
            time.sleep(3)

if __name__ == "__main__":
    with open("config.json") as f:
        cfg = json.load(f)
    AngelOfDeath(cfg).run()
