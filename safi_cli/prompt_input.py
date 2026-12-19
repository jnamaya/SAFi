from __future__ import annotations

import logging
import math
import os
import re
import shutil
import sys
import time

log = logging.getLogger(__name__)
from typing import Any, Callable, List, Optional, Tuple, Union


from . import ui

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.patch_stdout import patch_stdout
    from prompt_toolkit.auto_suggest import AutoSuggest, AutoSuggestFromHistory, Suggestion
    from prompt_toolkit.completion import Completer, Completion
    from prompt_toolkit.lexers import Lexer
    from prompt_toolkit.filters import is_done, to_filter
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.history import FileHistory, InMemoryHistory
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import Layout
    from prompt_toolkit.layout.containers import ConditionalContainer, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.styles import Style

    _HAS_PROMPT_TOOLKIT = True
    _CompleterBase = Completer
    _SessionBase = PromptSession
except Exception:
    _HAS_PROMPT_TOOLKIT = False

    class _CompleterBase:
        pass

    class _SessionBase:
        pass

    class FileHistory:

        def __init__(self, filename: str) -> None:
            self.filename = filename

    class InMemoryHistory:
        pass

    class Lexer:
        pass

    class AutoSuggest:
        pass

    class Suggestion:

        def __init__(self, text: str) -> None:
            self.text = text

try:
    import readline
except ImportError:
    try:
        import pyreadline3 as readline
    except ImportError:
        readline = None


MatchSpec = Union[str, Tuple[str, str]]
CompletionsFn = Callable[[str, str], List[MatchSpec]]


def using_prompt_toolkit() -> bool:
    return _HAS_PROMPT_TOOLKIT and sys.stdin.isatty()


def collect_multiline(initial: str) -> str:
    parts = [initial]
    while parts[-1].rstrip().endswith("\\"):
        parts[-1] = parts[-1].rstrip()[:-1]
        try:
            cont = input("    ")
        except (KeyboardInterrupt, EOFError):
            break
        parts.append(cont)
    return "\n".join(parts)


def wakeup_prompt_session() -> bool:
    try:
        app = getattr(_SESSION, "app", None) if _SESSION is not None else None
        if app is None:
            from prompt_toolkit.application.current import get_app
            app = get_app()
        if app and app.is_running:
            draft = ""
            try:
                if hasattr(app, "current_buffer") and app.current_buffer:
                    draft = app.current_buffer.text or ""
            except Exception:
                pass

            def _do_exit() -> None:
                try:
                    if app.is_running:
                        app.exit(result=("__QUEUED_WAKEUP__", draft))
                except Exception:
                    pass

            loop = getattr(app, "loop", None)
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(_do_exit)
            else:
                _do_exit()
            return True
    except Exception:
        pass
    return False


def set_reasoning_effort(level: Optional[str]) -> None:
    global _REASONING_EFFORT
    _REASONING_EFFORT = (level or "").strip().lower()


def set_workspace_path(path: Optional[Union[str, os.PathLike]]) -> None:
    global _WORKSPACE_PATH
    _WORKSPACE_PATH = os.fspath(path).strip() if path else ""


def read_prompt(
    agent_label: str,
    completions_fn: Optional[CompletionsFn] = None,
    history_path: Optional[str] = None,
    default: str = "",
    reasoning_effort: Optional[str] = None,
    workspace_path: Optional[Union[str, os.PathLike]] = None,
) -> Optional[Any]:
    if reasoning_effort is not None:
        set_reasoning_effort(reasoning_effort)
    if workspace_path is not None:
        set_workspace_path(workspace_path)
    if using_prompt_toolkit():
        return _read_prompt_toolkit(agent_label, completions_fn, history_path, default=default)
    return _read_prompt_readline(agent_label)


_SESSION = None
_SESSION_HISTORY: Optional[str] = None
_SESSION_COMPLETER_FN: Optional[CompletionsFn] = None
_KEY_BINDINGS = None
_STYLE = None
_REASONING_EFFORT: str = ""
_WORKSPACE_PATH: str = ""


def _get_divider(cols: Optional[int] = None) -> str:
    if cols is None:
        cols = _terminal_columns()
    return "─" * max(20, cols)


def _terminal_columns() -> int:
    try:
        from prompt_toolkit.application import get_app

        app = get_app()
        if app is not None and app.is_running:
            out_cols = app.output.get_size().columns
            if out_cols and out_cols > 0:
                return out_cols
    except Exception:
        pass
    try:
        return os.get_terminal_size(sys.__stdout__.fileno()).columns
    except (OSError, ValueError, AttributeError):
        pass
    try:
        return os.get_terminal_size().columns
    except (OSError, ValueError):
        return shutil.get_terminal_size((80, 24)).columns


