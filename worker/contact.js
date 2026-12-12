const allowedOrigins = new Set([
  "https://www.zhaocaishi.com",
  "https://kylinbid.github.io",
]);
const hourLimit = 5;
const duplicateSeconds = 600;

function json(data, status = 200, origin = "") {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": origin || "https://www.zhaocaishi.com",
      "Access-Control-Allow-Headers": "Content-Type",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
    },
  });
}

function clean(value, limit) {
  if (typeof value !== "string") return "";
  return value.trim().replace(/\s+/g, " ").slice(0, limit);
}

async function sha256(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const requestOrigin = request.headers.get("Origin") || "";
    if (request.method === "OPTIONS") {
      if (!allowedOrigins.has(requestOrigin)) {
        return json({ error: "来源校验失败" }, 403);
      }
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": requestOrigin,
          "Access-Control-Allow-Headers": "Content-Type",
          "Access-Control-Allow-Methods": "POST, OPTIONS",
          "Access-Control-Max-Age": "86400",
          "Cache-Control": "no-store",
        },
      });
    }
    if (request.method !== "POST" || url.pathname !== "/api/contact") {
      return json({ error: "接口不存在" }, 404);
    }
    if (!allowedOrigins.has(request.headers.get("Origin"))) {
      return json({ error: "来源校验失败" }, 403);
    }

    let payload;
    try {
      const contentType = (request.headers.get("Content-Type") || "").toLowerCase();
      if (contentType.includes("application/json")) {
        payload = await request.json();
      } else {
        payload = JSON.parse(await request.text());
      }
    } catch {
      return json({ error: "提交数据格式错误" }, 400);
    }
    if (payload.website) return json({ error: "提交校验失败" }, 400);

    const name = clean(payload.name, 30);
    const org = clean(payload.org, 100);
    const contact = clean(payload.contact, 100);
    const type = clean(payload.type, 30);
    const message = clean(payload.message, 2000);

    const validPhone = /^1\d{10}$/.test(contact);
    const validEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contact);
    if (!name || !message || (!validPhone && !validEmail)) {
      return json({ error: "请填写有效的姓名、联系方式和留言内容" }, 400);
    }
    const allowedTypes = new Set(["个人课程咨询", "企业内训需求", "讲师入驻合作", "内容纠错反馈", "商机订阅咨询"]);
    if (!allowedTypes.has(type)) return json({ error: "咨询类型无效" }, 400);

    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const hourKey = "rate:" + ip + ":" + Math.floor(Date.now() / 3600000);
    const count = Number((await env.ZBS_KV.get(hourKey)) || "0");
    if (count >= hourLimit) return json({ error: "提交过于频繁，请稍后再试" }, 429);

    const duplicate = await sha256(ip + "|" + contact.toLowerCase() + "|" + message);
    const duplicateKey = "duplicate:" + duplicate;
    if (await env.ZBS_KV.get(duplicateKey)) {
      return json({ error: "相同留言已提交，请勿重复发送" }, 429);
    }

    await env.ZBS_KV.put(hourKey, String(count + 1), { expirationTtl: 3700 });
    await env.ZBS_KV.put(duplicateKey, "1", { expirationTtl: duplicateSeconds });

    const response = await fetch("https://api.github.com/repos/kylinbid/zbs/dispatches", {
      method: "POST",
      headers: {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + env.GITHUB_DISPATCH_TOKEN,
        "Content-Type": "application/json",
        "User-Agent": "zbs-contact-worker",
        "X-GitHub-Api-Version": "2022-11-28",
      },
      body: JSON.stringify({
        event_type: "zbs-contact",
        client_payload: { name, org, contact, type, message, sourceIp: ip },
      }),
    });
    if (!response.ok) {
      return json({ error: "留言已校验，但邮件队列暂时不可用" }, 503);
    }
    return json({ ok: true, queued: true });
  },
};
