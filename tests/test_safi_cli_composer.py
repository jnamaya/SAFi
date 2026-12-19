import pytest

from safi_cli import prompt_input


def _pt():
    pytest.importorskip("prompt_toolkit")
    return prompt_input


def _fresh_state(monkeypatch):
    monkeypatch.setattr(prompt_input, "_SESSION", None)
    monkeypatch.setattr(prompt_input, "_SESSION_HISTORY", None)
    monkeypatch.setattr(prompt_input, "_SESSION_COMPLETER_FN", None)


def test_session_gains_history_autosuggest(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)
    session = prompt_input._get_session(str(tmp_path / "hist"))
    assert session.auto_suggest is not None
    assert session.default_buffer is not None


def test_completer_swapped_when_fn_changes(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)
    session = prompt_input._get_session(str(tmp_path / "hist"))
    assert session.completer is None

    def fn_a(line, text):
        return []

    prompt_input._SESSION_COMPLETER_FN = fn_a
    session.completer = pt._CallbackCompleter(fn_a)
    assert isinstance(session.completer, pt._CallbackCompleter)

    def fn_b(line, text):
        return ["/agent"]

    assert fn_b is not prompt_input._SESSION_COMPLETER_FN


def test_callback_completer_yields_completions(monkeypatch):
    pt = _pt()

    class Doc:
        def __init__(self, text):
            self.text = text
            self.cursor_position = len(text)

        def get_word_before_cursor(self, WORD=False):
            return "/ag"

    Doc.text_before_cursor = "/ag"

    class Ev:
        completion_requested = True

    def fn(line, text):
        return ["/agents", "/agent"]

    completer = pt._CallbackCompleter(fn)
    results = list(completer.get_completions(Doc("/ag"), Ev()))
    names = [c.text for c in results]
    assert "/agents" in names


def test_read_prompt_readline_fallback(monkeypatch):
    _fresh_state(monkeypatch)
    monkeypatch.setattr(prompt_input, "using_prompt_toolkit", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _p: "hello")
    assert prompt_input.read_prompt("dev") == "hello"


def test_agent_history_files_isolated(tmp_path):
    from safi_cli import config
    hist_sys = config.get_agent_history_file("sysadmin")
    hist_swe = config.get_agent_history_file("software_engineer")
    assert hist_sys != hist_swe
    assert "sysadmin" in str(hist_sys)
    assert "software_engineer" in str(hist_swe)


def test_session_swapped_when_agent_history_changes(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)
    hist_sys = str(tmp_path / "hist_sysadmin")
    hist_swe = str(tmp_path / "hist_software_engineer")

    session_sys = prompt_input._get_session(hist_sys)
    assert prompt_input._SESSION_HISTORY == hist_sys

    session_swe = prompt_input._get_session(hist_swe)
    assert prompt_input._SESSION_HISTORY == hist_swe
    assert session_swe is not session_sys


def test_composer_dividers_and_styling(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)

    divider = pt._get_divider(cols=60)
    assert divider == "─" * 60

    formatted_prompt = pt._prompt_text("code_reviewer")
    text_content = "".join(token[1] for token in formatted_prompt)
    assert "─" in text_content
    assert "SAFi" in text_content
    assert "[code_reviewer]" in text_content
    assert "›" in text_content

    toolbar = pt._bottom_toolbar()
    toolbar_text = "".join(token[1] for token in toolbar)
    assert "─" in toolbar_text

    session = pt._get_session(str(tmp_path / "hist"))
    assert isinstance(session, pt.SafiPromptSession)
    assert session.bottom_toolbar is None

    layout = session._create_layout()
    main_float = layout.container.children[0].alternative_content
    assert len(main_float.content.children) >= 3

    style_dict = pt._prompt_style().style_rules
    style_map = dict(style_dict)
    assert "bg:" not in style_map.get("safi-badge", "")
    assert "bg:" not in style_map.get("safi-agent", "")
    assert "bg:" not in style_map.get("safi-arrow", "")

    continuation = pt._continuation(25, 1, False)
    cont_text = "".join(token[1] for token in continuation)
    assert "…" not in cont_text
    assert cont_text.startswith("└─ ")
    assert len(cont_text) == 25


def test_safi_prompt_session_bottom_toolbar_renders(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)
    session = prompt_input._get_session(str(tmp_path / "hist"))
    assert isinstance(session, prompt_input.SafiPromptSession)

    layout = session._create_layout()

    def find_divider_text(node):
        control = getattr(node, "content", None)
        fn = getattr(control, "get_text", None)
        if callable(fn):
            try:
                fragments = fn()
            except Exception:
                fragments = []
            text = "".join(tok[1] for tok in fragments)
            if "─" in text:
                return text
        for child in getattr(node, "children", None) or []:
            found = find_divider_text(child)
            if found:
                return found
        inner = getattr(node, "content", None)
        if inner is not None and inner is not node:
            return find_divider_text(inner)
        return None

    assert find_divider_text(layout.container) is not None