def _prompt_style():
    global _STYLE
    if _STYLE is None:
        _STYLE = Style.from_dict({
            "safi-divider": ui.COLOR_PROMPT_DIVIDER,
            "safi-badge": f"{ui.COLOR_PROMPT_BRAND} bold",
            "safi-agent": ui.COLOR_PROMPT_AGENT,
            "safi-arrow": f"{ui.COLOR_PROMPT_CHEVRON} bold",
            "safi-scheduled": "bold #38bdf8",
            "safi-queued": "bold #34d399",
            "safi-reasoning-on": "bold #c084fc" if not ui.IS_LIGHT_THEME else "bold #7e22ce",
            "safi-reasoning-off": "#64748b",
            "safi-workspace": "#94a3b8" if not ui.IS_LIGHT_THEME else "#475569",
            "safi-dim": "#64748b",
            "safi-spinner": f"bold {ui.COLOR_BRAND_400}",
            "safi-step": "#94a3b8" if not ui.IS_LIGHT_THEME else "#475569",
            "safi-cmd-known": f"bold {ui.COLOR_PROMPT_BRAND}",
            "safi-cmd-unknown": "#f59e0b" if not ui.IS_LIGHT_THEME else "#b45309",
            "safi-cont-marker": "#475569" if not ui.IS_LIGHT_THEME else "#94a3b8",
            "safi-fence": "bg:#0f172a" if not ui.IS_LIGHT_THEME else "bg:#f1f5f9",
            "": "",
            "auto-suggest": f"{ui.COLOR_PROMPT_AGENT} italic",
            "bottom-toolbar": f"noinherit {ui.COLOR_PROMPT_DIVIDER}",
            "completion-menu": (
                "bg:#e2e8f0 #1e293b" if ui.IS_LIGHT_THEME
                else "bg:#1e293b #f8fafc"
            ),
            "completion-menu.completion": (
                "bg:#e2e8f0 #334155" if ui.IS_LIGHT_THEME
                else "bg:#1e293b #cbd5e1"
            ),
            "completion-menu.completion.current": (
                "bg:#cbd5e1 #0f172a bold" if ui.IS_LIGHT_THEME
                else "bg:#334155 #38bdf8 bold"
            ),
            "completion-menu.meta": (
                "bg:#f1f5f9 #475569" if ui.IS_LIGHT_THEME
                else "bg:#0f172a #94a3b8"
            ),
            "scrollbar.background": (
                "bg:#cbd5e1" if ui.IS_LIGHT_THEME else "bg:#1e293b"
            ),
            "scrollbar.button": (
                "bg:#94a3b8" if ui.IS_LIGHT_THEME else "bg:#475569"
            ),
        })
    return _STYLE


def _prompt_key_bindings():
    global _KEY_BINDINGS
    if _KEY_BINDINGS is not None:
        return _KEY_BINDINGS

    kb = KeyBindings()

    @kb.add("enter")
    def _submit(event):
        buf = event.current_buffer
        if buf.text.count("```") % 2 == 1:
            buf.insert_text("\n")
            return
        buf.validate_and_handle()

    @kb.add("escape", "enter")
    def _newline_alt(event):
        event.current_buffer.insert_text("\n")

    @kb.add("c-j")
    def _newline_ctrl_j(event):
        event.current_buffer.insert_text("\n")

    _KEY_BINDINGS = kb
    return kb


_SPINNER_FRAMES = ["❃", "✿", "❀", "❁", "❈", "❉"]


def _get_spinner_char() -> str:
    frame_idx = int(time.time() / 0.15) % len(_SPINNER_FRAMES)
    return _SPINNER_FRAMES[frame_idx]


def _top_divider_fragments(cols: int) -> List[tuple[str, str]]:
    return [("class:safi-divider", _get_divider(cols) + "\n")]


def _prompt_text(agent_label: str) -> "FormattedText":
    margin = " " * int(os.environ.get("SAFI_CLI_MARGIN", "2") or "2")
    agent = agent_label or "software_engineer"
    cols = _terminal_columns()

    fragments: List[tuple[str, str]] = [("", "\n")]

    try:
        from . import scheduler
        if scheduler.is_agent_busy():
            spinner_char = _get_spinner_char()
            status_desc = scheduler.get_agent_status_text() or "Running"
            elapsed = scheduler.get_agent_elapsed_time()
            elapsed_str = f" • {elapsed:.1f}s" if elapsed is not None else ""

            fragments.extend([
                ("", margin),
                ("class:safi-spinner", f"{spinner_char} "),
                ("class:safi-badge", "SAFi "),
                ("class:safi-dim", "• "),
                ("class:safi-step", f"{status_desc}"),
                ("class:safi-dim", f"{elapsed_str}\n\n"),
            ])
    except Exception:
        log.debug("prompt toolbar: failed to render agent status", exc_info=True)

    fragments.extend(_top_divider_fragments(cols))
    fragments.extend([
        ("", margin),
        ("class:safi-badge", "SAFi "),
        ("class:safi-agent", f"[{agent}] "),
        ("class:safi-arrow", "› "),
    ])
    return FormattedText(fragments)


