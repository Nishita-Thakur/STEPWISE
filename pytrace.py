import collections, io, json, sys, types

steps, out, heap, error = [], io.StringIO(), {}, None

class Stop(BaseException): pass

def show(v, depth=0):
    if depth > 4: return "..."
    if v is None or isinstance(v, (bool, int, float, str, complex)): return repr(v)[:40]
    box = lambda k, xs: {"k": k, "v": [show(x, depth + 1) for x in list(xs)[:100]]}
    if isinstance(v, list): return box("vector", v)
    if isinstance(v, tuple): return box("tuple", v)
    if isinstance(v, collections.deque): return box("queue", v)
    if isinstance(v, (set, frozenset)): return box("set", v)
    if isinstance(v, dict):
        return {"k": "map", "v": [[show(a, depth+1), show(b, depth+1)] for a, b in list(v.items())[:100]]}
    if type(v).__module__ == "__main__" and hasattr(v, "__dict__"):
        key = hex(id(v))
        if key not in heap and len(heap) < 60:
            heap[key] = {}
            heap[key].update({a: show(b, depth + 1) for a, b in vars(v).items()})
        return {"k": "ptr", "to": key}
    return type(v).__name__

def trace(frame, event, arg):
    if frame.f_code.co_filename != "main.py": return None
    if event in ("line", "return"):
        heap.clear()
        stack, f = [], frame
        while f and f.f_code.co_filename == "main.py":
            stack.append({"func": f.f_code.co_name.replace("<module>", "main"), "vars": {
                k: show(v) for k, v in f.f_locals.items() if not k.startswith("__")
                and not isinstance(v, (types.FunctionType, types.ModuleType, type))}})
            f = f.f_back
        steps.append({"line": frame.f_lineno, "stack": stack, "heap": dict(heap), "out": out.getvalue()[-5000:]})
        if len(steps) >= 500: raise Stop
    return trace

code = open("main.py").read()
real = sys.stdout
sys.stdin, sys.stdout = open("input.txt"), out
try:
    compiled = compile(code, "main.py", "exec")
    sys.settrace(trace)
    exec(compiled, {"__name__": "__main__"})
except Stop:
    error = "Stopped at 500 steps"
except BaseException as e:
    error = f"{type(e).__name__}: {e}"
finally:
    sys.settrace(None)
json.dump({"steps": steps, "output": out.getvalue()[-5000:], "error": error}, open("trace.json", "w"))
