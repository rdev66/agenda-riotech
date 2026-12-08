// Recebe o feedback do widget do index.html e guarda como comentário
// num issue do dia no próprio repositório. Sem banco de dados.
//
// Variáveis de ambiente (Vercel → Settings → Environment Variables):
//   GH_TOKEN  — token fine-grained com "Issues: Read and write" NESTE repo
//   GH_REPO   — "rdev66/agenda-riotech" (opcional; este é o padrão)
//
// O token nunca chega ao navegador: só existe aqui, no servidor.
//
// Assinatura: Web Handler (`export default { fetch }`), o formato que a
// Vercel espera em projetos sem framework. O estilo antigo (req, res)
// deixava /api/feedback com 404 NOT_FOUND (função não registrada).

const ORIGENS = [
  "https://rdev66.github.io",
  "http://localhost:8000",
  "http://127.0.0.1:8000",
];

const REPO = process.env.GH_REPO || "rdev66/agenda-riotech";
const LABEL = "feedback-web";
const MAX_BODY = 4096;        // bytes do corpo aceito
const MAX_COMENTARIOS = 200;  // trava anti-enxurrada por dia

const SEMAFOROS = ["verde", "amarelo", "vermelho"];

function diaRio() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Sao_Paulo",
    year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date());
}

function texto(v, max) {
  if (typeof v !== "string") return "";
  return v.replace(/\r/g, "").trim().slice(0, max);
}

// Só deixa passar o que o widget realmente manda.
function limpar(b) {
  if (!b || typeof b !== "object" || Array.isArray(b)) return null;
  const etapa = b.etapa === 1 || b.etapa === 2 ? b.etapa : null;
  if (!etapa) return null;

  const o = {
    etapa,
    resposta: texto(b.resposta, 40),
    agenda: texto(b.agenda, 24),
    cidade: texto(b.cidade, 24),
  };
  if (etapa === 1) {
    o.lang = texto(b.lang, 8);
    o.semaforo = SEMAFOROS.includes(b.semaforo) ? b.semaforo : "";
    o.visitas = Number.isFinite(b.visitas) ? Math.min(b.visitas, 9999) : null;
  } else {
    o.foi_evento = typeof b.foi_evento === "boolean" ? b.foi_evento : null;
    o.sugestoes = Array.isArray(b.sugestoes)
      ? b.sugestoes.slice(0, 10).map((s) => texto(s, 60)).filter(Boolean)
      : [];
    o.comentario = texto(b.comentario, 280);
  }
  return o;
}

function markdown(o) {
  const agora = new Date().toISOString().slice(11, 16);
  const L = [`**${agora} UTC** · etapa ${o.etapa} · \`${o.agenda || "?"}/${o.cidade || "?"}\``];
  if (o.etapa === 1) {
    if (o.semaforo) L.push(`- semáforo: **${o.semaforo}**`);
    if (o.resposta) L.push(`- resposta: ${o.resposta}`);
    if (o.visitas != null) L.push(`- visitas: ${o.visitas}`);
    if (o.lang) L.push(`- idioma: ${o.lang}`);
  } else {
    if (o.foi_evento != null) L.push(`- foi a algum evento: **${o.foi_evento ? "sim" : "não"}**`);
    if (o.sugestoes.length) L.push(`- sugestões: ${o.sugestoes.join(", ")}`);
    if (o.comentario) L.push(`\n> ${o.comentario.replace(/\n/g, "\n> ")}`);
  }
  return L.join("\n");
}

function json(obj, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...extraHeaders,
    },
  });
}

function corsHeaders(origem) {
  const h = {
    Vary: "Origin",
    "Access-Control-Allow-Methods": "POST, OPTIONS, GET",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
  };
  if (ORIGENS.includes(origem)) {
    h["Access-Control-Allow-Origin"] = origem;
  }
  return h;
}

function log(evento, campos = {}) {
  // Sem token nem corpo do feedback — só o necessário para depurar.
  console.log(JSON.stringify({
    src: "api/feedback",
    event: evento,
    ...campos,
    has_token: Boolean(process.env.GH_TOKEN),
  }));
}

