"""
Scrapy settings for planning_scraper project.

This is the central configuration file for the planning scraper.
Settings can be overridden via environment variables or spider custom_settings.
"""

import os

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# =============================================================================
# Core Scrapy Settings
# =============================================================================

BOT_NAME = "planning_scraper"

SPIDER_MODULES = [
    "planning_scraper.spiders.idox",
    "planning_scraper.spiders.camden",
    "planning_scraper.spiders.aspx",
    "planning_scraper.spiders.ocella",
    "planning_scraper.spiders.agile",
    "planning_scraper.spiders.atlas",
    "planning_scraper.spiders.fa_search",
    "planning_scraper.spiders.arcus",
    "planning_scraper.spiders.necsws",
]
NEWSPIDER_MODULE = "planning_scraper.spiders"

# Crawl responsibly by identifying yourself
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Obey robots.txt rules (disable for planning portals that block bots)
ROBOTSTXT_OBEY = False

# =============================================================================
# Concurrency and Throttling
# =============================================================================

# Conservative concurrency to avoid rate limiting on council sites
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = 2  # Max 2 concurrent requests per council
CONCURRENT_REQUESTS_PER_IP = 2

# Download delay between requests
DOWNLOAD_DELAY = 2.0

# Randomize download delay (0.5 = 50% variation, so 1.0s - 3.0s)
RANDOMIZE_DOWNLOAD_DELAY = True

# Enable auto-throttling for adaptive rate limiting
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 2.0
AUTOTHROTTLE_MAX_DELAY = 15.0
AUTOTHROTTLE_TARGET_CONCURRENCY = 1.5

# Request timeout
DOWNLOAD_TIMEOUT = 60

# =============================================================================
# Cookies and Sessions
# =============================================================================

COOKIES_ENABLED = True
COOKIES_DEBUG = False

# =============================================================================
# Retry Settings
# =============================================================================

RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [500, 502, 503, 504, 408, 429]

# Custom retry settings
HANDLE_202_WAIT = 5.0
HANDLE_202_MAX_RETRIES = 3
RATE_LIMIT_INITIAL_WAIT = 30.0
RATE_LIMIT_MAX_WAIT = 300.0
RATE_LIMIT_MAX_RETRIES = 5

# =============================================================================
# Downloader Middlewares
# =============================================================================

DOWNLOADER_MIDDLEWARES = {
    # Default middlewares (keep enabled)
    "scrapy.downloadermiddlewares.httpauth.HttpAuthMiddleware": 300,
    "scrapy.downloadermiddlewares.downloadtimeout.DownloadTimeoutMiddleware": 350,
    "scrapy.downloadermiddlewares.defaultheaders.DefaultHeadersMiddleware": 400,
    "scrapy.downloadermiddlewares.useragent.UserAgentMiddleware": 500,
    # Custom middlewares
    "planning_scraper.middlewares.proxy.ProxyMiddleware": 50,
    "planning_scraper.middlewares.retry.Handle202Middleware": 351,
    "planning_scraper.middlewares.retry.RateLimitMiddleware": 352,
    # Default retry middleware
    "scrapy.downloadermiddlewares.retry.RetryMiddleware": 550,
    # Compression middleware
    "scrapy.downloadermiddlewares.httpcompression.HttpCompressionMiddleware": 590,
    # Redirect and cookie middlewares
    "scrapy.downloadermiddlewares.redirect.RedirectMiddleware": 600,
    "scrapy.downloadermiddlewares.cookies.CookiesMiddleware": 700,
    "scrapy.downloadermiddlewares.httpproxy.HttpProxyMiddleware": 750,
}

# =============================================================================
# Item Pipelines
# =============================================================================
# Pipeline priority order:
#   40: Approval Filter (approved only) - NEW
#   50: Application Filter (residential only)
#   75: LLM Filter (new build/conversion 1-30 units) - NEW
#  100: Document Filter (drawings only)
#  200: PDF Download
#  300: PDF Compress
#  400: S3 Upload
#  500: Supabase (metadata storage)

ITEM_PIPELINES = {
    "planning_scraper.pipelines.approval_filter.ApprovalStatusFilterPipeline": 40,
    "planning_scraper.pipelines.application_filter.ApplicationFilterPipeline": 50,
    "planning_scraper.pipelines.llm_filter.LLMApplicationFilterPipeline": 75,
    "planning_scraper.pipelines.document_filter.DocumentFilterPipeline": 100,
    "planning_scraper.pipelines.pdf_download.PDFDownloadPipeline": 200,
    "planning_scraper.pipelines.pdf_compress.PDFCompressPipeline": 300,
    "planning_scraper.pipelines.s3_upload.S3UploadPipeline": 400,
    "planning_scraper.pipelines.supabase.SupabasePipeline": 500,
    "planning_scraper.pipelines.csv_export.LocalCsvExportPipeline": 900,
}

