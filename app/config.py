from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models.paypal import PayPalEnvironment


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    apl_golf_league_api_url: str
    apl_golf_league_api_database_user: str
    apl_golf_league_api_database_password: str
    apl_golf_league_api_database_url: str
    apl_golf_league_api_database_port_external: int
    apl_golf_league_api_database_port_internal: int
    apl_golf_league_api_database_name: str
    apl_golf_league_api_database_schema: str
    apl_golf_league_api_database_echo: bool = True
    apl_golf_league_api_access_token_secret_key: str
    apl_golf_league_api_access_token_algorithm: str
    apl_golf_league_api_access_token_expire_minutes: int = 120
    mail_username: str
    mail_password: str
    mail_from_address: str
    mail_from_name: str
    mail_server: str
    mail_port: int
    # PayPal REST app (#505). Optional, so the API starts without them; PayPal
    # payments answer 503 until both the client id and secret are set. Sandbox
    # by default, so a missing setting never charges real money.
    paypal_environment: PayPalEnvironment = PayPalEnvironment.SANDBOX
    paypal_client_id: str | None = None
    paypal_client_secret: SecretStr | None = None
    paypal_currency: str = "USD"


@lru_cache
def get_settings() -> Settings:
    return Settings()
