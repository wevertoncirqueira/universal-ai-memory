"""Operações locais sobre Markdown com metadados YAML de valores JSON."""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import unicodedata
import uuid

ROOT =Path(__file__).resolve().parents[2]
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
PLAN_ID = re.compile(r"plano-[0-9]{8}-[a-z0-9]+(?:-[a-z0-9]+)*")
PLAN_CHECKPOINT_STATES = {
    "em-execucao": {"rascunho", "aguardando-autorizacao", "autorizado", "em-execucao"},
    "implementado": {"em-execucao"},
}
CLASSES = ("pessoal", "publica", "interna", "confidencial", "restrita")
# Identidade declarada pelo cliente no registro MCP; acesso vem só da lista `agents` de cada projeto.
AGENTS = ("local", "codex", "claude", "antigravity")
TYPES = ("fato-verificado", "informacao-do-usuario", "hipotese", "recomendacao",
         "decisao-aprovada", "decisao-revogada", "desatualizada", "resultado-validado")
NOTES = dict(zip(("INDEX", "CONTEXTO", "ESTADO-ATUAL", "ARQUITETURA", "REGRAS",
                  "ROADMAP", "PENDENCIAS", "HANDOFF", "CHANGELOG"),
                 ("semantica", "semantica", "operacional", "semantica", "procedural",
                  "operacional", "operacional", "operacional", "operacional")))
FOLDERS = {"DECISOES": "decisoria", "SESSOES": "episodica", "ERROS": "episodica",
           "APRENDIZADOS": "procedural", "PESQUISAS": "semantica",
           "EVIDENCIAS": "episodica", "TRANSFERENCIAS": "operacional",
           # Trilha do desenvolvedor: explicações didáticas para o humano. Categoria própria para não entrar no
           # contexto padrão dos agentes (que filtra por categoria); continua pesquisável e endereçável.
           "LICOES": "didatica"}
LEVELS = ("iniciante", "intermediario", "avancado")
SKIP = re.compile(r"conflict|conflito|confidencial|restrit[oa]|segred|credential|credencial|^[.~]", re.I)
SECRET = re.compile(r"-----BEGIN [^\n]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[\w-]{16,}"
                    r"|AKIA[A-Z0-9]{16}|(?:senha|password|api[-_ ]?key|access[-_ ]?token|client[-_ ]?secret)"
                    r"\s*[:=]\s*[\"']?[^\s\"']{8,}|https?://[^/\s:@]+:[^/\s@]+@", re.I)
MAX = 262144