# =============================================================================
# Proxy Settings
# =============================================================================

PROXY_URL = os.environ.get("PROXY_URL")
PROXY_ENABLED = bool(PROXY_URL)

# =============================================================================
# AWS S3 Settings
# =============================================================================

S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME")
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.environ.get("AWS_REGION", "eu-west-2")

# =============================================================================
# Supabase Settings
# =============================================================================

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
# Store applications even if they have no matching documents (default: false)
SUPABASE_STORE_APPS_WITHOUT_DOCS = (
    os.environ.get("SUPABASE_STORE_APPS_WITHOUT_DOCS", "false").lower() == "true"
)

# =============================================================================
# LLM Settings (for intelligent application filtering)
# =============================================================================

# LLM Provider: 'openai', 'anthropic', or 'ollama'
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "openai")

# Model to use (provider-specific)
# OpenAI: gpt-4o-mini (recommended), gpt-4o
# Anthropic: claude-3-haiku-20240307, claude-3-5-sonnet-20241022
# Ollama: llama3.1, mistral
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")

# API Keys
LLM_API_KEY = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

# LLM Filter Settings
LLM_FILTER_ENABLED = os.environ.get("LLM_FILTER_ENABLED", "true").lower() == "true"
LLM_FILTER_FALLBACK = os.environ.get("LLM_FILTER_FALLBACK", "permissive")  # 'permissive' or 'strict'
LLM_FILTER_CACHE_TTL = int(os.environ.get("LLM_FILTER_CACHE_TTL", 86400))  # 24 hours
LLM_FILTER_MIN_UNITS = int(os.environ.get("LLM_FILTER_MIN_UNITS", 1))
LLM_FILTER_MAX_UNITS = int(os.environ.get("LLM_FILTER_MAX_UNITS", 30))

# Solar document filter terms (used by the City of London local workflow)
SOLAR_DIRECT_KEYWORDS = [
    "solar",
    "solar pv",
    "photovoltaic",
    "pv panels",
    "solar array",
]
SOLAR_POTENTIAL_DOCUMENT_TYPES = [
    "Energy Statement",
    "Sustainability Statement",
    "Renewable Energy Statement",
    "Roof Plan",
    "Design and Access Statement",
]
SOLAR_EXCLUDED_TERMS = [
    "Solar shading",
    "Solar gain",
    "Solar control glazing",
]

# Approval Filter Settings
APPROVAL_FILTER_ENABLED = os.environ.get("APPROVAL_FILTER_ENABLED", "true").lower() == "true"
APPROVAL_FILTER_LENIENT = os.environ.get("APPROVAL_FILTER_LENIENT", "true").lower() == "true"

# =============================================================================
# PDF Processing Settings
# =============================================================================

# Temporary directory for PDF downloads
PDF_TEMP_DIR = os.environ.get("PDF_TEMP_DIR")

# PDF compression settings
PDF_COMPRESS_THRESHOLD = 10 * 1024 * 1024  # 10MB
PDF_COMPRESS_DPI = 150

# =============================================================================
# Logging Settings
# =============================================================================

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
LOG_DATEFORMAT = "%Y-%m-%d %H:%M:%S"

# Stats collection
STATS_DUMP = True

# =============================================================================
# HTTP Cache (optional, for development)
# =============================================================================

# Enable HTTP caching for development (disable in production)
# HTTPCACHE_ENABLED = True
# HTTPCACHE_EXPIRATION_SECS = 3600
# HTTPCACHE_DIR = ".scrapy/httpcache"
# HTTPCACHE_IGNORE_HTTP_CODES = [500, 502, 503, 504]

# =============================================================================
# Memory and Performance
# =============================================================================

# Close spider if memory usage exceeds this limit (0 = disabled)
MEMUSAGE_ENABLED = True
MEMUSAGE_LIMIT_MB = 0
MEMUSAGE_WARNING_MB = 500

# Maximum depth to follow
DEPTH_LIMIT = 5

# =============================================================================
# Default Request Headers
# =============================================================================

DEFAULT_REQUEST_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}

# =============================================================================
# Feed Export (for debugging)
# =============================================================================

# Uncomment to enable JSON output for debugging
# FEEDS = {
#     "output/%(name)s_%(time)s.json": {
#         "format": "json",
#         "encoding": "utf-8",
#         "indent": 2,
#     },
# }

# =============================================================================
# Telnet Console (disable in production)
# =============================================================================

TELNETCONSOLE_ENABLED = False

# =============================================================================
# Extensions
# =============================================================================

EXTENSIONS = {
    "scrapy.extensions.telnet.TelnetConsole": None,
    "scrapy.extensions.memusage.MemoryUsage": 100,
    "scrapy.extensions.logstats.LogStats": 100,
    "planning_scraper.extensions.run_logger.RunLoggerExtension": 500,
}

# Run logger settings
RUN_LOG_DIR = "logs/runs"