def _format_workspace_path(path: str, max_len: int) -> str:
    display = path.strip()
    if not display or max_len <= 0:
        return ""
    try:
        home = os.path.expanduser("~")
        if home and home != "~":
            if display == home:
                display = "~"
            elif display.startswith(home + os.sep):
                display = "~" + display[len(home):]
    except Exception:
        pass
    if len(display) <= max_len:
        return display
    if max_len <= 1:
        return display[-max_len:]
    return "…" + display[-(max_len - 1):]


def _bottom_divider_text() -> "FormattedText":
    cols = _terminal_columns()
    divider = _get_divider(cols)
    margin = " " * int(os.environ.get("SAFI_CLI_MARGIN", "2") or "2")
    is_busy = False
    active_tasks = []
    queued_items = []
    try:
        from . import scheduler
        sched = scheduler.get_scheduler()
        is_busy = scheduler.is_agent_busy()
        active_tasks = sched.list_active_tasks()
        prompt_q = scheduler.get_prompt_queue()
        queued_items = prompt_q.peek_all() if prompt_q else []
    except Exception:
        log.debug("prompt toolbar: failed to read scheduler state", exc_info=True)

    try:
        right_parts: List[tuple[str, str]] = []
        right_len = 0

        reasoning_label = _REASONING_EFFORT or "off"
        reasoning_cls = "class:safi-reasoning-on" if _REASONING_EFFORT else "class:safi-reasoning-off"
        r_prefix = "reasoning: "
        right_parts.append(("class:safi-dim", r_prefix))
        right_parts.append((reasoning_cls, reasoning_label))
        right_len += len(r_prefix) + len(reasoning_label)

        if is_busy:
            sep = " · "
            right_parts.append(("class:safi-dim", sep))
            right_len += len(sep)
            if active_tasks:
                s_tasks = f"{len(active_tasks)} Scheduled · "
                right_parts.append(("class:safi-scheduled", s_tasks))
                right_len += len(s_tasks)

            s_abort = "(Ctrl+C to abort)"
            if cols < 55:
                s_abort = "(Ctrl+C)"
            right_parts.append(("class:safi-dim", s_abort))
            right_len += len(s_abort)
        elif active_tasks:
            from . import scheduler
            next_task = active_tasks[0]
            rem = scheduler.format_remaining_time(next_task.remaining_seconds)
            lbl = next_task.label
            if len(lbl) > 16:
                lbl = lbl[:13] + "..."
            sep = " · "
            s_label = f"{len(active_tasks)} Scheduled"
            s_detail = f" (next: '{lbl}' in {rem}) · /tasks"
            right_parts.extend([
                ("class:safi-dim", sep),
                ("class:safi-scheduled", s_label),
                ("class:safi-dim", s_detail),
            ])
            right_len += len(sep) + len(s_label) + len(s_detail)
        elif queued_items:
            s_q_hint = " · /queue"
            right_parts.append(("class:safi-dim", s_q_hint))
            right_len += len(s_q_hint)

        if _WORKSPACE_PATH:
            ws_prefix = "workspace: "
            ws_sep = " · "
            min_left = 26 if queued_items else len(margin)
            avail_ws = cols - right_len - min_left - len(ws_prefix) - len(ws_sep) - 2
            if avail_ws >= 8:
                ws_display = _format_workspace_path(_WORKSPACE_PATH, avail_ws)
                if ws_display:
                    ws_parts = [
                        ("class:safi-dim", ws_prefix),
                        ("class:safi-workspace", ws_display),
                        ("class:safi-dim", ws_sep),
                    ]
                    right_parts = ws_parts + right_parts
                    right_len += len(ws_prefix) + len(ws_display) + len(ws_sep)

        left_parts: List[tuple[str, str]] = []
        left_len = 0

        if queued_items:
            first_item = queued_items[0]
            prompt_raw = first_item.prompt.replace("\n", " ").strip()
            count = len(queued_items)

            q_prefix = "Queued: " if count == 1 else f"Queued ({count}): "
            q_suffix = f" (+{count - 1} more)" if count > 1 else ""

            fixed_len = len(margin) + len(q_prefix) + len(q_suffix) + 2
            avail_prompt = max(4, cols - right_len - fixed_len - 3)

            if len(prompt_raw) > avail_prompt:
                prompt_preview = prompt_raw[: max(3, avail_prompt - 3)].rstrip() + "..."
            else:
                prompt_preview = prompt_raw

            left_parts.append(("", margin))
            left_parts.append(("class:safi-queued", q_prefix))
            left_parts.append(("class:safi-step", f'"{prompt_preview}"'))
            if q_suffix:
                left_parts.append(("class:safi-dim", q_suffix))

            left_len = len(margin) + len(q_prefix) + len(prompt_preview) + 2 + len(q_suffix)

        gap = max(1, cols - left_len - right_len - 2)
        if not left_parts:
            gap = max(0, cols - right_len - 2)

        fragments: List[tuple[str, str]] = [
            ("class:safi-divider", divider + "\n"),
        ]
        fragments.extend(left_parts)
        fragments.append(("", " " * gap))
        fragments.extend(right_parts)
        return FormattedText(fragments)
    except Exception:
        log.debug("prompt toolbar: failed to compose right-hand fragments", exc_info=True)

    return FormattedText([("class:safi-divider", divider)])


