import subprocess, tempfile, os
from .base import LLM

class ClaudeCLI(LLM):
    """Kurulu `claude` komutunu (Claude Code) tek seferlik, araçsız sohbet için kullanır.
    API anahtarı gerekmez; oturum açık olması yeter."""
    name = "claude_cli"

    def __init__(self, model="sonnet", timeout=900, **_):
        super().__init__()
        self.model = model
        self.timeout = timeout

    supports_images = True

    def complete(self, system, user, images=None):
        with tempfile.TemporaryDirectory() as tmp:  # proje CLAUDE.md'lerinin karışmaması için boş dizin
            cmd = ["claude", "-p", "--model", self.model, "--no-session-persistence",
                   "--system-prompt", system, "--output-format", "text"]
            if images:   # görseller yalnızca Read aracıyla açılır
                dirs = sorted({os.path.dirname(os.path.abspath(i)) for i in images})
                cmd += ["--tools", "Read", "--allowedTools", "Read"]
                for d in dirs:
                    cmd += ["--add-dir", d]
                user = "Önce şu görsel dosyalarını Read aracıyla aç:\n" + "\n".join(os.path.abspath(i) for i in images) + "\n\n" + user
            else:
                cmd += ["--tools", ""]
            r = subprocess.run(cmd, input=user, capture_output=True, text=True,
                               timeout=self.timeout, cwd=tmp)
        if r.returncode != 0:
            raise RuntimeError(f"claude komutu hata verdi ({r.returncode}): {r.stderr[:500]}")
        return r.stdout
