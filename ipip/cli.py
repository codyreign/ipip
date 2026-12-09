"""
CLI interface for ipip - Intelligent pip package installer.
"""

import click
import sys
from typing import List, Optional
from .llm_resolver import LLMResolver
from .package_installer import PackageInstaller
from .requirements_manager import RequirementsManager
from .package_searcher import PackageSearcher
from .file_operations import FileOperationManager
from .ollama_installer import OllamaInstaller
from rich.console import Console
from rich.table import Table

console = Console()

@click.command(context_settings=dict(ignore_unknown_options=True, allow_extra_args=True))
@click.version_option(package_name='inpip')
@click.argument('query', nargs=-1, required=False)
@click.option('--dry-run', is_flag=True, help='Preview without changing packages or project files')
@click.option('--verbose', '-v', is_flag=True, help='Enable verbose output')
@click.option('--model', default='local', help='LLM model to use for resolution (local, openai, etc.)')
@click.option('--setup', is_flag=True, help='Run first-time setup')
@click.option('--undo', is_flag=True, help='Emergency undo recent file operations')
@click.option('--context', is_flag=True, help='Show current file context')
@click.option('--clear-context', is_flag=True, help='Clear current file context')
@click.pass_context
def main(ctx, query: tuple, dry_run: bool, verbose: bool, model: str, setup: bool, undo: bool, context: bool, clear_context: bool):
    """
    ipip - Intelligent pip package installer using AI.
    
    Examples:
        ipip blender                    # Installs bpy
        ipip "build a chatbot"          # AI suggests relevant packages  
        ipip "move test files to tests" # Organizes files intelligently
        ipip create requirements        # Creates requirements.txt
    """
    if dry_run and (setup or undo or clear_context):
        raise click.UsageError('--dry-run cannot be combined with --setup, --undo, or --clear-context.')
    
    # Handle setup command
    if setup:
        installer = OllamaInstaller(verbose=True)
        if not installer.interactive_setup():
            ctx.exit(1)
        return
    
    # Handle emergency undo
    if undo:
        from .emergency_undo import emergency_undo
        emergency_undo()
        return
    
    # Handle context commands
    if context:
        from .file_context import file_context
        file_context.show_context(verbose=True)
        return
    
    if clear_context:
        from .file_context import file_context
        file_context.clear_context()
        console.print("[green]✅ File context cleared[/green]")
        return
    
    if not query:
        click.echo("Usage: ipip <query>")
        click.echo("Try 'ipip --help' for more information.")
        click.echo("Run 'ipip --setup' for first-time setup.")
        return
    
    query_str = " ".join(query)
    
    try:
        resolver = LLMResolver(model=model, verbose=verbose)
        installer = PackageInstaller(dry_run=dry_run, verbose=verbose)
        searcher = PackageSearcher(verbose=verbose)
        requirements_manager = RequirementsManager(verbose=verbose)
        file_manager = FileOperationManager(dry_run=dry_run, verbose=verbose)
        
        # Use LLM to understand the intent
        intent = resolver.parse_intent(query_str)
        
        if verbose:
            console.print(f"[blue]Parsed intent: {intent.action}[/blue]")
        
        if intent.action == "install":
            _handle_install(intent, installer, resolver, dry_run, verbose)
        elif intent.action == "search":
            _handle_search(intent, searcher, dry_run, verbose)
        elif intent.action == "requirements":
            _handle_requirements(intent, requirements_manager, dry_run, verbose)
        elif intent.action == "file":
            _handle_file_operations(intent, file_manager, verbose)
        else:
            console.print(f"[red]Unknown action: {intent.action}[/red]")
            sys.exit(1)

    except click.ClickException:
        raise
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        if verbose:
            import traceback
            console.print(traceback.format_exc())
        sys.exit(1)


def _handle_install(intent, installer, resolver, dry_run: bool, verbose: bool):
    """Handle package installation."""
    # Show progress for package resolution
    if not verbose:
        with console.status("[bold blue]Resolving packages...", spinner="dots"):
            packages = resolver.resolve_packages(intent.target)
    else:
        packages = resolver.resolve_packages(intent.target)
    
    if not packages:
        raise click.ClickException(f'Could not resolve packages for: {intent.target}')
    
    if verbose:
        console.print(f"[blue]Resolved packages: {packages}[/blue]")
    
    if dry_run:
        console.print("[yellow]Dry run - would install:[/yellow]")
        for pkg in packages:
            console.print(f"  - {pkg}")
    else:
        click.echo(f'Packages to install: {", ".join(packages)}')
        if not click.confirm('Install these packages?', default=False):
            click.echo('Installation cancelled.')
            return
        if not installer.install_packages(packages):
            raise click.ClickException('One or more packages failed to install.')


def _handle_search(intent, searcher, dry_run: bool, verbose: bool):
    """Handle package search and discovery."""
    # Show progress for package search
    if not verbose:
        with console.status("[bold blue]Searching packages...", spinner="dots"):
            results = searcher.search_packages(intent.target)
    else:
        console.print(f"[blue]Searching for packages related to: {intent.target}[/blue]")
        results = searcher.search_packages(intent.target)
    
    if not results:
        console.print(f"[yellow]No packages found for: {intent.target}[/yellow]")
        return
    
    table = Table(title=f"Packages for '{intent.target}'")
    table.add_column("Package", style="cyan", no_wrap=True)
    table.add_column("Description", style="magenta")
    table.add_column("Version", style="green")
    
    for result in results:
        table.add_row(result.name, result.description, result.version)
    
    console.print(table)
    
    # Discovery is read-only. Install a result with a separate command.


def _handle_requirements(intent, requirements_manager, dry_run: bool, verbose: bool):
    """Preview or perform a requirements.txt operation."""
    action = "update" if intent.target.startswith("update") else "create"
    if dry_run:
        path = requirements_manager.project_root / "requirements.txt"
        click.echo(f"Dry run - would {action} {path}")
        return
    operation = (
        requirements_manager.update_requirements
        if action == "update"
        else requirements_manager.create_requirements
    )
    if not operation():
        raise click.ClickException(f"Could not {action} requirements.txt.")


def _handle_file_operations(intent, file_manager, verbose: bool):
    """Handle file operations."""
    if verbose:
        console.print(f"[blue]Executing file operation: {intent.target}[/blue]")
    
    results = file_manager.execute_file_command(intent.target)
    
    if not results:
        console.print("[yellow]No file operations were performed[/yellow]")
        return
    
    # Summary of results
    successful = [r for r in results if r.success]
    failed = [r for r in results if not r.success]
    
    if successful:
        action = 'previewed' if file_manager.dry_run else 'completed successfully'
        console.print(f"[green]✅ {len(successful)} operation(s) {action}[/green]")
    
    if failed:
        console.print(f"[red]❌ {len(failed)} operation(s) failed[/red]")
        for result in failed:
            console.print(f"[red]  • {result.message}[/red]")
        raise click.ClickException('One or more file operations failed.')


if __name__ == "__main__":
    main()