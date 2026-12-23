"""Regressão do timeout dos hooks (plano-20261207-hook-obsidian).

Garante que a varredura Git de todos os repositórios (sincronia.sync, 6-9 s) nunca roda no caminho síncrono dos
hooks SessionStart/Stop/PreCompact/SessionEnd, que ela continua sendo disparada em segundo plano (central ou, sem
central configurada, processo destacado) e que a checagem de trava da central não depende de tasklist.
Usa diretórios temporários e simulações; não consome tokens de IA nem altera o cofre.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import central  # noqa: E402
import session_hook  # noqa: E402
import sincronia  # noqa: E402

RESULTS = []
LIMIT = 10.0  # limite configurado pelo Codex para SessionStart/Stop/PreCompact


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


class FakeHub:
    def __init__(self, local):
        self.local = Path(local)


def main():
    calls = {"sync": 0}

    def slow_sync(*_a, **_k):  # simula a varredura Git pesada
        calls["sync"] += 1
        time.sleep(LIMIT)

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sincronia, "sync", slow_sync):
        local = Path(tmp)
        hub = FakeHub(local)
        # 1. Com central configurada: só dispara a central, nunca sincroniza em linha.
        (local / "central-config.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(central, "spawn", return_value=True) as spawn, \
                mock.patch.object(subprocess, "Popen") as popen:
            start = time.perf_counter()
            mode = session_hook.background_refresh(hub)
            took = time.perf_counter() - start
        check("R1 com central: delega à central", mode == "central" and spawn.call_count == 1, mode)
        check("R2 com central: sem sincronia em linha nem processo extra",
              calls["sync"] == 0 and popen.call_count == 0, str(calls))
        check("R3 com central: retorno imediato (< 1 s)", took < 1, f"{took:.3f}s")
        # 2. Sem central: sincronia roda em processo destacado, não em linha.
        (local / "central-config.json").unlink()
        with mock.patch.object(subprocess, "Popen") as popen:
            mode = session_hook.background_refresh(hub)
        args = popen.call_args[0][0] if popen.call_args else []
        check("R4 sem central: processo destacado de sincronia.py",
              mode == "sincronia" and any(str(a).endswith("sincronia.py") for a in args), str(args))
        check("R5 sem central: nenhuma sincronia em linha", calls["sync"] == 0, str(calls))
        # 3. Falha ao disparar nunca derruba o hook.
        (local / "central-config.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(central, "spawn", side_effect=OSError("queda")):
            check("R6 falha no disparo não propaga", session_hook.background_refresh(hub) is None)
        # 4. run(): nenhum evento de sessão chama sincronia.sync em linha.
        for event in ("SessionStart", "Stop", "PreCompact", "SessionEnd"):
            with mock.patch.object(session_hook, "background_refresh") as bg:
                bg.return_value = "central"
                fake = mock.MagicMock()
                fake.route.side_effect = KeyError("sem cadastro")  # encerra após o disparo
                with mock.patch.object(session_hook.Hub, "wrap", return_value=fake):
                    try:
                        session_hook.run(fake, {"hook_event_name": event, "cwd": str(local)})
                    except KeyError:
                        pass
            expected = event in ("SessionStart", "Stop")
            check(f"R7 {event}: disparo em segundo plano={expected}, sincronia em linha=0",
                  bg.call_count == (1 if expected else 0) and calls["sync"] == 0, f"bg={bg.call_count}")
    # 5. Trava da central: verificação de processo vivo sem tasklist.
    with mock.patch.object(subprocess, "run", side_effect=AssertionError("tasklist chamado")):
        start = time.perf_counter()
        alive_self = central._alive(os.getpid())
        took = time.perf_counter() - start
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
        alive_child = central._alive(child.pid)
        child.wait()
        dead_child = central._alive(child.pid)
    check("R8 _alive: processo atual vivo, rápido e sem tasklist", alive_self and took < 0.2, f"{took:.4f}s")
    check("R9 _alive: filho vivo e depois encerrado", alive_child and not dead_child)
    check("R10 _alive: PID inexistente", not central._alive(4_000_000))
    # 6. Trava viva de outra execução: spawn só marca o gatilho (a execução viva relê ao terminar).
    with tempfile.TemporaryDirectory() as tmp:
        p = central.paths(tmp)
        p["config"].write_text("{}", encoding="utf-8")
        p["lock"].parent.mkdir(parents=True, exist_ok=True)
        p["lock"].write_text(f"{os.getpid()} {time.time()}", encoding="ascii")
        with mock.patch.object(subprocess, "Popen") as popen:
            started = central.spawn(tmp)
        check("R11 concorrência: com trava viva não inicia outra central e marca o gatilho",
              started is False and popen.call_count == 0 and p["trigger"].is_file())
        p["lock"].write_text(f"4000000 {time.time()}", encoding="ascii")  # dono morto (queda)
        with mock.patch.object(subprocess, "Popen") as popen:
            started = central.spawn(tmp)
        check("R12 queda: trava de processo morto é ignorada e a central reinicia", started and popen.call_count == 1)
        args, kwargs = popen.call_args
        flags = kwargs.get("creationflags", 0)
        check("R13 central disparada com atraso e prioridade abaixo do normal (não disputa com o SessionEnd)",
              "--atraso" in args[0] and float(args[0][args[0].index("--atraso") + 1]) >= 3
              and (os.name != "nt" or flags & 0x00004000), f"{args[0][-2:]} flags={flags:#x}")
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(time, "sleep") as sleep:
        central.paths(tmp)["config"].write_text('{"x": 1}', encoding="utf-8")
        with mock.patch.dict(sys.modules, {"roots": mock.MagicMock(Hub=mock.MagicMock(side_effect=RuntimeError("fim")))}):
            try:
                central.main(tmp, 4)
            except RuntimeError:
                pass
        check("R14 central espera o atraso antes da varredura e libera a trava",
              sleep.call_args and sleep.call_args[0][0] == 4 and not central.paths(tmp)["lock"].exists())
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(("OK   " if ok else "FALHA") + f" {name}" + (f" ({detail})" if detail and not ok else ""))
    print(json.dumps({"total": len(RESULTS), "falhas": len(failed)}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
