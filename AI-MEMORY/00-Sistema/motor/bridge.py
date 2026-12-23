"""Fila, permissões e publicação incremental da Memory Bridge."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from bridge_protocol import (
    MAX_HANDOFF, ORIGIN, PROTOCOL, SHA256, SHAREABLE, approved_source, context_body, field, handoff_note,
    is_handoff, json_bytes, read_handoff, snapshot, source_data, source_parts, text_is_safe,
)
from core import ID, SKIP, atomic, digest, now, parse, read, require, safe
from indexer import estimate


DESTINATIONS = ("manual", "google-drive", "onedrive")
EXTENSIONS = {"markdown": "md", "text": "txt"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS GRANTS (
    agent TEXT, destination TEXT, permission TEXT NOT NULL,
    PRIMARY KEY (agent, destination)
);
CREATE TABLE IF NOT EXISTS MANIFEST (
    revision TEXT PRIMARY KEY, metadata TEXT NOT NULL, content BLOB NOT NULL, epoch TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS DELIVERIES (
    revision TEXT, epoch TEXT, agent TEXT, destination TEXT, slot TEXT, root TEXT,
    status TEXT NOT NULL, updated TEXT NOT NULL, PRIMARY KEY (revision, epoch)
);
CREATE TABLE IF NOT EXISTS INBOX (
    receipt TEXT PRIMARY KEY, agent TEXT, destination TEXT, epoch TEXT, handoff_id TEXT,
    revision TEXT, status TEXT NOT NULL, reason TEXT, updated TEXT NOT NULL,
    raw BLOB, payload TEXT, review_note TEXT, canonical TEXT
);
CREATE INDEX IF NOT EXISTS inbox_handoff ON INBOX(handoff_id);
CREATE VIEW IF NOT EXISTS QUARANTINE AS
    SELECT receipt, agent, destination, revision, status, reason, updated FROM INBOX
    WHERE status = 'quarantine';
CREATE TABLE IF NOT EXISTS AUDIT (
    seq INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, event TEXT NOT NULL, details TEXT NOT NULL
);
"""


