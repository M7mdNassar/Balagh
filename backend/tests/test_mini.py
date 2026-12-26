import hmac
import json
import time
import wave
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_durable_processing import LocalAdapters, fixture_photo, post
from test_durable_processing import services as services

from balagh.main import app
from balagh.mini_auth import verify
from balagh.processing.database import Database
from balagh.processing.jobs import Jobs
from balagh.processing.runtime import Runtime

TOKEN = "12345:testonly"
ORIGIN = "https://testserver"
ROOT = "/api/v1/mini"


def signed(uid: int, age: int = 0) -> str:
    fields = {
        "auth_date": str(int(time.time()) - age),
        "query_id": uuid4().hex,
        "user": json.dumps({"id": uid}),
    }
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.digest(
        key, "\n".join(f"{k}={v}" for k, v in fields.items()).encode(), "sha256"
    ).hex()
    return urlencode(fields)


def test_launch_validation() -> None:
    raw = signed(42)
    assert verify(raw, TOKEN)[0] == 42
    for bad in (signed(42, 320), signed(42, -90), raw + "&user=42", raw.replace("42", "32"), "x=4"):
        with pytest.raises(HTTPException):
            verify(bad, TOKEN)


def test_mini_flow(
    services: tuple[Runtime, LocalAdapters],
    postgres: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("Website")
    (tmp_path / "mini.html").write_text("Telegram Mini App")
    (tmp_path / "assets").mkdir()
    monkeypatch.setenv("WEB_DIST_DIR", str(tmp_path))
    runtime, _ = services
    bot = runtime.intake
    bot.tracking_origin = ORIGIN
    bot.mini_app_enabled = True
    bot.report_workflow_enabled = True
    bot.citizen_rag_enabled = True
    with psycopg.connect(make_conninfo(**postgres)) as c:
        c.execute("CREATE ROLE minilogin LOGIN IN ROLE balagh_api")
    dsn = make_conninfo(**{**postgres, "user": "minilogin"})
    bot.database = Database(dsn)
    bot.jobs = Jobs(bot.database)
    for k, v in {
        "CITIZEN_LIFECYCLE_ENABLED": "true",
        "TELEGRAM_BOT_TOKEN": TOKEN,
        "MINI_APP_ENABLED": "true",
        "ALLOWED_ORIGINS": ORIGIN,
        "PROCESSING_DATABASE_URL": dsn,
    }.items():
        monkeypatch.setenv(k, v)
    with TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN}) as client:
        shell = client.get("/mini")
        assert shell.text == "Telegram Mini App"
        policy = shell.headers["content-security-policy"]
        assert policy == policy.strip() and "https://telegram.org" in policy
        assert client.get(ROOT + "/home").status_code == 401
        assert (
            client.post(
                ROOT + "/session",
                headers={"Origin": "https://different.example"},
                json={"init_data": signed(42)},
            ).status_code
            == 403
        )

        def session(uid: int) -> str:
            data = {"init_data": signed(uid)}
            r = client.post(ROOT + "/session", json=data)
            assert r.status_code == 200, r.text
            assert client.post(ROOT + "/session", json=data).status_code == 403
            client.headers["authorization"] = "Bearer " + r.json()["token"]
            return str(r.json()["categories"][0]["id"])

        assert client.post(ROOT + "/session", json={"init_data": signed(42)}).status_code == 403
        assert (
            post(client, 1, text="/start")["reply_markup"]["inline_keyboard"][0][0]["web_app"][
                "url"
            ]
            == ORIGIN + "/mini"
        )
        cat = session(42)
        path = ROOT + "/draft"
        nonce = None

        def change(action: str, **values: str) -> str:
            nonlocal nonce
            r = client.patch(path, json={"action": action, "nonce": nonce, **values})
            assert r.status_code == 200, r.text
            nonce = r.json()["nonce"]
            return str(r.json()["state"])

        change("start")
        change("category", category=cat)
        change("save", text="حفرة")
        assert client.get(path).json()["edit"] == "حفرة"
        buf = BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 16000, 16000, "NONE", "NONE"))
            w.writeframes(bytes(32000))
        audio = client.post(f"{path}/transcribe?nonce={nonce}", content=buf.getvalue())
        assert audio.status_code == 200, audio.text
        nonce = audio.json()["nonce"]
        assert client.post(path + "/submit", json={"nonce": nonce}).status_code == 409
        assert client.patch(path, json={"action": "editloc", "nonce": nonce}).status_code == 409
        assert change("voice", text="حفرة عند مدرسة الكرامة") == "AWAITING_MEDIA"
        for _i in range(2):
            photo = client.post(f"{path}/photos?nonce={nonce}", content=fixture_photo())
            assert photo.status_code == 200, photo.text
            nonce = photo.json()["nonce"]
        first, second = photo.json()["photos"]
        removed = client.delete(f"{path}/photos/{first}?nonce={nonce}").json()
        assert removed["photos"] == [second]
        nonce = removed["nonce"]
        change("photos")
        assert change("location", text="قرب المدرسة") == "AWAITING_LOCATION"
        assert change("location", text="الكرامة") == "AWAITING_CONFIRM"
        assert client.get(ROOT + "/photos/" + second).status_code == 200
        key = str(uuid4())
        assert client.post(
            ROOT + "/questions", json={"key": key, "text": "موعد الدوام؟"}
        ).is_success
        assert client.get(ROOT + "/questions/" + key).json()["state"] == "waiting"
        receipt = client.post(path + "/submit", json={"nonce": nonce})
        assert receipt.status_code == 200, receipt.text
        assert client.post(path + "/submit", json={"nonce": nonce}).json() == receipt.json()
        detail = ROOT + "/reports/" + receipt.json()["id"]
        assert client.get(detail).json()["photos"] == [second]
        listing = client.get(ROOT + "/reports")
        assert listing.is_success and listing.json()[0]["id"] == receipt.json()["id"]
        assert client.get(ROOT + "/reports?offset=1").json() == []
        assert client.get(ROOT + "/reports?status=CLOSED").json() == []
        assert client.get(ROOT + "/reports?q=BLG").json() == listing.json()
        assert client.get(ROOT + "/home").json()["active"] == 1
        change("start")
        change("category", category=cat)
        old = nonce
        change("describe", text="حفرة كبيرة في الشارع")
        assert client.patch(path, json={"nonce": old, "action": "editcategory"}).status_code == 409
        change("photos")
        change("location", text="هون")
        change("location", text="ما بعرف")
        waiting = client.post(path + "/submit", json={"nonce": nonce}).json()
        req = ROOT + "/reports/" + waiting["id"]
        data = client.get(req).json()
        assert data["waiting"]
        endpoint = req + "/information?version=" + str(data["version"])
        assert client.post(endpoint, json={"text": "مش عارف"}).status_code == 422
        assert client.post(endpoint, json={}).json()["ready"]
        assert client.post(
            req + "/photos?nonce=" + waiting["id"], content=fixture_photo()
        ).is_success
        assert client.post(endpoint, json={"text": "شارع حيفا"}).json()["sent"]
        assert client.get(req).json()["status"] == "SUBMITTED"
        assert client.post(endpoint, json={"text": "شارع حيفا"}).status_code == 409
        post(client, 2, text="/start", sender=43)
        session(43)
        assert client.get(detail).status_code == 404
        assert client.get(ROOT + "/photos/" + second).status_code == 404
        assert client.get(ROOT + "/questions/" + key).status_code == 404
        assert client.post(path + "/submit", json={"nonce": nonce}).status_code == 409
