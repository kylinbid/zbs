import hashlib
import json
import mimetypes
import os
import smtplib
import ssl
import time
import secrets
import gzip
import re
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
PUBLIC_FILES = {"index.html", "robots.txt", "sitemap.xml", "llms.txt", "favicon.ico"}
CONFIG_FILES = (
    Path("/home/codespace/.config/zbs/.mail.env"),
    ROOT / ".mail.env",
)
ALLOWED_ORIGINS = {
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "https://www.zhaocaishi.com,https://kylinbid.github.io,http://127.0.0.1:4173,http://localhost:4173",
    ).split(",")
    if origin.strip()
}


def load_local_env():
    env_file = next((path for path in CONFIG_FILES if path.is_file()), None)
    if env_file is None:
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_local_env()

MAIL_TO = os.getenv("MAIL_TO", "findbid@163.com")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.163.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")

IP_WINDOW_SECONDS = int(os.getenv("CONTACT_IP_WINDOW_SECONDS", "3600"))
IP_LIMIT = int(os.getenv("CONTACT_IP_LIMIT", "5"))
DUPLICATE_WINDOW_SECONDS = int(os.getenv("CONTACT_DUPLICATE_WINDOW_SECONDS", "600"))

ip_requests = {}
duplicate_requests = {}
csrf_tokens = {}


def now():
    return time.time()


def is_limited(key, window, limit):
    cutoff = now() - window
    timestamps = [t for t in ip_requests.setdefault(key, []) if t >= cutoff]
    ip_requests[key] = timestamps
    if len(timestamps) >= limit:
        return True
    timestamps.append(now())
    return False


def is_duplicate(key):
    cutoff = now() - DUPLICATE_WINDOW_SECONDS
    old = duplicate_requests.get(key)
    if old and old >= cutoff:
        return True
    return False


def mark_duplicate(key):
    duplicate_requests[key] = now()


def minify_html(data):
    text = data.decode("utf-8")
    text = re.sub(r"<!--(?!\[if).*?-->", "", text, flags=re.S)
    text = re.sub(r">\s+<", "><", text)
    return text.encode("utf-8")


def issue_csrf_token(ip):
    for token, record in list(csrf_tokens.items()):
        if record["ip"] != ip or record["expires"] < now():
            csrf_tokens.pop(token, None)
    token = secrets.token_urlsafe(32)
    csrf_tokens[token] = {"ip": ip, "expires": now() + 900}
    return token


def consume_csrf_token(token, ip):
    record = csrf_tokens.get(token)
    if not record:
        return False
    csrf_tokens.pop(token, None)
    return record["ip"] == ip and record["expires"] >= now()


def clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    value = " ".join(value.strip().split())
    return value[:limit]


def valid_contact(value):
    if not value:
        return False
    if len(value) > 100:
        return False
    if value.isdigit():
        return len(value) == 11 and value.startswith("1")
    return "@" in value and len(value) <= 100 and "\r" not in value and "\n" not in value


def send_mail(payload):
    if not SMTP_USER or not SMTP_PASSWORD:
        raise RuntimeError("邮件服务尚未配置")

    message = EmailMessage()
    message["From"] = SMTP_USER
    message["To"] = MAIL_TO
    message["Subject"] = "招采师网站留言 - " + payload["type"]
    if "@" in payload["contact"]:
        message["Reply-To"] = payload["contact"]

    message.set_content(
        "姓名：{name}\n"
        "单位：{org}\n"
        "联系方式：{contact}\n"
        "咨询类型：{type}\n"
        "\n"
        "具体需求：\n"
        "{message}\n"
        "\n"
        "来源：招采师培训平台留言表\n"
        "提交时间：{time}\n".format(
            name=payload["name"],
            org=payload["org"] or "未填写",
            contact=payload["contact"],
            type=payload["type"],
            message=payload["message"],
            time=time.strftime("%Y-%m-%d %H:%M:%S"),
        ),
        charset="utf-8",
    )

    context = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15, context=context) as smtp:
            smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(message)


