"""Roteamento e política de autorização sobre um único motor.

Há uma raiz canônica (o cofre AI-MEMORY). Raízes adicionais isoladas continuam suportadas como
capacidade opcional, mas nenhuma é exigida. A classificação de um projeto não escolhe a raiz.

A política fica em armazenamento local (<local>/corporate-roots.json), fora de qualquer cofre
sincronizado, e separa cinco conceitos: classificação (metadado do projeto), autorização de
armazenamento, de sincronização, de acesso e de exportação. Negação por padrão: sem entrada válida,
um projeto interno não é cadastrado, indexado nem roteado.
"""
import json
from pathlib import Path

from core import AGENTS, CLASSES, ID, ROOT, local_base, now, require, safe, same_path
from indexer import Memory

REGISTRY = "corporate-roots.json"
CANONICAL = "canonica"
LEGACY = "pessoal"  # nome anterior da raiz canônica, aceito em --root e nas APIs por compatibilidade
PERSONAL = CANONICAL


def _policy(raw, canonical):
    """Valida uma política. Qualquer campo ausente ou inválido recusa a política inteira."""
    classes = raw["classes"]
    require(classes and all(c in CLASSES and c not in ("pessoal", "publica") for c in classes),
            "Classes autorizadas inválidas")
    agents = raw["agents"]
    require(agents and all(a in AGENTS for a in agents), "Agentes inválidos")
    require(raw.get("export") is False, "Exportação externa precisa estar bloqueada")
    require(isinstance(raw.get("authorization"), str) and raw["authorization"].strip(),
            "Referência de autorização ausente")
    path = raw.get("path")
    if canonical:
        require(path is None or Path(path).is_absolute(), "Raiz canônica precisa ser caminho absoluto")
    else:
        require(ID.fullmatch(raw["id"]) and raw["id"] not in (CANONICAL, LEGACY), "ID de raiz inválido")
        require(Path(path).is_absolute(), "Raiz precisa ser caminho absoluto")
    projects = {}
    for key, entry in raw["projects"].items():
        require(ID.fullmatch(key) and Path(entry["repo"]).is_absolute(), "Projeto autorizado inválido")
        access = entry.get("access", list(agents))
        require(isinstance(entry.get("storage", False), bool) and isinstance(entry.get("sync", False), bool),
                "Autorizações de armazenamento e sincronização precisam ser booleanas")
        require(access and all(a in agents for a in access), "Acesso fora dos agentes da política")
        require(entry.get("export", False) is False, "Exportação de projeto precisa estar bloqueada")
        # Negação por padrão: sem `storage` e `sync` explícitos, nada é autorizado.
        # Extensões retrocompatíveis do Context Scout, ambas negadas por padrão: `identities` restringe quem recebe
        # conteúdo (vazio = sem restrição por identidade); `delegation` lista concessões externas explícitas
        # ({provider, identities, purpose, authorization}). Entrada malformada é descartada, nunca ampliada.
        ids = entry.get("identities", [])
        deleg = [{"provider": g["provider"], "identities": [str(i) for i in g["identities"]],
                  "purpose": g["purpose"], "authorization": str(g.get("authorization", ""))}
                 for g in entry.get("delegation", []) if isinstance(g, dict) and isinstance(g.get("provider"), str)
                 and isinstance(g.get("identities"), list) and g["identities"] and isinstance(g.get("purpose"), str)
                 and str(g.get("authorization", "")).strip()]
        projects[key] = {"repo": entry["repo"], "storage": entry.get("storage", False),
                         "sync": entry.get("sync", False), "access": list(access), "export": False,
                         "identities": [str(i) for i in ids] if isinstance(ids, list) else [], "delegation": deleg}
    return {"id": CANONICAL if canonical else raw["id"], "path": path, "classes": list(classes),
            "agents": list(agents), "projects": projects, "exclusive": not canonical,
            "erp_projects": [g for g in raw.get("erp_projects", []) if g in projects],
            "export": False, "authorization": raw["authorization"]}


def load_registry(base):
    """Retorna (política canônica ou None, políticas de raízes adicionais, erros).

    Registro inválido nunca derruba a memória: a entrada recusada simplesmente não concede nada."""
    file, canonical, extras, errors = Path(base) / REGISTRY, None, [], []
    if not file.is_file():
        return canonical, extras, errors
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        require(isinstance(data, dict), "Registro inválido")
        raw_roots, raw_canonical = data.get("roots", []), data.get("canonical")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return canonical, extras, [f"Registro de autorizações ilegível: {error}"]
    if raw_canonical is not None:
        try:
            canonical = _policy(raw_canonical, True)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            errors.append(f"Política canônica ignorada: {error}")
    for raw in raw_roots:
        try:
            extras.append(_policy(raw, False))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            errors.append(f"Raiz ignorada: {error}")
    ids = [p["id"] for p in extras]
    require(len(ids) == len(set(ids)), "IDs de raiz duplicados")
    return canonical, extras, errors


def load_policies(base):
    """Políticas das raízes adicionais opcionais e erros (compatibilidade)."""
    _, extras, errors = load_registry(base)
    return extras, errors