_bottom_toolbar = _bottom_divider_text


class SafiPromptSession(_SessionBase):

    def _create_layout(self) -> "Layout":
        layout = super()._create_layout()
        bottom_divider_window = ConditionalContainer(
            Window(
                FormattedTextControl(_bottom_divider_text),
                dont_extend_height=True,
            ),
            filter=~is_done,
        )
        for container in (
            getattr(layout.container.children[0], "alternative_content", None),
            getattr(layout.container.children[0], "content", None),
        ):
            if container is None:
                continue
            hsplit = getattr(container, "content", container)
            if hasattr(hsplit, "children") and len(hsplit.children) > 1:
                buf_win = getattr(hsplit.children[1], "content", hsplit.children[1])
                if hasattr(buf_win, "dont_extend_height"):
                    buf_win.dont_extend_height = to_filter(True)
                hsplit.children.insert(2, bottom_divider_window)
                break
        return layout


_COMMAND_VOCAB: frozenset = frozenset()


def set_known_commands(commands) -> None:
    global _COMMAND_VOCAB
    try:
        _COMMAND_VOCAB = frozenset(
            c for c in (commands or ()) if c and c.startswith("/")
        )
    except Exception:
        log.debug("set_known_commands: invalid command iterable", exc_info=True)
        _COMMAND_VOCAB = frozenset()


class SafiCommandLexer(Lexer):

    def lex_document(self, document):
        lines = document.text.split("\n")
        fence_depths = self._precompute_fence_depths(lines)
        return lambda lineno: self._lex_line(lines, lineno, fence_depths)

    @staticmethod
    def _precompute_fence_depths(lines):
        """Fence depth *before* each line, computed in one pass (O(n))."""
        depths = []
        depth = 0
        for line in lines:
            depths.append(depth)
            depth += line.count("```")
        return depths

    def _lex_line(self, lines, lineno, fence_depths):
        line = lines[lineno] if 0 <= lineno < len(lines) else ""
        if lineno == 0:
            return self._lex_command_line(line)
        if lineno < len(fence_depths) and fence_depths[lineno] % 2 == 1:
            return [("class:safi-fence", line)] if line else [("", "")]
        return [("", line)]

    @staticmethod
    def _lex_command_line(line):
        stripped = line.lstrip()
        fragments = []
        margin_len = len(line) - len(stripped)
        if margin_len:
            fragments.append(("", line[:margin_len]))
        if stripped.startswith("/"):
            tokens = stripped.split()
            token = tokens[0] if tokens else stripped
            cls = (
                "class:safi-cmd-known"
                if token.lower() in _COMMAND_VOCAB
                else "class:safi-cmd-unknown"
            )
            fragments.append((cls, token))
            fragments.append(("", stripped[len(token):]))
        else:
            fragments.append(("", stripped))
        return fragments


class CommandAutoSuggest(AutoSuggest):

    def __init__(self, fallback=None):
        self._fallback = fallback or (
            AutoSuggestFromHistory() if _HAS_PROMPT_TOOLKIT else None
        )

    def get_suggestion(self, buffer, document):
        text = document.text
        if "\n" in text:
            return None
        stripped = text.lstrip()
        if not stripped.startswith("/"):
            if self._fallback is not None:
                try:
                    return self._fallback.get_suggestion(buffer, document)
                except Exception:
                    return None
            return None
        tokens = stripped.split()
        if len(tokens) > 1 or stripped.endswith(" "):
            return None
        token = tokens[0] if tokens else "/"
        for cmd in sorted(_COMMAND_VOCAB):
            if cmd.startswith(token.lower()) and cmd.lower() != token.lower():
                return Suggestion(cmd[len(token):])
        return None


