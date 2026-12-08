# Feedback sem banco de dados

O widget de feedback do `index.html` mandava os envios para o Supabase.
No plano gratuito o projeto era pausado por inatividade, e o limite de dois
projetos ativos por organização deixou de permitir despausá-lo.

Agora o widget manda para `POST /api/feedback`, uma função serverless na
Vercel que abre **um issue por dia** neste repositório e guarda cada envio
como um comentário dentro dele. Nenhum banco de dados, nenhuma chave no
navegador, nenhum custo.

## O que a função faz

- Aceita só `POST` de uma origem conhecida (`ORIGENS` em `feedback.mjs`).
- Valida o corpo campo a campo e corta o tamanho de cada texto.
- Procura o issue `Feedback da web — AAAA-MM-DD` com a etiqueta `feedback-web`.
  Se não existir, cria. Depois adiciona um comentário com o envio.
- Se o issue do dia já tem 200 comentários, descarta em silêncio. Isso é a
  trava anti-enxurrada: o próprio issue serve de contador.
- `GET /api/feedback` devolve `{ "ok": true }` e serve de health check para
  o workflow `saude.yml`.

Erro 5xx não perde nada: o widget tem fila offline no navegador e tenta de novo.

## Como publicar (uma vez)

1. **Token do GitHub.** Em github.com → Settings → Developer settings →
   Personal access tokens → *Fine-grained tokens*: criar um token **só**
   para o repositório `rdev66/agenda-riotech`, com permissão
   **Issues: Read and write**. Nada mais. Não coloque o valor do token no
   chat nem no repositório.
2. **Etiqueta (opcional).** Criar a etiqueta `feedback-web` no repositório
   (Issues → Labels). A função tenta usá-la; se a etiqueta não existir,
   cria o issue do dia sem ela.
3. **Vercel → Environment Variables.** No projeto `agenda-riotech`
   (Settings → Environment Variables), para o ambiente **Production**:
   - `GH_TOKEN` = o token do passo 1
   - `GH_REPO` = `rdev66/agenda-riotech` (opcional)
   Depois: **Redeploy** do último deployment (Deployments → ⋮ → Redeploy)
   para a função passar a ver o token. Sem `GH_TOKEN`, o `POST` responde
   `500` com `{"erro":"GH_TOKEN não configurado"}` e o widget guarda o
   envio na fila offline.
4. **Build.** Framework **Other**, Root Directory **`.`** (vazio),
   Output Directory **`public`** (já no `vercel.json`). No deployment,
   o resumo tem de listar **Serverless Functions** → `api/feedback`.
5. **Conferir o domínio.** Se a Vercel der outro domínio que não
   `agenda-riotech.vercel.app`, trocar em dois lugares:
   - `FEEDBACK_URL` no `index.html`
   - a URL do curl em `.github/workflows/saude.yml`
6. **Deploy (CLI, a partir da raiz do repo):**
   ```bash
   npx vercel link   # projeto agenda-riotech, se ainda não estiver linkado
   npx vercel --prod --yes
   ```

## Como testar (CORS + issue do dia)

O workflow `saude.yml` só faz `GET` (saúde verde ≠ POST ok). Confira o
`POST` à mão, com a mesma `Origin` do site em Pages:

```bash
# Saúde
curl -sS https://agenda-riotech.vercel.app/api/feedback
# {"ok":true,"repo":"rdev66/agenda-riotech"}

# Preflight CORS (tem de devolver Allow-Origin e Allow-Headers: Content-Type)
curl -sS -i -X OPTIONS https://agenda-riotech.vercel.app/api/feedback \
  -H "Origin: https://rdev66.github.io" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: content-type"

# Envio real → HTTP 204 e issue «Feedback da web — AAAA-MM-DD»
curl -sS -i -X POST https://agenda-riotech.vercel.app/api/feedback \
  -H "Origin: https://rdev66.github.io" \
  -H "Content-Type: application/json" \
  -d '{"etapa":1,"resposta":"teste","semaforo":"verde","agenda":"tech","cidade":"rio","lang":"pt","visitas":2}'
```

Nos logs da função (Vercel → Deployments → Function Logs) aparecem linhas
JSON com `method`/`event`, `origin`, `result` e `has_token` — sem o valor
do token. Se `result` for `missing_gh_token`, volte ao passo 3.

O plano Hobby da Vercel é para uso não comercial. Se um dia a agenda virar
negócio, o endereço muda de plano ou de casa (Cloudflare Workers faz o mesmo
e também tem camada gratuita).

## O que sobrou do Supabase

A pasta `supabase/` ainda tem o esquema antigo. O projeto `riotech` segue
pausado e pode ser recuperado por um ano. Depois de confirmar que o feedback
novo chega, dá para apagar a pasta e o projeto.