def require(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def local_base(override=None):
    return Path(override or os.environ.get("UAM_LOCAL_DIR") or
                Path(os.environ.get("LOCALAPPDATA", Path.home())) / "UniversalAIMemory").absolute()


def persistent(path):
    temp = Path(tempfile.gettempdir()).resolve()
    require(not path.resolve().is_relative_to(temp), "Backups e instalação exigem armazenamento local permanente")
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe(root, *parts):
    file = root.joinpath(*parts)
    require(file.resolve().is_relative_to(root.resolve()), "Caminho fora da raiz")
    for item in (file, *file.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
                "Link ou ponto de redirecionamento recusado")
    return file


@contextmanager
def write_lock(file):
    """Serializa escritores deste computador; o SO libera o lock após interrupção.

    Não oferece exclusão entre computadores sincronizados pelo OneDrive.
    """
    folder = Path(tempfile.gettempdir()) / "uam-write-locks"
    folder.mkdir(parents=True, exist_ok=True)
    key = digest(os.fsencode(os.path.normcase(str(Path(file).resolve()))))
    # Nada é gravado no arquivo de lock: no Windows, travar além do fim do arquivo é válido, e gravar o
    # byte inicial disputava com outro escritor que já o travara (PermissionError na primeira gravação).
    with open(folder / key, "a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def atomic(file, data, revision=None, new=False):
    with write_lock(file):
        return _atomic_locked(file, data, revision, new)


def _replace(source, target, attempts=8):
    """No Windows, antivírus, indexador ou OneDrive podem abrir o destino sem FILE_SHARE_DELETE por instantes;
    os.replace falha com acesso negado. Repete por até ~1,3 s e depois propaga o erro original."""
    import time
    for attempt in range(attempts):
        try:
            return os.replace(source, target)
        except PermissionError:
            if os.name != "nt" or attempt == attempts - 1:
                raise
            time.sleep(0.01 * 2 ** attempt)


def _atomic_locked(file, data, revision=None, new=False):
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".uam-", suffix=".tmp", dir=file.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if new:
            os.link(name, file)
        else:
            if revision is not None:
                require(digest(file.read_bytes()) == revision, "Revisão obsoleta. Releia antes de salvar")
            _replace(name, file)
    finally:
        Path(name).unlink(missing_ok=True)


def checked(text, limit=16000, optional=False, field=""):
    prefix = f"Campo '{field}': " if field else ""
    require(isinstance(text, str) and len(text) <= limit and (optional or text.strip()),
            f"{prefix}Texto vazio ou acima do limite ({limit} caracteres)")
    require(not SECRET.search(text) and "\x00" not in text, f"{prefix}Possível segredo ou caractere inválido")
    return text.strip()


TOOL_MARKUP = re.compile(r"</?\s*(?:antml:)?(?:parameter|invoke|function_calls|learned|failed|changelog|state|changes|tests|"
                         r"pending|next_steps|lesson|context|explanation|why|terms|apply)(?![\w-])[^>]*>", re.I)


def no_markup(label, text):
    """Recusa marcacao de chamada de ferramenta vazada em campo de texto (ex.: `</failed>` ou `<parameter name=...>`).
    Ela fazia um campo absorver os seguintes e gravar o registro malformado; quem chama deve reenviar campos limpos."""
    require(not TOOL_MARKUP.search(text or ""),
            f"Campo '{label}' contém marcação de chamada de ferramenta; reenvie cada campo separado, sem tags")
    return text


def render(meta, title, body):
    fields = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
    return f"---\n{fields}\n---\n# {title}\n\n{body.strip()}\n".encode()


def parse(data):
    raw = data.decode("utf-8-sig").replace("\r\n", "\n")
    if not raw.startswith("---\n"):
        return {}, raw, 0
    header, close, body = raw[4:].partition("\n---\n")
    require(close, "Front matter sem fechamento")
    meta = {}
    for line in header.splitlines():
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        require(separator and key not in meta, "Metadado duplicado ou inválido")
        try:
            meta[key] = json.loads(value.strip())
        except json.JSONDecodeError:
            meta[key] = value.strip()
    return meta, body, header.count("\n") + 3


def read(file):
    require(file.stat().st_size <= MAX, "Arquivo acima do limite")
    return file.read_bytes()


def indexable(project):
    # "authorized" (armazenamento) é calculado pelo Store a partir da política local; nunca vem do cofre.
    return project["classification"] in ("publica", "pessoal") or (
        project["classification"] == "interna" and (project.get("authorized") is True or (
            project.get("synthetic") is True and project["id"].startswith("memory-lab"))))


def same_path(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


class Store:
    """Uma raiz de memória. A classificação de um projeto descreve sua confidencialidade; ela não decide
    onde ele fica nem o que pode ocorrer com ele. Quatro autorizações independentes, todas vindas da
    política local (`policy`, fora do cofre), regem projetos não públicos e não pessoais:

    - armazenamento (`storage`): o projeto pode ter memória nesta raiz;
    - sincronização (`sync`): necessária quando a raiz fica em armazenamento sincronizado (OneDrive etc.);
    - acesso (`access`): agentes que podem ler e gravar;
    - exportação (`export`): sempre negada; nenhum canal externo (Bridge, pacotes, upload) a concede.

    Sem entrada na política, um projeto interno não é cadastrado nem indexado (negação por padrão).
    `policy["exclusive"]` marca raízes adicionais opcionais que só aceitam projetos autorizados."""

    def __init__(self, root=ROOT, local=None, agent=None, policy=None):
        self.root = safe(Path(root).absolute())
        self.policy = policy
        exclusive = bool(policy and policy.get("exclusive"))
        local = local_base(local)
        cloud = [Path(os.environ[k]).resolve() for k in
                 ("OneDrive", "OneDriveCommercial", "OneDriveConsumer") if os.environ.get(k)]
        # A raiz está em armazenamento sincronizado? Isso exige a autorização `sync` de cada projeto interno.
        self.synced = (any(self.root.resolve().is_relative_to(p) for p in cloud) or
                       bool(re.search(r"google ?drive|dropbox|onedrive", str(self.root.resolve()), re.I)))
        # O índice, os locks e as exportações ficam sempre fora do cofre e de qualquer armazenamento sincronizado.
        outside = [self.root, *cloud] if exclusive else [self.root.parent, *cloud]
        require(not any(local.resolve().is_relative_to(p) for p in outside),
                "Índice, locks e exportações precisam ficar fora do cofre e do OneDrive")
        self.local = safe(local, digest(os.fsencode(os.path.normcase(str(self.root))))[:16])
        self.agent = agent
        self.fixture_only = bool(agent and os.environ.get('UAM_FIXTURE_ONLY') == 'memory-lab')

    def at(self, *parts):
        return safe(self.root, *parts)

    def grants(self, meta):
        """Autorizações vigentes de um projeto na política local: armazenamento, sincronização, acesso, exportação."""
        pol = self.policy
        entry = pol["projects"].get(meta.get("id")) if pol else None
        try:
            ok = bool(entry and meta.get("classification") in pol["classes"] and same_path(meta["repo"], entry["repo"]))
        except (OSError, KeyError, TypeError, ValueError):
            ok = False
        if not ok:
            return {"storage": False, "sync": False, "access": [], "export": False}
        return {"storage": entry["storage"] is True, "sync": entry["sync"] is True,
                "access": list(entry["access"]), "export": False}

    def authorized(self, meta):
        """Armazenamento autorizado para este projeto nesta raiz (sincronização exigida quando a raiz é sincronizada)
        e, quando há um agente, acesso autorizado a ele."""
        g = self.grants(meta)
        return bool(g["storage"] and (not self.synced or g["sync"]) and (not self.agent or self.agent in g["access"]))

    @contextmanager
    def db(self):
        self.local.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(safe(self.local, "index.sqlite3"), timeout=25)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA busy_timeout=25000")
            db.execute("CREATE TABLE IF NOT EXISTS notes (source TEXT PRIMARY KEY, hash TEXT, "
                       "project TEXT, category TEXT, tags TEXT, created TEXT, expires TEXT, "
                       "kind TEXT, id TEXT, subject TEXT)")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(source UNINDEXED, "
                       "line UNINDEXED, text, tokenize='unicode61 remove_diacritics 2')")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.execute("ALTER TABLE notes ADD COLUMN classification TEXT")
                db.execute("ALTER TABLE notes ADD COLUMN author TEXT")
                db.execute("ALTER TABLE notes ADD COLUMN updated TEXT")
                db.execute("ALTER TABLE notes ADD COLUMN evidence TEXT")
                db.execute("ALTER TABLE notes ADD COLUMN signature TEXT")
                db.execute("CREATE INDEX notes_project ON notes(project, category, created)")
                db.execute("PRAGMA user_version=1")
            yield db

    def projects(self, unfiltered=False):
        projects = []
        seen = set()
        for folder in sorted(self.at("01-Projetos").glob("*")):
            if not ID.fullmatch(folder.name) or not (folder / "INDEX.md").is_file():
                continue
            data = read(self.at("01-Projetos", folder.name, "INDEX.md"))
            require(not SECRET.search(data.decode("utf-8-sig")), "Possível segredo no cadastro")
            meta, _, _ = parse(data)
            require(meta.get("id") == folder.name and meta.get("classification") in CLASSES,
                    "Identidade ou classificação divergente")
            repo = meta.get("repo")
            require(isinstance(repo, str) and Path(repo).is_absolute(), "Repositório inválido")
            canonical = os.path.normcase(str(Path(repo).resolve()))
            require(canonical not in seen, "Repositório cadastrado mais de uma vez")
            seen.add(canonical)
            agents = meta.get("agents")
            require(isinstance(agents, list) and all(isinstance(a, str) for a in agents), "Lista de agentes inválida")
            # Compatibilidade futura: um agente que este processo não conhece (incluído depois do início) é ignorado e
            # nunca concede acesso; não invalida o cadastro inteiro nem derruba os demais projetos de sessões abertas.
            agents = [a for a in agents if a in AGENTS]
            # Identificação determinística: aliases e raízes conhecidas (worktrees, laboratórios, caminhos antigos) são
            # opcionais e só identificam; nunca concedem acesso. Entradas inválidas são descartadas.
            aliases, roots = meta.get("aliases"), meta.get("roots")
            meta["aliases"] = [a for a in aliases if isinstance(a, str) and ID.fullmatch(a)] if isinstance(aliases, list) else []
            meta["roots"] = [r for r in roots if isinstance(r, str) and Path(r).is_absolute()] if isinstance(roots, list) else []
            meta["authorized"] = self.authorized(meta)
            permitted = (self.agent in agents and not meta.get('archived') and indexable(meta) and
                         (not (self.policy and self.policy.get("exclusive")) or meta["authorized"]) and
                         (not self.fixture_only or folder.name == 'memory-lab' and meta.get('synthetic') is True
                          and meta['classification'] == 'publica'))
            if unfiltered or not self.agent or permitted:
                projects.append(meta | {"memory": f"01-Projetos/{folder.name}"})
        return projects

    @staticmethod
    def slug(text):
        text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
        return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:63]

    def resolve_ref(self, ref, items):
        """Identificação determinística por referência, sem busca em disco nem modelos: ID, ID de planejamento
        (plano-AAAAMMDD-<projeto>-...), alias ou nome. Só considera os projetos recebidos (já filtrados por política)."""
        if re.search(r"[\\/]|\.\.", str(ref)):  # referencia nunca e caminho: "../beta" nao vira "beta"
            return None
        key = self.slug(ref)
        names = {p["id"]: {p["id"], *p.get("aliases", []), self.slug(p.get("name", ""))} - {""} for p in items}
        found = [p for p in items if p["id"] == key]
        if not found and PLAN_ID.fullmatch(key):
            rest = key.split("-", 2)[2]
            best = {}
            for p in items:
                hits = [n for n in names[p["id"]] if rest == n or rest.startswith(n + "-")]
                if hits:
                    best[p["id"]] = max(map(len, hits))
            if best:
                top = max(best.values())
                found = [p for p in items if best.get(p["id"]) == top]
        if not found:
            found = [p for p in items if key in names[p["id"]]]
        require(len(found) <= 1, "Referência ambígua entre projetos. Use o ID do projeto")
        return found[0] if found else None

    def project(self, project=None, cwd=None):
        # Operações só resolvem projetos indexáveis; um interno sem autorização pode ser listado, nunca operado.
        items = [p for p in self.projects() if indexable(p)]
        if project:
            item = self.resolve_ref(project, items)
            if item:
                return item
        elif cwd or not self.agent:
            path = Path(cwd or Path.cwd()).resolve()
            all_items = self.projects(True) if self.agent else items
            known = lambda p: [Path(r).resolve() for r in (p["repo"], *p.get("roots", ()))]
            matches = [(p, len(r.parts)) for p in all_items for r in known(p) if path.is_relative_to(r)]
            # O dicionario canonico (caminhos.json) acrescenta locais mais especificos (worktrees, laboratorios, backups).
            by_id = {p["id"]: p for p in all_items}
            try:
                import caminhos
                matches += [(by_id[pid], depth) for pid, _, depth in caminhos.match(path, self.root, self.local) if pid in by_id]
            except (OSError, ValueError, KeyError):
                caminhos = None
            if matches:
                top = max(depth for _, depth in matches)
                best = {p["id"]: p for p, depth in matches if depth == top}
                require(len(best) == 1, "Diretorio ambiguo entre projetos: " + ", ".join(sorted(best)) +
                        ". Use o ID do projeto")
                match = next(iter(best.values()))
                if not match.get("archived") and any(p["id"] == match["id"] for p in items):
                    env = caminhos.environment(path, match["id"], self.root, self.local) if caminhos else None
                    return match | ({"environment": env} if env else {})
        raise ValueError("Projeto indisponível. Indique um ID autorizado ou o diretório de trabalho")

    def alias(self, project, add=(), roots=(), remove=()):
        """Cadastra aliases e raízes conhecidas (worktrees, laboratórios, caminhos anteriores) de um projeto. Só
        identificação: não altera classificação, autorização, acesso nem delegação."""
        found = {p["id"]: p for p in self.projects(True)}
        require(project in found and not found[project].get("archived"), "Projeto inexistente ou arquivado")
        add = [self.slug(a) for a in add]
        require(all(ID.fullmatch(a) for a in add), "Alias inválido. Use letras ASCII minúsculas, dígitos e hífens")
        require(all(a not in found or a == project for a in add) and
                all(a not in q.get("aliases", ()) for q in found.values() if q["id"] != project for a in add),
                "Alias já usado por outro projeto")
        new_roots = [str(Path(r).resolve(strict=True)) for r in roots]
        require(all(Path(r).is_dir() for r in new_roots), "A raiz conhecida precisa ser um diretório")
        path = self.at("01-Projetos", project, "INDEX.md")
        with self.db():
            data = read(path)
            meta, body, _ = parse(data)
            require(meta.get("id") == project, "Identidade divergente")
            drop = {self.slug(a) for a in remove}
            keep_a = [a for a in found[project]["aliases"] if a not in drop]
            keep_r = [r for r in found[project]["roots"] if self.slug(r) not in drop and r not in remove]
            meta["aliases"] = list(dict.fromkeys([*keep_a, *add]))
            meta["roots"] = list(dict.fromkeys([*keep_r, *new_roots]))
            meta["updated"] = now()
            fields = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
            atomic(path, f"---\n{fields}\n---\n{body}".encode(), revision=digest(data))
        return {"id": project, "aliases": meta["aliases"], "roots": meta["roots"], "access_unchanged": True}

    def register(self, project, name, repo, description, classification, agents, synthetic=False):
        require(ID.fullmatch(project) and not re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9]", project),
                "ID inválido. Use letras ASCII minúsculas, dígitos e hífens")
        require(project != "conhecimento", "ID reservado para os endereços uam://conhecimento/... da biblioteca")
        canonical = Path(repo).resolve(strict=True)
        require(canonical.is_dir(), "O caminho precisa ser um diretório")
        require(classification in CLASSES, "Classificação inválida")
        pol = self.policy
        lab = classification == "interna" and synthetic and project.startswith("memory-lab")
        if classification in ("publica", "pessoal") or lab:
            require(not (pol and pol.get("exclusive")),
                    "Projeto fora da autorização desta raiz: ela só aceita projetos autorizados")
        else:
            # Projeto interno (ou mais restrito): só com autorização de armazenamento na política local.
            entry = pol["projects"].get(project) if pol else None
            require(entry and entry["storage"] is True and classification in pol["classes"] and
                    same_path(canonical, entry["repo"]) and not synthetic,
                    "Projeto interno sem autorização de armazenamento na política local (negado por padrão)")
            require(not self.synced or entry["sync"] is True,
                    "Raiz sincronizada: o projeto interno exige autorização de sincronização")
            require(agents and all(a in entry["access"] for a in agents), "Agente fora da autorização de acesso do projeto")
        require(not re.search(r"\berp\b", " ".join((project, name, str(canonical))), re.I) or
                bool(pol and project in pol.get("erp_projects", ())),
                "Cadastro do ERP requer autorização corporativa")
        require(agents and all(a in AGENTS for a in agents), "Agente desconhecido")
        from changelog import default_body
        stamp = now()
        meta = {"id": project, "name": checked(name, 120), "repo": checked(str(canonical), 2048),
                "description": checked(description, 500), "classification": classification, "agents": agents,
                "state": "ativo", "archived": False, "synthetic": synthetic, "created": stamp, "updated": stamp}
        target = self.at("01-Projetos", project)
        with self.db():
            require(not target.exists() and all(Path(p["repo"]).resolve() != canonical for p in self.projects(True)),
                    "ID ou repositório já cadastrado")
            target.parent.mkdir(parents=True, exist_ok=True)
            staging = target.parent / ('.uam-' + uuid.uuid4().hex)
            staging.mkdir()
            try:
                defaults = {"INDEX": "\n".join(f"- [[01-Projetos/{project}/{n}|{n}]]" for n in NOTES if n != "INDEX"),
                            "CONTEXTO": description + "\n\n## Restrições\n\nA registrar.",
                            "ESTADO-ATUAL": "Cadastro criado. Estado de execução a registrar.",
                            "REGRAS": "Consulte o protocolo universal e as regras do repositório. Autonomia operacional: [[00-Sistema/AUTONOMIA-OPERACIONAL]].",
                            "CHANGELOG": default_body()}
                for title, category in NOTES.items():
                    fields = meta if title == "INDEX" else {"project": project, "created": stamp, "updated": stamp}
                    (staging / f"{title}.md").write_bytes(render(
                        fields | {"category": category, "kind": "informacao-do-usuario"},
                        name if title == "INDEX" else title, defaults.get(title, "A registrar.")))
                for folder in FOLDERS:
                    (staging / folder).mkdir()
                os.rename(staging, target)
            finally:
                if staging.is_dir():
                    shutil.rmtree(staging)
        return meta | {"memory": target.relative_to(self.root).as_posix()}

    def set_note(self, project, name, body, author="local"):
        """Atualiza uma nota-base (CONTEXTO, REGRAS...) de forma idempotente. ESTADO-ATUAL usa status()."""
        p = self.project(project)
        require(name in NOTES and name != "INDEX" and not p.get("archived"), "Nota inválida ou projeto arquivado")
        path, body = self.at(p["memory"], name + ".md"), checked(body, 6000)
        with self.db():
            data = read(path)
            meta, content, _ = parse(data)
            if content.strip() == f"# {name}\n\n{body}":
                return {"source": path.relative_to(self.root).as_posix(), "reused": True}
            atomic(path, render(meta | {"updated": now(), "author": self.agent or checked(author, 80)}, name, body),
                   revision=digest(data))
        return {"source": path.relative_to(self.root).as_posix(), "reused": False}

    def archive(self, project, archived):
        p = self.project(project)
        path = self.at(p["memory"], "INDEX.md")
        with self.db():
            data = read(path)
            meta, body, _ = parse(data)
            require(meta.get("id") == p["id"], "Identidade divergente")
            meta.update(archived=archived, state="arquivado" if archived else "ativo", updated=now())
            fields = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
            atomic(path, f"---\n{fields}\n---\n{body}".encode(), revision=digest(data))
        return self.project(project)

    def relocate(self, project, repo):
        """Atualiza só o caminho do repositório de um projeto pessoal ou público movido ou renomeado. O ID, as notas e o
        histórico permanecem. Projeto interno não é movido aqui: a autorização é vinculada ao caminho na política local."""
        canonical = Path(repo).resolve(strict=True)
        require(canonical.is_dir(), "O caminho precisa ser um diretório")
        path = self.at("01-Projetos", project, "INDEX.md")
        with self.db():
            found = {p["id"]: p for p in self.projects(True)}
            require(project in found and not found[project].get("archived"), "Projeto inexistente ou arquivado")
            require(found[project]["classification"] in ("publica", "pessoal"),
                    "Projeto interno: o caminho acompanha a política local de autorização; atualize-a pelo operador")
            require(all(q["id"] == project or not same_path(q["repo"], canonical) for q in found.values()),
                    "Repositório já cadastrado em outro projeto")
            data = read(path)
            meta, body, _ = parse(data)
            require(meta.get("id") == project, "Identidade divergente")
            meta.update(repo=checked(str(canonical), 2048), updated=now())
            fields = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
            atomic(path, f"---\n{fields}\n---\n{body}".encode(), revision=digest(data))
        return {"id": project, "repo": str(canonical), "history_preserved": True}

    def record(self, folder, project, title, body, author="local", kind="informacao-do-usuario",
               tags=(), subject="", expires="", reference="", deduplicate=False, before_write=None,
               supersedes=(), related=()):
        from datetime import date
        p = self.project(project)
        require(not p.get("archived"), "Projeto arquivado")
        require(folder in FOLDERS and kind in TYPES, "Categoria ou tipo inválido")
        # Relações por tags reservadas: o registro anterior permanece intacto (histórico imutável) e sai da
        # recuperação padrão pela validade 'substituida' calculada no índice.
        require(not any(t.startswith(("substitui-", "relaciona-")) for t in tags), "Tag reservada para relações")
        for target in (*supersedes, *related):
            require(re.fullmatch(r"[a-f0-9]{32}", target or "") and self._record_file(p, target),
                    "Registro relacionado inexistente neste projeto")
        tags = (*tags, *(f"substitui-{t}" for t in supersedes), *(f"relaciona-{t}" for t in related))
        if kind.startswith("decisao-"):
            require(folder == "DECISOES" and subject, "Decisão aprovada ou revogada exige assunto")
        if kind in ("decisao-aprovada", "decisao-revogada", "fato-verificado", "resultado-validado"):
            checked(reference, 500, field="reference")
        require(all(ID.fullmatch(t) for t in tags) and (not subject or ID.fullmatch(subject)), "Tag ou assunto inválido")
        if expires:
            date.fromisoformat(expires)
        identifier = uuid.uuid4().hex
        title, body = checked(title, 160, field="title"), checked(body, field="body")
        meta = {"id": identifier, "project": p["id"], "category": FOLDERS[folder],
                "classification": p["classification"], "kind": kind,
                "author": self.agent or checked(author, 80, field="author"), "tags": list(tags),
                "subject": subject, "source": checked(reference, 500, optional=True, field="reference"),
                "expires": expires,
                # Conexões legíveis no Obsidian (propriedades com wikilink entram no grafo e no Bases) sem
                # acrescentar texto ao corpo recuperado pelos agentes. Fora do hash de deduplicação.
                "title": title, "hub": f"[[{p['memory']}/INDEX|{p['name']}]]"}
        links = [f"[[{f.relative_to(self.root).as_posix().removesuffix('.md')}]]"
                 for t in (*supersedes, *related) if (f := self._record_file(p, t))]
        if links:
            meta["relacionados"] = links
        directory = self.at(p["memory"], folder)
        if deduplicate or self.agent:
            fields = {k: meta[k] for k in ("project", "kind", "tags", "subject", "source", "expires")}
            fields["tags"] = sorted(set(tags))
            identifier = digest(json.dumps([fields, title, body], sort_keys=True).encode())[:32]
            meta["id"] = identifier
        with self.db():
            if deduplicate or self.agent:
                for candidate in sorted(directory.glob(f"*-{identifier}.md")):
                    prior, content, _ = parse(read(self.at(*candidate.relative_to(self.root).parts)))
                    if prior.get("id") == identifier and content.strip() == f"# {title}\n\n{body}":
                        return {"id": identifier, "reference": f"uam://{p['id']}/registro/{identifier}",
                                "source": candidate.relative_to(self.root).as_posix(),
                                "sha256": digest(read(candidate)), "created": prior.get("created"),
                                "reused": True}
            if before_write is not None:
                before_write()
            stamp = now()
            meta.update(created=stamp, updated=stamp)
            path = directory / f"{stamp[:10]}-{identifier}.md"
            if path.exists():
                identifier = uuid.uuid4().hex
                meta["id"] = identifier
                path = directory / f"{stamp[:10]}-{identifier}.md"
            data = render(meta, title, body)
            atomic(path, data, new=True)
        result = {"id": identifier, "reference": f"uam://{p['id']}/registro/{identifier}",
                  "source": path.relative_to(self.root).as_posix(), "created": stamp, "sha256": digest(data)}
        if subject:
            # Sinaliza, sem bloquear: registros já indexados sobre o mesmo assunto podem ser complemento,
            # substituição (use supersedes) ou contradição (mantida com a origem e apontada por audit_memory).
            try:  # consulta o índice como está (busca e contexto o atualizam); escrever não varre o projeto
                with self.db() as db:
                    same = [r[0] for r in db.execute(
                        "SELECT source FROM notes WHERE project=? AND subject=? AND source<>? ORDER BY created DESC LIMIT 5",
                        (p["id"], subject, result["source"]))]
            except (sqlite3.Error, OSError, ValueError):
                same = []
            if same:
                result["same_subject"] = same
                result["note"] = "Há registros sobre o mesmo assunto: relacione (related), substitua (supersedes) ou revise"
        return result

    def _record_file(self, p, identifier):
        base = self.at(p["memory"])
        return next((f for folder in FOLDERS for f in (base / folder).glob(f"*-{identifier}.md")), None)

    def check_plan_transition(self, project, plan_id, status):
        p = self.project(project)
        directory = self.at(p["memory"], "TRANSFERENCIAS")
        latest = None
        prior_status = None
        for note in sorted(directory.glob("*.md")):
            if SKIP.search(note.name):
                continue
            try:
                meta, body, _ = parse(read(self.at(p["memory"], "TRANSFERENCIAS", note.name)))
            except (OSError, ValueError):
                continue
            tags = meta.get("tags", [])
            if (meta.get("project") != p["id"] or meta.get("subject") != plan_id or
                    meta.get("classification") not in ("publica", p["classification"]) or
                    not isinstance(tags, list) or "plano" not in tags or plan_id not in tags):
                continue
            created = meta.get("created")
            if isinstance(created, str) and (latest is None or created > latest):
                latest = created
                status_line = re.search(r"^Status: ([a-z-]+)$", body, re.M)
                prior_status = status_line[1] if status_line and f"status-{status_line[1]}" in tags else None
        require(prior_status in PLAN_CHECKPOINT_STATES[status], "Plano ausente ou transição incompatível com o estado atual")

    def lesson(self, project, title, context, explanation, why, terms="", apply="", level="", related=(), tags=()):
        """Lição para o desenvolvedor (Trilha do desenvolvedor): explicação em linguagem simples do que foi feito e,
        principalmente, do porquê. Fica em LICOES do projeto de origem, com a mesma classificação e autorização dele;
        a trilha em 03-Desenvolvedor é só uma visão gerada. Idempotente: conteúdo idêntico é reaproveitado."""
        require(not level or level in LEVELS, "Nível inválido: iniciante, intermediario ou avancado")
        sections = {"O que aconteceu": context, "Explicação simples": explanation, "Por que foi feito assim": why,
                    "Termos explicados": terms, "Como reaproveitar": apply}
        for label, text in sections.items():
            no_markup(label, text)
        require(all(sections[k] and sections[k].strip() for k in ("O que aconteceu", "Explicação simples",
                                                                   "Por que foi feito assim")),
                "Informe context (o que aconteceu), explanation (explicação simples) e why (por que)")
        body = "\n\n".join(f"## {k}\n\n{checked(v, 3000)}" for k, v in sections.items() if v and v.strip())
        return self.record("LICOES", project, title, body, tags=sorted({"licao", *([level] if level else []), *tags}),
                           related=related, deduplicate=True)

    def checkpoint(self, project, title, state, changes, tests, pending, next_steps, reference="",
                   learned="", failed="", changelog="", plan_id="", plan_status="", plan_authorization="", lesson=""):
        """Handoff idempotente. Campos opcionais: `learned`/`failed` (o que funcionou e o que deu errado, com causa
        confirmada ou hipótese) geram também um registro em APRENDIZADOS; `changelog` (linhas 'Categoria: texto')
        atualiza o CHANGELOG.md do projeto; `lesson` (explicação didática ao desenvolvedor: o que, por quê, termos)
        gera uma lição na Trilha do desenvolvedor. Tudo é validado antes de gravar e repetir não duplica nada."""
        import changelog as changes_log
        for label, text in (("state", state), ("changes", changes), ("tests", tests), ("pending", pending),
                            ("next_steps", next_steps), ("learned", learned), ("failed", failed),
                            ("changelog", changelog), ("lesson", lesson)):
            no_markup(label, text)
        if lesson and lesson.strip():
            checked(lesson, 3000, field="lesson")
        sections = [("Estado", "state", state), ("Alterações", "changes", changes), ("Testes executados", "tests", tests),
                    ("Pendências", "pending", pending), ("Próximas ações", "next_steps", next_steps)]
        learning = [("O que funcionou", "learned", learned), ("O que deu errado", "failed", failed)]
        learning = [(k, f, v) for k, f, v in learning if v and v.strip()]
        entries = changes_log.parse_entries(changelog)
        body = "\n\n".join(f"## {heading}\n\n{checked(text, 1500, field=fname)}" for heading, fname, text in sections)
        if learning:
            body += "\n\n" + "\n\n".join(f"## Aprendizado · {k}\n\n{checked(v, 1500, field=fname)}" for k, fname, v in learning)
        tags = ["checkpoint"]
        before_write = None
        if plan_id or plan_status or plan_authorization:
            require(ID.fullmatch(plan_id) and PLAN_ID.fullmatch(plan_id), "ID de planejamento inválido")
            require(plan_status in PLAN_CHECKPOINT_STATES, "Estado de execução inválido")
            authorization = checked(plan_authorization, 500)
            require("\n" not in authorization and "\r" not in authorization,
                    "Referência de autorização deve ocupar uma linha")
            tags += ["plano", plan_id, f"status-{plan_status}"]
            body = f"ID: {plan_id}\nStatus: {plan_status}\nAutorização explícita e escopo: {authorization}\n\n{body}"
            before_write = lambda: self.check_plan_transition(project, plan_id, plan_status)
        result = self.record("TRANSFERENCIAS", project, title, body, tags=tags, subject=plan_id,
                             reference=reference, deduplicate=True, before_write=before_write)
        if learning:
            text = "\n\n".join(f"## {k}\n\n{v.strip()}" for k, _, v in learning)
            kind = "resultado-validado" if reference.strip() else "hipotese"
            note = self.record("APRENDIZADOS", project, "Aprendizado: " + title[:140],
                               f"{text}\n\nOrigem: [[{result['source'].removesuffix('.md')}]]",
                               tags=["aprendizado", "checkpoint"], reference=reference, kind=kind, deduplicate=True,
                               related=(result["id"],))
            result["learning"] = note["source"]
            result["learning_reference"] = note["reference"]
        if lesson and lesson.strip():
            note = self.record("LICOES", project, "Lição: " + title[:150],
                               f"## Explicação para o desenvolvedor\n\n{lesson.strip()}\n\n"
                               f"Origem: [[{result['source'].removesuffix('.md')}]]",
                               tags=["checkpoint", "licao"], deduplicate=True, related=(result["id"],))
            result["lesson"] = note["source"]
            result["lesson_reference"] = note["reference"]
        if entries:
            result["changelog"] = changes_log.add(self, project, entries, result["source"])
        return result

    def status(self, project, body=None, revision=None, author="local"):
        p = self.project(project)
        path = self.at(p["memory"], "ESTADO-ATUAL.md")
        data = read(path)
        meta, content, _ = parse(data)
        require(not SECRET.search(data.decode("utf-8-sig")), "Possível segredo no estado")
        require(meta.get("classification", p["classification"]) in ("publica", p["classification"]) and
                meta.get("project", p["id"]) == p["id"], "Estado indisponível")
        if body is None:
            return {"project": p["id"], "revision": digest(data), "text": content,
                    "updated": meta.get("updated"), "source": path.relative_to(self.root).as_posix()}
        require(not p.get("archived") and revision, "Projeto ativo e revisão são obrigatórios")
        with self.db():
            atomic(path, render(meta | {"updated": now(), "author": self.agent or checked(author, 80)},
                                "ESTADO-ATUAL", checked(body, 4000)), revision=revision)
        return self.status(project)

    def files(self, p):
        base = self.at(p["memory"])
        for name in NOTES:
            file = base / (name + ".md")
            if file.is_file():
                yield file
        for name in FOLDERS:
            folder = base / name
            if folder.exists():
                try:
                    safe(base, name)
                except ValueError:
                    continue
                yield from sorted(folder.glob("*.md"))