async function gh(caminho, opcoes = {}) {
  const r = await fetch(`https://api.github.com${caminho}`, {
    ...opcoes,
    headers: {
      Authorization: `Bearer ${process.env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      ...(opcoes.headers || {}),
    },
  });
  if (!r.ok) {
    const detalhe = await r.text().catch(() => "");
    throw new Error(`GitHub ${r.status} em ${caminho}${detalhe ? `: ${detalhe.slice(0, 200)}` : ""}`);
  }
  return r.status === 204 ? null : r.json();
}

async function acharIssuePorTitulo(titulo) {
  // Preferência: etiqueta feedback-web (se existir). Sem ela, a API
  // devolve lista vazia — aí buscamos por título nos issues abertos.
  try {
    const rotulados = await gh(
      `/repos/${REPO}/issues?labels=${encodeURIComponent(LABEL)}&state=open&per_page=20`
    );
    const achado = rotulados.find((i) => i.title === titulo);
    if (achado) return achado;
  } catch (e) {
    log("label_search_failed", { err: String(e.message || e) });
  }

  const abertos = await gh(`/repos/${REPO}/issues?state=open&per_page=50`);
  return abertos.find((i) => i.title === titulo) || null;
}

async function criarIssue(titulo, dia) {
  const corpo = {
    title: titulo,
    body: `Feedback enviado pelo widget da agenda em ${dia} (America/Sao_Paulo).\nCada comentário abaixo é um envio.`,
  };
  try {
    return await gh(`/repos/${REPO}/issues`, {
      method: "POST",
      body: JSON.stringify({ ...corpo, labels: [LABEL] }),
    });
  } catch (e) {
    // Label ausente → 422. Cria sem etiqueta para não perder o feedback.
    log("issue_create_without_label", { err: String(e.message || e) });
    return gh(`/repos/${REPO}/issues`, {
      method: "POST",
      body: JSON.stringify(corpo),
    });
  }
}

// Um issue por dia; cada feedback vira um comentário dentro dele.
async function issueDoDia(dia) {
  const titulo = `Feedback da web — ${dia}`;
  const achado = await acharIssuePorTitulo(titulo);
  if (achado) return achado;
  return criarIssue(titulo, dia);
}

export default {
  async fetch(request) {
    const origem = request.headers.get("origin") || "";
    const headers = corsHeaders(origem);
    const method = request.method;

    if (method === "OPTIONS") {
      log("options", { origin: origem, result: "ok" });
      return new Response(null, { status: 204, headers });
    }

    // GET serve de health check para o workflow de saúde.
    if (method === "GET") {
      log("get", { origin: origem || "(none)", result: "ok" });
      return json({ ok: true, repo: REPO }, 200, headers);
    }
    if (method !== "POST") {
      log("reject", { method, origin: origem, result: "method_not_allowed" });
      return json({ erro: "método não permitido" }, 405, headers);
    }
    if (!process.env.GH_TOKEN) {
      log("post", { origin: origem, result: "missing_gh_token" });
      return json({ erro: "GH_TOKEN não configurado" }, 500, headers);
    }
    if (!ORIGENS.includes(origem)) {
      log("post", { origin: origem || "(none)", result: "forbidden_origin" });
      return json({ erro: "origem não permitida" }, 403, headers);
    }

    const raw = await request.text();
    if (raw.length > MAX_BODY) {
      log("post", { origin: origem, result: "body_too_large", bytes: raw.length });
      return new Response(null, { status: 413, headers });
    }
    let corpo;
    try {
      corpo = raw ? JSON.parse(raw) : null;
    } catch {
      log("post", { origin: origem, result: "invalid_json" });
      return new Response(null, { status: 400, headers });
    }

    const o = limpar(corpo);
    if (!o) {
      log("post", { origin: origem, result: "invalid_body" });
      return json({ erro: "corpo inválido" }, 400, headers);
    }

    try {
      const issue = await issueDoDia(diaRio());
      // Trava: se o dia já estourou o limite, descarta em silêncio.
      if ((issue.comments || 0) >= MAX_COMENTARIOS) {
        log("post", {
          origin: origem,
          result: "day_cap",
          issue: issue.number,
          etapa: o.etapa,
        });
        return new Response(null, { status: 204, headers });
      }
      await gh(`/repos/${REPO}/issues/${issue.number}/comments`, {
        method: "POST",
        body: JSON.stringify({ body: markdown(o) }),
      });
      log("post", {
        origin: origem,
        result: "comment_ok",
        issue: issue.number,
        etapa: o.etapa,
      });
      return new Response(null, { status: 204, headers });
    } catch (e) {
      // O widget já tem fila offline: um 5xx faz ele tentar de novo depois.
      log("post", {
        origin: origem,
        result: "github_error",
        err: String(e.message || e).slice(0, 300),
        etapa: o.etapa,
      });
      return json({ erro: String(e.message || e) }, 502, headers);
    }
  },
};
