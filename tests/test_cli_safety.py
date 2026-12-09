from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from ipip import cli
from ipip import file_operations
from ipip.llm_resolver import LLMResolver
from ipip.ollama_installer import OllamaInstaller
from ipip.package_installer import PackageInstaller


@pytest.fixture
def isolated_project(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(file_operations.file_context, "context_file", tmp_path / "file-context.json")
    monkeypatch.setattr(file_operations.file_context, "current_context", None)
    ensure = Mock(side_effect=AssertionError("implicit Ollama setup"))
    monkeypatch.setattr(OllamaInstaller, "ensure_ollama_ready", ensure)
    return tmp_path


def test_help_version_and_preview_need_no_setup(isolated_project, monkeypatch):
    install = Mock(side_effect=AssertionError("install during preview"))
    monkeypatch.setattr(PackageInstaller, "install_packages", install)
    runner = CliRunner()
    assert runner.invoke(cli.main, ["--help"]).exit_code == 0
    version = runner.invoke(cli.main, ["--version"])
    assert version.exit_code == 0
    assert "version" in version.output
    preview = runner.invoke(cli.main, ["--dry-run", "pillow"])
    assert preview.exit_code == 0
    assert "pillow" in preview.output
    install.assert_not_called()


@pytest.mark.parametrize("flag", ["--setup", "--undo", "--clear-context"])
def test_dry_run_rejects_conflicting_flags(isolated_project, flag):
    result = CliRunner().invoke(cli.main, ["--dry-run", flag])
    assert result.exit_code == 2
    assert "cannot be combined" in result.output


def test_requirements_dry_run_preserves_file(isolated_project):
    requirements = isolated_project / "requirements.txt"
    requirements.write_text("pillow==1.0\n", encoding="utf-8")
    result = CliRunner().invoke(cli.main, ["--dry-run", "update requirements"])
    assert result.exit_code == 0
    assert "would update" in result.output
    assert requirements.read_text(encoding="utf-8") == "pillow==1.0\n"


def test_search_is_read_only(isolated_project, monkeypatch):
    packages = [SimpleNamespace(name="click", description="CLI", version="1"),
                SimpleNamespace(name="rich", description="Console", version="2")]
    search = Mock(return_value=packages)
    monkeypatch.setattr(cli.PackageSearcher, "search_packages", search)
    install = Mock(side_effect=AssertionError("install from a search"))
    monkeypatch.setattr(PackageInstaller, "install_packages", install)
    result = CliRunner().invoke(cli.main, ["search packages for console"], input="all\n")
    assert result.exit_code == 0
    assert "click" in result.output
    assert "rich" in result.output
    search.assert_called_once_with("console")
    install.assert_not_called()


@pytest.mark.parametrize(("answer", "called", "exit_code"), [
    ("\n", False, 0), ("n\n", False, 0), ("y\n", True, 1)
])
def test_install_confirmation_and_failed_exit(isolated_project, monkeypatch, answer, called, exit_code):
    install = Mock(return_value=False)
    monkeypatch.setattr(PackageInstaller, "install_packages", install)
    result = CliRunner().invoke(cli.main, ["pillow"], input=answer)
    assert result.exit_code == exit_code
    assert "Packages to install: pillow" in result.output
    if called:
        install.assert_called_once_with(["pillow"])
    else:
        install.assert_not_called()


@pytest.mark.parametrize(("args", "answer", "applied"), [
    ([], "\n", False), (["--dry-run"], "", False), ([], "y\n", True)
])
def test_local_file_preview_decline_and_apply(isolated_project, monkeypatch, args, answer, applied):
    target = isolated_project / "example.txt"
    original = isolated_project / "file-context.json"
    original.write_text("{}", encoding="utf-8")
    operation = file_operations.FileOperation("create", None, target, content="sample")
    monkeypatch.setattr(file_operations.FileOperationManager, "_parse_file_command",
                        Mock(return_value=[operation]))
    result = CliRunner().invoke(cli.main, [*args, "create file example.txt"], input=answer)
    assert result.exit_code == 0
    assert target.exists() is applied
    if applied:
        assert target.read_text(encoding="utf-8") == "sample"
    else:
        assert original.read_text(encoding="utf-8") == "{}"


def test_intent_routes_explicit_actions_and_package_names():
    resolver = LLMResolver(model="heuristic")
    assert resolver.parse_intent("create requirements").action == "requirements"
    assert resolver.parse_intent("update requirements.txt").target == "update requirements"
    assert resolver.parse_intent("list installer files").action == "file"
    assert resolver.parse_intent("requests").action == "install"
    assert resolver.parse_intent("filelock").action == "install"


def test_no_model_does_not_run_unavailable_ollama_model(monkeypatch):
    resolver = LLMResolver()
    monkeypatch.setattr(resolver, "_get_ollama_command", lambda: "ollama")
    monkeypatch.setattr(resolver, "_get_best_ollama_model", lambda: None)
    monkeypatch.setattr(resolver, "_resolve_heuristic", lambda query: ["pillow"])
    run = Mock(side_effect=AssertionError("ran Ollama without a local model"))
    monkeypatch.setattr("ipip.llm_resolver.subprocess.run", run)
    assert resolver._resolve_with_local_llm("image processing") == ["pillow"]
    run.assert_not_called()


def test_explicit_setup_defaults_to_no_if_model_missing(monkeypatch):
    installer = OllamaInstaller()
    monkeypatch.setattr(installer, "get_setup_info", lambda: {
        "ollama_installed": True, "ollama_running": True, "has_model": False
    })
    ensure = Mock(return_value=True)
    monkeypatch.setattr(installer, "ensure_ollama_ready", ensure)
    confirm = Mock(return_value=False)
    monkeypatch.setattr("ipip.ollama_installer.Confirm.ask", confirm)
    assert installer.interactive_setup() is False
    assert confirm.call_args.kwargs["default"] is False
    ensure.assert_not_called()


@pytest.mark.parametrize("action", ["move", "copy"])
def test_existing_destination_is_unchanged(isolated_project, monkeypatch, action):
    source = isolated_project / "original.txt"
    target = isolated_project / "existing.txt"
    source.write_text("original", encoding="utf-8")
    target.write_text("keep this", encoding="utf-8")
    operation = file_operations.FileOperation(action, source, target)
    monkeypatch.setattr(file_operations.FileOperationManager, "_parse_file_command",
                        Mock(return_value=[operation]))
    result = CliRunner().invoke(cli.main, [f"{action} the original file"], input="y\n")
    assert result.exit_code == 1
    assert "Destination already exists" in result.output
    assert source.read_text(encoding="utf-8") == "original"
    assert target.read_text(encoding="utf-8") == "keep this"
