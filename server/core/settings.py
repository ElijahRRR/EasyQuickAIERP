"""设置。全部来自 ~/EasyQuickData/.env 或环境变量，仓库里没有真值。"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DATA_DIR = Path(os.environ.get("EQE_DATA_DIR", "~/EasyQuickData")).expanduser()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=DATA_DIR / ".env", env_prefix="EQE_", extra="ignore")

    #: 程序用的账号，不是表的主人，绕不过团队隔离
    database_url: SecretStr
    #: 只有改表和建账号用
    owner_database_url: SecretStr
    #: 加密店铺密钥和代理密码的主密钥（Fernet）。丢了就要重新填所有店铺的凭证
    secret_key: SecretStr

    walmart_base_url: str = "https://marketplace.walmartapis.com"
    session_days: int = 14
    #: 用 https 打开时改成 true
    cookie_secure: bool = False
    #: 除了本机，还允许哪些网址发起改数据的请求
    extra_origins: list[str] = []
    #: 时间表里写的钟点按哪里的时间算
    timezone: str = "Asia/Singapore"


@lru_cache
def get_settings() -> Settings:
    return Settings()
