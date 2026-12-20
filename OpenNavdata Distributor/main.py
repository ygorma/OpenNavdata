import json
import os
from tempfile import NamedTemporaryFile
from pathlib import Path
import re
from queue import Queue, Empty
from threading import Thread
from tkinter import filedialog

import customtkinter as ctk

import ond
import xplane
import gns430

LEGACY_CONFIG = ond.ROOT / "config.json"
CONFIG = Path(os.getenv("APPDATA") or Path.home() / ".config") / "OpenNavdata" / "config.json"
FORMATS = {"X-Plane 11.50+": xplane.export, gns430.NAME: gns430.export}
DEFAULT = Path(r"D:\SteamLibrary\steamapps\common\X-Plane 11\Custom Data")
ctk.set_appearance_mode("dark")


def local_cycle(folder, format_name=None):
    if not folder:
        return None
    try:
        data = json.loads((Path(folder) / "cycle.json").read_bytes())
        value = str(data["cycle"]).strip()
        if format_name and data.get("name") and (
                (format_name == gns430.NAME) != ("GNS430" in str(data["name"]))):
            return None
        if data.get("name") == "OpenNavdata Brasil (user_fix.dat e user_nav.dat)":
            return None
        return value if re.fullmatch(r"[0-9]{2}(0[1-9]|1[0-3])", value) else "Inválido"
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, KeyError, OSError):
        return "Inválido"


def destinations(saved):
    if isinstance(saved, dict):
        saved = list(saved.items())
    if not isinstance(saved, list):
        return []
    return [(item[0], item[1]) for item in saved if isinstance(item, (list, tuple))
            and len(item) == 2 and isinstance(item[0], str)
            and item[0] in FORMATS and isinstance(item[1], str)]


def save_destinations(rows):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=CONFIG.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf8")
        path.replace(CONFIG)
    finally:
        path.unlink(missing_ok=True)


def load_destinations():
    try:
        return destinations(json.loads(CONFIG.read_bytes()))
    except FileNotFoundError:
        pass
    try:
        rows = destinations(json.loads(LEGACY_CONFIG.read_bytes()))
    except FileNotFoundError:
        rows = [(next(iter(FORMATS)), str(DEFAULT) if DEFAULT.exists() else "")]
    try:
        save_destinations(rows)
    except OSError:
        pass  # A configuração anterior continua disponível para a próxima abertura.
    return rows


def update_targets(targets, start, database, *, force=False):
    pending = {(name, Path(folder)): folder for name, folder in targets
               if folder and (force or local_cycle(folder, name) != ond.cycle(start))}
    if not pending:
        return "done", "Todos os destinos estão atualizados."
    failures = []
    results = []
    for (name, _), folder in pending.items():
        try:
            results.append(FORMATS[name](database, start, folder))
        except Exception as exc:
            failures.append(f"{folder} — {exc}")
    if failures:
        return "error", f"Concluídos: {len(results)}. Falhas: {len(failures)}. {failures[0]}"
    return "done", "Destinos de exportação atualizados!"


def load_base(events):
    base = ond.cached()
    events.put(("cycle", base[0]))
    events.put(("ready", base))
    events.put(("done", "Base local atualizada."))


