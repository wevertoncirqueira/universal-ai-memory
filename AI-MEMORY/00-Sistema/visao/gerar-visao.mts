// Gera AI-MEMORY/PAINEL/visao.html a partir das notas do painel (somente leitura das notas).
// Sem dependências: Node >= 22.6 executa TypeScript removendo os tipos.
//   node --experimental-strip-types gerar-visao.mts   (Node 24+: basta node gerar-visao.mts)
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

type Estado = "feito" | "atual" | "futuro";

interface Etapa {
  texto: string;
  estado: Estado;
}

interface Projeto {
  arquivo: string;
  nome: string;
  objetivo: string;
  situacao: string;
  etapa: string;
  proximaAcao: string;
  dependeDeVoce: string;
  bloqueio: string;
  confirmadoEm: string;
  fonte: string;
  prazo: string;
  trilha: Etapa[];
}

interface Ideia {
  titulo: string;
  projeto: string;
  situacao: string;
  dependeDe: string;
}

const AQUI = dirname(fileURLToPath(import.meta.url));
const PAINEL = join(AQUI, "..", "..", "PAINEL");
const LIMITE_DIAS = 3;

function frontmatter(texto: string): Record<string, string> {
  const m = /^---\r?\n([\s\S]*?)\r?\n---/.exec(texto);
  const saida: Record<string, string> = {};
  if (!m) return saida;
  for (const linha of m[1].split(/\r?\n/)) {
    const k = /^([A-Za-z_]+):\s*(.*)$/.exec(linha);
    if (!k) continue;
    let v = k[2].trim();
    if (v.length >= 2 && v.startsWith('"') && v.endsWith('"')) v = v.slice(1, -1);
    saida[k[1]] = v;
  }
  return saida;
}

function trilha(texto: string): Etapa[] {
  const etapas: Etapa[] = [];
  const bloco = /```mermaid\r?\n([\s\S]*?)```/.exec(texto);
  if (!bloco) return etapas;
  const re = /\w+\["([^"]+)"\]:::(feito|atual|futuro)/g;
  const vistos = new Set<string>();
  for (const m of bloco[1].matchAll(re)) {
    const t = m[1].replace(/<br\s*\/?>/g, " ");
    if (vistos.has(t)) continue;
    vistos.add(t);
    etapas.push({ texto: t, estado: m[2] as Estado });
  }
  return etapas;
}

function lerProjetos(): Projeto[] {
  const dir = join(PAINEL, "Mapas");
  return readdirSync(dir)
    .filter((f) => f.endsWith(".md"))
    .map((f): Projeto => {
      const t = readFileSync(join(dir, f), "utf8");
      const p = frontmatter(t);
      return {
        arquivo: f.replace(/\.md$/, ""),
        nome: p.nome ?? f,
        objetivo: p.objetivo ?? "não informado",
        situacao: p.situacao ?? "sem situação",
        etapa: p.etapa ?? "não informada",
        proximaAcao: p.proxima_acao ?? "não informada",
        dependeDeVoce: p.depende_de_voce ?? "não informado",
        bloqueio: p.bloqueio ?? "não informado",
        confirmadoEm: p.confirmado_em ?? "",
        fonte: p.fonte ?? "",
        prazo: p.prazo ?? "a estimar",
        trilha: trilha(t),
      };
    });
}

function lerIdeias(): Ideia[] {
  const dir = join(PAINEL, "Ideias");
  return readdirSync(dir)
    .filter((f) => f.endsWith(".md"))
    .map((f): Ideia => {
      const p = frontmatter(readFileSync(join(dir, f), "utf8"));
      return {
        titulo: p.titulo ?? f,
        projeto: p.projeto ?? "",
        situacao: p.situacao ?? "1-proposta",
        dependeDe: p.depende_de ?? "",
      };
    });
}

function diasDesde(data: string, hoje: Date): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(data);
  if (!m) return null;
  const d = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const h = Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate());
  return Math.round((h - d) / 86_400_000);
}

function esc(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c);
}

const ROTULO_ESTADO: Record<Estado, string> = { feito: "Feito", atual: "Estamos aqui", futuro: "Futuro" };

function classeSituacao(s: string): string {
  if (s === "Em andamento") return "andamento";
  if (s === "Aguardando você") return "voce";
  if (s === "Bloqueado") return "bloqueado";
  return "parado";
}

function cartao(p: Projeto, hoje: Date): string {
  const dias = diasDesde(p.confirmadoEm, hoje);
  const idade =
    dias === null
      ? '<span class="idade velha">sem data: não confirmado</span>'
      : `<span class="idade ${dias > LIMITE_DIAS ? "velha" : ""}">confirmado em ${esc(p.confirmadoEm)} (${dias} dia${dias === 1 ? "" : "s"})${dias > LIMITE_DIAS ? " — pode estar desatualizado" : ""}</span>`;
  const passos = p.trilha
    .map((e) => `<li class="${e.estado}"><b>${ROTULO_ESTADO[e.estado]}</b>${esc(e.texto)}</li>`)
    .join("");
  return `<article class="cartao ${classeSituacao(p.situacao)}">
  <header><h2>${esc(p.nome)}</h2><span class="selo">${esc(p.situacao)}</span></header>
  <p class="obj">${esc(p.objetivo)}</p>
  <ol class="trilha">${passos || "<li class=\"futuro\">Trilha não encontrada no mapa</li>"}</ol>
  <dl>
    <dt>Etapa</dt><dd>${esc(p.etapa)}</dd>
    <dt>Próxima ação</dt><dd>${esc(p.proximaAcao)}</dd>
    <dt>Depende de você</dt><dd>${esc(p.dependeDeVoce)}</dd>
    <dt>Bloqueio</dt><dd>${esc(p.bloqueio)}</dd>
    <dt>Prazo</dt><dd>${esc(p.prazo)}</dd>
  </dl>
  <footer>${idade}<code>${esc(p.fonte)}</code></footer>
</article>`;
}

