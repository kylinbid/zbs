import getpass
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ENV_FILE = Path("/home/codespace/.config/zbs/.mail.env")


def main():
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    account = input("163邮箱账号 [findbid@163.com]: ").strip() or "findbid@163.com"
    auth_code = getpass.getpass("请输入163邮箱SMTP授权码（不是登录密码）: ").strip()
    if not auth_code:
        print("未输入授权码，配置已取消。")
        return

    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL("smtp.163.com", 465, timeout=15, context=context) as smtp:
            smtp.login(account, auth_code)
    except smtplib.SMTPAuthenticationError:
        print("鉴权失败：请确认已开启SMTP服务，并使用授权码而不是登录密码。")
        return
    except (smtplib.SMTPException, TimeoutError, OSError) as error:
        print("连接163 SMTP失败：%s" % error)
        return

    ENV_FILE.write_text(
        "MAIL_TO=%s\n"
        "SMTP_HOST=smtp.163.com\n"
        "SMTP_PORT=465\n"
        "SMTP_USER=%s\n"
        "SMTP_PASSWORD=%s\n" % (account, account, auth_code),
        encoding="utf-8",
    )
    os.chmod(ENV_FILE, 0o600)

    message = EmailMessage()
    message["From"] = account
    message["To"] = account
    message["Subject"] = "招采师网站邮件配置验证"
    message.set_content("如果收到此邮件，163 SMTP配置已成功。", charset="utf-8")
    try:
        with smtplib.SMTP_SSL("smtp.163.com", 465, timeout=15, context=context) as smtp:
            smtp.login(account, auth_code)
            smtp.send_message(message)
    except (smtplib.SMTPException, TimeoutError, OSError) as error:
        print("SMTP鉴权成功，但测试邮件发送失败：%s" % error)
        return

    print("配置成功：授权码已保存到本地 .mail.env，权限为600，并已发送测试邮件。")
    print("请重启 server.py。")


if __name__ == "__main__":
    main()
