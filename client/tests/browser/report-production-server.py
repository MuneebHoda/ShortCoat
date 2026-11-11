"""Loopback-only synthetic worker probe; never starts application/vendor services."""

import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from matchwise_web.config import WebSettings
from matchwise_web.http_security import SecurityHeadersMiddleware, security_headers
from matchwise_web.spa import add_frontend_routes

app = FastAPI()
app.state.security_headers = security_headers(
    WebSettings.from_environment(
        {
            "APP_ENV": "production",
            "MOCK_MODE": "false",
            "DEV_AUDIO_ENABLED": "false",
            "AVATAR_MODE": "none",
            "PUBLIC_ORIGIN": "https://shortcoat.synthetic.invalid",
            "LIVEKIT_URL": "wss://synthetic.livekit.invalid",
            "LIVEKIT_API_KEY": "synthetic-key-id",
            "LIVEKIT_API_SECRET": "synthetic-" * 4,
            "DATABASE_URL": "postgresql://synthetic:synthetic@localhost:5432/synthetic",
            "SESSION_SECRET": "synthetic-session-secret",
            "EMAIL_HASH_SECRET": "synthetic-email-secret",
            "PILOT_CODE_SECRET": "synthetic-code-secret",
            "PILOT_ALLOWED_EMAILS": "student@synthetic.invalid",
            "ADMIN_EMAILS": "admin@synthetic.invalid",
            "AGENT_SHARED_SECRET": "synthetic-shared-secret",
            "ANTHROPIC_API_KEY": "synthetic-anthropic-secret",
        }
    )
)
app.add_middleware(SecurityHeadersMiddleware)
add_frontend_routes(app, Path(sys.argv[1]))
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), access_log=False)
