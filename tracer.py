# Runs inside GDB: steps through main.cpp and writes trace.json
import gdb, json, itertools

MAX_STEPS = 500

heap, todo = {}, []

def show(v, depth=0):
    if depth > 4: return "..."
    try:
        t = v.type.strip_typedefs()
        if t.code == gdb.TYPE_CODE_REF:
            return show(v.referenced_value(), depth)
        pp = gdb.default_visualizer(v)
        if pp:
            if not hasattr(pp, "children"): return str(pp.to_string())
            kids = [c for _, c in itertools.islice(pp.children(), 100)]
            name = str(t).replace("std::__cxx11::", "std::")
            kind = name.split("<")[0].replace("std::", "")
            if kind.endswith("map"):
                return {"k": "map", "v": [[show(k, depth+1), show(x, depth+1)] for k, x in zip(kids[::2], kids[1::2])]}
            return {"k": kind, "v": [show(c, depth+1) for c in kids]}
        if t.code == gdb.TYPE_CODE_PTR and t.target().strip_typedefs().code == gdb.TYPE_CODE_STRUCT:
            if int(v) == 0: return {"k": "ptr", "to": None}
            todo.append(v)
            return {"k": "ptr", "to": hex(int(v))}
        if t.code == gdb.TYPE_CODE_PTR:
            if int(v) == 0: return "null"
            if t.target().strip_typedefs().code == gdb.TYPE_CODE_INT:
                return v.string()[:40] if t.target().sizeof == 1 else "→ " + str(v.dereference())
            return "pointer"
        if t.code == gdb.TYPE_CODE_ARRAY:
            lo, hi = t.range()
            return {"k": "array", "v": [show(v[i], depth+1) for i in range(lo, min(hi+1, lo+50))]}
        if t.code == gdb.TYPE_CODE_STRUCT:
            return {"k": "obj", "v": {f.name: show(v[f], depth+1) for f in t.fields() if f.name}}
        if t.code == gdb.TYPE_CODE_INT and t.sizeof == 1:
            return chr(int(v) & 255)
        return str(v)
    except Exception:
        return "?"

def walk_heap():
    while todo and len(heap) < 60:
        p = todo.pop(0)
        key = hex(int(p))
        if key in heap: continue
        o = show(p.dereference())
        if isinstance(o, dict) and o.get("k") == "obj": heap[key] = o["v"]

def local_vars(frame):
    out, block, line = {}, frame.block(), frame.find_sal().line
    while block:
        for s in block:
            # skip variables whose declaration hasn't run yet
            if (s.is_argument or (s.is_variable and s.line < line)) and s.name not in out and not s.name.startswith("__"):
                out[s.name] = show(s.value(frame))
        if block.function: break
        block = block.superblock
    return out

def global_vars(frame):
    out, tab = {}, frame.find_sal().symtab
    for block in (tab.global_block(), tab.static_block()):
        for s in block:
            if s.is_variable and s.symtab.filename == tab.filename and not s.name.startswith("_") and "::" not in s.name:
                out[s.name] = show(s.value(frame))
    return out

def mine(f):
    s = f.find_sal().symtab
    return bool(s) and s.filename.endswith(("main.cpp", "main.c"))

def output():
    try: gdb.execute("call (int)fflush(0)", to_string=True)
    except gdb.error: pass
    return open("out.txt", errors="replace").read()[:5000]

steps, error, signals = [], None, []
def on_stop(e):
    if isinstance(e, gdb.SignalEvent): signals.append(e.stop_signal)
gdb.events.stop.connect(on_stop)
gdb.execute("set pagination off")
gdb.execute("start < input.txt > out.txt", to_string=True)
def set_breakpoints():
    # stop at every statement in main.cpp; library code then runs at full speed
    done = set()
    for e in gdb.newest_frame().find_sal().symtab.linetable():
        block = gdb.block_for_pc(e.pc)
        while block and not block.function: block = block.superblock
        if not block or e.pc in done or e.pc == block.start or e.line == 0: continue
        if block.function.name.startswith(("__", "_GLOBAL")): continue
        done.add(e.pc)
        gdb.Breakpoint("*" + hex(e.pc), internal=True).silent = True

def record():
    f = gdb.newest_frame()
    heap.clear(); todo.clear()
    stack, cur = [], f
    while cur and mine(cur):
        stack.append({"func": cur.name(), "vars": local_vars(cur)})
        cur = cur.older()
    g = global_vars(f)
    if g: stack.append({"func": "global", "vars": g})
    walk_heap()
    step = {"heap": dict(heap), "line": f.find_sal().line, "stack": stack, "out": output()}
    if not steps or steps[-1] != step: steps.append(step)

try:
    set_breakpoints()
    count = 0
    while gdb.selected_inferior().pid and count < MAX_STEPS:
        if signals:
            error = f"Program crashed ({signals[0]}) on line {steps[-1]['line']}"
            break
        if mine(gdb.newest_frame()): record()
        count += 1
        gdb.execute("continue", to_string=True)
except gdb.error as e:
    error = str(e)
final = open("out.txt", errors="replace").read()[:5000]
json.dump({"steps": steps, "output": final, "error": error}, open("trace.json", "w"))