def _continuation(width: int, line_number: int, is_soft_wrap: bool) -> "FormattedText":
    marker = "└─ "
    if is_soft_wrap or width < len(marker):
        return FormattedText([("", " " * width)])
    return FormattedText([
        ("class:safi-cont-marker", marker),
        ("", " " * max(0, width - len(marker))),
    ])


class _CallbackCompleter(_CompleterBase):

    def __init__(self, fn: CompletionsFn):
        self._fn = fn

    def get_completions(self, document, complete_event):
        text = document.get_word_before_cursor(WORD=True)
        line = document.text_before_cursor
        try:
            matches = self._fn(line, text) or []
        except Exception:
            matches = []
        seen = set()
        for match in matches:
            if isinstance(match, tuple):
                match_text, description = match
            else:
                match_text, description = match, None
            if not match_text or match_text in seen:
                continue
            seen.add(match_text)
            if description:
                yield Completion(match_text, start_position=-len(text), display_meta=description)
            else:
                yield Completion(match_text, start_position=-len(text))


class _TrimmingHistory(FileHistory):

    TRIM_INTERVAL = 500
    MAX_ENTRIES = 1000

    def __init__(self, filename: str):
        super().__init__(filename)
        self._appends_since_trim = 0

    def append_string(self, line: str) -> None:
        super().append_string(line)
        self._appends_since_trim += 1
        if self._appends_since_trim >= self.TRIM_INTERVAL:
            self._appends_since_trim = 0
            self._trim()

    def _trim(self) -> None:
        import tempfile

        try:
            entries = list(self.load_history_strings())
        except Exception:
            return
        trimmed = _TrimmingHistory._drop_consecutive_dupes(entries)[: self.MAX_ENTRIES]
        oldest_first = list(reversed(trimmed))
        try:
            dirname = os.path.dirname(os.path.abspath(self.filename)) or "."
            os.makedirs(dirname, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=dirname, prefix=".history-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    for entry in oldest_first:
                        fh.write("\n# trimmed\n")
                        for line in entry.split("\n"):
                            fh.write("+" + line + "\n")
                os.replace(tmp_path, self.filename)
            except BaseException:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
        except Exception:
            pass

    @staticmethod
    def _drop_consecutive_dupes(entries: List[str]) -> List[str]:
        out: List[str] = []
        for entry in entries:
            if not out or out[-1] != entry:
                out.append(entry)
        return out


def _get_session(history_path: Optional[str]):
    global _SESSION, _SESSION_HISTORY, _SESSION_COMPLETER_FN
    if _SESSION is not None and _SESSION_HISTORY == history_path:
        return _SESSION
    history = _TrimmingHistory(history_path) if history_path else InMemoryHistory()
    kwargs = dict(
        history=history,
        key_bindings=_prompt_key_bindings(),
        style=_prompt_style(),
        multiline=True,
        complete_while_typing=False,
        auto_suggest=CommandAutoSuggest(),
        prompt_continuation=_continuation,
        erase_when_done=True,
    )
    if _HAS_PROMPT_TOOLKIT:
        kwargs["lexer"] = SafiCommandLexer()
    _SESSION = SafiPromptSession(**kwargs)
    _SESSION_HISTORY = history_path
    _SESSION_COMPLETER_FN = None
    return _SESSION


def _read_prompt_toolkit(
    agent_label: str,
    completions_fn: Optional[CompletionsFn],
    history_path: Optional[str],
    default: str = "",
) -> Optional[Any]:
    global _SESSION_COMPLETER_FN
    session = _get_session(history_path)
    if completions_fn is not _SESSION_COMPLETER_FN:
        session.completer = _CallbackCompleter(completions_fn) if completions_fn else None
        _SESSION_COMPLETER_FN = completions_fn
    try:
        with patch_stdout(raw=True):
            return session.prompt(
                lambda: _prompt_text(agent_label),
                default=default,
                refresh_interval=0.15,
            )
    except EOFError:
        return None


def _read_prompt_readline(agent_label: str) -> Optional[str]:
    if readline:
        try:
            readline.parse_and_bind("set enable-bracketed-paste on")
        except Exception:
            pass
    try:
        first = input(ui.get_input_prompt(agent=agent_label))
    except EOFError:
        return None
    return collect_multiline(first)
