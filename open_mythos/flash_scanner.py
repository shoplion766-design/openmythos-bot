from web3 import Web3
import requests, struct, time
from .blockchain import BlockchainConnector
from .notifier import TelegramNotifier
from .price_fetcher import PriceFetcher, encode_v3_path

TOKEN_DECIMALS = {
    "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": 6,
    "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca": 6,
    "0x50c5725949a6f0c72e6c4a641f24049a917db0cb": 18,
    "0x4200000000000000000000000000000000000006": 18,
    "0x2ae3f1ec7f1f5012cfeab0185bfc7aa3cf0dec22": 18,
}
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"

def _addr(a):
    return Web3.to_checksum_address(a.lower())

class FlashArbScanner:
    def __init__(self, rpc_url, private_key, contract_address, arb_abi,
                 bot_token=None, chat_id=None):
        self.conn     = BlockchainConnector(rpc_url, private_key)
        self.w3       = self.conn.w3
        self.account  = self.conn.account
        self.contract = self.w3.eth.contract(address=_addr(contract_address), abi=arb_abi)
        self.telegram = TelegramNotifier(bot_token, chat_id) if bot_token and chat_id else None
        self.fetcher  = PriceFetcher(self.w3)
        self._scan_count = 0
        self._eth_cache  = (2400, 0)

    def _dec(self, token):
        return TOKEN_DECIMALS.get(token.lower(), 18)

    def _eth_price(self):
        now = time.time()
        if now - self._eth_cache[1] < 30:
            return self._eth_cache[0]
        try:
            r = requests.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=usd",
                timeout=5)
            price = r.json()['ethereum']['usd']
            self._eth_cache = (price, now)
            return price
        except:
            return self._eth_cache[0]

    def find_arb(self, token_in, token_out, amount_in):
        src_dec = self._dec(token_in)
        dst_dec = self._dec(token_out)
        prices = self.fetcher.best_price(token_in, token_out, amount_in, src_dec, dst_dec)
        if len(prices) < 2:
            return None
        best_dex,  best_out,  best_fee  = prices[0]
        worst_dex, worst_out, worst_fee = prices[-1]
        spread = best_out - worst_out
        if spread <= 0:
            return None
        eth_price = self._eth_price()
        if token_out.lower() == USDC:
            spread_usd = spread / 10**6
        else:
            spread_usd = (spread / 10**dst_dec) * eth_price
        if token_in.lower() == USDC:
            fee_usd = (amount_in / 10**6) * 0.0005
        else:
            fee_usd = (amount_in / 10**src_dec) * eth_price * 0.0005
        gas_usd = (self.w3.eth.gas_price * 700_000 / 1e18) * eth_price
        net = spread_usd - fee_usd - gas_usd
        print(f"[ARB] {token_in[:8]}->{token_out[:8]} spread=${spread_usd:.3f} "
              f"fee=${fee_usd:.4f} gaz=${gas_usd:.4f} net=${net:.3f} | {best_dex} vs {worst_dex}")
        if net > 0.50:
            return {"net": net, "buy_dex": best_dex, "buy_fee": best_fee,
                    "sell_dex": worst_dex, "sell_fee": worst_fee,
                    "expected_out": best_out, "token_in": token_in,
                    "token_out": token_out, "amount_in": amount_in}
        return None

    def _build_path(self, token_in, token_out, fee):
        if fee is not None:
            return encode_v3_path(token_in, fee, token_out)
        t_in  = bytes.fromhex(token_in.lower().replace("0x", ""))
        t_out = bytes.fromhex(token_out.lower().replace("0x", ""))
        return t_in + t_out

    def execute_if_profitable(self, token_in, token_out, amount_in):
        self._scan_count += 1
        if self._scan_count % 100 == 0 and self.telegram:
            self.telegram.send(
                f"Rapport #{self._scan_count}\n"
                f"Bloc: {self.w3.eth.block_number}\n"
                f"Gas: {self.w3.eth.gas_price/1e9:.3f} Gwei\n"
                f"ETH: ${self._eth_price():.0f}"
            )
        arb = self.find_arb(token_in, token_out, amount_in)
        if not arb:
            return None
        if self.telegram:
            self.telegram.send(
                f"OPPORTUNITE ${arb['net']:.2f}\n"
                f"Buy: {arb['buy_dex']} | Sell: {arb['sell_dex']}\n"
                f"{token_in[:10]}->{token_out[:10]}"
            )
        try:
            path1     = self._build_path(token_in,  token_out, arb['buy_fee'])
            path2     = self._build_path(token_out, token_in,  arb['sell_fee'])
            min_profit = int(arb['expected_out'] * 0.97)
            tx = self.contract.functions.startArbitrage(
                _addr(token_in), amount_in, path1, path2, min_profit
            ).build_transaction({
                'from':     self.account.address,
                'gas':      700_000,
                'gasPrice': self.w3.eth.gas_price,
                'nonce':    self.w3.eth.get_transaction_count(self.account.address),
            })
            signed  = self.account.sign_transaction(tx)
            tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
            if receipt:
                msg = (f"TRADE EXECUTE!\nProfit: ${arb['net']:.2f}\n"
                       f"TX: https://basescan.org/tx/{receipt.transactionHash.hex()}")
                print(msg)
                if self.telegram:
                    self.telegram.send(msg)
            return receipt
        except Exception as e:
            print(f"[EXEC] Erreur: {e}")
            if self.telegram:
                self.telegram.send(f"Erreur exec: {str(e)[:120]}")
            return None
