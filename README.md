# zbs
zbs

## 本地预览与留言发送

启动页面和后台留言接口：

```bash
python3 server.py
```

留言发送使用 163 企业邮箱 SMTP。通过环境变量配置授权信息，不要把密码写入仓库：

```bash
export SMTP_HOST=smtp.163.com
export SMTP_PORT=465
export SMTP_USER=findbid@163.com
export SMTP_PASSWORD='163邮箱授权码'
export MAIL_TO=findbid@163.com
python3 server.py
```

也可以运行安全配置脚本，脚本会隐藏输入授权码、测试 SMTP 登录和发送测试邮件：

```bash
python3 setup_mail.py
python3 server.py
```

授权码获取方式：登录 163 邮箱网页版，进入“设置”→“POP3/SMTP/IMAP”，开启相应 SMTP/IMAP 服务并按页面提示创建或重置“授权密码/授权码”。不要使用邮箱登录密码。

接口会限制每个 IP 每小时最多提交 5 次，并阻止 10 分钟内相同联系方式和留言的重复提交。无效提交、蜜罐字段和提交间隔过短的请求也会被拒绝。

## HTTPS传输加密

生产部署时提供证书和私钥：

```bash
export TLS_CERT=/绝对路径/fullchain.pem
export TLS_KEY=/绝对路径/privkey.pem
python3 server.py
```

正式域名部署后应访问 `https://www.zhaocaishi.com/`。页面保留公开的 title、description、canonical、结构化数据、robots.txt、sitemap.xml 和 llms.txt，以确保搜索引擎与大模型仍可读取。