class Handler(BaseHTTPRequestHandler):
    server_version = "ZBSPreview/1.0"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def same_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return False
        return origin in ALLOWED_ORIGINS

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            path = "/index.html"
        if path == "/api/health":
            self.send_json(200, {"ok": True, "mailConfigured": bool(SMTP_USER and SMTP_PASSWORD)})
            return
        if path == "/api/csrf":
            ip = self.client_address[0]
            self.send_json(200, {"token": issue_csrf_token(ip)})
            return
        relative = path.lstrip("/")
        if relative not in PUBLIC_FILES:
            self.send_error(404)
            return
        file_path = (ROOT / relative).resolve()
        if not file_path.is_file():
            self.send_error(404)
            return
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        data = file_path.read_bytes()
        if file_path.name == "index.html":
            data = minify_html(data)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            data = gzip.compress(data, compresslevel=9, mtime=0)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(data)))
        if file_path.name in {"robots.txt", "sitemap.xml", "llms.txt"}:
            self.send_header("Cache-Control", "public, max-age=86400")
        else:
            self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("X-Permitted-Cross-Domain-Policies", "none")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline' https://aisearch-task.bj.bcebos.com; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    def do_HEAD(self):
        path = urlparse(self.path).path
        if path == "/":
            path = "/index.html"
        relative = path.lstrip("/")
        if relative not in PUBLIC_FILES:
            self.send_error(404)
            return
        file_path = (ROOT / relative).resolve()
        if not file_path.is_file():
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(file_path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(file_path.stat().st_size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.end_headers()

    def do_OPTIONS(self):
        origin = self.headers.get("Origin")
        if origin not in ALLOWED_ORIGINS:
            self.send_json(403, {"error": "来源校验失败"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        if urlparse(self.path).path != "/api/contact":
            self.send_json(404, {"error": "接口不存在"})
            return
        if not self.same_origin():
            self.send_json(403, {"error": "来源校验失败"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 30000:
            self.send_json(413, {"error": "提交内容无效"})
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "提交数据格式错误"})
            return
        if not isinstance(payload, dict):
            self.send_json(400, {"error": "提交数据格式错误"})
            return

        if not consume_csrf_token(clean_text(payload.get("csrf"), 128), self.client_address[0]):
            self.send_json(403, {"error": "页面校验已失效，请刷新后重试"})
            return

        if clean_text(payload.get("website"), 100):
            self.send_json(400, {"error": "提交校验失败"})
            return

        try:
            started = int(payload.get("startedAt", "0"))
        except (TypeError, ValueError):
            started = 0
        if started and (now() * 1000 - started) / 1000 < 3:
            self.send_json(429, {"error": "提交过快，请稍后再试"})
            return

        allowed_types = {"个人课程咨询", "企业内训需求", "讲师入驻合作", "内容纠错反馈", "商机订阅咨询"}
        data = {
            "name": clean_text(payload.get("name"), 30),
            "org": clean_text(payload.get("org"), 100),
            "contact": clean_text(payload.get("contact"), 100),
            "type": clean_text(payload.get("type"), 30),
            "message": clean_text(payload.get("message"), 2000),
        }
        if not data["name"] or not data["message"] or not valid_contact(data["contact"]):
            self.send_json(400, {"error": "请填写有效的姓名、联系方式和留言内容"})
            return
        if data["type"] not in allowed_types:
            data["type"] = "个人课程咨询"

        ip = self.client_address[0]
        if is_limited("ip:" + ip, IP_WINDOW_SECONDS, IP_LIMIT):
            self.send_json(429, {"error": "提交过于频繁，请稍后再试"})
            return

        duplicate_key = hashlib.sha256(
            (ip + "|" + data["contact"].lower() + "|" + data["message"]).encode("utf-8")
        ).hexdigest()
        if is_duplicate(duplicate_key):
            self.send_json(429, {"error": "相同留言已提交，请勿重复发送"})
            return

        if "http://" in data["message"].lower() or "https://" in data["message"].lower():
            if data["message"].count("http") > 3:
                self.send_json(400, {"error": "留言中包含异常链接，请修改后重试"})
                return

        try:
            send_mail(data)
        except smtplib.SMTPAuthenticationError:
            self.send_json(502, {"error": "邮件账户鉴权失败，请联系管理员"})
            return
        except RuntimeError as error:
            self.send_json(503, {"error": str(error)})
            return
        except (smtplib.SMTPException, TimeoutError, OSError) as error:
            detail = str(error).strip()
            if detail:
                self.send_json(503, {"error": "邮件服务暂时不可用：" + detail[:160]})
            else:
                self.send_json(503, {"error": "邮件服务暂时不可用：" + type(error).__name__})
            return

        mark_duplicate(duplicate_key)
        self.send_json(200, {"ok": True})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "4173"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    tls_cert = os.getenv("TLS_CERT")
    tls_key = os.getenv("TLS_KEY")
    if tls_cert and tls_key:
        tls_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls_context.load_cert_chain(tls_cert, tls_key)
        server.socket = tls_context.wrap_socket(server.socket, server_side=True)
        print("ZBS preview server listening on https://0.0.0.0:%d" % port)
    else:
        print("ZBS preview server listening on http://0.0.0.0:%d" % port)
    server.serve_forever()