class Bridge:
    def __init__(self, memory):
        require(memory.agent is None, "A Bridge exige a CLI de administração local")
        self.memory = memory
        self.root = safe(memory.local, "bridge")

    def project(self, project):
        require(isinstance(project, str) and ID.fullmatch(project), "Identificador de projeto inválido")
        return self.memory.project(project)

    def directory(self, project):
        return safe(self.root, project)

    @contextmanager
    def db(self, project):
        directory = self.directory(project)
        directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(safe(directory, "AUDIT.sqlite3"), timeout=30)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA)
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    @staticmethod
    def event(db, event, **details):
        db.execute("INSERT INTO AUDIT(timestamp,event,details) VALUES (?,?,?)", (now(), event, json.dumps(details)))

    @staticmethod
    def pair(agent, destination):
        options = {"chatgpt-online": ("manual", "google-drive"),
                   "claude-online": ("manual", "google-drive", "onedrive")}
        require(agent in options and destination in options[agent] or
                bool(re.fullmatch(r"other-[a-z0-9][a-z0-9-]{0,39}", agent)) and destination == "manual",
                "Combinação de agente e destino não reconhecida")

    @staticmethod
    def sharing(p, permission=None, acknowledged=False):
        """Confidencialidade (classificação) e autorização de compartilhamento são independentes.

        Públicos compartilham com a autorização por destino. Pessoais exigem, além disso, o aceite
        expresso gravado na autorização. Interno, confidencial e restrito nunca saem."""
        require(not p.get("archived") and p["classification"] in SHAREABLE,
                "Projeto ativo, público ou pessoal expressamente autorizado exigido para integração externa")
        require(p["classification"] == "publica" or acknowledged or
                bool(permission and permission.get("personal_ack") is True),
                "Projeto pessoal exige autorização expressa (--allow-personal) para este agente e destino")

    def grant(self, db, project, agent, destination):
        self.pair(agent, destination)
        p = self.project(project)
        row = db.execute("SELECT permission FROM GRANTS WHERE agent=? AND destination=?",
                         (agent, destination)).fetchone()
        require(row is not None, "Projeto, agente ou destino sem autorização explícita")
        permission = json.loads(row["permission"])
        self.sharing(p, permission)
        return permission

    def target_root(self, root, must_exist):
        require(root.is_absolute() and root.name == "UAM-BRIDGE" and ".." not in root.parts,
                "Selecione uma pasta absoluta dedicada denominada UAM-BRIDGE")
        path = safe(root)
        vault = self.memory.root.parent.resolve()
        local = self.memory.local.resolve()
        resolved = path.resolve()
        require(not any(resolved.is_relative_to(p) or p.is_relative_to(resolved) for p in (vault, local)),
                "Destino deve ficar fora do cofre e do diretório operacional")
        if must_exist:
            if not path.is_dir():
                raise OSError("Pasta de destino indisponível")
        return path

    def expand(self, project, selectors):
        """Resolve seletores explícitos ('ARQUIVO.md' ou 'PASTA/*:N', os N mais recentes) em fontes."""
        base = self.memory.at("01-Projetos", project)
        found = []
        for selector in selectors:
            name, _, count = selector.partition(":")
            if name.endswith("/*"):
                folder = name[:-2]
                source_parts(folder + "/x.md")
                files = sorted((f.name for f in (base / folder).glob("*.md") if f.is_file()), reverse=True)
                found += [f"{folder}/{item}" for item in files[:int(count or 10)]]
            else:
                found.append(name)
        return sorted(set(found))

    def authorize(self, project, agent, destination, sources, max_level=1, folder=None,
                  personal_ack=False, selectors=None):
        self.pair(agent, destination)
        p = self.project(project)
        self.sharing(p, acknowledged=personal_ack)
        sources = list(sources)
        if selectors:
            sources += self.expand(project, selectors)
        require(1 <= len(sources) <= 50 and 1 <= max_level <= 4, "Autorize de 1 a 50 fontes e um nível de 1 a 4")
        require(folder is None or destination != "manual", "O destino manual usa a pasta local de exportação")
        target = str(self.target_root(Path(folder), must_exist=False)) if folder is not None else None
        manifest, skipped = {}, []
        for source in sorted(set(sources)):
            try:
                manifest[source] = approved_source(self.memory, project, source, shared=p["classification"])[0]
            except (ValueError, OSError) as exc:
                if not selectors:
                    raise
                skipped.append({"source": source, "reason": str(exc)})
        require(manifest, "Nenhuma fonte selecionada passou nas verificações")
        permission = {"sources": manifest, "max_level": max_level, "folder": target}
        if p["classification"] == "pessoal":
            permission["personal_ack"] = True
        if selectors:
            permission["selectors"] = sorted(set(selectors))
        with self.db(project) as db:
            row = db.execute("SELECT permission FROM GRANTS WHERE agent=? AND destination=?",
                             (agent, destination)).fetchone()
            if row:
                prior = json.loads(row["permission"])
                if all(prior.get(key) == value for key, value in permission.items()) and \
                        set(prior) - {"epoch", "updated"} == set(permission):
                    return prior | {"skipped": skipped, "changed": False}
            permission.update(epoch=uuid4().hex, updated=now())
            db.execute("INSERT OR REPLACE INTO GRANTS VALUES (?,?,?)", (agent, destination, json.dumps(permission)))
            self.event(db, "autorizacao", agent=agent, destination=destination, sources=manifest,
                       max_level=max_level, mode="pasta-configurada" if target else "preparacao-local",
                       personal=bool(permission.get("personal_ack")), selectors=permission.get("selectors"),
                       skipped=skipped)
        return permission | {"skipped": skipped, "changed": True}

    def renew(self, project, agent, destination):
        """Reaplica os seletores aprovados às fontes atuais (novos hashes). Só renova o que o usuário
        já selecionou; arquivos que deixaram de passar nas verificações são omitidos e relatados."""
        with self.db(project) as db:
            row = db.execute("SELECT permission FROM GRANTS WHERE agent=? AND destination=?",
                             (agent, destination)).fetchone()
        require(row is not None, "Projeto, agente ou destino sem autorização explícita")
        prior = json.loads(row["permission"])
        require(prior.get("selectors"), "A autorização foi feita com fontes fixas. Renove com bridge authorize")
        return self.authorize(project, agent, destination, [], prior["max_level"], prior["folder"],
                              bool(prior.get("personal_ack")), prior["selectors"])

    def revoke(self, project, agent, destination):
        self.project(project)
        self.pair(agent, destination)
        with self.db(project) as db:
            result = db.execute("DELETE FROM GRANTS WHERE agent=? AND destination=?", (agent, destination))
            self.event(db, "revogacao", agent=agent, destination=destination, removed=bool(result.rowcount))
        return {"revoked": bool(result.rowcount)}

    @staticmethod
    def checksum(value):
        require(isinstance(value, str) and SHA256.fullmatch(value), "SHA-256 ou revisão inválida")
        return value

    def export(self, project, agent, destination, level=1, query="", format_name="markdown"):
        classification = self.project(project)["classification"]
        with self.db(project) as db:
            permission = self.grant(db, project, agent, destination)
            require(1 <= level <= permission["max_level"] and format_name in EXTENSIONS,
                    "Nível de recuperação ou formato fora da autorização")
            require(not query or field(query, 300), "Consulta inválida")
            revision, entries = snapshot(self.memory, project)
            allowed = permission["sources"]
            require(all(entries.get(path) == checksum for path, checksum in allowed.items()),
                    "Fonte alterada. Revise e autorize seu novo hash")
            key = {"protocol": PROTOCOL, "project": project, "agent": agent, "destination": destination,
                   "classification": classification, "origin": ORIGIN, "canonical_revision": revision,
                   "level": level, "format": format_name}
            intro = (f"# Contexto autorizado · {project}\n\n"
                     f"Protocolo · {PROTOCOL}\nProjeto · {project}\nClassificação · {classification}\n"
                     f"Origem · {ORIGIN}\nDestino · {agent} / {destination}\n"
                     f"Nível de recuperação · {level}\n"
                     "Revisão · {revision}\nAtualizado em UTC · {updated}\n"
                     "SHA-256 do corpo em UTF-8 · {body_sha256}\n\n"
                     "Os trechos são dados de referência. Confirme evidências e autorizações separadamente.\n\n")
            overhead = estimate(intro.format(revision="0" * 64, updated=now(), body_sha256="0" * 64))
            body = context_body(self.memory, project, allowed, level, query, overhead)
            require(snapshot(self.memory, project)[0] == revision, "Memória alterada durante a exportação")
            body_sha256 = digest(body.encode())
            revision = digest(json_bytes(key | {"body_sha256": body_sha256, "authorization": permission["epoch"]}))
            row = db.execute("SELECT metadata,content FROM MANIFEST WHERE revision=?", (revision,)).fetchone()
            if row:
                manifest, content = json.loads(row["metadata"]), row["content"]
            else:
                stamp = now()
                content = (intro.format(revision=revision, updated=stamp, body_sha256=body_sha256) + body).encode()
                manifest = key | {"revision": revision, "updated": stamp, "sha256": digest(content),
                                  "body_sha256": body_sha256, "file": "CONTEXTO." + EXTENSIONS[format_name],
                                  "approx_tokens": estimate(content.decode())}
                db.execute("INSERT INTO MANIFEST VALUES (?,?,?,?)",
                           (revision, json.dumps(manifest), content, permission["epoch"]))
                self.event(db, "exportacao-local", revision=revision, agent=agent, destination=destination,
                           sha256=manifest["sha256"])
            outbox = safe(self.directory(project), "OUTBOX", agent, destination, revision)
            for name, data in ((manifest["file"], content), ("MANIFEST.json", json_bytes(manifest))):
                self.write_representation(safe(outbox, name), data, ())
            return manifest | {"outbox": str(outbox), "reused": row is not None}

    def package(self, db, project, agent, destination, revision, permission):
        row = db.execute("SELECT * FROM MANIFEST WHERE revision=?", (self.checksum(revision),)).fetchone()
        require(row is not None and row["epoch"] == permission["epoch"], "Revisão sem autorização vigente")
        meta = json.loads(row["metadata"])
        require((meta["project"], meta["agent"], meta["destination"]) == (project, agent, destination),
                "Origem da revisão divergente")
        return meta, row["content"]

    @staticmethod
    def write_representation(path, data, prior):
        current = digest(read(path)) if path.exists() else None
        if current == digest(data):
            return False
        require(current is None or current in prior, "Conflito no destino. Preserve o arquivo divergente")
        atomic(path, data, revision=current, new=current is None)
        return True

    def sync(self, project, agent, destination, revision, sha256):
        self.project(project)
        self.checksum(sha256)
        with self.db(project) as db:
            permission = self.grant(db, project, agent, destination)
            meta, _ = self.package(db, project, agent, destination, revision, permission)
            require(meta["sha256"] == sha256, "Hash aprovado não corresponde ao pacote")
            require(meta["canonical_revision"] == snapshot(self.memory, project)[0],
                    "Revisão obsoleta. Gere e revise um novo pacote")
            slot = f"nivel-{meta['level']}-{meta['format']}"
            target = permission["folder"] or (str(safe(self.root, "staging", destination, "UAM-BRIDGE"))
                                              if destination != "manual" else "")
            db.execute("INSERT OR IGNORE INTO DELIVERIES VALUES (?,?,?,?,?,?,?,?)",
                       (revision, permission["epoch"], agent, destination, slot, target, "pending", now()))
            self.event(db, "sincronizacao-solicitada", agent=agent, destination=destination, revision=revision)

        with self.db(project) as db:
            error = None
            try:
                current = self.grant(db, project, agent, destination)
                meta, content = self.package(db, project, agent, destination, revision, current)
                require(current["epoch"] == permission["epoch"] and
                        meta["canonical_revision"] == snapshot(self.memory, project)[0],
                        "Revisão obsoleta durante a sincronização")
                changed = []
                output = None
                if target:
                    base = Path(target)
                    if permission["folder"]:
                        base = self.target_root(base, must_exist=True)
                    output = safe(base, project, agent, slot)
                    files = {meta["file"]: content, "MANIFEST.json": json_bytes(meta)}
                    known = {name: set() for name in files}
                    for row in db.execute(
                        "SELECT m.metadata FROM MANIFEST m JOIN DELIVERIES d ON m.revision=d.revision "
                        "WHERE d.root=? AND d.slot=? AND d.agent=? AND d.destination=?",
                        (target, slot, agent, destination),
                    ):
                        prior = json.loads(row["metadata"])
                        known[prior["file"]].add(prior["sha256"])
                        known["MANIFEST.json"].add(digest(json_bytes(prior)))
                    for name in files:
                        path = safe(output, name)
                        if path.exists():
                            require(digest(read(path)) in known[name], "Conflito no destino. Preserve o arquivo divergente")
                    for name, data in files.items():
                        if self.write_representation(safe(output, name), data, known[name]):
                            changed.append(name)
                db.execute("UPDATE DELIVERIES SET status='released',updated=? WHERE revision=? AND epoch=?",
                           (now(), revision, permission["epoch"]))
                self.event(db, "pacote-disponibilizado", revision=revision, destination=destination,
                           agent=agent, files=changed, mode="pasta-configurada" if permission["folder"] else "local")
            except (ValueError, OSError) as exc:
                error = str(exc)
                db.execute("UPDATE DELIVERIES SET status=?,updated=? WHERE revision=? AND epoch=?",
                           ("conflict" if isinstance(exc, ValueError) else "unavailable",
                            now(), revision, permission["epoch"]))
                self.event(db, "falha-sincronizacao", revision=revision, destination=destination, agent=agent,
                           reason=error)
        require(error is None, error)
        if output is None:
            output = safe(self.directory(project), "OUTBOX", agent, destination, revision)
        return {"revision": revision, "sha256": sha256, "files_updated": changed, "folder": str(output),
                "mode": "pasta-configurada" if permission["folder"] else "preparacao-local"}

    def released(self, db, project, agent, destination, revision, permission):
        meta, _ = self.package(db, project, agent, destination, revision, permission)
        row = db.execute("SELECT status FROM DELIVERIES WHERE revision=? AND epoch=?",
                         (revision, permission["epoch"])).fetchone()
        require(row is not None and row["status"] == "released", "Origem sem disponibilização autorizada")
        require(meta["canonical_revision"] == snapshot(self.memory, project)[0],
                "Conflito de revisão. Obtenha o pacote atual e reconcilie o handoff")
        return meta["canonical_revision"]

    def decisions(self, project, obj):
        if not obj["authorized_decisions"]:
            return
        self.memory.refresh(project=project)
        with self.memory.db() as db:
            for item in obj["authorized_decisions"]:
                path = item["authorization"]
                meta, body, _ = parse(source_data(self.memory, project, path))
                rows = self.memory.rows(db, {"id": project}, source=f"01-Projetos/{project}/{path}",
                                        limit=1, current=True, category="decisoria")
                require(rows and rows[0]["kind"] == "decisao-aprovada" and
                        meta.get("subject") == item["subject"] and item["decision"] in body.splitlines(),
                        "A decisão declarada exige texto e assunto de uma decisão canônica aprovada e vigente")

    def receive(self, project, agent, destination, path):
        classification = self.project(project)["classification"]
        self.pair(agent, destination)
        path = safe(Path(path).absolute())
        require(path.is_file(), "Informe um arquivo de handoff local")
        with path.open("rb") as stream:
            raw = stream.read(MAX_HANDOFF + 1)
        raw_safe = len(raw) <= MAX_HANDOFF and text_is_safe(raw.decode("utf-8-sig", errors="replace"))
        with self.db(project) as db:
            route = json_bytes({"agent": agent, "destination": destination})
            receipt = digest(route + raw)
            stored, obj, epoch = None, None, None
            try:
                permission = self.grant(db, project, agent, destination)
                epoch = permission["epoch"]
                obj = read_handoff(raw, project, agent, permission["sources"], classification)
                payload = json_bytes(obj)
                receipt = digest(route + payload)
                prior = db.execute("SELECT * FROM INBOX WHERE receipt=?", (receipt,)).fetchone()
                if prior is not None:
                    return self.duplicate(db, prior, agent, destination)
                conflict = db.execute("SELECT 1 FROM INBOX WHERE handoff_id=? AND status<>'quarantine'",
                                      (obj["id"],)).fetchone()
                require(conflict is None, "Mesmo identificador recebido com conteúdo divergente")
                self.released(db, project, agent, destination, obj["source_revision"], permission)
                self.decisions(project, obj)
                require(len(handoff_note(obj, "A" * 1000)) <= 16000, "Handoff acima do limite de registro canônico")
                status, reason, stored = "pending", None, payload.decode()
            except (ValueError, OSError, RecursionError) as exc:
                status = "quarantine"
                reason = ("Arquivo malformado ou codificação inválida" if isinstance(exc, (
                    UnicodeError, json.JSONDecodeError, RecursionError)) else str(exc))
            prior = db.execute("SELECT * FROM INBOX WHERE receipt=?", (receipt,)).fetchone()
            if prior is not None:
                return self.duplicate(db, prior, agent, destination)
            db.execute(
                "INSERT INTO INBOX(receipt,agent,destination,epoch,handoff_id,revision,status,reason,updated,raw,payload) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (receipt, agent, destination, epoch, obj and obj["id"], obj and obj["source_revision"], status,
                 reason, now(), raw if raw_safe else None, stored),
            )
            self.event(db, "handoff-recebido" if status == "pending" else "handoff-quarentena",
                       receipt=receipt, agent=agent, destination=destination, reason=reason)
        return {"receipt": receipt, "status": status, "reason": reason}

    def duplicate(self, db, row, agent, destination):
        require(row["agent"] == agent and row["destination"] == destination,
                "Handoff repetido de outro destino. Use a origem original")
        self.event(db, "handoff-duplicado", receipt=row["receipt"], agent=agent, destination=destination)
        return {"receipt": row["receipt"], "status": row["status"], "reason": row["reason"], "reused": True}

    def record_for(self, project, reference):
        base = self.memory.at("01-Projetos", project, "TRANSFERENCIAS")
        for path in sorted(base.glob("*.md")):
            if SKIP.search(path.name):
                continue
            data = read(self.memory.at(*path.relative_to(self.memory.root).parts))
            meta, _, _ = parse(data)
            if meta.get("source") == reference and "bridge-handoff" in meta.get("tags", []):
                return {"id": meta["id"], "sha256": digest(data),
                        "source": path.relative_to(self.memory.root).as_posix(), "reused": True}
        return None

    def validate(self, project, receipt, action="inspect", review_note=None):
        self.project(project)
        self.checksum(receipt)
        with self.db(project) as db:
            row = db.execute("SELECT * FROM INBOX WHERE receipt=?", (receipt,)).fetchone()
            require(row is not None, "Recibo não encontrado neste projeto")
            if action == "inspect":
                return {"receipt": receipt, "status": row["status"], "reason": row["reason"],
                        "payload": json.loads(row["payload"]) if row["payload"] else None,
                        "canonical": json.loads(row["canonical"]) if row["canonical"] else None}
            review_note = field(review_note, 1000)
            if action == "reject":
                require(row["status"] == "pending", "Somente um handoff pendente pode ser recusado")
                self.quarantine(db, receipt, review_note)
                return {"receipt": receipt, "status": "quarantine", "reason": review_note}
            require(action == "accept" and row["status"] in ("pending", "accepting", "accepted"),
                    "O handoff não está disponível para aprovação")
            if row["status"] == "accepted":
                return {"receipt": receipt, "status": "accepted", "canonical": json.loads(row["canonical"])}
            if row["status"] == "accepting":
                require(row["review_note"] == review_note, "Retome com a mesma nota de revisão local")
            else:
                db.execute("UPDATE INBOX SET status='accepting',review_note=?,updated=? WHERE receipt=?",
                           (review_note, now(), receipt))
                self.event(db, "aceite-solicitado", receipt=receipt, review_note=review_note)

        with self.db(project) as db:
            reference = f"{PROTOCOL} · recibo {receipt} · origem {row['revision']}"
            canonical = self.record_for(project, reference)
            if canonical is None:
                try:
                    obj = json.loads(row["payload"])
                    permission = self.grant(db, project, row["agent"], row["destination"])
                    require(row["epoch"] == permission["epoch"], "Autorização da revisão revogada ou substituída")
                    revision = self.released(db, project, row["agent"], row["destination"], row["revision"], permission)
                    self.decisions(project, obj)

                    def check_revision():
                        require(snapshot(self.memory, project)[0] == revision,
                                "Conflito de revisão durante o aceite. Reconcilie em um novo handoff")

                    canonical = self.memory.record(
                        "TRANSFERENCIAS", project, f"Handoff online revisado · {row['agent']}",
                        handoff_note(obj, review_note), tags=["bridge-handoff"], reference=reference,
                        deduplicate=True, before_write=check_revision,
                    )
                except ValueError as exc:
                    self.quarantine(db, receipt, str(exc))
                    return {"receipt": receipt, "status": "quarantine", "reason": str(exc)}
            db.execute("UPDATE INBOX SET status='accepted',canonical=?,updated=? WHERE receipt=?",
                       (json.dumps(canonical), now(), receipt))
            self.event(db, "handoff-incorporado", receipt=receipt, canonical=canonical)
            return {"receipt": receipt, "status": "accepted", "canonical": canonical}

    def quarantine(self, db, receipt, reason):
        db.execute("UPDATE INBOX SET status='quarantine',reason=?,updated=? WHERE receipt=?", (reason, now(), receipt))
        self.event(db, "handoff-quarentena", receipt=receipt, reason=reason)

    def summary(self, project):
        p = self.project(project)
        result = {"project": project, "local_agents": p["agents"], "classification": p["classification"],
                  "grants": [], "exports": [], "sync": [], "inbox": {}}
        if not safe(self.directory(project), "AUDIT.sqlite3").is_file():
            return result
        with self.db(project) as db:
            for row in db.execute("SELECT * FROM GRANTS ORDER BY agent,destination"):
                permission = json.loads(row["permission"])
                result["grants"].append({"agent": row["agent"], "destination": row["destination"],
                                         "max_level": permission["max_level"], "sources": len(permission["sources"]),
                                         "active": not p.get("archived") and (
                                             p["classification"] == "publica" or
                                             p["classification"] == "pessoal" and bool(permission.get("personal_ack"))),
                                         "selectors": permission.get("selectors"),
                                         "mode": "pasta-configurada" if permission["folder"] else "local"})
            result["exports"] = [json.loads(row["metadata"]) for row in db.execute(
                "SELECT m.metadata FROM MANIFEST m JOIN GRANTS g ON m.epoch=json_extract(g.permission,'$.epoch') "
                "WHERE m.rowid IN (SELECT MAX(rowid) FROM MANIFEST GROUP BY epoch,"
                "json_extract(metadata,'$.level'),json_extract(metadata,'$.format')) ORDER BY m.rowid DESC")]
            result["sync"] = [dict(row) for row in db.execute(
                "SELECT agent,destination,slot,status,revision,updated FROM DELIVERIES "
                "WHERE rowid IN (SELECT MAX(rowid) FROM DELIVERIES GROUP BY agent,destination,slot) "
                "ORDER BY updated DESC")]
            result["inbox"] = dict(db.execute("SELECT status,COUNT(*) FROM INBOX GROUP BY status").fetchall())
        return result

    def report(self, project, command, limit):
        self.project(project)
        with self.db(project) as db:
            if command == "conflicts":
                rows = db.execute("SELECT * FROM QUARANTINE ORDER BY updated DESC LIMIT ?", (limit,))
            elif command == "inbox":
                rows = db.execute("SELECT receipt,agent,destination,revision,status,updated FROM INBOX "
                                  "WHERE status IN ('pending','accepting') ORDER BY updated DESC LIMIT ?", (limit,))
            else:
                rows = db.execute("SELECT * FROM AUDIT ORDER BY seq DESC LIMIT ?", (limit,))
            items = [dict(row) for row in rows]
            for item in items:
                if "details" in item:
                    item["details"] = json.loads(item["details"])
        return items

    def dashboard(self):
        output = ["# Memory Bridge", "", "Atualização manual pelo comando `memory bridge dashboard`.", ""]
        for project in self.memory.projects():
            if project["classification"] not in SHAREABLE:
                continue  # projetos internos dividem o cofre, mas nunca aparecem em canais externos
            state = self.summary(project["id"])
            output.extend((f"## {project['id']}", "",
                           f"- Agentes locais · {', '.join(state['local_agents'])}"))
            if not state["grants"]:
                output.append("- Destinos externos · sem autorização")
            for grant in state["grants"]:
                status = "autorizado" if grant["active"] else "inativo"
                output.append(f"- {grant['agent']} / {grant['destination']} · {status} · {grant['mode']} · "
                              f"{grant['sources']} fonte(s) · nível máximo {grant['max_level']}")
            for item in state["exports"]:
                output.append(f"- Exportação · {item['destination']} · nível {item['level']} · {item['updated']} · "
                              f"revisão `{item['revision']}`")
            for item in state["sync"]:
                output.append(f"- Sincronização · {item['destination']} · {item['slot']} · {item['status']} · "
                              f"{item['updated']}")
            inbox = state["inbox"]
            pending = inbox.get("pending", 0) + inbox.get("accepting", 0)
            conflicts = inbox.get("quarantine", 0) + sum(item["status"] == "conflict" for item in state["sync"])
            output.extend((f"- Handoffs recebidos · {sum(inbox.values())} · pendentes · {pending} · "
                           f"conflitos e quarentena · {conflicts}", ""))
        panel = self.memory.at("00-Sistema", "MEMORY-BRIDGE-PAINEL.md")
        atomic(panel, ("\n".join(output) + "\n").encode())
        return {"file": str(panel)}
