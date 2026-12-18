"""Argus CLI entry point."""

from pathlib import Path

import typer

app = typer.Typer(
    name="argus",
    help="Deterministic security enforcement layer for AI agents.",
    no_args_is_help=True,
    add_completion=False,
)


def _register() -> None:
    from argus.cli.audit import audit_command
    from argus.cli.demo import demo_command
    from argus.cli.run import run_command
    from argus.cli.scan import scan_command
    from argus.cli.serve import serve_command

    # Register all commands directly so they work as first-class commands
    # (not groups), matching `argus run`, `argus scan <target>`, `argus demo`, `argus audit` patterns.
    app.command(name="run")(run_command)
    app.command(name="scan")(scan_command)
    app.command(name="demo")(demo_command)
    app.command(name="audit")(audit_command)
    app.command(name="serve")(serve_command)


_register()

config_app = typer.Typer()
app.add_typer(config_app, name="config")


@config_app.command("validate")
def validate_config(config: Path = typer.Argument(Path("argus.yaml"))):
    import yaml

    from argus.llm.config import model_config_from_raw
    from argus.policy.config import load_gateway_config
    from argus.security.exceptions import ConfigValidationError

    try:
        from argus.cli.serve import auth_config

        raw = yaml.safe_load(config.read_text())
        raw = {} if raw is None else raw
        model_config_from_raw(raw)
        load_gateway_config(raw)
        auth_config(raw)
    except (OSError, yaml.YAMLError, ConfigValidationError) as exc:
        typer.echo(
            str(exc) if isinstance(exc, ConfigValidationError) else "Cannot read YAML",
            err=True,
        )
        raise typer.Exit(2)
    typer.echo("Configuration valid")
