# Telemetria · últimos 30 dia(s)

> Gerado localmente por `memory telemetria painel`. Sem IA e sem prompts. Tokens são estimativas (bytes/3).

Eventos: **41** · sessões distintas (com hook): **1**

## Por tipo

| Tipo | Nome | Eventos | Tokens estimados | Média (ms) |
| --- | --- | ---: | ---: | ---: |
| mcp | list_projects | 6 | 7458 | 52.0 |
| mcp | identify_project | 6 | 1242 | 47.7 |
| memory | get_context | 12 | 3108 | 62.1 |
| memory | search_knowledge | 2 | 1620 | 86.0 |
| session | start | 15 | 8226 | 0.0 |

## Scout

Consultas 0 · cache 0 · suficiente só com o local 0 · delegadas 0 · bloqueadas ou indisponíveis 0 · média 0 ms

## Projetos

- `universal-ai-memory` · 3
- projetos internos (agregado) · 30

## Skills usadas (Claude Code)

- (nenhuma registrada)

## Relatado pelas ferramentas (globais; não somar)

- rtk · {"coletado": "2026-12-02T04:22:48", "total_commands": 8513, "total_input": 2845155, "total_output": 1961623, "total_saved": 884355, "avg_savings_pct": 31.082840829409996}

## Métricas indisponíveis

- Tokens reais de cada tarefa: os clientes não os informam aos hooks; só há estimativa por bytes.
- Economia do RTK e do Headroom por tarefa: as ferramentas reportam totais globais; não há atribuição por projeto.
- Uso do RTK por comando: o hook de reescrita pertence ao RTK; só o relatório agregado dele está disponível.
- Codex e Antigravity: sem hook de ferramenta; só eventos de início/fim e chamadas ao MCP da memória.
- Skills do Codex e do Antigravity: sem evento de uso; a telemetria de skills cobre apenas o Claude Code.
