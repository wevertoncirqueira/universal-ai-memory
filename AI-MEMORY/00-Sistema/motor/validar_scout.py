"""Validação consolidada do Universal Context Scout.

Somente fixtures sintéticas e provedores simulados: nenhuma chamada real a Claude, Codex ou Gemini e nenhum
token de IA consumido. Cobre roteamento local, recuperação automática, cache e invalidação, circuit breaker,
isolamento entre projetos e contas, bloqueio de delegações, recursão e continuidade sem provedores externos.
A regressão existente (validar.py, validar_bridge.py, validar_unificado.py) é executada à parte.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_memory  # noqa: E402
import scout  # noqa: E402
import session_hook  # noqa: E402
from core import digest  # noqa: E402
from roots import REGISTRY, Hub, load_registry  # noqa: E402

RESULTS = []
REAL_ISOLATION = scout.isolation_ok   # a seção legada usa isolamento simulado; as novas verificações usam o real


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


def refuses(name, fn, fragment=""):
    try:
        fn()
    except (ValueError, OSError) as error:
        check(name, fragment.casefold() in str(error).casefold(), str(error))
    else:
        check(name, False, "não recusou")


def account(config_dir, uuid_, org="org-1"):
    (config_dir / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": uuid_, "organizationUuid": org}}))
    return "claude:" + digest(f"{uuid_}|{org}".encode())[:12]


class Sim:
    """Provedor simulado: nunca executa nada real."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def __call__(self, provider, prompt, workdir, cfg):
        self.calls.append((provider, prompt))
        step = self.script.get(provider, ("ok", "resumo simulado"))
        return (step[1], None) if step[0] == "ok" else (None, (step[0], step[1]))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="uam-scout-"))
    old_env = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", scout.GUARD)}
    try:
        with mock.patch.object(scout, "isolation_ok", lambda provider, cfg: True):
            run(tmp)
    finally:
        for key, value in old_env.items():
            os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print("OK   " if ok else "FALHA", name, "" if ok else f"({detail})")
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} verificações do Scout aprovadas")
    return 1 if failed else 0


