"""Interactive installer task. No account access and no authentication prompts."""
import subprocess
import connections as con

def prepare():
    try:
        con.install_cli()
        con.remember(cli_setup_error='')
    except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        reason=str(exc) if isinstance(exc,RuntimeError) else 'CLIの導入を完了できませんでした。'
        con.remember(cli_setup_error=reason[:260])
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(prepare())
