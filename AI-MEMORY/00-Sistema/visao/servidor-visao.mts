// Painel ao vivo: serve a visão dos projetos em http://127.0.0.1:4317 e empurra mudanças
// das notas de AI-MEMORY/PAINEL ao navegador (SSE). Somente leitura; sem dependências.
//   node servidor-visao.mts [porta]      (Node 24+)
import { createServer } from "node:http";
import { readFileSync, readdirSync, watch, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import type { ServerResponse } from "node:http";

type Estado = "feito" | "atual" | "futuro";
interface Etapa { texto: string; estado: Estado }
interface Projeto {
  id: string; nome: string; objetivo: string; situacao: string; etapa: string;
  proximaAcao: string; dependeDeVoce: string; bloqueio: string; confirmadoEm: string;
  fonte: string; prazo: string; trilha: Etapa[];
}
interface Ideia { titulo: string; projeto: string; situacao: string; dependeDe: string }
interface Snapshot { versao: number; geradoEm: string; projetos: Projeto[]; ideias: Ideia[] }

const AQUI = dirname(fileURLToPath(import.meta.url));
const PAINEL = join(AQUI, "..", "..", "PAINEL");
const PORTA = Number(process.argv[2] ?? 4317);
const HOST = "127.0.0.1";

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
  const bloco = /```mermaid\r?\n([\s\S]*?)```/.exec(texto);
  if (!bloco) return [];
  const vistos = new Set<string>();
  const etapas: Etapa[] = [];
  for (const m of bloco[1].matchAll(/\w+\["([^"]+)"\]:::(feito|atual|futuro)/g)) {
    const t = m[1].replace(/<br\s*\/?>/g, " ");
    if (vistos.has(t)) continue;
    vistos.add(t);
    etapas.push({ texto: t, estado: m[2] as Estado });
  }
  return etapas;
}

function md(dir: string): string[] {
  return existsSync(dir) ? readdirSync(dir).filter((f) => f.endsWith(".md")) : [];
}

let versao = 0;
function ler(): Snapshot {
  const projetos = md(join(PAINEL, "Mapas")).map((f): Projeto => {
    const t = readFileSync(join(PAINEL, "Mapas", f), "utf8");
    const p = frontmatter(t);
    return {
      id: f.replace(/\.md$/, ""), nome: p.nome ?? f, objetivo: p.objetivo ?? "não informado",
      situacao: p.situacao ?? "sem situação", etapa: p.etapa ?? "não informada",
      proximaAcao: p.proxima_acao ?? "não informada", dependeDeVoce: p.depende_de_voce ?? "não informado",
      bloqueio: p.bloqueio ?? "não informado", confirmadoEm: p.confirmado_em ?? "",
      fonte: p.fonte ?? "", prazo: p.prazo ?? "a estimar", trilha: trilha(t),
    };
  });
  const ideias = md(join(PAINEL, "Ideias")).map((f): Ideia => {
    const p = frontmatter(readFileSync(join(PAINEL, "Ideias", f), "utf8"));
    return { titulo: p.titulo ?? f, projeto: p.projeto ?? "", situacao: p.situacao ?? "1-proposta", dependeDe: p.depende_de ?? "" };
  });
  return { versao: ++versao, geradoEm: new Date().toISOString(), projetos, ideias };
}

let atual: Snapshot = ler();
const clientes = new Set<ServerResponse>();

function conteudo(s: Snapshot): string {
  return JSON.stringify({ projetos: s.projetos, ideias: s.ideias });
}

function atualizar(): void {
  try {
    const novo = ler();
    if (conteudo(novo) === conteudo(atual)) { versao--; return; }
    atual = novo;
    for (const c of clientes) c.write(`event: estado\ndata: ${JSON.stringify(atual)}\n\n`);
    console.log(`[${new Date().toLocaleTimeString("pt-BR")}] mudança detectada -> v${atual.versao}, ${clientes.size} cliente(s)`);
  } catch (e) {
    // arquivo no meio de uma gravação: a próxima notificação refaz a leitura
    console.warn("leitura adiada:", (e as Error).message);
  }
}

let temporizador: NodeJS.Timeout | undefined;
function agendar(): void {
  clearTimeout(temporizador);
  temporizador = setTimeout(atualizar, 250);
}
watch(PAINEL, { recursive: true }, (_ev, nome) => {
  if (nome && /\.md$/.test(nome)) agendar();
});
setInterval(atualizar, 15_000).unref(); // rede de segurança caso o watcher perca um evento

const PAGINA = readFileSync(join(AQUI, "painel.html"), "utf8");

const servidor = createServer((req, res) => {
  const host = (req.headers.host ?? "").split(":")[0];
  if (host !== "127.0.0.1" && host !== "localhost") { res.writeHead(403).end("host não permitido"); return; }
  if (req.method !== "GET") { res.writeHead(405).end(); return; }
  const url = (req.url ?? "/").split("?")[0];
  const base = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };

  if (url === "/") {
    res.writeHead(200, { ...base, "Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'" });
    res.end(PAGINA);
  } else if (url === "/api/estado") {
    res.writeHead(200, { ...base, "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify(atual));
  } else if (url === "/eventos") {
    res.writeHead(200, { ...base, "Content-Type": "text/event-stream", Connection: "keep-alive" });
    res.write(`retry: 2000\nevent: estado\ndata: ${JSON.stringify(atual)}\n\n`);
    clientes.add(res);
    const bat = setInterval(() => res.write("event: bat\ndata: 1\n\n"), 5_000);
    req.on("close", () => { clearInterval(bat); clientes.delete(res); });
  } else {
    res.writeHead(404).end("não encontrado");
  }
});

servidor.listen(PORTA, HOST, () => {
  console.log(`Painel ao vivo: http://${HOST}:${PORTA}  (observando ${PAINEL})`);
  console.log(`${atual.projetos.length} projetos, ${atual.ideias.length} ideias. Ctrl+C para encerrar.`);
});
