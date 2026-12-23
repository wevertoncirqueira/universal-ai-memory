"""Operações administrativas da Memory Bridge na CLI existente."""
from pathlib import Path

from bridge import Bridge, DESTINATIONS, EXTENSIONS
from core import require


def add_bridge(commands):
    group = commands.add_parser("bridge", help="Exportações autorizadas e handoffs online")
    actions = group.add_subparsers(dest="bridge_action", required=True)
    routes = ("authorize", "renew", "revoke", "export", "import", "sync")
    reports = ("audit", "conflicts", "inbox")
    for action in (*routes, *reports, "validate", "status", "dashboard"):
        cmd = actions.add_parser(action)
        if action != "dashboard":
            cmd.add_argument("--project", required=True)
        if action in routes:
            cmd.add_argument("--agent", dest="bridge_agent", required=True)
            cmd.add_argument("--destination", choices=DESTINATIONS, required=True)
        if action in reports:
            cmd.add_argument("--limit", type=int, default=30)
        if action == "authorize":
            cmd.add_argument("--source", action="append", default=[])
            cmd.add_argument("--select", action="append", default=[],
                             help="Seletor renovável: ARQUIVO.md ou PASTA/*:N (os N mais recentes)")
            cmd.add_argument("--allow-personal", action="store_true",
                             help="Autoriza expressamente o compartilhamento de um projeto pessoal")
            cmd.add_argument("--max-level", type=int, choices=range(1, 5), default=1)
            cmd.add_argument("--folder", type=Path)
        if action == "export":
            cmd.add_argument("--level", type=int, choices=range(1, 5), default=1)
            cmd.add_argument("--query", default="")
            cmd.add_argument("--format", choices=EXTENSIONS, default="markdown")
        if action == "import":
            cmd.add_argument("--file", type=Path, required=True)
        if action == "sync":
            cmd.add_argument("--revision", required=True)
            cmd.add_argument("--sha256", required=True)
        if action == "validate":
            cmd.add_argument("--receipt", required=True)
            choice = cmd.add_mutually_exclusive_group()
            choice.add_argument("--accept", action="store_const", const="accept", dest="review_action")
            choice.add_argument("--reject", action="store_const", const="reject", dest="review_action")
            cmd.set_defaults(review_action="inspect")
            cmd.add_argument("--review-note")


def run_bridge(memory, args):
    bridge = Bridge(memory)
    action = args.bridge_action
    if action == "dashboard":
        return bridge.dashboard()
    project = args.project
    if action == "status":
        return bridge.summary(project)
    if action in ("audit", "conflicts", "inbox"):
        require(1 <= args.limit <= 500, "Limite entre 1 e 500")
        return bridge.report(project, action, args.limit)
    if action == "validate":
        return bridge.validate(project, args.receipt, args.review_action, args.review_note)
    route = (project, args.bridge_agent, args.destination)
    if action == "authorize":
        return bridge.authorize(*route, args.source, args.max_level, args.folder,
                                args.allow_personal, args.select or None)
    if action == "renew":
        return bridge.renew(*route)
    if action == "revoke":
        return bridge.revoke(*route)
    if action == "export":
        return bridge.export(*route, args.level, args.query, args.format)
    if action == "sync":
        return bridge.sync(*route, args.revision, args.sha256)
    return bridge.receive(*route, args.file)
