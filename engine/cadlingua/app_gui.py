from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .runtime import configure_logging, output_path_for, prepare_config, translate_file


LANGS = ("DE", "EN-GB", "EN-US", "FR", "IT", "PT-PT", "NL", "PL", "ES")


class CADlinguaApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("CADlingua DWG/DXF 4.7.5")
        self.geometry("860x620")
        self.minsize(760, 540)

        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker: threading.Thread | None = None

        self.input_var = tk.StringVar()
        self.output_dir_var = tk.StringVar(value=str(Path.cwd() / "output"))
        self.api_key_var = tk.StringVar()
        self.source_var = tk.StringVar(value="auto")
        self.target_var = tk.StringVar(value="DE")
        self.glossaries_var = tk.BooleanVar(value=True)
        self.clear_proxy_var = tk.BooleanVar(value=True)

        self._build_ui()
        self.after(150, self._drain_events)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        header = ttk.Frame(self, padding=(18, 16, 18, 8))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="DWG/DXF multilanguage translator", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, sticky="w"
        )

        form = ttk.Frame(self, padding=(18, 8, 18, 8))
        form.grid(row=1, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Input").grid(row=0, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.input_var).grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(form, text="Browse", command=self._choose_input).grid(row=0, column=2, pady=5)

        ttk.Label(form, text="Output folder").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.output_dir_var).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(form, text="Browse", command=self._choose_output_dir).grid(row=1, column=2, pady=5)

        ttk.Label(form, text="DeepL key").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.api_key_var, show="*").grid(row=2, column=1, sticky="ew", padx=8, pady=5)
        ttk.Label(form, text="or DEEPL_API_KEY env").grid(row=2, column=2, sticky="w", pady=5)

        row = ttk.Frame(form)
        row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        row.columnconfigure(5, weight=1)
        ttk.Label(row, text="Source").grid(row=0, column=0, sticky="w")
        ttk.Combobox(row, width=10, textvariable=self.source_var, values=("auto",) + LANGS, state="readonly").grid(
            row=0, column=1, padx=(8, 18)
        )
        ttk.Label(row, text="Target").grid(row=0, column=2, sticky="w")
        ttk.Combobox(row, width=10, textvariable=self.target_var, values=LANGS, state="readonly").grid(
            row=0, column=3, padx=(8, 18)
        )
        ttk.Checkbutton(row, text="DeepL glossaries", variable=self.glossaries_var).grid(row=0, column=4, padx=(0, 18))
        ttk.Checkbutton(row, text="Clear proxy env", variable=self.clear_proxy_var).grid(row=0, column=5, sticky="w")

        actions = ttk.Frame(self, padding=(18, 6, 18, 10))
        actions.grid(row=2, column=0, sticky="ew")
        self.run_button = ttk.Button(actions, text="Translate", command=self._start_translation)
        self.run_button.grid(row=0, column=0, sticky="w")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(actions, textvariable=self.status_var).grid(row=0, column=1, sticky="w", padx=14)

        log_frame = ttk.Frame(self, padding=(18, 0, 18, 18))
        log_frame.grid(row=3, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=18, wrap="word")
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)

    def _choose_input(self) -> None:
        path = filedialog.askopenfilename(
            title="Select DWG/DXF",
            filetypes=(("CAD drawings", "*.dxf *.dwg"), ("DXF", "*.dxf"), ("DWG", "*.dwg"), ("All files", "*.*")),
        )
        if path:
            self.input_var.set(path)

    def _choose_output_dir(self) -> None:
        path = filedialog.askdirectory(title="Select output folder")
        if path:
            self.output_dir_var.set(path)

    def _append_log(self, text: str) -> None:
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")

    def _start_translation(self) -> None:
        input_path = Path(self.input_var.get().strip())
        if not input_path.exists():
            messagebox.showerror("CADlingua", "Input DWG/DXF file not found.")
            return

        self.run_button.configure(state="disabled")
        self.status_var.set("Translating...")
        self._append_log(f"Input: {input_path}")
        self.worker = threading.Thread(target=self._run_translation, args=(input_path,), daemon=True)
        self.worker.start()

    def _run_translation(self, input_path: Path) -> None:
        try:
            configure_logging()
            config = prepare_config(
                api_key=self.api_key_var.get().strip() or None,
                source_lang=self.source_var.get(),
                target_lang=self.target_var.get(),
                use_glossaries=self.glossaries_var.get(),
                clear_proxy=self.clear_proxy_var.get(),
            )
            output_path = output_path_for(input_path, self.output_dir_var.get().strip(), config["target_lang"])
            self.events.put(("log", f"Output: {output_path}"))
            summary = translate_file(input_path, output_path, config)
            self.events.put(("done", f"Done: {summary['translated_count']} translated, {summary['skipped_count']} preserved"))
            self.events.put(("log", f"Written: {summary['output']}"))
        except Exception as exc:
            self.events.put(("error", str(exc)))

    def _drain_events(self) -> None:
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == "log":
                    self._append_log(text)
                elif kind == "done":
                    self._append_log(text)
                    self.status_var.set("Ready")
                    self.run_button.configure(state="normal")
                    messagebox.showinfo("CADlingua", text)
                elif kind == "error":
                    self._append_log(f"ERROR: {text}")
                    self.status_var.set("Error")
                    self.run_button.configure(state="normal")
                    messagebox.showerror("CADlingua", text)
        except queue.Empty:
            pass
        self.after(150, self._drain_events)


def main() -> None:
    app = CADlinguaApp()
    app.mainloop()


if __name__ == "__main__":
    main()