class Hub:
    """Fachada com a mesma interface de Memory. Cada projeto é atendido pela raiz que o contém."""

    def __init__(self, local=None, agent=None, root=None):
        self.agent = agent
        canonical, extras, self.errors = None, [], []
        try:
            canonical, extras, self.errors = load_registry(local_base(local))
        except ValueError as error:
            self.errors = [str(error)]
        base_root = Path(root or ROOT)
        if canonical and canonical["path"] and not same_path(canonical["path"], base_root):
            self.errors.append("Política canônica aponta para outra raiz e foi ignorada")
            canonical = None
        self.canonical = Memory(root=base_root, local=local, agent=agent, policy=canonical)
        self.local = self.canonical.local
        self.stores = {CANONICAL: self.canonical}
        for pol in extras:
            try:
                require(not same_path(pol["path"], self.canonical.root), "Raiz adicional repete a raiz canônica")
                self.stores[pol["id"]] = Memory(root=pol["path"], local=local, agent=agent, policy=pol)
            except ValueError as error:
                self.errors.append(f"Raiz {pol['id']} recusada: {error}")

    @property
    def personal(self):  # nome anterior da raiz canônica
        return self.canonical

    @classmethod
    def wrap(cls, memory):
        """Compatibilidade: encapsula um Memory único como Hub de uma só raiz."""
        hub = cls.__new__(cls)
        hub.agent, hub.canonical, hub.local = memory.agent, memory, memory.local
        hub.stores, hub.errors = {CANONICAL: memory}, []
        return hub

    # -- roteamento ---------------------------------------------------------------------------
    def store(self, root=None):
        key = CANONICAL if root in (None, LEGACY) else root
        require(key in self.stores, "Raiz desconhecida ou não autorizada")
        return self.stores[key]

    def route(self, project=None, cwd=None):
        found, ambiguous = [], None
        for key, store in self.stores.items():
            try:
                found.append((store, store.project(project, cwd)))
            except ValueError as error:
                ambiguous = ambiguous or (str(error) if "ambiguo" in str(error) else None)  # nao esconde a ambiguidade
        require(found, ambiguous or "Projeto indisponível. Indique um ID autorizado ou o diretório de trabalho")
        store, meta = found[0] if project else max(found, key=lambda f: len(Path(f[1]["repo"]).resolve().parts))
        self._log(store, "route", meta)
        return store, meta

    def _log(self, store, operation, meta):
        if not store.policy or not meta.get("authorized"):
            return  # a trilha cobre apenas projetos sob autorização; nunca grava conteúdo de memória
        try:
            line = json.dumps({"time": now(), "agent": self.agent, "op": operation, "project": meta["id"]})
            log = safe(store.local, "logs", "access.jsonl")
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        except OSError:
            pass

    def root_of(self, store):
        return next(k for k, v in self.stores.items() if v is store)

    # -- interface de Memory ------------------------------------------------------------------
    def projects(self, unfiltered=False):
        return [p | {"root": key} for key, s in self.stores.items() for p in s.projects(unfiltered)]

    def project(self, project=None, cwd=None):
        store, meta = self.route(project, cwd)
        return meta | {"root": self.root_of(store)}

    # Todas as operações recebem a referência do usuário (ID, alias, ID de plano) e usam o ID canônico do projeto.
    def context(self, project, *args, **kwargs):
        store, meta = self.route(project)
        return store.context(meta["id"], *args, **kwargs)

    def search(self, project, **filters):
        store, meta = self.route(project)
        return store.search(meta["id"], **filters)

    def status(self, project, *args, **kwargs):
        store, meta = self.route(project)
        return store.status(meta["id"], *args, **kwargs)

    def record(self, folder, project, *args, **kwargs):
        store, meta = self.route(project)
        return store.record(folder, meta["id"], *args, **kwargs)

    def checkpoint(self, project, *args, **kwargs):
        store, meta = self.route(project)
        return store.checkpoint(meta["id"], *args, **kwargs)

    def lesson(self, project, *args, **kwargs):
        store, meta = self.route(project)
        return store.lesson(meta["id"], *args, **kwargs)

    def alias(self, project, **kwargs):
        store, meta = self.route(project)
        return store.alias(meta["id"], **kwargs)

    def audit(self, project=None):
        if project:
            store, meta = self.route(project)
            return store.audit(meta["id"])
        findings = []
        for key, store in self.stores.items():
            findings += [f | {"root": key} for f in store.audit()["findings"]]
        return {"findings": findings, "method": "Detecção por regras. Contradições semânticas exigem revisão."}

    def register(self, root, project, name, repo, description, classification, agents, synthetic=False):
        target = self.store(root)
        for store in self.stores.values():
            if store is not target:
                require(all(p["id"] != project and not same_path(p["repo"], repo) for p in store.projects(True)),
                        "ID ou repositório já cadastrado em outra raiz")
        result = target.register(project, name, repo, description, classification, agents, synthetic) | {
            "root": CANONICAL if root in (None, LEGACY) else root}
        if target is self.canonical:  # cadastro minimo no dicionario de caminhos: faz parte do fluxo, sem passo manual
            try:
                import caminhos
                scope = "laboratorio" if synthetic else classification if classification in ("pessoal", "publica") \
                    else "corporativo-" + classification
                result["caminhos"] = caminhos.ensure(self, project, repo, scope)
            except (OSError, ValueError, KeyError) as error:
                result["caminhos"] = {"aviso": f"Dicionario nao atualizado: {error}. Rode memory caminhos registrar"}
        return result
