import os


class Settings:
    WORKBENCH_WORKSPACE = os.getenv("WORKBENCH_WORKSPACE", os.path.expanduser("~/.ai-workbench"))
    WORKBENCH_ROOTS = [p.strip() for p in os.getenv("WORKBENCH_ROOTS", "").split(",") if p.strip()]
    WORKBENCH_NODE_ID = os.getenv("WORKBENCH_NODE_ID", "local")
    WORKBENCH_API_PORT = int(os.getenv("WORKBENCH_API_PORT", "8000"))
    WORKBENCH_API_TOKEN = os.getenv("WORKBENCH_API_TOKEN", "")
    WORKBENCH_API_URL = os.getenv("WORKBENCH_API_URL", "http://127.0.0.1:8000")
    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b")
    EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
    MAX_SCAN_FILE_MB = int(os.getenv("MAX_SCAN_FILE_MB", "50"))
    MCP_WRITE_TOOLS = os.getenv("MCP_WRITE_TOOLS", "false").lower() == "true"
    ALIPAY_PROVIDER = os.getenv("ALIPAY_PROVIDER", "mock")
    ALIPAY_APP_ID = os.getenv("ALIPAY_APP_ID", "")
    ALIPAY_SELLER_ID = os.getenv("ALIPAY_SELLER_ID", "")
    ALIPAY_PUBLIC_KEY = os.getenv("ALIPAY_PUBLIC_KEY", "")
    ALIPAY_PRIVATE_KEY = os.getenv("ALIPAY_PRIVATE_KEY", "")
    ALIPAY_SANDBOX = os.getenv("ALIPAY_SANDBOX", "true").lower() == "true"
    WECHAT_PROVIDER = os.getenv("WECHAT_PROVIDER", "mock")
    WECHAT_MCH_ID = os.getenv("WECHAT_MCH_ID", "")
    WECHAT_APP_ID = os.getenv("WECHAT_APP_ID", "")
    WECHAT_APIV3_KEY = os.getenv("WECHAT_APIV3_KEY", "")
    WECHAT_PLATFORM_CERT = os.getenv("WECHAT_PLATFORM_CERT", "")
    CALLBACK_MAX_SKEW_SECONDS = int(os.getenv("CALLBACK_MAX_SKEW_SECONDS", "300"))
    ESIGN_PROVIDER = os.getenv("ESIGN_PROVIDER", "mock")
    INVOICE_PROVIDER = os.getenv("INVOICE_PROVIDER", "mock")
    REALNAME_PROVIDER = os.getenv("REALNAME_PROVIDER", "mock")
    SETTLEMENT_PROVIDER = os.getenv("SETTLEMENT_PROVIDER", "mock")
    REGISTRATION_PROVIDER = os.getenv("REGISTRATION_PROVIDER", "mock")
    NOTARY_PROVIDER = os.getenv("NOTARY_PROVIDER", "mock")
    FIELD_ENCRYPTION_KEY = os.getenv("FIELD_ENCRYPTION_KEY", "")
    BACKUP_ENCRYPTION_KEY = os.getenv("BACKUP_ENCRYPTION_KEY", "")
    MOCK_CALLBACK_SECRET = os.getenv("MOCK_CALLBACK_SECRET", "dev-secret")
    OFFSITE_BUCKET = os.getenv("OFFSITE_BUCKET", "")
    SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "72"))
    MAX_FAILED_ATTEMPTS = int(os.getenv("MAX_FAILED_ATTEMPTS", "5"))
    LOCK_MINUTES = int(os.getenv("LOCK_MINUTES", "15"))
    ALLOW_X_USER_ID = os.getenv("ALLOW_X_USER_ID", "false").lower() == "true"
    STREAM_MODE = os.getenv("STREAM_MODE", "mock")
    ALLOW_OVERSEAS = os.getenv("ALLOW_OVERSEAS", "false").lower() == "true"
    ALLOWED_ENDPOINT_DOMAINS = [d.strip() for d in os.getenv("ALLOWED_ENDPOINT_DOMAINS", "").split(",") if d.strip()]
    NEIGHBOR_NODES = [n.strip() for n in os.getenv("NEIGHBOR_NODES", "").split(",") if n.strip()]
    ANCHOR_URL = os.getenv("ANCHOR_URL", "")
    ANCHOR_TOKEN = os.getenv("ANCHOR_TOKEN", "")
    SMTP_HOST = os.getenv("SMTP_HOST", "")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER = os.getenv("SMTP_USER", "")
    SMTP_PASS = os.getenv("SMTP_PASS", "")
    SMTP_FROM = os.getenv("SMTP_FROM", "")
    COMPUTE_AUTO_BILL = os.getenv("COMPUTE_AUTO_BILL", "false").lower() == "true"
    COMPUTE_PROVIDER_TOKEN = os.getenv("COMPUTE_PROVIDER_TOKEN", "")


settings = Settings()
