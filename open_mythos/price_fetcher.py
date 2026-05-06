from web3 import Web3
import struct, requests

UNIV3_QUOTER = "0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a"
AERO_ROUTER  = "0xcf77a3ba9a5ca399b7c97c74d54e5b1beb874e43"
AERO_FACTORY = "0x420dd381b31aef6683db6b902084cb0ffece40da"

STABLE_PAIRS = {
    frozenset(["0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
               "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca"]),
    frozenset(["0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
               "0x50c5725949a6f0c72e6c4a641f24049a917db0cb"]),
    frozenset(["0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca",
               "0x50c5725949a6f0c72e6c4a641f24049a917db0cb"]),
}

# Tokens considérés comme "ETH-like" (prix ~1 ETH)
ETH_LIKE = {
    "0x4200000000000000000000000000000000000006",  # WETH
    "0x2ae3f1ec7f1f5012cfeab0185bfc7aa3cf0dec22",  # cbETH
}

# Tokens considérés comme stablecoins (~$1)
STABLE_LIKE = {
    "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",  # USDC
    "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca",  # USDbC
    "0x50c5725949a6f0c72e6c4a641f24049a917db0cb",  # DAI
}

QUOTER_ABI = [{"inputs": [{"components": [
    {"name": "tokenIn",           "type": "address"},
    {"name": "tokenOut",          "type": "address"},
    {"name": "amountIn",          "type": "uint256"},
    {"name": "fee",               "type": "uint24"},
    {"name": "sqrtPriceLimitX96", "type": "uint160"}
], "name": "params", "type": "tuple"}],
    "name": "quoteExactInputSingle",
    "outputs": [
        {"name": "amountOut",               "type": "uint256"},
        {"name": "sqrtPriceX96After",       "type": "uint160"},
        {"name": "initializedTicksCrossed", "type": "uint32"},
        {"name": "gasEstimate",             "type": "uint256"}
    ],
    "stateMutability": "nonpayable", "type": "function"}]

AERO_ROUTER_ABI = [{"inputs": [
    {"name": "amountIn", "type": "uint256"},
    {"components": [
        {"name": "from",    "type": "address"},
        {"name": "to",      "type": "address"},
        {"name": "stable",  "type": "bool"},
        {"name": "factory", "type": "address"}
    ], "name": "routes", "type": "tuple[]"}],
    "name": "getAmountsOut",
    "outputs": [{"name": "amounts", "type": "uint256[]"}],
    "stateMutability": "view", "type": "function"}]

def _addr(a):
    return Web3.to_checksum_address(a.lower())

def encode_v3_path(token_in, fee, token_out):
    t_in  = bytes.fromhex(token_in.lower().replace("0x", ""))
    t_out = bytes.fromhex(token_out.lower().replace("0x", ""))
    fee_b = struct.pack(">I", fee)[1:]
    return t_in + fee_b + t_out

_eth_price_cache = [2400, 0]

def get_eth_price():
    import time
    if time.time() - _eth_price_cache[1] < 60:
        return _eth_price_cache[0]
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=usd",
            timeout=5)
        p = r.json()['ethereum']['usd']
        _eth_price_cache[0] = p
        _eth_price_cache[1] = time.time()
        return p
    except:
        return _eth_price_cache[0]

def _sanity(amount_in, amount_out, src_dec, dst_dec, token_in, token_out):
    """
    Vérifie que le prix retourné est dans une fourchette réaliste (+/-40%)
    en tenant compte de la valeur USD de chaque token.
    """
    if amount_out == 0:
        return False

    src = token_in.lower()
    dst = token_out.lower()

    # Valeur USD approximative de chaque unité native
    eth_price = get_eth_price()

    if src in STABLE_LIKE:
        src_usd_per_unit = 1.0
    elif src in ETH_LIKE:
        src_usd_per_unit = eth_price
    else:
        src_usd_per_unit = eth_price  # fallback

    if dst in STABLE_LIKE:
        dst_usd_per_unit = 1.0
    elif dst in ETH_LIKE:
        dst_usd_per_unit = eth_price
    else:
        dst_usd_per_unit = eth_price  # fallback

    value_in  = (amount_in  / 10**src_dec) * src_usd_per_unit
    value_out = (amount_out / 10**dst_dec) * dst_usd_per_unit

    if value_in == 0:
        return False

    ratio = value_out / value_in
    ok = 0.60 < ratio < 1.40  # accept si entre 60% et 140% de la valeur d'entrée
    if not ok:
        pass  # silencieux pour ne pas spammer les logs
    return ok

class PriceFetcher:
    def __init__(self, w3: Web3):
        self.w3     = w3
        self.quoter = w3.eth.contract(address=_addr(UNIV3_QUOTER), abi=QUOTER_ABI)
        self.router = w3.eth.contract(address=_addr(AERO_ROUTER),  abi=AERO_ROUTER_ABI)

    def _is_stable_pair(self, a, b):
        return frozenset([a.lower(), b.lower()]) in STABLE_PAIRS

    def univ3_quote(self, token_in, token_out, amount_in, fee, src_dec, dst_dec):
        try:
            result = self.quoter.functions.quoteExactInputSingle({
                "tokenIn":           _addr(token_in),
                "tokenOut":          _addr(token_out),
                "amountIn":          amount_in,
                "fee":               fee,
                "sqrtPriceLimitX96": 0
            }).call()
            out = result[0]
            if _sanity(amount_in, out, src_dec, dst_dec, token_in, token_out):
                return out
        except:
            pass
        return None

    def aero_volatile_quote(self, token_in, token_out, amount_in, src_dec, dst_dec):
        try:
            routes = [{"from": _addr(token_in), "to": _addr(token_out),
                       "stable": False, "factory": _addr(AERO_FACTORY)}]
            amounts = self.router.functions.getAmountsOut(amount_in, routes).call()
            out = amounts[-1]
            if _sanity(amount_in, out, src_dec, dst_dec, token_in, token_out):
                return out
        except:
            pass
        return None

    def aero_stable_quote(self, token_in, token_out, amount_in, src_dec, dst_dec):
        if not self._is_stable_pair(token_in, token_out):
            return None
        try:
            routes = [{"from": _addr(token_in), "to": _addr(token_out),
                       "stable": True, "factory": _addr(AERO_FACTORY)}]
            amounts = self.router.functions.getAmountsOut(amount_in, routes).call()
            out = amounts[-1]
            if _sanity(amount_in, out, src_dec, dst_dec, token_in, token_out):
                return out
        except:
            pass
        return None

    def best_price(self, token_in, token_out, amount_in, src_dec=18, dst_dec=18):
        prices = []
        for fee in [100, 500, 3000, 10000]:
            q = self.univ3_quote(token_in, token_out, amount_in, fee, src_dec, dst_dec)
            if q:
                prices.append((f"univ3_{fee}", q, fee))
        q = self.aero_volatile_quote(token_in, token_out, amount_in, src_dec, dst_dec)
        if q:
            prices.append(("aero_vol", q, None))
        q = self.aero_stable_quote(token_in, token_out, amount_in, src_dec, dst_dec)
        if q:
            prices.append(("aero_stab", q, None))
        prices.sort(key=lambda x: x[1], reverse=True)
        return prices
