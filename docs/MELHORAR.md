# Como melhorar

## Invariantes

Uma mudança que quebre um destes não é melhoria.

1. Markdown é a fonte de verdade; índice e cache são descartáveis.
2. Negação por padrão; nota nunca concede permissão; exportação de projeto interno é bloqueada.
3. Um pedido recupera a memória de um só projeto.
4. Núcleo sem dependências externas, sem rede e sem chamada a modelo.
5. JSON-RPC limpo no stdout do servidor MCP.
6. Escrita atômica, com revisão conferida nas notas vivas.
7. Falha de telemetria ou de ferramenta auxiliar não derruba a memória.
8. Hooks rápidos: varredura de Git fica fora do caminho síncrono.
9. Instalação reversível, com backup.

## Melhorias candidatas

Sugestões a partir da publicação; nenhuma foi aprovada nem medida.

| Melhoria | Ganho |
| --- | --- |
| Validadores com fixtures próprias no lugar do cofre real | `testar.py` cobriria tudo em qualquer máquina |
| Falhar com aviso claro quando `rg` não existir, ou busca em Python como reserva | Scout previsível |
| Agentes e nome protegido (`erp`) vindos de configuração | Adoção sem editar código |
| Dividir `scout.py` e `central.py` (mais de 700 linhas cada) | Manutenção |
| Suporte a Linux e macOS | Portabilidade |
| Ensaiar a instalação numa segunda máquina | Confiança no `INSTALACAO.md` |
| Exportar para este repositório de forma automática e verificada | Origem e cópia não divergem |

## Antes de propor

Na instalação de origem, procure se já foi decidido ou descartado; prefira reutilizar o que existe e descreva como o ganho será medido.