class DestinationList(ctk.CTkScrollableFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent", height=100)
        self._scrollbar.grid_remove()
        self._parent_canvas.configure(yscrollcommand=self._update_scrollbar)

    def _update_scrollbar(self, first, last):
        self._scrollbar.set(float(first), float(last))
        overflow = float(first) > 0 or float(last) < 1
        if overflow and not self._scrollbar.winfo_manager():
            self._scrollbar.grid()
        elif not overflow and self._scrollbar.winfo_manager():
            self._scrollbar.grid_remove()


class Manager(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("OpenNavdata Distributor   •   Gerenciador de navegação")
        self.geometry("960x530")
        self.minsize(830, 490)
        self.configure(fg_color="#0d192b")
        self.events = Queue()
        self.buttons = []
        self.rows = []
        self.current_cycle = None
        self.base = None
        try:
            initial = load_destinations()
        except (OSError, ValueError):
            initial = []
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=34, pady=(30, 24))
        ctk.CTkLabel(top, text="OpenNavdata", font=("Segoe UI", 30, "bold")).pack(side="left")
        self.airac = ctk.CTkLabel(top, text="AIRAC   —", text_color="#61e2ce", font=("Segoe UI", 19, "bold"))
        self.airac.pack(side="right")
        self.period = ctk.CTkLabel(self, text="Brasil   /   OpenNavdata", text_color="#a9c3df")
        self.period.pack(anchor="w", padx=36)
        panel = ctk.CTkFrame(self, fg_color="#192c44", corner_radius=14)
        panel.pack(fill="both", expand=True, padx=32, pady=18)
        heading = ctk.CTkFrame(panel, fg_color="transparent")
        heading.pack(fill="x", padx=18, pady=10)
        ctk.CTkLabel(heading, text="Destinos de exportação", font=("Segoe UI", 19, "bold")).pack(side="left")
        self.button(heading, "+", self.add_row, True, 38)
        self.listing = DestinationList(panel)
        self.listing.pack(fill="both", expand=True, padx=12)
        self.bar = ctk.CTkProgressBar(self, mode="determinate", height=4, progress_color="#61e2ce")
        self.bar.pack(fill="x", padx=34)
        self.bar.set(0)
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=32, pady=16)
        self.update_all = self.button(bottom, "Atualizar tudo", lambda: self.run(self.rows), True)
        self.button(bottom, "Verificar ciclo", self.run)
        self.status = ctk.CTkLabel(bottom, text="", wraplength=485, justify="left")
        self.status.pack(side="left")
        for name, folder in initial:
            self.add_row(name, folder)
        self.refresh_rows()

    def add_row(self, name=None, folder=""):
        row = ctk.CTkFrame(self.listing, fg_color="#223b57")
        row.pack(fill="x", pady=4)
        row.format_menu = ctk.CTkOptionMenu(row, values=list(FORMATS), width=150, height=34,
                                            dynamic_resizing=False, fg_color="#305679", command=lambda _: self.save())
        row.format_menu.set(name or next(iter(FORMATS)))
        row.format_menu.pack(side="left", padx=8)
        self.buttons.append(row.format_menu)
        row.path = ctk.StringVar(value=folder)
        row.remove = self.button(row, "×", lambda: self.remove_row(row), width=30)
        row.restore = self.button(row, "Restaurar", lambda: self.run(restore_folder=row.path.get()), width=86)
        row.action = self.button(row, "Instalar", lambda: self.run([row], force=row.matched), True, width=148)
        row.cycle_label = ctk.CTkLabel(row, text="", text_color="#bbcee4")
        row.cycle_label.pack(side="right", padx=4)
        row.choose = self.button(row, "Escolher pasta", lambda: self.choose(row.path))
        ctk.CTkEntry(row, textvariable=row.path, height=34, state="readonly").pack(
            side="left", fill="x", expand=True, pady=12)
        self.rows.append(row)
        if name is None:
            self.save()
            self.after_idle(lambda: self.listing._parent_canvas.yview_moveto(1))

    def remove_row(self, row):
        self.rows.remove(row)
        for control in (row.remove, row.restore, row.action, row.choose, row.format_menu):
            self.buttons.remove(control)
        row.destroy()
        self.save()

    def refresh_rows(self):
        pending = False
        for row in self.rows:
            folder = row.path.get()
            local = local_cycle(folder, row.format_menu.get())
            row.restore.configure(state="normal" if xplane.backup_files(folder) else "disabled")
            matched = local is not None and local == self.current_cycle
            pending |= bool(folder) and not matched
            row.cycle_label.configure(text=f"Ciclo {local or '—'}")
            row.matched = matched
            row.action.configure(text="Forçar Atualização" if matched else "Instalar" if local is None else "Atualizar",
                                 state="normal")
        self.update_all.configure(state="normal" if pending else "disabled")

    def button(self, parent, title, action, accent=False, width=116):
        btn = ctk.CTkButton(parent, text=title, command=action, height=34, width=width,
                            fg_color="#087d74" if accent else "#305679")
        btn.pack(side="right", padx=5)
        self.buttons.append(btn)
        return btn

    def choose(self, path):
        folder = filedialog.askdirectory(initialdir=path.get(), mustexist=True, title="Selecionar pasta de destino")
        if folder:
            path.set(folder)
            self.save()

    def save(self):
        self.refresh_rows()
        try:
            data = [(row.format_menu.get(), row.path.get()) for row in self.rows]
            save_destinations(data)
        except OSError:
            self.status.configure(text="Não foi possível salvar os destinos para a próxima sessão.")

    def run(self, rows=None, restore_folder=None, *, force=False):
        targets = [(r.format_menu.get(), r.path.get()) for r in rows or [] if r.path.get()]
        if rows is not None and not targets:
            self.status.configure(text="Escolha uma pasta de destino.")
            return
        base = self.base if targets and ond.active(self.base) else None
        if targets and not base:
            self.status.configure(text="Verifique o ciclo para preparar a base local antes de exportar.")
            return
        for btn in self.buttons:
            btn.configure(state="disabled")
        self.bar.configure(mode="indeterminate")
        self.bar.start()
        if not base and not restore_folder:
            self.base = None
            self.current_cycle = None
            self.airac.configure(text="AIRAC   —")
            self.period.configure(text="Brasil   /   OpenNavdata")
        self.status.configure(text="Restaurando arquivos…" if restore_folder else
                              "Exportando da base local…" if base else "Verificando a base local…")

        def work():
            try:
                if restore_folder:
                    self.events.put(("done", xplane.restore(restore_folder)))
                elif base:
                    self.events.put(update_targets(targets, *base, force=force))
                else:
                    load_base(self.events)
            except Exception as exc:
                self.events.put(("error", str(exc)))

        Thread(target=work, daemon=True).start()
        self.after(100, self.poll)

    def poll(self):
        try:
            event, value = self.events.get_nowait()
        except Empty:
            self.after(100, self.poll)
            return
        if event == "status":
            self.status.configure(text=value)
            self.after(100, self.poll)
            return
        if event == "ready":
            self.base = value
            self.status.configure(text="Base local pronta.")
            self.after(100, self.poll)
            return
        if event == "cycle":
            self.current_cycle = ond.cycle(value)
            self.airac.configure(text=f"AIRAC   {ond.cycle(value)}")
            end = value + ond.timedelta(days=27)
            self.period.configure(text=f"Brasil   /   OpenNavdata      •      Vigência de {value:%d/%m/%Y} a {end:%d/%m/%Y} UTC")
            self.status.configure(text="Preparando dados do Brasil…")
            self.after(100, self.poll)
            return
        self.status.configure(text=value, text_color="#ffb591" if event == "error" else "#61e2ce")
        self.bar.stop()
        self.bar.configure(mode="determinate")
        self.bar.set(1 if event == "done" else 0)
        for btn in self.buttons:
            btn.configure(state="normal")
        self.refresh_rows()


if __name__ == "__main__":
    app = Manager()
    app.after(100, app.run)
    app.mainloop()
