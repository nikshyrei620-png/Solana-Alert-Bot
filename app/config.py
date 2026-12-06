from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    BOT_TOKEN: str
    ADMIN_IDS: list[int] = []
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/bot.db"
    JUPITER_API_KEY: str | None = None
    SOLANA_RPC_URL: str = "https://api.mainnet-beta.solana.com"
    WEBAPP_URL: str = ""

    class Config:
        env_file = ".env"

settings = Settings()