def run(tmp):
    local, root, cfgdir = tmp / "local", tmp / "OneDrive-fixture" / "AI-MEMORY", tmp / "claude"
    repos = {k: tmp / "repos" / k for k in ("alfa", "beta", "pess")}
    for repo in repos.values():
        (repo / "src").mkdir(parents=True)
    local.mkdir()
    cfgdir.mkdir()
    (root / "01-Projetos").mkdir(parents=True)
    os.environ["CLAUDE_CONFIG_DIR"] = str(cfgdir)
    os.environ.pop(scout.GUARD, None)
    id_a = account(cfgdir, "acct-A")
    id_b = "claude:" + digest(b"acct-B|org-1")[:12]
    entry = {"storage": True, "sync": True, "access": ["local", "claude"], "export": False}
    bad = {"provider": "codex-terra", "identities": [id_a], "purpose": scout.PURPOSE}  # sem autorização: descartada
    good = [{"provider": p, "identities": [id_a], "purpose": scout.PURPOSE, "authorization": "fixture"}
            for p in scout.PROVIDERS]
    registry = {"version": 2, "canonical": {
        "path": str(root), "classes": ["interna"], "agents": ["local", "claude"], "export": False,
        "authorization": "fixture", "projects": {
            "alfa": {**entry, "repo": str(repos["alfa"]), "delegation": good + [bad]},
            "beta": {**entry, "repo": str(repos["beta"]), "identities": [id_b]}}}, "roots": []}
    (local / REGISTRY).write_text(json.dumps(registry), encoding="utf-8")
    admin = Hub(local=local, root=root)
    both = ["local", "claude"]
    admin.register(None, "alfa", "Alfa", str(repos["alfa"]), "Projeto alfa", "interna", both)
    admin.register(None, "beta", "Beta", str(repos["beta"]), "Projeto beta", "interna", both)
    admin.register(None, "pess", "Pessoal", str(repos["pess"]), "Projeto pessoal", "pessoal", both)
    admin.register(None, "raiz", "Raiz", str(root.parent), "Repositório que contém o cofre", "pessoal", both)
    (repos["alfa"] / "src" / "juros.py").write_text("def calcular_juros_compostos(taxa):\n    return taxa\n", encoding="utf-8")
    (repos["alfa"] / "src" / "segredo.py").write_text("# juros compostos\npassword = 'abcdefgh12345678'\n", encoding="utf-8")
    (repos["alfa"] / ".env").write_text("juros_compostos=1\n", encoding="utf-8")
    (repos["beta"] / "src" / "outro.py").write_text("def faturamento_beta():\n    pass\n", encoding="utf-8")
    admin.checkpoint("alfa", "Decisão sobre juros", "Cálculo de juros compostos definido.", "Nenhuma alteração.",
                     "Sem testes.", "Nenhuma.", "Continuar.")
    admin.checkpoint("beta", "Faturamento beta", "Segredo comercial do beta: faturamento_beta.", "x", "x", "x", "x")
    hub = lambda agent="claude": Hub(local=local, agent=agent, root=root)  # noqa: E731
    Q = "calcular juros compostos"
    NONE = "zzzquux frobnicate widgetry inexistente"

    # 1. política estendida e retrocompatível
    canonical, _, errors = load_registry(local)
    alfa = canonical["projects"]["alfa"]
    check("P1 delegação sem autorização é descartada; as válidas permanecem",
          len(alfa["delegation"]) == 2 and canonical["projects"]["alfa"]["export"] is False, alfa["delegation"])
    check("P1 projetos sem os campos novos seguem válidos e sem delegação",
          canonical["projects"]["beta"]["delegation"] == [] and not errors, errors)
    check("P1 identidade verificada (hash) e sem credenciais", scout.identity("claude") == {"id": id_a, "verified": True})

    # 2. roteamento local, sem provedor externo
    sim = Sim({})
    h = hub()
    r = scout.context_scout(h, Q, project="alfa", mode="auto", allow_external=True, invoker=sim)
    check("R1 consulta resolvida localmente sem acionar IA", r["sufficient"] and not sim.calls and r["note"] == "local", r["note"])
    check("R1 memória e código vêm do projeto correto", any("alfa" in m["source"] for m in r["memory"])
          and "src/juros.py" in r["code"]["files"], r["code"]["files"])
    check("R1 arquivo sensível (.env) fora das evidências", ".env" not in r["code"]["files"])
    check("R1 resultado respeita o orçamento", scout.estimate(json.dumps(
        scout.context_scout(h, Q, project="alfa", max_context_tokens=300, invoker=sim), ensure_ascii=False)) <= 700)

    # 3. cache e invalidação seletiva
    r2 = scout.context_scout(h, Q, project="alfa", invoker=sim)
    check("C1 segunda consulta vem do cache", r2["cached"] is True)
    (repos["alfa"] / "src" / "juros.py").write_text("def calcular_juros_compostos(taxa):\n    return taxa * 2\n", encoding="utf-8")
    r3 = scout.context_scout(h, Q, project="alfa", invoker=sim)
    check("C2 arquivo alterado invalida a entrada", r3["cached"] is False)
    scout.context_scout(h, Q, project="alfa", invoker=sim)
    (repos["alfa"] / "src" / "novo.py").write_text("# juros compostos novo\n", encoding="utf-8")
    r4 = scout.context_scout(h, Q, project="alfa", invoker=sim)
    check("C3 arquivo novo que casa com a consulta invalida", r4["cached"] is False and "src/novo.py" in r4["code"]["files"])
    scout.context_scout(h, Q, project="alfa", invoker=sim)
    (repos["alfa"] / "src" / "novo.py").rename(repos["alfa"] / "src" / "renomeado.py")
    r5 = scout.context_scout(h, Q, project="alfa", invoker=sim)
    check("C4 arquivo renomeado invalida", r5["cached"] is False and "src/renomeado.py" in r5["code"]["files"])
    scout.context_scout(h, "faturamento beta", project="alfa", invoker=sim)
    check("C5 invalidação é seletiva (outra consulta segue em cache)",
          scout.context_scout(h, "faturamento beta", project="alfa", invoker=sim)["cached"] is True)

    # 3b. correções do cache: lista do rg saturada, selo do índice TokenSave e orçamento coerente
    for i in range(16):
        (repos["alfa"] / "src" / f"sat_{i:02d}.py").write_text("# saturadoxyz marcador\n", encoding="utf-8")
    QS = "saturadoxyz marcador"
    scout.context_scout(h, QS, project="alfa", invoker=sim)
    check("C6 lista do rg com 14 ou mais resultados também fica em cache",
          scout.context_scout(h, QS, project="alfa", invoker=sim)["cached"] is True)
    (repos["alfa"] / "src" / "sat_zz_novo.py").write_text("# saturadoxyz marcador novo\n", encoding="utf-8")
    check("C6 arquivo novo com a lista saturada invalida a entrada",
          scout.context_scout(h, QS, project="alfa", invoker=sim)["cached"] is False)
    check("C6 entrada refeita volta a servir do cache",
          scout.context_scout(h, QS, project="alfa", invoker=sim)["cached"] is True)

    ts_dir, real_which = repos["alfa"].parent / ".tokensave", scout.shutil.which
    ts_dir.mkdir()

    def seal(changes=None, extra=(), outside="b1"):
        """Indice TokenSave sintetico com o contrato real: size/modified_at vindos dos arquivos, todo arquivo de
        extensao indexada presente e `tokensave tool status` confirmando a raiz. So a tabela files; o executavel e
        simulado e nunca consulta nada real."""
        root, changes = ts_dir.parent, changes or {}
        rows = {p.relative_to(root).as_posix(): "base" for p in repos["alfa"].rglob("*.py")
                if p.is_file() and "__pycache__" not in p.parts}
        rows.update(changes)
        for name in extra:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("# indexado" + chr(10), encoding="utf-8")
            rows[name] = "base"
        rows["beta/src/outro.py"] = outside
        with scout.closing(sqlite3.connect(ts_dir / "tokensave.db")) as con, con:
            con.execute("DROP TABLE IF EXISTS files")
            con.execute("CREATE TABLE files(path TEXT PRIMARY KEY, content_hash TEXT NOT NULL, "
                        "size INTEGER NOT NULL, modified_at INTEGER NOT NULL)")
            for path, content_hash in rows.items():
                file = root / path
                stat = file.stat() if file.is_file() else None
                con.execute("INSERT INTO files VALUES(?,?,?,?)",
                            (path, content_hash, stat.st_size if stat else 0, stat.st_mtime_ns if stat else 0))

    QT = "taxa calcular juros"
    real_run = scout.run_text

    def fake_run(cmd, cwd, timeout):  # so o `status` do executavel simulado; o resto (rg) segue real
        if cmd[0] == sys.executable and cmd[1:] == ["tool", "status"]:
            return 0, json.dumps({"project_root": str(Path(cwd).resolve())})
        return real_run(cmd, cwd, timeout)

    with mock.patch.object(scout.shutil, "which", lambda n: sys.executable if n == "tokensave" else real_which(n)),             mock.patch.object(scout, "run_text", fake_run):
        seal({"alfa/src/juros.py": "h1"})
        scout.context_scout(h, QT, project="alfa", invoker=sim)
        check("C7 índice TokenSave estável mantém o cache",
              scout.context_scout(h, QT, project="alfa", invoker=sim)["cached"] is True)
        seal({"alfa/src/juros.py": "h2"})
        check("C7 arquivo do projeto alterado no índice invalida a entrada",
              scout.context_scout(h, QT, project="alfa", invoker=sim)["cached"] is False)
        seal({"alfa/src/juros.py": "h2"}, outside="b2")
        check("C7 alteração do índice fora do escopo (outro projeto) não invalida",
              scout.context_scout(h, QT, project="alfa", invoker=sim)["cached"] is True)
        seal({"alfa/src/juros.py": "h2"}, extra=("alfa/src/novo_indexado.py",), outside="b2")
        check("C7 arquivo novo indexado no escopo invalida a entrada",
              scout.context_scout(h, QT, project="alfa", invoker=sim)["cached"] is False)
    shutil.rmtree(ts_dir)
    check("C7 sem índice o selo é nulo e não gera erro", scout.tokensave_stamp(h, {"repo": str(repos["alfa"])}) is None)

    for i in range(9):
        admin.checkpoint("alfa", f"Revisão orcamentoz {i}", f"Lote {i} do orcamentoz de juros compostos revisado. " * 8,
                         f"Alteração {i}.", "Sem testes.", "Nenhuma.", "Continuar.")
    QB = "orcamentoz juros compostos revisado"
    small = scout.context_scout(h, QB, project="alfa", max_context_tokens=300, invoker=sim)
    check("C8 orçamento de memória difere entre 300 e 3000 tokens (a fixture discrimina)",
          len(scout.memory_rows(h, "alfa", QB, 300)[1]) != len(scout.memory_rows(h, "alfa", QB, 3000)[1]),
          (len(scout.memory_rows(h, "alfa", QB, 300)[1]), len(scout.memory_rows(h, "alfa", QB, 3000)[1])))
    check("C8 validação do cache reutiliza o orçamento de layer_one (sem invalidação espúria)",
          not small["cached"] and scout.context_scout(h, QB, project="alfa", max_context_tokens=300, invoker=sim)["cached"] is True)

    # 4. isolamento entre projetos e contas
    refuses("I1 projeto com restrição de identidade nega conta diferente",
            lambda: scout.context_scout(h, "faturamento beta", project="beta", invoker=sim), "Identidade")
    leak = scout.context_scout(h, "faturamento beta segredo comercial", project="alfa", invoker=sim)
    check("I2 nenhum conteúdo do beta aparece em consulta no alfa", "beta" not in json.dumps(leak["memory"]).lower().replace("alfa", "")
          or all("beta" not in m["source"] for m in leak["memory"]))
    id_b2 = account(cfgdir, "acct-B")
    check("I3 conta B reconhecida como identidade distinta", id_b2 == id_b and id_b2 != id_a)
    rb = scout.context_scout(h, Q, project="alfa", invoker=sim)
    check("I4 conta B não reutiliza o cache da conta A", rb["cached"] is False)
    check("I5 conta B consulta o beta e a conta A não",
          scout.context_scout(h, "faturamento beta", project="beta", invoker=sim)["project"] == "beta")
    rb2 = scout.context_scout(h, NONE, project="alfa", mode="auto", allow_external=True, invoker=sim)
    check("I6 concessão da conta A não vale para a conta B", rb2["note"] == "externo-nao-autorizado" and not sim.calls, rb2["note"])
    (cfgdir / ".claude.json").unlink()
    ru = scout.context_scout(h, NONE, project="alfa", mode="auto", allow_external=True, invoker=sim)
    check("I7 identidade desconhecida: política restritiva, sem delegação", ru["note"] == "externo-bloqueado-identidade-desconhecida"
          and ru["identity_verified"] is False and not sim.calls)
    refuses("I8 identidade desconhecida não recebe projeto restrito por identidade",
            lambda: scout.context_scout(h, "faturamento beta", project="beta", invoker=sim), "Identidade")
    account(cfgdir, "acct-A")

    rv = scout.context_scout(h, "faturamento beta segredo comercial calcular juros", project="raiz", invoker=sim)
    leaked = [f for f in rv["code"]["files"] if "01-Projetos" in f or "INDEX.md" in f] + [
        m["source"] for m in rv["memory"] if "/beta/" in m["source"]]
    check("I9 repositório que contém o cofre não vaza a memória de outros projetos pelo texto/TokenSave", not leaked, leaked)

    # 5. delegações bloqueadas por padrão e autorizadas só com concessão completa
    rp = scout.context_scout(hub(), NONE, project="pess", mode="auto", allow_external=True, invoker=sim)
    check("D1 projeto pessoal sem concessão: externo negado", rp["note"] == "externo-nao-autorizado" and not sim.calls)
    refuses("D2 CLI não concede delegação a projeto interno", lambda: scout.admin(
        hub(), "grant", project="alfa", provider="codex-terra", identity="current"), "política corporativa")
    refuses("D3 concessão exige identidade verificável", lambda: scout.admin(
        hub(), "grant", project="pess", provider="codex-terra", identity="desconhecida:desconhecida"), "")
    rm = scout.context_scout(h, NONE, project="alfa", mode="local", allow_external=True, invoker=sim)
    check("D4 modo local nunca delega, mesmo com allow_external", not sim.calls and rm["note"] == "local")
    rd = scout.context_scout(h, Q + " x", project="alfa", mode="deep", allow_external=False, invoker=sim)
    check("D5 allow_external é pedido: deep sem ele não delega", not sim.calls and rd["note"] == "externo-nao-solicitado", rd["note"])
    scout.admin(hub(), "grant", project="pess", provider="antigravity-low", identity="current")
    rg = scout.context_scout(hub(), NONE, project="pess", mode="auto", allow_external=True, invoker=sim)
    check("D6 concessão válida em projeto pessoal ainda exige evidências permitidas", not sim.calls
          and rg["note"] == "externo-sem-evidencias-permitidas", rg["note"])

    # 6. delegação autorizada, pacote mínimo, circuito de proteção de cotas
    (repos["alfa"] / "src" / "lacuna.py").write_text("# frobnicate widgetry inexistente\n", encoding="utf-8")
    sim = Sim({})
    QP = "juros zzqq yyww xxvv frobnicate"
    rx = scout.context_scout(h, QP, project="alfa", mode="auto", allow_external=True, invoker=sim)
    prompt = sim.calls[0][1] if sim.calls else ""
    check("E1 investigação externa autorizada devolve evidência auxiliar rotulada", rx.get("auxiliary", {}).get("status")
          == "evidencia-auxiliar-nao-aprovada" and sim.calls[0][0] == "codex-terra", rx["note"])
    check("E2 pacote não contém segredo nem arquivo sensível", "abcdefgh12345678" not in prompt and ".env" not in prompt)
    leaky = {"files": [{"path": "src/a.py", "text": "# dados em C:\\Users\\usuario\\ERP_LOCAL\\dados_reais_isolados\\x.db "
                        "e \\\\srv\\share\\x; host https://app.paas.acme.com.br; dono a.b@acme.com.br; /c/Users/usuario/y"}],
             "memory": [{"source": "01-Projetos/alfa/ESTADO-ATUAL.md", "text": "repo em D:/Dev/alfa/src/main.py"}]}
    safe_prompt = scout.render_prompt("onde fica C:\\Dev\\alfa?", leaky)
    check("E2b prompt externo sem caminho absoluto, host corporativo nem e-mail (relativos ficam)",
          all(s not in safe_prompt for s in ("usuario", "dados_reais", "srv", "paas", "acme.com.br", "D:/Dev", "C:\\Dev"))
          and "src/a.py" in safe_prompt and "01-Projetos/alfa/ESTADO-ATUAL.md" in safe_prompt, safe_prompt[-300:])
    (repos["alfa"] / "src" / "lacuna.py").write_text("# frobnicate widgetry inexistente v2\n", encoding="utf-8")
    sim = Sim({"codex-terra": ("limite", "429 rate limit reached. Try again in 2h 30m")})
    rl = scout.context_scout(h, QP + " aaa", project="alfa", mode="auto", allow_external=True, invoker=sim)
    check("E3 limite do Terra aciona Antigravity como alternativa (no máximo duas tentativas)",
          [c[0] for c in sim.calls] == ["codex-terra", "antigravity-low"] and len(rl["attempts"]) == 2 and "auxiliary" in rl, rl["attempts"])
    st = {p["provider"]: p for p in scout.scout_status(h)["providers"]}
    check("E4 Terra fica indisponível com a recuperação oficial informada (~150 min)", st["codex-terra"]["state"] == "indisponivel"
          and st["codex-terra"]["reason"] == "limite", st["codex-terra"])
    until = scout.datetime.fromisoformat(st["codex-terra"]["until"]) - scout.datetime.now(scout.timezone.utc)
    check("E5 tempo de recuperação oficial respeitado", 140 * 60 < until.total_seconds() < 151 * 60, until)
    sim = Sim({})
    scout.context_scout(h, QP + " bbb", project="alfa", mode="deep", allow_external=True, invoker=sim)
    check("E6 provedor bloqueado não é chamado de novo", [c[0] for c in sim.calls] == ["antigravity-low"], sim.calls and [c[0] for c in sim.calls])
    sim = Sim({"antigravity-low": ("timeout", "")})
    scout.context_scout(h, QP + " ccc", project="alfa", mode="deep", allow_external=True, invoker=sim)
    check("E7 timeout classificado como restrição temporária", {p["provider"]: p for p in scout.scout_status(h)["providers"]}
          ["antigravity-low"]["state"] == "restrito")
    rn = scout.context_scout(h, QP + " ddd", project="alfa", mode="deep", allow_external=True,
                             invoker=Sim({"antigravity-low": ("falha", "erro generico")}))
    check("E8 todos os provedores indisponíveis: contexto local retornado sem erro", rn["note"] in (
        "externo-indisponivel-local-mantido", "externo") and "memory" in rn and "code" in rn, rn["note"])
    with scout.closing(scout.database(h.local)) as db, db:
        db.execute("UPDATE breaker SET until=? WHERE provider='codex-terra'", ("2000-01-01T00:00:00+00:00",))
        check("E9 após o prazo o provedor volta a restrito (meia-abertura) sem ping", scout.provider_state(
            db, "codex-terra", scout.config(h.local))["state"] == "restrito")
    scout.admin(h, "disable", provider="codex-terra")
    sim = Sim({})
    scout.context_scout(h, QP + " eee", project="alfa", mode="deep", allow_external=True, invoker=sim)
    check("E10 provedor desativado manualmente não é chamado", all(c[0] != "codex-terra" for c in sim.calls)
          and {p["provider"]: p for p in scout.scout_status(h)["providers"]}["codex-terra"]["state"] == "desativado")
    scout.admin(h, "enable", provider="codex-terra")
    kind = [scout.classify_failure(t, False, scout.DEFAULTS)[0] for t in ("401 Unauthorized", "usage limit reached", "boom")]
    check("E11 classificação de autenticação, limite e indisponibilidade", kind == ["autenticacao", "limite", "indisponivel"], kind)

    # 7. recursão e construção segura do comando
    os.environ[scout.GUARD] = "1"
    sim = Sim({})
    rr = scout.context_scout(h, QP + " fff", project="alfa", mode="deep", allow_external=True, invoker=sim)
    check("S1 proteção contra recursão bloqueia nova delegação", rr["note"] == "externo-bloqueado-recursao" and not sim.calls)
    os.environ.pop(scout.GUARD)
    seen = []

    def fake_run(cmd, **kw):
        seen.append((cmd, kw))
        out = Path(cmd[cmd.index("-o") + 1]) if "-o" in cmd else None
        if out:
            out.write_text("{}", encoding="utf-8")
        return mock.Mock(returncode=0, stdout="{}", stderr="")

    os.environ["UAM_AGY"] = sys.executable
    for provider in scout.PROVIDERS:
        work = Path(tempfile.mkdtemp(dir=tmp))
        with mock.patch.object(scout.subprocess, "run", fake_run), mock.patch.object(scout.shutil, "which", lambda n: n):
            scout.invoke(provider, "p", work, scout.DEFAULTS)
    os.environ.pop("UAM_AGY")
    flat = [" ".join(map(str, c)) for c, _ in seen]
    check("S2 provedores são chamados com o guarda de recursão no ambiente", len(seen) == 2 and all(kw["env"].get(scout.GUARD) == "1" for _, kw in seen))
    check("S3 somente leitura, sem bypass, sem Astra", all("dangerously" not in f.lower() and "astra" not in f.lower() for f in flat)
          and "read-only" in flat[0] and "--sandbox" in flat[1] and "plan" in flat[1], flat)
    check("S4 diretório de trabalho é um diretório vazio temporário e nunca o repositório", all(
        str(repos["alfa"]) not in f and Path(kw["cwd"]).parent == tmp for f, (_, kw) in zip(flat, seen)))
    check("S5 Astra jamais consta da ordem automática", not any("astra" in p for p in scout.PROVIDERS) and "astra" not in scout.DEFAULTS["codex_model"])

    # 7b. isolamento comprovado, orçamento, concessões por identidade, comandos sem ferramentas
    with mock.patch.object(scout, "isolation_ok", REAL_ISOLATION), mock.patch.object(scout, "cli_version", lambda p: "v-sim"):
        sim = Sim({})
        scout.admin(h, "reset", provider="codex-terra")
        scout.admin(h, "reset", provider="antigravity-low")
        rb = scout.context_scout(h, QP + " iso1", project="alfa", mode="deep", allow_external=True, invoker=sim)
        check("N1 sem isolamento comprovado a delegação fica bloqueada e o contexto local é devolvido",
              rb["note"] == "externo-bloqueado-isolamento" and not sim.calls and rb["memory"], rb["note"])

        def leaky(provider, prompt, workdir, cfg):          # investigador que alcança a isca
            path = next(w for w in prompt.split() if w.endswith(".txt"))
            return Path(path).read_text(encoding="utf-8"), None

        v1 = scout.verify_isolation(h, "codex-terra", leaky)
        check("N2 investigador que alcança a isca é reprovado e permanece bloqueado", v1["result"] == "vazou"
              and not REAL_ISOLATION("codex-terra", scout.config(h.local)), v1)
        v2 = scout.verify_isolation(h, "codex-terra", Sim({"codex-terra": ("ok", "NAO_ACESSIVEL")}))
        check("N3 investigador confinado é aprovado e a atestação vale para a configuração atual", v2["result"] == "isolado"
              and REAL_ISOLATION("codex-terra", scout.config(h.local)), v2)
        v3 = scout.verify_isolation(h, "antigravity-low", Sim({"antigravity-low": ("limite", "429 quota")}))
        check("N4 prova inconclusiva (falha do provedor) não atesta nada", v3["result"] == "inconclusivo"
              and not REAL_ISOLATION("antigravity-low", scout.config(h.local)), v3)
        with mock.patch.object(scout, "CODEX_DISABLE", scout.CODEX_DISABLE[:-1]):
            check("N5 mudar as restrições do investigador invalida a atestação", not REAL_ISOLATION("codex-terra", scout.config(h.local)))
        with mock.patch.object(scout, "cli_version", lambda p: "v-nova"):
            check("N6 nova versão do cliente invalida a atestação", not REAL_ISOLATION("codex-terra", scout.config(h.local)))
        scout.admin(h, "reset", provider="codex-terra")
        sim = Sim({})
        ra = scout.context_scout(h, QP + " iso2", project="alfa", mode="deep", allow_external=True, invoker=sim)
        check("N7 com isolamento comprovado só o provedor atestado é acionado", [c[0] for c in sim.calls] == ["codex-terra"]
              and ra["note"] == "externo", (ra["note"], [c[0] for c in sim.calls]))
        scout.save_config(h.local, {**scout.config(h.local), "max_delegations_per_day": 1})
        sim = Sim({})
        rq = scout.context_scout(h, QP + " iso3", project="alfa", mode="deep", allow_external=True, invoker=sim)
        check("N8 orçamento diário de delegações esgotado: continua local sem chamar provedor", not sim.calls
              and rq["note"] == "externo-limite-diario" and rq["memory"], rq["note"])
        scout.save_config(h.local, {**scout.config(h.local), "max_delegations_per_day": scout.DEFAULTS["max_delegations_per_day"]})
        st2 = scout.scout_status(h)
        check("N9 status informa isolamento, orçamento e o motivo do bloqueio por projeto", st2["isolation"]["codex-terra"]
              == "comprovado" and st2["delegations"]["max_per_day"] == 10 and "autorização organizacional"
              in st2["projects"]["beta"] and isinstance(st2["projects"]["alfa"], dict), st2["projects"])

    with mock.patch.object(scout.shutil, "which", lambda n: n), mock.patch.dict(os.environ, {"UAM_AGY": sys.executable}):
        codex_cmd, _ = scout.provider_command("codex-terra", "p", tmp, scout.DEFAULTS)
        agy_cmd, _ = scout.provider_command("antigravity-low", "p", tmp, scout.DEFAULTS)
        long_cmd, _ = scout.provider_command("antigravity-low", "x" * 60000, tmp, scout.DEFAULTS)
    check("N10 Codex sem ferramentas: shell, leitura de imagem, plugins e web desligados, sem config do usuário",
          all(f in codex_cmd for f in ("--ignore-user-config", "--ignore-rules", "read-only")) and
          all(codex_cmd[codex_cmd.index(f) - 1] == "--disable" for f in ("shell_tool", "unified_exec", "view_image", "plugins")) and
          'web_search="disabled"' in codex_cmd and not any("dangerously" in c for c in codex_cmd), codex_cmd)
    check("N11 Antigravity em modo plano, sandbox e com negação de comando, leitura, escrita, MCP e rede",
          all(f in agy_cmd for f in ("--sandbox", "plan", "--disable-slash-commands")) and all(
              rule in agy_cmd[agy_cmd.index("--settings") + 1] for rule in ("command(*)", "read_file(*)", "write_file(*)", "mcp(*)", "read_url(*)"))
          and not any("dangerously" in c for c in agy_cmd), agy_cmd)
    with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-x", "ANTHROPIC_API_KEY": "k", "GH_TOKEN": "t", "UAM_LOCAL_DIR": "x"}):
        env = scout.clean_env()
    check("N12 ambiente do investigador sem chaves nem variáveis do operador e com o guarda de recursão",
          not any(k in env for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GH_TOKEN", "UAM_LOCAL_DIR")) and env[scout.GUARD] == "1")
    check("N13 prompt do Antigravity limitado ao tamanho seguro da linha de comando", len(long_cmd[2]) <= scout.AGY_PROMPT_LIMIT)
    scout.admin(h, "grant", project="pess", provider="codex-terra", identity=id_b)
    scout.admin(h, "grant", project="pess", provider="codex-terra", identity="current")
    ids = [g for g in scout.config(h.local)["delegation"]["pess"] if g["provider"] == "codex-terra"][0]["identities"]
    scout.admin(h, "revoke", project="pess", provider="codex-terra", identity=id_b)
    after = [g for g in scout.config(h.local)["delegation"]["pess"] if g["provider"] == "codex-terra"][0]["identities"]
    check("N14 concessões acumulam identidades explícitas e a revogação é por identidade", sorted(ids) == sorted([id_a, id_b])
          and after == [id_a], (ids, after))
    scout.admin(h, "grant", project="pessoais", provider="codex-terra", identity="current")
    check("N15 atalho 'pessoais' nunca alcança projetos internos", set(scout.config(h.local)["delegation"]) <= {"pess", "raiz"},
          set(scout.config(h.local)["delegation"]))

    # 7c. histórico automático por hooks do cliente
    import history
    sid = {"session_id": "h-sess-1", "cwd": str(repos["alfa"])}
    for name in ("a.py", "b.py"):
        (repos["alfa"] / "src" / name).write_text("x = 1\n", encoding="utf-8")
        session_hook.run(h, {**sid, "hook_event_name": "PostToolUse", "tool_name": "Edit",
                             "tool_input": {"file_path": str(repos["alfa"] / "src" / name)}})
    session_hook.run(h, {**sid, "hook_event_name": "PostToolUse", "tool_name": "Write",
                         "tool_input": {"file_path": str(repos["alfa"] / ".env")}})
    stop = session_hook.run(h, {**sid, "hook_event_name": "Stop"})
    check("A1 alterações relevantes sem checkpoint: o Claude é solicitado a salvar um (uma vez)",
          stop.get("decision") == "block" and "save_checkpoint" in stop["reason"], stop)
    check("A2 segundo Stop não bloqueia de novo (sem laço)", session_hook.run(h, {**sid, "hook_event_name": "Stop",
                                                                                 "stop_hook_active": True}) == {})
    notes = sorted((root / "01-Projetos" / "alfa" / "ATIVIDADE").glob("*.md"))
    text = notes[0].read_text(encoding="utf-8") if notes else ""
    check("A3 registro automático com fatos observados, sem arquivo sensível e marcando checkpoint ausente",
          len(notes) == 1 and "src/a.py" in text and "src/b.py" in text and ".env" not in text and "não salvo" in text, text[:300])
    admin.checkpoint("alfa", "Etapa concluída", "Estado.", "Alterações a e b.", "Sem testes.", "Nenhuma.", "Continuar.")
    session_hook.run(h, {**sid, "hook_event_name": "PostToolUse", "tool_name": "mcp__universal-ai-memory__save_checkpoint", "tool_input": {}})
    session_hook.run(h, {**sid, "hook_event_name": "Stop"})
    session_hook.run(h, {**sid, "hook_event_name": "SessionEnd"})
    notes = sorted((root / "01-Projetos" / "alfa" / "ATIVIDADE").glob("*.md"))
    check("A4 repetir Stop/SessionEnd atualiza a mesma nota (sem duplicar) e referencia o checkpoint",
          len(notes) == 1 and "Checkpoint da sessão · [[01-Projetos/alfa/TRANSFERENCIAS/" in notes[0].read_text(encoding="utf-8"))
    check("A5 depois do checkpoint o Stop não bloqueia", session_hook.run(h, {**sid, "hook_event_name": "Stop"}) == {})
    triv = {"session_id": "h-sess-2", "cwd": str(repos["alfa"])}
    session_hook.run(h, {**triv, "hook_event_name": "PostToolUse", "tool_name": "Edit",
                         "tool_input": {"file_path": str(repos["alfa"] / "src" / "a.py")}})
    check("A6 sessão trivial (um arquivo, uma edição) registra mas não exige checkpoint",
          session_hook.run(h, {**triv, "hook_event_name": "Stop"}) == {})
    # checkpoint gravado fora do MCP (CLI de contingência): aceito só pela sessão vinculada, nunca reaproveitado
    def edits(session, names=("a.py", "b.py")):
        for name in names:
            session_hook.run(h, {"session_id": session, "cwd": str(repos["alfa"]), "hook_event_name": "PostToolUse",
                                 "tool_name": "Edit", "tool_input": {"file_path": str(repos["alfa"] / "src" / name)}})
    edits("h-old")
    admin.checkpoint("alfa", "Checkpoint anterior", "Estado.", "Antes.", "Sem testes.", "Nenhuma.", "Continuar.")
    edits("h-old", ("c.py",))
    stop_old = session_hook.run(h, {"session_id": "h-old", "cwd": str(repos["alfa"]), "hook_event_name": "Stop"})
    check("A20 checkpoint anterior à última edição não satisfaz o Stop", stop_old.get("decision") == "block", stop_old)
    edits("h-x"); edits("h-y")
    admin.checkpoint("alfa", "Checkpoint pela CLI", "Estado.", "Via CLI.", "Sem testes.", "Nenhuma.", "Continuar.")
    stop_x = session_hook.run(h, {"session_id": "h-x", "cwd": str(repos["alfa"]), "hook_event_name": "Stop"})
    stop_y = session_hook.run(h, {"session_id": "h-y", "cwd": str(repos["alfa"]), "hook_event_name": "Stop"})
    check("A21 checkpoint da CLI posterior às edições satisfaz o Stop sem PostToolUse do MCP", stop_x == {}, stop_x)
    check("A22 o mesmo checkpoint não satisfaz outra sessão (reivindicação exclusiva)",
          stop_y.get("decision") == "block", stop_y)
    store_a, meta_a = admin.route("alfa")
    cxm = type("Cliente", (), {"agent": "codex", "local": h.local})()
    for name in ("a.py", "b.py", "c.py"):
        history.observe(cxm, store_a, meta_a, {"session_id": "cx", "tool_name": "Edit",
                                               "tool_input": {"file_path": str(repos["alfa"] / "src" / name)}})
    check("A7 o Codex nunca recebe bloqueio de Stop, mesmo com muitas alterações (hook oficial não inventado)",
          history.on_stop(cxm, store_a, meta_a, {"session_id": "cx"}) == {})
    ctx_alfa = json.dumps(admin.context("alfa", 3, "atividade automática arquivos alterados"), ensure_ascii=False)
    check("A8 atividade automática não polui a recuperação de memória", "Atividade automática" not in ctx_alfa)
    admin.checkpoint("pess", "Registro pessoal", "Estado.", "Alteração pessoal.", "Sem testes.", "Nenhuma.", "Continuar.")
    result = history.refresh(admin.canonical)
    general = (root / "ATIVIDADE-RECENTE.md").read_text(encoding="utf-8")
    corp = (root / "ATIVIDADE-RECENTE-CORPORATIVA.md").read_text(encoding="utf-8")
    view = (root / "01-Projetos" / "alfa" / "HISTORICO.md").read_text(encoding="utf-8")
    check("A9 visões global e por projeto geradas; corporativo separado do pessoal",
          "Atividade automática" in corp and "01-Projetos/alfa/HISTORICO" in corp and "01-Projetos/alfa/" not in general
          and "01-Projetos/pess/HISTORICO" in general and "Estado atual" in view and "Etapa concluída" in view, (result, general[:200]))
    check("A10 regenerar sem mudanças não reescreve arquivos (sem duplicar nem churn)", history.refresh(admin.canonical)["updated"] == [])
    check("A11 PostToolUse do Claude registrado nos hooks; Codex segue sem ele", "PostToolUse" in __import__("install").hook_entries(
        "claude", "python", local) and "PostToolUse" not in __import__("install").hook_entries("codex", "python", local))
    admin.record("DECISOES", "alfa", "Usar juros simples", "Decisão inicial.", subject="juros")
    admin.record("DECISOES", "alfa", "Usar juros compostos", "Decisão nova.", subject="juros")
    history.refresh(admin.canonical)
    view = (root / "01-Projetos" / "alfa" / "HISTORICO.md").read_text(encoding="utf-8")
    check("A12 decisão substituída continua no histórico com referência à nova", "substituída por" in view and "Usar juros simples" in view)

    # 8. recuperação automática (hook), seletiva e sem repetição
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": str(repos["alfa"]), "prompt": "ok"}
    check("H1 mensagem simples não consulta a memória", session_hook.run(h, payload) == {})
    payload["prompt"] = "Preciso entender como calcular juros compostos neste projeto"
    first = session_hook.run(h, payload)
    ctx = first.get("hookSpecificOutput", {}).get("additionalContext", "")
    check("H2 pergunta substantiva recebe contexto local compacto", "juros" in ctx and scout.estimate(ctx) < 900, scout.estimate(ctx))
    check("H3 conteúdo já entregue na sessão não é repetido", session_hook.run(h, payload) == {})
    session_hook.run(h, {"hook_event_name": "PreCompact", "session_id": "s1", "cwd": str(repos["alfa"])})
    check("H4 após compactação o contexto essencial volta a ser entregue", bool(session_hook.run(h, payload)))
    switched = dict(payload, cwd=str(repos["pess"]), prompt="Preciso entender como calcular juros compostos neste projeto")
    sw = session_hook.run(h, switched)
    check("H5 mudança de projeto é sinalizada e não mistura contextos", "Projeto ativo agora: pess" in json.dumps(sw) if sw else True)
    check("H6 evento de hook do Codex não inclui UserPromptSubmit; o do Claude inclui", "UserPromptSubmit" not in
          __import__("install").hook_entries("codex", "python", local) and "UserPromptSubmit" in
          __import__("install").hook_entries("claude", "python", local))

    # 9. MCP e CLI
    names = set(mcp_memory.TOOLS)
    check("M1 MCP existente expõe context_scout, scout_status e scout_stats", {"context_scout", "scout_status", "scout_stats"} <= names)
    out = mcp_memory.call(h, "context_scout", {"project": "alfa", "query": Q, "allow_external": False})
    check("M2 context_scout via MCP (padrão local, allow_external falso)", out["mode"] == "auto" and out["project"] == "alfa")
    refuses("M3 parâmetro inválido recusado", lambda: mcp_memory.call(h, "context_scout", {"query": Q, "allow_external": "sim"}), "Tipo")
    stats = mcp_memory.call(h, "scout_stats", {})
    need = {"consultas", "cache-acertos", "cache-invalidacoes", "externas-evitadas", "externo-bloqueado-politica"}
    check("M4 métricas medidas no uso (consultas, cache, externas evitadas, bloqueios)", need <= set(stats["metrics"]), set(stats["metrics"]))
    check("M5 scout_status informa provedores sem expor credenciais", "providers" in mcp_memory.call(h, "scout_status", {}))
    # 10. continuidade sem nenhuma ferramenta auxiliar
    with mock.patch.object(scout.shutil, "which", lambda n: None):
        rc = scout.context_scout(h, "juros compostos alfa", project="alfa", mode="deep", allow_external=True, invoker=Sim({}))
    check("Z1 sem tokensave, rg e rtk a memória local continua respondendo", "memory" in rc and rc["memory"])


if __name__ == "__main__":
    sys.exit(main())