const ROTULO_COLUNA: Record<string, string> = {
  "1-proposta": "Proposta",
  "2-autorizado": "Autorizado",
  "3-em-execucao": "Em execução",
  "4-validacao": "Validação",
  "5-concluido": "Concluído",
  "6-pausado-ou-bloqueado": "Pausado ou bloqueado",
};

function quadro(ideias: Ideia[]): string {
  const ordem = ["1-proposta", "2-autorizado", "3-em-execucao", "4-validacao", "5-concluido", "6-pausado-ou-bloqueado"];
  return ordem
    .map((s) => {
      const itens = ideias
        .filter((i) => i.situacao === s)
        .map((i) => `<li>${esc(i.titulo)}<small>${esc(i.projeto)}${i.dependeDe ? " · depende de: " + esc(i.dependeDe) : ""}</small></li>`)
        .join("");
      return `<section class="col"><h3>${esc(ROTULO_COLUNA[s] ?? s)}</h3><ul>${itens || '<li class="vazio">—</li>'}</ul></section>`;
    })
    .join("");
}

function pagina(projetos: Projeto[], ideias: Ideia[], hoje: Date): string {
  const ordem = ["Aguardando você", "Bloqueado", "Em andamento", "Em observação", "Parado"];
  const ordenados = [...projetos].sort(
    (a, b) => ordem.indexOf(a.situacao) - ordem.indexOf(b.situacao) || a.nome.localeCompare(b.nome),
  );
  const precisam = ordenados.filter((p) => p.situacao === "Aguardando você" || p.situacao === "Bloqueado");
  const gerado = hoje.toLocaleString("pt-BR");
  return `<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Visão dos projetos</title>
<style>
:root{color-scheme:dark;--bg:#14151a;--card:#1d1f27;--tx:#e8e8ec;--mut:#9aa0ad;--ok:#4a8f4a;--at:#d9a62b;--fu:#6b7280;--vc:#e0a030;--bl:#d9534f}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,Segoe UI,sans-serif;padding:24px;max-width:1200px;margin-inline:auto}
h1{margin:0 0 4px}.sub{color:var(--mut);margin:0 0 20px}
.aviso{border-left:4px solid var(--at);background:#2a2618;padding:10px 14px;border-radius:6px;margin:0 0 20px}
.precisam{margin:0 0 24px}.precisam b{color:var(--vc)}
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px}
.cartao{background:var(--card);border-radius:10px;padding:16px;border-top:4px solid var(--fu)}
.cartao.andamento{border-top-color:var(--ok)}.cartao.voce{border-top-color:var(--vc)}.cartao.bloqueado{border-top-color:var(--bl)}
.cartao header{display:flex;justify-content:space-between;gap:8px;align-items:start}.cartao h2{font-size:17px;margin:0}
.selo{font-size:12px;background:#2c2f3a;border-radius:99px;padding:2px 10px;white-space:nowrap}
.obj{color:var(--mut);margin:6px 0 10px}
.trilha{list-style:none;margin:0 0 12px;padding:0;display:flex;flex-direction:column;gap:4px}
.trilha li{padding:5px 10px;border-radius:6px;font-size:13px;color:#111}
.trilha li b{display:block;font-size:10px;text-transform:uppercase;letter-spacing:.05em;opacity:.7}
.trilha .feito{background:#cfe8cf}.trilha .atual{background:#ffe9a8;outline:2px solid var(--at)}.trilha .futuro{background:#e6e6e6}
dl{display:grid;grid-template-columns:110px 1fr;gap:4px 10px;margin:0;font-size:13px}dt{color:var(--mut)}dd{margin:0}
footer{margin-top:10px;font-size:12px;color:var(--mut);display:flex;flex-direction:column;gap:2px}.idade.velha{color:var(--bl)}
footer code{word-break:break-all}
h2.sec{margin:32px 0 12px}.quadro{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
.col{background:var(--card);border-radius:8px;padding:10px}.col h3{margin:0 0 8px;font-size:13px;color:var(--mut)}
.col ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}.col li{background:#262935;border-radius:6px;padding:6px 8px;font-size:13px}
.col small{display:block;color:var(--mut)}.vazio{color:var(--mut)}
</style></head><body>
<h1>Visão dos projetos</h1>
<p class="sub">Gerado em ${esc(gerado)} a partir de <code>AI-MEMORY/PAINEL</code>. A UAM continua sendo a fonte canônica.</p>
<div class="aviso">Esta página é uma <b>cópia do momento da geração</b>: não atualiza sozinha. Prazos aparecem como <b>a estimar</b> onde não há avaliação. Informação com mais de ${LIMITE_DIAS} dias é marcada em vermelho.</div>
<section class="precisam"><b>Precisam de você agora:</b> ${precisam.length ? precisam.map((p) => esc(p.nome)).join(" · ") : "nenhum projeto"}</section>
<div class="grade">${ordenados.map((p) => cartao(p, hoje)).join("\n")}</div>
<h2 class="sec">Planejamento futuro <small style="color:var(--mut);font-size:13px">(registrar ideia não inicia nada)</small></h2>
<div class="quadro">${quadro(ideias)}</div>
</body></html>`;
}

const hoje = new Date();
const projetos = lerProjetos();
const ideias = lerIdeias();
const destino = join(PAINEL, "visao.html");
writeFileSync(destino, pagina(projetos, ideias, hoje), "utf8");
console.log(`visao.html gerado: ${projetos.length} projetos, ${ideias.length} ideias -> ${destino}`);
