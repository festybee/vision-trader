from contextlib import asynccontextmanager
import asyncio
import logging
import os
from fastapi import FastAPI
from app.database import Base, engine
from app.core.config import SYMBOLS, COMMODITY_SYMBOLS, TWELVEDATA_API_KEY, COMMODITIES_ENABLED
from app.services.ws_price_manager import run_ws_price_manager, init_ws_symbols
from app.services.telegram_bot import run_bot_polling
from app.services.market_refresh import run_market_refresh
from app.core.logging_config import setup_logging
from app.routes import auth_routes, session_routes, stripe_routes, market_routes, alert_routes, trade_log_routes
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
from app.core.rate_limiter import limiter
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI
from pathlib import Path
import hashlib
import time

Base.metadata.create_all(bind=engine)


logger = logging.getLogger(__name__)


def _build_version() -> str:
    """
    Generate a short hash from the combined mtime of all static JS/CSS files.
    Changes every time any static file is modified — forces browser cache bust.
    Falls back to current timestamp if files are inaccessible.
    """
    try:
        static_dir = Path("app/static")
        files = sorted(static_dir.rglob("*.js")) + sorted(static_dir.rglob("*.css"))
        combined = "".join(str(f.stat().st_mtime) for f in files if f.is_file())
        return hashlib.md5(combined.encode()).hexdigest()[:8]
    except Exception:
        return str(int(time.time()))


BUILD_VERSION = _build_version()
logger.info(f"Static build version: {BUILD_VERSION}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Logging ───────────────────────────────────────────────
    setup_logging(level=os.getenv("LOG_LEVEL", "INFO"))

    # ── Sentry (optional — only active if SENTRY_DSN is set) ─
    sentry_dsn = os.getenv("SENTRY_DSN", "").strip()
    if sentry_dsn and sentry_dsn.startswith("https:/"):
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        sentry_sdk.init(
            dsn         = sentry_dsn,
            integrations= [FastApiIntegration(), SqlalchemyIntegration()],
            traces_sample_rate = 0.1,   # 10% of requests traced — adjust as needed
            environment = os.getenv("ENV", "production"),
            release     = "visiontrader@1.0.0",
        )
        logger.info("Sentry initialised")
    else:
        logger.info("Sentry disabled — set SENTRY_DSN in .env to enable")

    # Combine forex + commodity symbols (if enabled), take first 8 for WS
    all_symbols = list(SYMBOLS)
    if COMMODITIES_ENABLED:
        all_symbols += list(COMMODITY_SYMBOLS)

    ws_symbols, rest_symbols = init_ws_symbols(all_symbols)
    logger.info(f"WS symbols ({len(ws_symbols)}): {ws_symbols}")
    if rest_symbols:
        logger.info(f"REST fallback symbols ({len(rest_symbols)}): {rest_symbols}")

    # Start WebSocket price manager as a background task
    task = asyncio.create_task(
        run_ws_price_manager(ws_symbols, TWELVEDATA_API_KEY)
    )

    # Start Telegram bot polling (handles /start → replies with chat_id)
    bot_task = asyncio.create_task(run_bot_polling())

    # Start H1-aligned background market refresh task
    refresh_task = asyncio.create_task(run_market_refresh())

    logger.info("VisionTrader startup complete")
    yield  # app is running

    logger.info("VisionTrader shutting down")
    task.cancel()
    bot_task.cancel()
    refresh_task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    try:
        await bot_task
    except asyncio.CancelledError:
        pass
    try:
        await refresh_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="Trading Session SaaS", lifespan=lifespan)


app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.middleware("http")
async def cache_control_middleware(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        if "?v=" in str(request.url):
            # Versioned static file — cache for 1 year (immutable)
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            # Unversioned — revalidate every time
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif path in ("/dashboard", "/pair/"):
        # HTML pages — never cache, always fresh
        response.headers["Cache-Control"] = "no-store"
    return response
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

@app.exception_handler(RateLimitExceeded)
def rate_limit_handler(request, exc):
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests"}
    )

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    html_path = Path("app/templates/dashboard.html")
    html = html_path.read_text(encoding="utf-8")
    # Inject build version as cache-bust suffix on all static file references.
    # Browser treats ?v=abc123 as a unique URL — fetches fresh on each deploy.
    html = html.replace('/static/css/dashboard.css"',
                        f'/static/css/dashboard.css?v={BUILD_VERSION}"')
    for js in ["state","auth","auth-ui","sessions","market","commodities",
               "alerts","tradelog","dashboard"]:
        html = html.replace(f'/static/js/{js}.js"',
                            f'/static/js/{js}.js?v={BUILD_VERSION}"')
    return HTMLResponse(html)

@app.get("/pair/{symbol:path}", response_class=HTMLResponse)
async def pair_detail(symbol: str):
    html_path = Path("app/templates/pair_detail.html")
    html = html_path.read_text(encoding="utf-8")
    html = html.replace('/static/css/dashboard.css"',
                        f'/static/css/dashboard.css?v={BUILD_VERSION}"')
    return HTMLResponse(html)


@app.get("/methodology", response_class=HTMLResponse)
def methodology():
    html_path = Path("app/templates/methodology.html")
    return html_path.read_text(encoding="utf-8")

@app.get("/success", response_class=HTMLResponse)
def payment_success():
    return """
    <html><body style="background:#0d1117;color:#00ff87;font-family:monospace;
    display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
    <div style="text-align:center">
      <h1>Payment Successful</h1>
      <p style="color:#7d8590">Your Pro subscription is now active.</p>
      <a href="/dashboard" style="color:#00ff87">Go to Dashboard →</a>
    </div></body></html>
    """

@app.get("/cancel", response_class=HTMLResponse)
def payment_cancel():
    return """
    <html><body style="background:#0d1117;color:#ffb800;font-family:monospace;
    display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
    <div style="text-align:center">
      <h1>Payment Cancelled</h1>
      <p style="color:#7d8590">No charge was made.</p>
      <a href="/dashboard" style="color:#00ff87">Back to Dashboard →</a>
    </div></body></html>
    """

app.include_router(auth_routes.router)
app.include_router(session_routes.router)
app.include_router(stripe_routes.router)
app.include_router(market_routes.router)
app.include_router(alert_routes.router)
app.include_router(trade_log_routes.router)