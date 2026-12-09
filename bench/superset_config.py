# Superset config for the cache benchmark. Everything lives under BENCH_WORK
# (default ~/superset-bench-work in WSL); no Redis, no shared services.
import os

WORK = os.environ["BENCH_WORK"]
SECRET_KEY = "bench-only-not-a-secret"
SQLALCHEMY_DATABASE_URI = f"sqlite:///{WORK}/meta.db"
CACHE_DEFAULT_TIMEOUT = 900
DATA_CACHE_CONFIG = {
    "CACHE_TYPE": "FileSystemCache",
    "CACHE_DIR": os.environ.get("BENCH_CACHE_DIR", f"{WORK}/cache"),
    "CACHE_DEFAULT_TIMEOUT": 900,
    "CACHE_THRESHOLD": 0,  # default 500 would prune entries and skew hit rates
}
CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
FILTER_STATE_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
EXPLORE_FORM_DATA_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
THUMBNAIL_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
RESULTS_BACKEND = None
WTF_CSRF_ENABLED = False
PREVENT_UNSAFE_DB_CONNECTIONS = False
FEATURE_FLAGS = {"ENABLE_TEMPLATE_PROCESSING": False}
