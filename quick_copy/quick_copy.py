#!/usr/bin/env python3

import os
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

MIN_BUTTON_WIDTH = 150
BUTTON_PAD_X = 4
BUTTON_PAD_Y = 4
POLL_INTERVAL_MS = 1000

# Two buttons that always appear on startup with fixed multi-line or single-line text
PINNED_SNIPPETS: list[tuple[str, str]] = [
    (
        "Copy Snippet 1",
        "First fixed block of text.\nLine two of snippet 1.",
    ),
    (
        "Copy Snippet 2",
        "Second fixed block of text.\nLine two of snippet 2.",
    ),
]


def copy_to_clipboard(root: tk.Tk, text: str) -> str:
    """Copy text using Tk clipboard, with Wayland/X11 CLI fallbacks."""
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update()

    first_line = text.splitlines()[0] if text else ""
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy"], input=text.encode("utf-8"), check=False)
        return f"Copied (wl-copy): {first_line}"
    if shutil.which("xclip"):
        subprocess.run(
            ["xclip", "-selection", "clipboard"],
            input=text.encode("utf-8"),
            check=False,
        )
        return f"Copied (xclip): {first_line}"
    if shutil.which("xsel"):
        subprocess.run(["xsel", "--clipboard", "--input"], input=text.encode("utf-8"), check=False)
        return f"Copied (xsel): {first_line}"

    return f"Copied: {first_line}"


def load_names(file_path: Path) -> tuple[list[str], tuple[int, int]]:
    stat = file_path.stat()
    sig = (stat.st_mtime_ns, stat.st_size)
    content = file_path.read_text(encoding="utf-8")
    names = [line.strip() for line in content.splitlines() if line.strip()]
    return names, sig


def partition_new_names(
    raw_text: str, existing_names: list[str]
) -> tuple[list[str], list[str]]:
    """Split input lines into unique new names and duplicates (case-insensitive)."""
    seen = {n.casefold() for n in existing_names}
    added: list[str] = []
    skipped: list[str] = []

    for line in raw_text.splitlines():
        entry = line.strip()
        if not entry:
            continue
        key = entry.casefold()
        if key in seen:
            skipped.append(entry)
        else:
            seen.add(key)
            added.append(entry)

    return added, skipped


