import secrets
from pathlib import Path

if __name__ == "__main__":
    target = Path(".env")
    if not target.exists():
        text = Path(".env.example").read_text()
        with target.open("x") as out:
            for line in text.splitlines():
                print(line.replace("replace-on-setup", secrets.token_hex(18)), file=out)
        target.chmod(0o600)
