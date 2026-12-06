import aiohttp
from app.config import settings

class JupiterClient:
    BASE = "https://api.jup.ag/price/v3"

    def __init__(self, session: aiohttp.ClientSession):
        self.session = session

    async def get_prices(self, mints: list[str]) -> dict[str, float]:
        if not mints:
            return {}
        headers = {}
        if settings.JUPITER_API_KEY:
            headers["x-api-key"] = settings.JUPITER_API_KEY
        params = {"ids": ",".join(mints)}
        async with self.session.get(self.BASE, params=params, headers=headers) as r:
            if r.status != 200:
                return {}
            data = await r.json()
            return {m: float(v.get("usdPrice", 0)) for m, v in data.items() if v.get("usdPrice")}
