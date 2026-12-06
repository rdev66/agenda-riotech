// Recebe o feedback do widget do index.html e guarda como comentário
// num issue do dia no próprio repositório. Sem banco de dados.
//
// Variáveis de ambiente (Vercel → Settings → Environment Variables):
//   GH_TOKEN  — token fine-grained com "Issues: Read and write" NESTE repo
//   GH_REPO   — "rdev66/agenda-riotech" (opcional; este é o padrão)
//
// O token nunca chega ao navegador: só existe aqui, no servidor.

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
  if (!r.ok) throw new Error(`GitHub ${r.status} em ${caminho}`);
  return r.status === 204 ? null : r.json();
}

// Um issue por dia; cada feedback vira um comentário dentro dele.
async function issueDoDia(dia) {
  const titulo = `Feedback da web — ${dia}`;
  const abertos = await gh(
    `/repos/${REPO}/issues?labels=${LABEL}&state=open&per_page=20`
  );
  const achado = abertos.find((i) => i.title === titulo);
  if (achado) return achado;
  return gh(`/repos/${REPO}/issues`, {
    method: "POST",
    body: JSON.stringify({
      title: titulo,
      labels: [LABEL],
      body: `Feedback enviado pelo widget da agenda em ${dia} (America/Sao_Paulo).\nCada comentário abaixo é um envio.`,
    }),
  });
}

export default async function handler(req, res) {
  const origem = req.headers.origin || "";
  if (ORIGENS.includes(origem)) {
    res.setHeader("Access-Control-Allow-Origin", origem);
  }
  res.setHeader("Vary", "Origin");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  res.setHeader("Access-Control-Max-Age", "86400");

  if (req.method === "OPTIONS") return res.status(204).end();

  // GET serve de health check para o workflow de saúde.
  if (req.method === "GET") {
    return res.status(200).json({ ok: true, repo: REPO });
  }
  if (req.method !== "POST") {
    return res.status(405).json({ erro: "método não permitido" });
  }
  if (!process.env.GH_TOKEN) {
    return res.status(500).json({ erro: "GH_TOKEN não configurado" });
  }
  if (!ORIGENS.includes(origem)) {
    return res.status(403).json({ erro: "origem não permitida" });
  }

  let corpo = req.body;
  if (typeof corpo === "string") {
    if (corpo.length > MAX_BODY) return res.status(413).end();
    try { corpo = JSON.parse(corpo); } catch { return res.status(400).end(); }
  }

  const o = limpar(corpo);
  if (!o) return res.status(400).json({ erro: "corpo inválido" });

  try {
    const issue = await issueDoDia(diaRio());
    // Trava: se o dia já estourou o limite, descarta em silêncio.
    if ((issue.comments || 0) >= MAX_COMENTARIOS) return res.status(204).end();
    await gh(`/repos/${REPO}/issues/${issue.number}/comments`, {
      method: "POST",
      body: JSON.stringify({ body: markdown(o) }),
    });
    return res.status(204).end();
  } catch (e) {
    // O widget já tem fila offline: um 5xx faz ele tentar de novo depois.
    return res.status(502).json({ erro: String(e.message || e) });
  }
}
