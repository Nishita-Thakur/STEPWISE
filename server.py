# Local use only: this runs whatever code it is given.
import json, pathlib, re, shutil, subprocess, sys, tempfile
from flask import Flask, request, send_file

HERE = pathlib.Path(__file__).parent.resolve()
app = Flask(__name__)

@app.get("/")
def home():
    return send_file(HERE / "index.html")

ZERO = {"c": "#include <stdlib.h>\nvoid *__wrap_malloc(size_t n) { return calloc(1, n ? n : 1); }\n",
"cpp": """#include <cstdlib>
#include <new>
void *operator new(std::size_t n) { if (void *p = std::calloc(1, n ? n : 1)) return p; throw std::bad_alloc(); }
void operator delete(void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }
"""}

def sh(cmd, d, **kw):
    return subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=40, **kw)

@app.post("/run")
def run():
    q = request.get_json()
    lang = q.get("lang", "cpp")
    name = {"c": "main.c", "cpp": "main.cpp", "python": "main.py", "java": "Main.java"}[lang]
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        if lang == "java":
            # use whatever class name the person wrote: the public one, else the one holding main
            code = q["code"]
            found = re.findall(r"public\s+(?:final\s+)?class\s+(\w+)", code) or re.findall(r"\bclass\s+(\w+)", code.split("static void main")[0])[-1:]
            main_class = found[0] if found else "Main"
            name = main_class + ".java"
        (d / name).write_text(q["code"])
        (d / "input.txt").write_text(q.get("input", ""))
        try:
            if lang == "python":
                r = sh([sys.executable, str(HERE / "pytrace.py")], d)
            elif lang == "java":
                if not shutil.which("javac"):
                    return {"error": "Java needs a JDK. Install one and make sure javac is on PATH."}
                c = sh(["javac", "-g", name], d)
                if c.returncode: return {"error": c.stderr}
                r = sh(["java", str(HERE / "Tracer.java"), main_class], d)
            else:
                cc, ext = ("gcc", "c") if lang == "c" else ("g++", "cpp")
                (d / f"zero.{ext}").write_text(ZERO[lang])
                z = sh([cc, "-c", f"zero.{ext}", "-o", "zero.o"], d)
                if z.returncode: return {"error": z.stderr}
                extra = ["-Wl,--wrap=malloc"] if lang == "c" else []
                c = sh([cc, "-g", "-O0", "-ftrivial-auto-var-init=zero", name, "zero.o", "-o", "prog.exe", *extra], d)
                if c.returncode: return {"error": c.stderr}
                r = sh(["gdb", "-q", "-batch", "-x", str(HERE / "tracer.py"), "prog.exe"], d)
        except subprocess.TimeoutExpired:
            return {"error": "Timed out. Check for an infinite loop."}
        except FileNotFoundError as e:
            return {"error": f"Tool not found: {e.filename}"}
        if not (d / "trace.json").exists():
            return {"error": r.stderr or "Tracing failed."}
        return json.loads((d / "trace.json").read_text(errors="replace"))

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