def write_names_atomic(file_path: Path, lines: list[str]) -> None:
    payload = "\n".join(lines) + ("\n" if lines else "")
    parent = file_path.parent
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=f".{file_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
        os.replace(tmp_path, file_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def append_names_to_file(file_path: Path, entries: list[str]) -> None:
    if not entries:
        return

    needs_leading_newline = False
    if file_path.exists() and file_path.stat().st_size > 0:
        existing_bytes = file_path.read_bytes()
        needs_leading_newline = not existing_bytes.endswith(b"\n")

    prefix = "\n" if needs_leading_newline else ""
    with file_path.open("a", encoding="utf-8") as handle:
        handle.write(prefix + "\n".join(entries) + "\n")


def remove_name_from_file(file_path: Path, target_name: str) -> tuple[bool, int]:
    """Remove the first matching entry (case-insensitive) atomically.

    Returns (removed, non_empty_index) so Undo can restore near the original slot.
    """
    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    target_key = target_name.strip().casefold()

    removed = False
    non_empty_idx = 0
    removed_slot = 0
    kept: list[str] = []

    for line in raw_lines:
        stripped = line.strip()
        if not removed and stripped.casefold() == target_key:
            removed = True
            removed_slot = non_empty_idx
            continue
        if stripped:
            non_empty_idx += 1
        kept.append(line)

    if not removed:
        return False, 0

    write_names_atomic(file_path, kept)
    return True, removed_slot


def restore_name_in_file(file_path: Path, name: str, slot_index: int) -> None:
    """Restore a removed name at its original non-empty position atomically."""
    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    non_empty_positions = [i for i, line in enumerate(raw_lines) if line.strip()]

    if slot_index < len(non_empty_positions):
        insert_at = non_empty_positions[slot_index]
        raw_lines.insert(insert_at, name)
    else:
        raw_lines.append(name)

    write_names_atomic(file_path, raw_lines)


def build_app(names_file: Path) -> None:
    root = tk.Tk()
    root.title("Quick Copy")
    root.geometry("680x520")
    root.minsize(480, 260)

    status_var = tk.StringVar(value=f"Loading {names_file.name}...")
    search_var = tk.StringVar()

    # Top bar: pinned snippets + live search box + action/status row
    top_bar = ttk.Frame(root, padding=(10, 8))
    top_bar.pack(fill="x")

    pinned_row = ttk.Frame(top_bar)
    pinned_row.pack(fill="x", pady=(0, 8))
    for col_idx, (label, snippet) in enumerate(PINNED_SNIPPETS):
        pinned_row.columnconfigure(col_idx, weight=1, uniform="pinned")
        btn = ttk.Button(
            pinned_row,
            text=label,
            command=lambda s=snippet, lbl=label: status_var.set(
                f"{lbl} -> {copy_to_clipboard(root, s)}"
            ),
        )
        btn.grid(
            row=0,
            column=col_idx,
            sticky="ew",
            padx=(0 if col_idx == 0 else 4, 0 if col_idx == len(PINNED_SNIPPETS) - 1 else 4),
        )

    search_row = ttk.Frame(top_bar)
    search_row.pack(fill="x")

    ttk.Label(search_row, text="Filter:").pack(side="left", padx=(0, 6))
    search_entry = ttk.Entry(search_row, textvariable=search_var)
    search_entry.pack(side="left", fill="x", expand=True)
    search_entry.focus_set()

    def clear_search() -> None:
        search_var.set("")
        search_entry.focus_set()

    ttk.Button(search_row, text="Clear", width=6, command=clear_search).pack(
        side="left", padx=(6, 0)
    )
    search_entry.bind("<Escape>", lambda _e: clear_search())

    meta_row = ttk.Frame(top_bar)
    meta_row.pack(fill="x", pady=(6, 0))

    ttk.Label(meta_row, textvariable=status_var, anchor="w").pack(
        side="left", fill="x", expand=True
    )

    state: dict[str, object] = {
        "all_names": [],
        "filtered_names": [],
        "file_sig": None,
        "columns": 0,
        "resize_job": None,
        "poll_job": None,
        "add_win": None,
        "undo_stack": [],  # list[tuple[str, int]]
    }

    # Reusable right-click context menu for name buttons
    context_menu = tk.Menu(root, tearoff=0)
    context_target: dict[str, str | None] = {"name": None}

    undo_btn_ref: dict[str, ttk.Button | None] = {"btn": None}

    def sync_undo_button() -> None:
        btn = undo_btn_ref["btn"]
        if btn is None:
            return
        stack: list[tuple[str, int]] = state["undo_stack"]  # type: ignore[assignment]
        if stack:
            btn.state(["!disabled"])
        else:
            btn.state(["disabled"])

    def undo_last_removal(_event: tk.Event | None = None) -> None:
        stack: list[tuple[str, int]] = state["undo_stack"]  # type: ignore[assignment]
        if not stack:
            return

        name, slot_index = stack[-1]
        try:
            disk_names, _ = load_names(names_file)
            if any(n.casefold() == name.casefold() for n in disk_names):
                stack.pop()
                sync_undo_button()
                status_var.set(f'"{name}" is already in {names_file.name}')
                return

            restore_name_in_file(names_file, name, slot_index)
            updated_names, updated_sig = load_names(names_file)
        except OSError as exc:
            messagebox.showerror(
                "Undo Error",
                f"Could not restore {name} to {names_file}:\n{exc}",
                parent=root,
            )
            return

        stack.pop()
        state["all_names"] = updated_names
        state["file_sig"] = updated_sig
        sync_undo_button()
        apply_filter()
        status_var.set(f"Restored: {name}")

    def on_menu_copy() -> None:
        name = context_target["name"]
        if name:
            status_var.set(copy_to_clipboard(root, name))

    def on_menu_remove() -> None:
        name = context_target["name"]
        if not name:
            return

        confirmed = messagebox.askyesno(
            "Remove Name",
            f'Remove "{name}" from {names_file.name}?',
            parent=root,
        )
        if not confirmed:
            return

        try:
            removed, slot_index = remove_name_from_file(names_file, name)
            if not removed:
                messagebox.showinfo(
                    "Not Found",
                    f'"{name}" was already removed from {names_file.name}.',
                    parent=root,
                )
                reload_names("manual", show_error=True)
                return

            updated_names, updated_sig = load_names(names_file)
        except OSError as exc:
            messagebox.showerror(
                "Write Error",
                f"Could not update {names_file}:\n{exc}",
                parent=root,
            )
            return

        stack: list[tuple[str, int]] = state["undo_stack"]  # type: ignore[assignment]
        stack.append((name, slot_index))
        sync_undo_button()

        state["all_names"] = updated_names
        state["file_sig"] = updated_sig
        apply_filter()
        status_var.set(f"Removed: {name} (Undo available)")

    context_menu.add_command(label="Copy", command=on_menu_copy)
    context_menu.add_separator()
    context_menu.add_command(label="Remove from file", command=on_menu_remove)

    def show_button_menu(event: tk.Event, name: str) -> str:
        context_target["name"] = name
        try:
            context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            context_menu.grab_release()
        return "break"

    # Scrollable responsive grid container
    container = ttk.Frame(root)
    container.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    canvas = tk.Canvas(container, highlightthickness=0)
    scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
    grid_frame = ttk.Frame(canvas)

    window_id = canvas.create_window((0, 0), window=grid_frame, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)

    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    def compute_columns(width: int) -> int:
        usable = max(width, MIN_BUTTON_WIDTH)
        return max(1, usable // MIN_BUTTON_WIDTH)

    def render_grid(force: bool = False) -> None:
        canvas_width = canvas.winfo_width()
        if canvas_width <= 1:
            return

        new_cols = compute_columns(canvas_width)
        if not force and new_cols == state["columns"]:
            return

        state["columns"] = new_cols

        for child in grid_frame.winfo_children():
            child.destroy()

        for col in range(new_cols):
            grid_frame.columnconfigure(col, weight=1, uniform="name_col")

        names: list[str] = state["filtered_names"]  # type: ignore[assignment]
        if not names:
            ttk.Label(grid_frame, text="No matching names.").grid(
                row=0, column=0, columnspan=new_cols, pady=24
            )
        else:
            for idx, name in enumerate(names):
                row, col = divmod(idx, new_cols)
                btn = ttk.Button(
                    grid_frame,
                    text=name,
                    command=lambda n=name: status_var.set(copy_to_clipboard(root, n)),
                )
                btn.bind(
                    "<Button-3>",
                    lambda event, n=name: show_button_menu(event, n),
                )
                btn.grid(
                    row=row,
                    column=col,
                    sticky="ew",
                    padx=BUTTON_PAD_X,
                    pady=BUTTON_PAD_Y,
                )

        grid_frame.update_idletasks()
        canvas.configure(scrollregion=canvas.bbox("all"))

    def apply_filter(*_args: object) -> None:
        all_names: list[str] = state["all_names"]  # type: ignore[assignment]
        query = search_var.get().strip().lower()
        if not query:
            state["filtered_names"] = list(all_names)
            status_var.set(f"{len(all_names)} names from {names_file.name}")
        else:
            filtered = [n for n in all_names if query in n.lower()]
            state["filtered_names"] = filtered
            status_var.set(
                f"{len(filtered)} of {len(all_names)} match \"{search_var.get().strip()}\""
            )
        canvas.yview_moveto(0)
        render_grid(force=True)

    def reload_names(source: str = "manual", show_error: bool = True) -> None:
        try:
            names, sig = load_names(names_file)
        except OSError as exc:
            if show_error:
                messagebox.showerror("File Error", f"Could not read {names_file}:\n{exc}")
            status_var.set(f"Error reading {names_file.name}")
            return

        state["all_names"] = names
        state["file_sig"] = sig
        apply_filter()
        if source == "auto":
            status_var.set(f"Auto-reloaded {len(names)} names from {names_file.name}")
        elif source == "manual":
            status_var.set(f"Reloaded {len(names)} names from {names_file.name}")

    def open_add_window() -> None:
        existing: tk.Toplevel | None = state["add_win"]  # type: ignore[assignment]
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return

        win = tk.Toplevel(root)
        win.title("Add Names")
        win.geometry("380x240")
        win.minsize(280, 180)
        win.transient(root)
        state["add_win"] = win

        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text=f"Add names to {names_file.name} (one per line):").pack(
            anchor="w"
        )

        text_box = tk.Text(frame, height=6, wrap="word")
        text_box.pack(fill="both", expand=True, pady=(6, 10))
        text_box.focus_set()

        def close_add_window() -> None:
            state["add_win"] = None
            win.destroy()

        def submit(_event: tk.Event | None = None) -> None:
            raw = text_box.get("1.0", "end")
            if not raw.strip():
                messagebox.showinfo(
                    "Nothing to Add",
                    "Enter at least one name before saving.",
                    parent=win,
                )
                return

            try:
                disk_names, _ = load_names(names_file)
                state["all_names"] = disk_names
            except OSError:
                disk_names = list(state["all_names"])  # type: ignore[arg-type]

            added, skipped = partition_new_names(raw, disk_names)

            if not added:
                messagebox.showinfo(
                    "Duplicates Skipped",
                    f"All {len(skipped)} entered name(s) are already in {names_file.name}.",
                    parent=win,
                )
                return

            try:
                append_names_to_file(names_file, added)
                updated_names, updated_sig = load_names(names_file)
            except OSError as exc:
                messagebox.showerror(
                    "Write Error",
                    f"Could not write to {names_file}:\n{exc}",
                    parent=win,
                )
                return

            state["all_names"] = updated_names
            state["file_sig"] = updated_sig
            apply_filter()

            if skipped:
                status_var.set(
                    f"Added {len(added)}, skipped {len(skipped)} duplicate(s)"
                )
                messagebox.showwarning(
                    "Added with Duplicates Skipped",
                    f"Added {len(added)} name(s).\nSkipped duplicates: {', '.join(skipped)}",
                    parent=win,
                )
            else:
                status_var.set(f"Added {len(added)} name(s) to {names_file.name}")

            close_add_window()

        text_box.bind("<Control-Return>", submit)
        win.bind("<Escape>", lambda _e: close_add_window())
        win.protocol("WM_DELETE_WINDOW", close_add_window)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill="x")
        ttk.Button(btn_row, text="Cancel", command=close_add_window).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(btn_row, text="Save", command=submit).pack(side="right")

    ttk.Button(
        meta_row,
        text="Reload",
        width=8,
        command=lambda: reload_names("manual", show_error=True),
    ).pack(side="right")

    ttk.Button(
        meta_row,
        text="Add...",
        width=8,
        command=open_add_window,
    ).pack(side="right", padx=(0, 6))

    undo_btn = ttk.Button(
        meta_row,
        text="Undo",
        width=7,
        command=undo_last_removal,
    )
    undo_btn.state(["disabled"])
    undo_btn.pack(side="right", padx=(0, 6))
    undo_btn_ref["btn"] = undo_btn

    def poll_file_changes() -> None:
        try:
            stat = names_file.stat()
            current_sig = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            current_sig = None

        if current_sig is not None and current_sig != state["file_sig"] and current_sig[1] > 0:
            reload_names("auto", show_error=False)

        state["poll_job"] = root.after(POLL_INTERVAL_MS, poll_file_changes)

    def on_canvas_resize(event: tk.Event) -> None:
        canvas.itemconfigure(window_id, width=event.width)
        resize_job = state["resize_job"]
        if resize_job is not None:
            root.after_cancel(resize_job)  # type: ignore[arg-type]
        state["resize_job"] = root.after(60, lambda: render_grid(force=False))

    def on_frame_configure(_event: tk.Event) -> None:
        canvas.configure(scrollregion=canvas.bbox("all"))

    def on_mousewheel(event: tk.Event) -> None:
        if event.num == 4 or event.delta > 0:
            canvas.yview_scroll(-3, "units")
        elif event.num == 5 or event.delta < 0:
            canvas.yview_scroll(3, "units")

    def on_close() -> None:
        for job_key in ("resize_job", "poll_job"):
            job = state[job_key]
            if job is not None:
                root.after_cancel(job)  # type: ignore[arg-type]
        root.destroy()

    search_var.trace_add("write", apply_filter)
    canvas.bind("<Configure>", on_canvas_resize)
    grid_frame.bind("<Configure>", on_frame_configure)
    canvas.bind_all("<Button-4>", on_mousewheel)
    canvas.bind_all("<Button-5>", on_mousewheel)
    canvas.bind_all("<MouseWheel>", on_mousewheel)
    root.bind_all("<Control-z>", undo_last_removal)
    root.protocol("WM_DELETE_WINDOW", on_close)

    reload_names("initial", show_error=True)
    state["poll_job"] = root.after(POLL_INTERVAL_MS, poll_file_changes)
    root.after(10, lambda: render_grid(force=True))
    root.mainloop()


if __name__ == "__main__":
    default_path = Path(__file__).with_name("group_list.txt")
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else default_path
    build_app(target)