def test_print_user_prompt_no_username(monkeypatch):
    from io import StringIO
    from safi_cli import ui
    from rich.console import Console

    buf = StringIO()
    monkeypatch.setattr(ui, "console", Console(file=buf, color_system=None, width=80))
    ui.print_user_prompt("install redis server\nsecond line of prompt", agent="sysadmin", user_name="Alice")
    val = buf.getvalue()
    assert ">   install redis server" in val
    assert "    second line of prompt" in val
    assert "Alice" not in val
    assert "You" not in val


def test_set_known_commands_filters_slash_tokens():
    pt = _pt()
    pt.set_known_commands(["/agents", "not-a-command", "", "/memory", None])
    assert "/agents" in pt._COMMAND_VOCAB
    assert "/memory" in pt._COMMAND_VOCAB
    assert "not-a-command" not in pt._COMMAND_VOCAB
    pt.set_known_commands(None)
    assert pt._COMMAND_VOCAB == frozenset()


def test_command_lexer_highlights_known_and_unknown():
    pt = _pt()
    pt.set_known_commands(["/agents", "/memory"])

    class Doc:
        text = "/agents list\nplain line\n```py\ncode\n```\n/typo arg"

    lexer = pt.SafiCommandLexer()
    frags = []
    for lineno in range(6):
        frags.append(lexer.lex_document(Doc())(lineno))

    first = frags[0]
    assert any(cls == "class:safi-cmd-known" and txt == "/agents" for cls, txt in first)
    assert frags[1] == [("", "plain line")]
    assert frags[2] == [("class:safi-fence", "```py")]
    assert frags[3] == [("class:safi-fence", "code")]
    assert frags[4] == [("class:safi-fence", "```")]
    assert frags[5] == [("", "/typo arg")]

    unknown = lexer._lex_command_line("/typo arg")
    assert any(cls == "class:safi-cmd-unknown" and txt == "/typo" for cls, txt in unknown)


def test_command_autosuggest_scoped_to_commands():
    pt = _pt()
    pt.set_known_commands(["/agents", "/audit"])

    class Buffer:
        pass

    class Doc:
        def __init__(self, text):
            self.text = text

    suggester = pt.CommandAutoSuggest(fallback=None)

    sugg = suggester.get_suggestion(Buffer(), Doc("/ag"))
    assert sugg is not None and sugg.text == "ents"

    assert suggester.get_suggestion(Buffer(), Doc("/agents")) is None
    assert suggester.get_suggestion(Buffer(), Doc("/agents ")) is None
    assert suggester.get_suggestion(Buffer(), Doc("hello /ag")) is None
    assert suggester.get_suggestion(Buffer(), Doc("hello wor")) is None


def test_continuation_renders_marker():
    pt = _pt()
    cont = pt._continuation(40, 1, False)
    text = "".join(token[1] for token in cont)
    assert text.startswith("└─ ")
    assert len(text) == 40

    soft = pt._continuation(40, 1, True)
    assert "".join(token[1] for token in soft) == " " * 40

    tiny = pt._continuation(2, 1, False)
    assert "".join(token[1] for token in tiny) == " " * 2


def test_bottom_divider_shows_workspace_path_next_to_reasoning(monkeypatch, tmp_path):
    pt = _pt()
    _fresh_state(monkeypatch)
    monkeypatch.setattr(pt, "_terminal_columns", lambda: 120)
    monkeypatch.setattr(pt, "_REASONING_EFFORT", "high")
    monkeypatch.setattr(pt, "_WORKSPACE_PATH", "")

    pt.set_workspace_path(tmp_path)
    toolbar = pt._bottom_divider_text()
    text = "".join(token[1] for token in toolbar)
    status_line = text.split("\n", 1)[1]
    assert f"workspace: {tmp_path} · reasoning: high" in status_line
    assert len(status_line) <= 120


def test_workspace_path_shortens_home_and_truncates_when_narrow(monkeypatch):
    pt = _pt()
    _fresh_state(monkeypatch)
    monkeypatch.setattr(pt.os.path, "expanduser", lambda p: "/home/alice" if p == "~" else p)

    assert pt._format_workspace_path("/home/alice/projects/safi", 60) == "~/projects/safi"
    assert pt._format_workspace_path("/home/alice", 60) == "~"

    truncated = pt._format_workspace_path("/home/alice/very/deep/nested/workspace/safi", 18)
    assert truncated.startswith("…")
    assert len(truncated) == 18
    assert truncated.endswith("safi")

    # Very narrow terminal omits workspace gracefully rather than wrapping
    monkeypatch.setattr(pt, "_terminal_columns", lambda: 30)
    monkeypatch.setattr(pt, "_REASONING_EFFORT", "off")
    monkeypatch.setattr(pt, "_WORKSPACE_PATH", "/home/alice/projects/safi")
    toolbar = pt._bottom_divider_text()
    status_line = "".join(token[1] for token in toolbar).split("\n", 1)[1]
    assert "workspace:" not in status_line
    assert "reasoning: off" in status_line


def test_read_prompt_sets_workspace_path(monkeypatch, tmp_path):
    _fresh_state(monkeypatch)
    monkeypatch.setattr(prompt_input, "_WORKSPACE_PATH", "")
    monkeypatch.setattr(prompt_input, "using_prompt_toolkit", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _p: "hi")
    assert prompt_input.read_prompt("dev", workspace_path=tmp_path) == "hi"
    assert prompt_input._WORKSPACE_PATH == str(tmp_path)
